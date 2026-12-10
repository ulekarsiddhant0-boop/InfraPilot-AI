"""Telemetry processing and the human-approved sandbox incident lifecycle."""

import json
import logging
import math
import os
import re
import time
from datetime import datetime

from . import engine
from .accounts import ADMIN, OPERATOR, role_required
from .core import ApiError, PLANS, audit, dumps, meter, new_id, now, redact, slug, string, usage


LOG = logging.getLogger(__name__)
SUMMARY = "id,title,severity,status,source,created_at,updated_at"
TERMINAL = ("resolved", "rolled_back")
KINDS = {"metric", "log", "trace", "deploy"}


def milliseconds():
    return time.time_ns() // 1_000_000


def event_input(event, current):
    if not isinstance(event, dict):
        raise ApiError(400, "Each telemetry event must be an object.")
    kind = string(event.get("kind"), "telemetry kind", 12)
    ts = event.get("ts")
    if kind not in KINDS or type(ts) is not int or not current - 86_400_000 <= ts <= current + 60_000:
        raise ApiError(400, "Use a supported telemetry kind and a recent Unix timestamp in milliseconds.")
    event_id = string(event.get("id"), "event ID", 128)
    name = string(event.get("name"), "event name", 96)
    if not re.fullmatch(r"[A-Za-z0-9_.:-]+", event_id) or not re.fullmatch(r"[A-Za-z0-9_.:-]+", name):
        raise ApiError(400, "Use identifier characters in event IDs and event names.")
    value = event.get("value")
    if (value is not None or kind == "metric") and (
        type(value) not in (int, float) or not -1e12 <= value <= 1e12 or not math.isfinite(value)
    ):
        raise ApiError(400, "Metric values must be finite numbers in the supported range.")
    clean = {"id": event_id, "service": slug(event.get("service")), "ts": ts, "kind": kind, "name": redact(name)}
    if value is not None:
        clean["value"] = value
    for key, limit in (("level", 16), ("message", 1024), ("trace_id", 128)):
        if key in event:
            clean[key] = redact(string(event[key], key.replace("_", " "), limit, 0))
    if "parent_service" in event:
        clean["parent_service"] = slug(event["parent_service"])
    return clean


def save_events(tx, workspace_id, events, simulated):
    rows = [(workspace_id, e["id"], e["service"], e["ts"], e["kind"], int(simulated),
             dumps({**e, "simulated": simulated})) for e in events]
    return tx.many("INSERT INTO events VALUES (?,?,?,?,?,?,?) ON CONFLICT (workspace_id,id) DO NOTHING", rows)


def sandbox_samples(state, count, end=None):
    end = milliseconds() if end is None else end
    return [event for offset in reversed(range(count)) for event in engine.sample(state, end - offset * 1000)]


def seed_sandbox(tx, workspace_id):
    events = sandbox_samples(engine.initial_state(), 12)
    saved = save_events(tx, workspace_id, events, True)
    meter(tx, workspace_id, events=saved, processed=saved)


def event_feed(tx, workspace_id, *, service=None, kind=None, limit=100, simulated=None, since=None):
    clauses, params = ["workspace_id=?"], [workspace_id]
    for field, value in (("service", service), ("kind", kind), ("simulated", simulated)):
        if value is not None:
            clauses.append(f"{field}=?")
            params.append(value)
    if since is not None:
        clauses.append("ts>=?")
        params.append(since)
    rows = tx.all(f"SELECT payload FROM events WHERE {' AND '.join(clauses)} ORDER BY ts DESC,id DESC LIMIT ?",
                  *params, limit)
    return [json.loads(row["payload"]) for row in rows]


def add_telemetry(tx, workspace_id, data, queue_limit):
    raw = data.get("events")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 500:
        raise ApiError(400, "Send between one and 500 events per request.")
    current = milliseconds()
    events = [event_input(event, current) for event in raw]
    services = {row["id"] for row in tx.all("SELECT id FROM services WHERE workspace_id=?", workspace_id)}
    if any(e["service"] not in services or (e.get("parent_service") and e["parent_service"] not in services) for e in events):
        raise ApiError(400, "Register each emitting service and trace parent in this workspace first.")
    job = tx.one("SELECT pending,failed FROM jobs WHERE workspace_id=?", workspace_id)
    if job and not job["failed"] and job["pending"] >= queue_limit:
        raise ApiError(429, "The telemetry queue is full. Retry shortly.")
    accepted = save_events(tx, workspace_id, events, False)
    if accepted:
        meter(tx, workspace_id, events=accepted)
        tx.execute("""INSERT INTO jobs (workspace_id,due,pending) VALUES (?,?,?)
            ON CONFLICT (workspace_id) DO UPDATE SET pending=jobs.pending+excluded.pending,
            due=CASE WHEN jobs.failed=1 THEN excluded.due ELSE jobs.due END,
            attempts=CASE WHEN jobs.failed=1 THEN 0 ELSE jobs.attempts END, failed=0""",
            workspace_id, current + 400, accepted)
    return {"accepted": accepted, "duplicates": len(events) - accepted}


