"""Shared validation, identities, usage limits and append-only audit writes."""

import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import UTC, datetime


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def dumps(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, allow_nan=False, separators=(",", ":"))


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def new_id():
    return secrets.token_hex(12)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=64 * 1024**2)
    return f"{salt}:{key.hex()}"


def valid_password(password, encoded):
    return hmac.compare_digest(encoded, password_hash(password, encoded.split(":", 1)[0]))


def string(value, label, limit, minimum=1):
    if not isinstance(value, str):
        raise ApiError(400, f"Enter a valid {label}.")
    value = value.strip()
    if not minimum <= len(value) <= limit or any(ord(char) < 32 for char in value):
        raise ApiError(400, f"{label.capitalize()} must contain {minimum}–{limit} characters.")
    return value


def email_address(value):
    value = string(value, "email address", 254).casefold()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
        raise ApiError(400, "Enter a valid email address.")
    return value


def slug(value):
    value = string(value, "service ID", 48)
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", value):
        raise ApiError(400, "Use a lowercase service ID with letters, numbers, and single hyphens.")
    return value


def redact(value):
    value = re.sub(r"(?i)\bbearer\s+[\w.\-/+=]+", "Bearer [redacted]", value)
    value = re.sub(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token|authorization)([\s:=]+)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)", r"\1\2[redacted]", value)
    value = re.sub(r"(?i)\b(?:sk_(?:live|test)_[a-z0-9]+|gh[pousr]_[a-z0-9]+|AKIA[A-Z0-9]{16})\b", "[redacted]", value)
    return re.sub(r"(://[^:\s/]+:)[^@\s/]+@", r"\1[redacted]@", value)


PLANS = {
    key: {"id": key, "name": key.title(), "price": price,
          "services": int(os.getenv(f"PLAN_{key.upper()}_SERVICES", services)),
          "investigations": int(os.getenv(f"PLAN_{key.upper()}_INVESTIGATIONS", investigations))}
    for key, price, services, investigations in (
        ("starter", 29, 12, 100), ("growth", 99, 40, 500), ("business", 299, 150, 2500)
    )
}


def usage(tx, workspace_id):
    counter = tx.one("SELECT events, processed_events, investigations, cost_usd FROM usage WHERE workspace_id=? AND month=?",
                     workspace_id, now()[:7])
    counter = counter or {"events": 0, "processed_events": 0, "investigations": 0, "cost_usd": 0}
    counter["services"] = tx.one("SELECT count(*) AS n FROM services WHERE workspace_id=?", workspace_id)["n"]
    return counter


def meter(tx, workspace_id, *, events=0, processed=0, investigations=0, cost=0):
    tx.execute("""INSERT INTO usage VALUES (?,?,?,?,?,?) ON CONFLICT (workspace_id,month) DO UPDATE SET
        events=usage.events+excluded.events, processed_events=usage.processed_events+excluded.processed_events,
        investigations=usage.investigations+excluded.investigations, cost_usd=usage.cost_usd+excluded.cost_usd""",
        workspace_id, now()[:7], events, processed, investigations, cost)


def audit(tx, workspace_id, actor, action, detail, incident_id=None):
    previous = tx.one("SELECT seq,hash FROM audit WHERE workspace_id=? ORDER BY seq DESC LIMIT 1", workspace_id)
    row = {"workspace_id": workspace_id, "seq": previous["seq"] + 1 if previous else 1,
           "incident_id": incident_id, "at": now(), "action": action, "actor": actor, "detail": detail,
           "previous_hash": previous["hash"] if previous else "0" * 64}
    tx.execute("INSERT INTO audit VALUES (?,?,?,?,?,?,?,?,?)", *row.values(), digest(dumps(row)))


def audit_chain(tx, workspace_id):
    previous = "0" * 64
    verified = True
    rows = tx.all("SELECT * FROM audit WHERE workspace_id=? ORDER BY seq", workspace_id)
    for seq, row in enumerate(rows, 1):
        payload = {key: value for key, value in row.items() if key != "hash"}
        verified &= row["seq"] == seq and row["previous_hash"] == previous and row["hash"] == digest(dumps(payload))
        previous = row["hash"]
    return {"entries": list(reversed(rows[-200:])), "verified": verified}
