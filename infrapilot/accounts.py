"""Tenant membership and revocable cookie sessions."""

import secrets
import time

from . import engine
from .core import ApiError, audit, digest, dumps, email_address, new_id, now, password_hash, string, valid_password


SESSION_SECONDS = 60 * 60 * 24 * 7
_DUMMY_HASH = "0" * 32 + ":" + "0" * 128
ADMIN = {"owner", "admin"}
OPERATOR = ADMIN | {"approver"}


def role_required(session, roles):
    if session["role"] not in roles:
        raise ApiError(403, "Your workspace role cannot perform this action.")


def session_for(tx, token):
    if not token:
        return None
    return tx.one("""SELECT u.id AS user_id,u.email,w.id AS workspace_id,w.name,w.plan,m.role
        FROM sessions s JOIN users u ON u.id=s.user_id JOIN workspaces w ON w.id=s.workspace_id
        JOIN memberships m ON m.user_id=s.user_id AND m.workspace_id=s.workspace_id
        WHERE s.hash=? AND s.expires>?""", digest(token), int(time.time()))


def workspace(session):
    return {"id": session["workspace_id"], "name": session["name"], "plan": session["plan"], "role": session["role"]}


def present_session(tx, session):
    if not session:
        return {"user": None}
    workspaces = tx.all("""SELECT w.id,w.name,w.plan,m.role FROM memberships m JOIN workspaces w ON w.id=m.workspace_id
        WHERE m.user_id=? ORDER BY w.name,w.id""", session["user_id"])
    return {"user": {"id": session["user_id"], "email": session["email"]},
            "workspace": workspace(session), "workspaces": workspaces}


def _issue(tx, user_id, workspace_id, old_token):
    if old_token:
        tx.execute("DELETE FROM sessions WHERE hash=?", digest(old_token))
    tx.execute("DELETE FROM sessions WHERE expires<=?", int(time.time()))
    token = secrets.token_urlsafe(32)
    tx.execute("INSERT INTO sessions VALUES (?,?,?,?)", digest(token), user_id, workspace_id,
               int(time.time()) + SESSION_SECONDS)
    return token


def register(db, data, old_token, seed, demo=False):
    user_id, workspace_id = new_id(), new_id()
    email = f"demo-{user_id[:12]}@sandbox.invalid" if demo else email_address(data.get("email"))
    if not demo and email.endswith("@sandbox.invalid"):
        raise ApiError(400, "Choose an email address outside the reserved sandbox domain.")
    password = None if demo else string(data.get("password"), "password", 128, 12)
    name = "Demo workspace" if demo else string(data.get("workspace"), "workspace name", 70)
    encoded = "disabled" if demo else password_hash(password)
    with db.transaction(write=True) as tx:
        created = tx.execute("INSERT INTO users VALUES (?,?,?) ON CONFLICT (email) DO NOTHING", user_id, email, encoded)
        if not created.rowcount:
            raise ApiError(409, "An account with that email already exists.")
        tx.execute("INSERT INTO workspaces VALUES (?,?,?,?,NULL,?)", workspace_id, name, "starter",
                   dumps(engine.initial_state()), int(demo))
        tx.execute("INSERT INTO memberships VALUES (?,?,?)", workspace_id, user_id, "owner")
        for service in engine.DEFAULT_SERVICES:
            tx.execute("INSERT INTO services VALUES (?,?,?,?,?)", workspace_id, service["id"], service["name"],
                       service["description"], "sandbox")
        for edge in engine.DEFAULT_EDGES:
            tx.execute("INSERT INTO edges VALUES (?,?,?)", workspace_id, edge["source"], edge["target"])
        seed(tx, workspace_id)
        audit(tx, workspace_id, email, "workspace.created", name)
        token = _issue(tx, user_id, workspace_id, old_token)
        return present_session(tx, session_for(tx, token)), token


def login(db, data, old_token):
    email = email_address(data.get("email"))
    password = string(data.get("password"), "password", 128)
    with db.transaction() as tx:
        user = tx.one("SELECT * FROM users WHERE email=?", email)
    encoded = user["password_hash"] if user and user["password_hash"] != "disabled" else _DUMMY_HASH
    if not valid_password(password, encoded):
        raise ApiError(401, "The email or password is incorrect.")
    with db.transaction(write=True) as tx:
        first = tx.one("""SELECT workspace_id FROM memberships WHERE user_id=?
            ORDER BY CASE WHEN role='owner' THEN 0 ELSE 1 END, workspace_id LIMIT 1""", user["id"])
        token = _issue(tx, user["id"], first["workspace_id"], old_token)
        return present_session(tx, session_for(tx, token)), token


def switch_workspace(tx, session, token, target):
    membership = tx.one("SELECT role FROM memberships WHERE user_id=? AND workspace_id=?", session["user_id"], target)
    if not membership:
        raise ApiError(404, "Workspace unavailable.")
    tx.execute("UPDATE sessions SET workspace_id=? WHERE hash=?", target, digest(token))
    return present_session(tx, session_for(tx, token))


def add_member(tx, session, data):
    role_required(session, ADMIN)
    email = email_address(data.get("email"))
    role = data.get("role")
    permitted = {"viewer", "approver"} | ({"admin"} if session["role"] == "owner" else set())
    if not isinstance(role, str) or role not in permitted:
        raise ApiError(400, "Choose a role that you can grant.")
    target = tx.one("SELECT id FROM users WHERE email=? AND password_hash<>'disabled'", email)
    if not target:
        raise ApiError(404, "Ask this teammate to create an account first.")
    workspace_id = session["workspace_id"]
    existing = tx.one("SELECT role FROM memberships WHERE workspace_id=? AND user_id=?", workspace_id, target["id"])
    if existing:
        raise ApiError(409, "This teammate is already a member.")
    tx.execute("INSERT INTO memberships VALUES (?,?,?)", workspace_id, target["id"], role)
    audit(tx, workspace_id, session["email"], "workspace.member_added", f"{email} joined as {role}.")
    return {"email": email, "role": role}


def create_key(tx, session):
    role_required(session, ADMIN)
    workspace_id = session["workspace_id"]
    tx.execute("DELETE FROM ingest_keys WHERE workspace_id=?", workspace_id)
    key = "ip_ingest_" + secrets.token_urlsafe(32)
    tx.execute("INSERT INTO ingest_keys VALUES (?,?,?)", digest(key), workspace_id, now())
    audit(tx, workspace_id, session["email"], "ingestion.key_rotated", "Issued a new telemetry key and revoked the previous key.")
    return {"key": key}