def get_incident(tx, workspace_id, incident_id):
    row = tx.one("SELECT * FROM incidents WHERE workspace_id=? AND id=?", workspace_id, incident_id)
    if not row:
        raise ApiError(404, "Incident unavailable.")
    return row


def present_incident(tx, row):
    workspace_id, incident_id = row["workspace_id"], row["id"]
    result = {key: row[key] for key in SUMMARY.split(",")} | json.loads(row["detail"])
    result["timeline"] = tx.all("""SELECT at,action,actor,detail FROM audit WHERE workspace_id=? AND incident_id=?
        ORDER BY seq""", workspace_id, incident_id)
    result["comments"] = tx.all("""SELECT author,body,at FROM comments WHERE workspace_id=? AND incident_id=?
        ORDER BY at,id LIMIT 200""", workspace_id, incident_id)
    result["rollback_available"] = bool(row["snapshot"] and row["status"] == "resolved" and tx.one("""
        SELECT i.id FROM incidents i JOIN workspaces w ON w.id=i.workspace_id
        WHERE i.workspace_id=? AND i.id=? AND w.active_scenario IS NULL AND i.id=(
            SELECT id FROM incidents WHERE workspace_id=i.workspace_id AND source='sandbox' ORDER BY created_at DESC,id DESC LIMIT 1
        )""", workspace_id, incident_id))
    return result


def _new_incident(tx, workspace, diagnosis, source, title, scenario=None, incident_id=None):
    workspace_id = workspace["id"]
    if usage(tx, workspace_id)["investigations"] >= PLANS[workspace["plan"]]["investigations"]:
        raise ApiError(429, "This workspace reached its monthly investigation limit.")
    incident_id = incident_id or new_id()
    detail = {**diagnosis, "scenario": scenario, "verification": None, "postmortem": None}
    if source == "observed":
        detail["recommendation"] = {"action": "", "service": diagnosis["causes"][0]["service"],
                                    "description": "Review the evidence with the service owner and apply your change policy."}
    status = "awaiting_approval" if source == "sandbox" and diagnosis["recommendation"]["action"] else "needs_review"
    at = now()
    tx.execute("""INSERT INTO incidents (workspace_id,id,title,severity,status,source,fingerprint,created_at,updated_at,detail)
        VALUES (?,?,?,?,?,?,?,?,?,?)""", workspace_id, incident_id, title, diagnosis["severity"], status, source,
        diagnosis["fingerprint"], at, at, dumps(detail))
    meter(tx, workspace_id, investigations=1, cost=diagnosis["cost_usd"])
    audit(tx, workspace_id, "Investigator", "incident.created", "Ranked causes and recorded supporting telemetry.", incident_id)
    return incident_id


def inject_fault(tx, workspace, session, scenario):
    role_required(session, OPERATOR)
    if not isinstance(scenario, str) or scenario not in engine.SCENARIOS:
        raise ApiError(400, "Choose a supported sandbox failure.")
    if workspace["active_scenario"]:
        raise ApiError(409, "Resolve or reset the active sandbox scenario first.")
    workspace_id = workspace["id"]
    end = milliseconds()
    healthy = engine.initial_state()
    fault = engine.inject(healthy, scenario, end - 8000)
    readings = sandbox_samples(healthy, 12, end - 9000) + sandbox_samples(fault, 9, end)
    diagnosis = engine.investigate(readings)
    if not diagnosis:
        raise ApiError(503, "The investigator needs more evidence to open this incident.")
    incident_id = new_id()
    audit(tx, workspace_id, session["email"], "sandbox.injected", engine.SCENARIOS[scenario]["name"], incident_id)
    created = _new_incident(tx, workspace, diagnosis, "sandbox", engine.SCENARIOS[scenario]["name"], scenario, incident_id)
    saved = save_events(tx, workspace_id, readings, True)
    meter(tx, workspace_id, events=saved, processed=saved)
    tx.execute("UPDATE workspaces SET sandbox_state=?,active_scenario=? WHERE id=?", dumps(fault), scenario, workspace_id)
    return {"incident_id": created}


def reset_sandbox(tx, workspace, session):
    role_required(session, OPERATOR)
    workspace_id = workspace["id"]
    tx.execute("UPDATE workspaces SET sandbox_state=?,active_scenario=NULL WHERE id=?", dumps(engine.initial_state()), workspace_id)
    # A reset invalidates prior approvals and makes their snapshots ineligible for restoration.
    tx.execute("UPDATE incidents SET snapshot=NULL WHERE workspace_id=? AND source='sandbox'", workspace_id)
    rows = tx.all("""SELECT id FROM incidents WHERE workspace_id=? AND source='sandbox'
        AND status NOT IN ('resolved','rolled_back')""", workspace_id)
    for row in rows:
        tx.execute("UPDATE incidents SET status='rolled_back',updated_at=? WHERE workspace_id=? AND id=?", now(), workspace_id, row["id"])
        audit(tx, workspace_id, session["email"], "sandbox.reset", "Reset scenario and revoked its recovery approval.", row["id"])
    seed_sandbox(tx, workspace_id)
    audit(tx, workspace_id, session["email"], "sandbox.reset", "Restored the isolated workspace to baseline.")
    return {"reset": True}


def _update_incident(tx, row, status, detail, snapshot):
    tx.execute("UPDATE incidents SET status=?,detail=?,snapshot=?,updated_at=? WHERE workspace_id=? AND id=?",
               status, dumps(detail), snapshot, now(), row["workspace_id"], row["id"])


def _postmortem(row, detail, verification):
    start = datetime.fromisoformat(row["created_at"])
    end = datetime.fromisoformat(now())
    elapsed = max(0, round((end - start).total_seconds()))
    baseline = int(os.getenv("INFRAPILOT_MANUAL_BASELINE_SECONDS", "900"))
    return {"summary": f"{row['title']} was resolved after the sandbox recovery passed its health checks.",
            "impact": f"{len(verification['checks'])} sandbox services checked. No customer impact measured.",
            "downtime_seconds": elapsed, "estimated_saved_seconds": max(0, baseline - elapsed),
            "assumed_manual_baseline_seconds": baseline,
            "follow_up": "Review the alert and recovery policy with the service owner before a production change.",
            "root_cause": detail["causes"][0]["reason"]}


def transition(tx, workspace, session, row, action, data):
    workspace_id, incident_id = row["workspace_id"], row["id"]
    actor = session["email"]
    status, detail, snapshot = row["status"], json.loads(row["detail"]), row["snapshot"]
    if action == "comments":
        body = redact(string(data.get("body"), "comment", 1000))
        tx.execute("INSERT INTO comments VALUES (?,?,?,?,?,?)", new_id(), workspace_id, incident_id, actor, body, now())
        audit(tx, workspace_id, actor, "incident.commented", "Added a comment to the incident.", incident_id)
        return present_incident(tx, row)
    role_required(session, OPERATOR)
    if action == "close" and row["source"] == "observed" and status == "needs_review":
        _update_incident(tx, row, "resolved", detail, None)
        audit(tx, workspace_id, actor, "incident.closed", "Closed after workspace review.", incident_id)
        return present_incident(tx, get_incident(tx, workspace_id, incident_id))
    if row["source"] != "sandbox":
        raise ApiError(403, "Recovery is restricted to isolated sandbox incidents.")
    if action == "approve" and status == "awaiting_approval":
        _update_incident(tx, row, "approved", detail, snapshot)
        audit(tx, workspace_id, actor, "recovery.approved", detail["recommendation"]["description"], incident_id)
    elif action == "execute" and status == "approved" and workspace["active_scenario"] == detail["scenario"]:
        _execute_recovery(tx, workspace, row, detail, actor)
    elif action == "rollback" and status in ("resolved", "verification_failed") and snapshot:
        latest = tx.one("""SELECT id FROM incidents WHERE workspace_id=? AND source='sandbox'
            ORDER BY created_at DESC,id DESC LIMIT 1""", workspace_id)
        if latest["id"] != incident_id or workspace["active_scenario"]:
            raise ApiError(409, "A newer sandbox run or active scenario prevents restoring this snapshot.")
        tx.execute("UPDATE workspaces SET sandbox_state=?,active_scenario=? WHERE id=?", snapshot, detail["scenario"], workspace_id)
        readings = sandbox_samples(json.loads(snapshot), 3)
        saved = save_events(tx, workspace_id, readings, True)
        meter(tx, workspace_id, events=saved, processed=saved)
        detail["rollback_verification"] = engine.verify(readings)
        _update_incident(tx, row, "rolled_back", detail, None)
        audit(tx, workspace_id, actor, "recovery.rolled_back", "Restored the pre-recovery sandbox snapshot and sampled its health.", incident_id)
    else:
        raise ApiError(409, "This action is unavailable in the current incident state.")
    return present_incident(tx, get_incident(tx, workspace_id, incident_id))


def _execute_recovery(tx, workspace, row, detail, actor):
    workspace_id, incident_id = row["workspace_id"], row["id"]
    snapshot = workspace["sandbox_state"]
    try:
        recovered = engine.recover(json.loads(snapshot), detail["recommendation"])
    except ValueError as error:
        raise ApiError(409, "The approved action is unavailable for this sandbox target.") from error
    audit(tx, workspace_id, actor, "recovery.executed", detail["recommendation"]["description"], incident_id)
    readings = sandbox_samples(recovered, 4)
    saved = save_events(tx, workspace_id, readings, True)
    meter(tx, workspace_id, events=saved, processed=saved)
    verification = engine.verify(readings)
    healthy = verification["healthy"]
    detail["verification"] = {**verification, "samples": verification["sample_count"],
                              "summary": "All sandbox services passed health checks." if healthy else "Health thresholds were missed. The pre-recovery state was restored."}
    tx.execute("UPDATE workspaces SET sandbox_state=?,active_scenario=? WHERE id=?",
               dumps(recovered) if healthy else snapshot, None if healthy else detail["scenario"], workspace_id)
    audit(tx, workspace_id, "Verifier", "recovery.verified" if healthy else "recovery.verification_failed",
          detail["verification"]["summary"], incident_id)
    if healthy:
        detail["postmortem"] = _postmortem(row, detail, verification)
        audit(tx, workspace_id, "Verifier", "postmortem.generated", "Recorded recovery outcome and follow-up.", incident_id)
    else:
        audit(tx, workspace_id, "Verifier", "recovery.auto_rolled_back", "Restored the pre-recovery simulator state.", incident_id)
    _update_incident(tx, row, "resolved" if healthy else "verification_failed", detail, snapshot if healthy else None)


def overview(tx, workspace):
    workspace_id = workspace["id"]
    services = tx.all("SELECT id,name,description,environment FROM services WHERE workspace_id=? ORDER BY name", workspace_id)
    events = event_feed(tx, workspace_id, limit=450)
    latest = {}
    has_telemetry = set()
    for event in events:
        if event["simulated"] and any(service["id"] == event["service"] and service["environment"] != "sandbox" for service in services):
            continue
        has_telemetry.add(event["service"])
        if event["kind"] == "metric" and event["name"] in ("error_rate", "latency_ms"):
            latest.setdefault((event["service"], event["name"]), event["value"])
    for service in services:
        ident = service["id"]
        if ident not in has_telemetry:
            service["status"] = "unknown"
        elif latest.get((ident, "error_rate"), 0) >= .07 or latest.get((ident, "latency_ms"), 0) >= 245:
            service["status"] = "degraded"
        else:
            service["status"] = "healthy"
    return {"services": services, "edges": tx.all("SELECT source,target FROM edges WHERE workspace_id=? ORDER BY source,target", workspace_id),
            "incidents": tx.all(f"SELECT {SUMMARY} FROM incidents WHERE workspace_id=? ORDER BY created_at DESC,id DESC LIMIT 100", workspace_id),
            "events": events, "usage": usage(tx, workspace_id), "scenarios": list(engine.SCENARIOS.values()),
            "sandbox": {"active": workspace["active_scenario"]}}


def register_service(tx, workspace, session, data):
    role_required(session, ADMIN)
    workspace_id = workspace["id"]
    ident = slug(data.get("id"))
    name = string(data.get("name"), "service name", 60)
    description = string(data.get("description", ""), "description", 240, 0)
    if usage(tx, workspace_id)["services"] >= PLANS[workspace["plan"]]["services"]:
        raise ApiError(429, "This workspace reached its registered-service limit.")
    result = tx.execute("INSERT INTO services VALUES (?,?,?,?,?) ON CONFLICT (workspace_id,id) DO NOTHING",
                        workspace_id, ident, name, description, "observed")
    if not result.rowcount:
        raise ApiError(409, "This service ID is already registered.")
    audit(tx, workspace_id, session["email"], "service.registered", ident)
    return {"id": ident, "name": name, "description": description, "environment": "observed"}


def register_edge(tx, workspace_id, session, data):
    role_required(session, ADMIN)
    source, target = slug(data.get("source")), slug(data.get("target"))
    services = {row["id"] for row in tx.all("SELECT id FROM services WHERE workspace_id=?", workspace_id)}
    if source == target or not {source, target} <= services:
        raise ApiError(400, "Choose two distinct registered services.")
    result = tx.execute("INSERT INTO edges VALUES (?,?,?) ON CONFLICT (workspace_id,source,target) DO NOTHING", workspace_id, source, target)
    if result.rowcount:
        audit(tx, workspace_id, session["email"], "dependency.registered", f"{source} calls {target}.")
    return {"source": source, "target": target}


def process_jobs(db, shutdown, provider=None):
    while not shutdown.wait(.2):
        try:
            with db.transaction() as tx:
                jobs = tx.all("SELECT workspace_id FROM jobs WHERE failed=0 AND due<=? ORDER BY due LIMIT 8", milliseconds())
            for job in jobs:
                if shutdown.is_set():
                    return
                _process_job(db, job["workspace_id"], provider)
        except Exception:
            LOG.exception("telemetry_worker_error")
            shutdown.wait(1)


def _process_job(db, workspace_id, provider):
    try:
        with db.transaction() as tx:
            job = tx.one("SELECT * FROM jobs WHERE workspace_id=? AND failed=0", workspace_id)
            if not job or job["due"] > milliseconds():
                return
            workspace = tx.one("SELECT id,plan FROM workspaces WHERE id=?", workspace_id)
            can_investigate = usage(tx, workspace_id)["investigations"] < PLANS[workspace["plan"]]["investigations"]
            events = event_feed(tx, workspace_id, limit=6000, simulated=0, since=milliseconds() - 120_000) if can_investigate else []
            edges = tx.all("SELECT source,target FROM edges WHERE workspace_id=?", workspace_id) if events else []
        diagnosis = engine.investigate(events, edges) if events else None
        if diagnosis and provider:
            with db.transaction() as tx:
                if _open_fingerprint(tx, workspace_id, diagnosis["fingerprint"]):
                    provider_for_job = None
                else:
                    provider_for_job = provider
            if provider_for_job:
                diagnosis = engine.investigate(events, edges, mode="hybrid", provider=provider_for_job) or diagnosis
        with db.transaction(write=True) as tx:
            workspace = tx.lock_workspace(workspace_id)
            current = tx.one("SELECT * FROM jobs WHERE workspace_id=?", workspace_id)
            if not current or current["due"] != job["due"] or current["failed"]:
                return
            if diagnosis and not _open_fingerprint(tx, workspace_id, diagnosis["fingerprint"]):
                if usage(tx, workspace_id)["investigations"] < PLANS[workspace["plan"]]["investigations"]:
                    root = diagnosis["causes"][0]["service"]
                    _new_incident(tx, workspace, diagnosis, "observed", f"Anomalous telemetry on {root}")
            meter(tx, workspace_id, processed=job["pending"])
            if current["pending"] > job["pending"]:
                tx.execute("UPDATE jobs SET pending=pending-?,due=?,attempts=0 WHERE workspace_id=?",
                           job["pending"], milliseconds() + 400, workspace_id)
            else:
                tx.execute("DELETE FROM jobs WHERE workspace_id=?", workspace_id)
    except Exception:
        LOG.exception("investigation_job_failed workspace_id=%s", workspace_id)
        with db.transaction(write=True) as tx:
            tx.lock_workspace(workspace_id)
            current = tx.one("SELECT attempts FROM jobs WHERE workspace_id=?", workspace_id)
            if current:
                attempts = current["attempts"] + 1
                tx.execute("UPDATE jobs SET attempts=?,due=?,failed=? WHERE workspace_id=?", attempts,
                           milliseconds() + min(16, 2**attempts) * 1000, int(attempts >= 5), workspace_id)


def _open_fingerprint(tx, workspace_id, fingerprint):
    return tx.one("""SELECT id FROM incidents WHERE workspace_id=? AND source='observed'
        AND fingerprint=? AND status NOT IN ('resolved','rolled_back') LIMIT 1""", workspace_id, fingerprint)
