import hashlib
import hmac
import http.cookiejar
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


WEBHOOK_TEST_SECRET = "whsec_fixture"


class Client:
    def __init__(self, url):
        self.url = url
        self.opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, path, method="GET", payload=None, headers=None):
        request_headers = {"Accept": "application/json"}
        body = None
        if payload is not None:
            request_headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")
        request_headers.update(headers or {})
        request = Request(self.url + path, data=body, method=method, headers=request_headers)
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            body = response.read().decode("utf-8")
            if response.headers.get_content_type() == "application/json":
                body = json.loads(body)
            return response.status, body


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        cls.url = f"http://127.0.0.1:{port}"
        cls.run_id = uuid4().hex[:10]
        cls.postgres_url = os.environ.get("INFRAPILOT_TEST_DATABASE_URL")
        folder = tempfile.TemporaryDirectory(prefix="infrapilot-http-")
        cls.addClassCleanup(folder.cleanup)
        base = Path(folder.name)
        cls.database_path = base / "workspace.sqlite3"
        log_path = base / "server.log"
        env = {
            key: value for key, value in os.environ.items()
            if not key.startswith(("INFRAPILOT_", "STRIPE_")) and key != "DATABASE_URL"
        }
        env["INFRAPILOT_DB"] = str(cls.database_path)
        env["STRIPE_WEBHOOK_SECRET"] = WEBHOOK_TEST_SECRET
        if cls.postgres_url:
            env["DATABASE_URL"] = cls.postgres_url
        with log_path.open("wb") as log:
            server = subprocess.Popen(
                [sys.executable, "-m", "infrapilot", "--host", "127.0.0.1", "--port", str(port)],
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )

        def stop_server():
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)

        cls.addClassCleanup(stop_server)
        health = Client(cls.url)
        ready_by = time.monotonic() + 12
        while time.monotonic() < ready_by and server.poll() is None:
            try:
                status, _ = health.request("/healthz")
                if status == 200:
                    return
            except URLError:
                pass
            time.sleep(0.05)
        raise RuntimeError(f"InfraPilot failed to start:\n{log_path.read_text(encoding='utf-8', errors='replace')}")

    def assert_success(self, result):
        status, payload = result
        self.assertIn(status, (200, 201, 202, 204), payload)
        return payload

    def assert_denied(self, result, *codes):
        status, payload = result
        self.assertIn(status, codes, payload)

    def signup(self, client, name, workspace):
        credentials = {"email": f"{name}-{self.run_id}@example.test", "password": "local-test-passphrase"}
        self.assert_success(client.request("/api/auth/signup", "POST", {**credentials, "workspace": workspace}))
        return credentials

    def test_signup_login_logout_and_ui(self):
        browser = Client(self.url)
        status, html = browser.request("/")
        self.assertEqual(status, 200)
        self.assertIn("InfraPilot", html)
        self.assert_denied(browser.request("/api/overview"), 401, 403)

        credentials = self.signup(browser, "operator", "Operator Tenant")
        session = self.assert_success(browser.request("/api/session"))
        self.assertEqual(session["user"]["email"], credentials["email"])
        self.assertEqual(session["workspace"]["name"], "Operator Tenant")

        self.assert_success(browser.request("/api/auth/logout", "POST", {}))
        self.assert_denied(browser.request("/api/overview"), 401, 403)
        self.assert_denied(
            browser.request("/api/auth/login", "POST", {**credentials, "password": "invalid-password"}),
            400, 401, 403,
        )
        self.assert_success(browser.request("/api/auth/login", "POST", credentials))
        self.assert_success(browser.request("/api/overview"))

    def test_ingestion_authentication_and_replay(self):
        browser = Client(self.url)
        self.assert_success(browser.request("/api/auth/demo", "POST", {}))
        overview = self.assert_success(browser.request("/api/overview"))
        self.assertTrue(overview["services"])
        service = overview["services"][0]
        event = {
            "id": "http-replay-001",
            "service": service.get("slug", service.get("id", service.get("name"))),
            "ts": time.time_ns() // 1_000_000,
            "kind": "metric",
            "name": "latency_ms",
            "value": 8,
        }
        sender = Client(self.url)
        body = {"events": [event]}
        self.assert_denied(sender.request("/api/ingest", "POST", body), 401, 403)
        key = self.assert_success(browser.request("/api/keys", "POST", {}))["key"]
        authorization = {"Authorization": f"Bearer {key}"}
        accepted = self.assert_success(sender.request("/api/ingest", "POST", body, authorization))
        self.assertEqual((accepted["accepted"], accepted["duplicates"]), (1, 0))
        replay = self.assert_success(sender.request("/api/ingest", "POST", body, authorization))
        self.assertEqual((replay["accepted"], replay["duplicates"]), (0, 1))

        concurrent_body = {"events": [{**event, "id": "http-concurrent-replay"}]}

        def concurrent_post(_):
            return Client(self.url).request("/api/ingest", "POST", concurrent_body, authorization)

        with ThreadPoolExecutor(max_workers=4) as clients:
            results = [self.assert_success(result) for result in clients.map(concurrent_post, range(4))]
        self.assertEqual(sum(result["accepted"] for result in results), 1)
        self.assertEqual(sum(result["duplicates"] for result in results), 3)

    def test_observed_telemetry_worker_deduplicates_and_blocks_recovery(self):
        owner = Client(self.url)
        self.signup(owner, "telemetry", "Telemetry Tenant")
        service = "orders-http"
        self.assert_success(owner.request("/api/services", "POST", {"id": service, "name": "Order Intake"}))
        key = self.assert_success(owner.request("/api/keys", "POST", {}))["key"]
        sender = Client(self.url)
        authorization = {"Authorization": f"Bearer {key}"}
        initial_data = self.assert_success(owner.request("/api/overview"))
        processed_start = initial_data["usage"]["processed_events"]

        def metric_batch(label):
            now = time.time_ns() // 1_000_000
            return [
                {"id": f"{label}-{name}-{i}", "service": service, "ts": now - i * 1000,
                 "kind": "metric", "name": name, "value": value}
                for i in range(7)
                for name, value in (("error_rate", .22), ("latency_ms", 530))
            ]

        def overview_after(processed):
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                data = self.assert_success(owner.request("/api/overview"))
                if data["usage"]["processed_events"] >= processed:
                    return data
                time.sleep(.1)
            self.fail(f"The worker did not process {processed} total workspace events")

        events = metric_batch("first-burst")
        events.append({"id": "redaction-log", "service": service, "ts": time.time_ns() // 1_000_000,
                       "kind": "log", "name": "request-error", "level": "error",
                       "message": "Order unavailable password=sample-fixture-secret"})
        first = self.assert_success(sender.request("/api/ingest", "POST", {"events": events}, authorization))
        self.assertEqual(first["accepted"], len(events))
        overview = overview_after(processed_start + len(events))
        self.assertEqual(len(overview["incidents"]), 1)
        incident = overview["incidents"][0]
        self.assertEqual((incident["source"], incident["status"]), ("observed", "needs_review"))
        path = f"/api/incidents/{incident['id']}"
        detail = self.assert_success(owner.request(path))
        self.assertEqual(detail["causes"][0]["service"], service)
        self.assert_denied(owner.request(path + "/approve", "POST", {}), 403)
        logs = self.assert_success(owner.request(f"/api/events?service={service}&kind=log"))["events"]
        self.assertEqual(logs[0]["message"], "Order unavailable password=[redacted]")

        repeat = metric_batch("second-burst")
        second = self.assert_success(sender.request("/api/ingest", "POST", {"events": repeat}, authorization))
        self.assertEqual(second["accepted"], len(repeat))
        deduplicated = overview_after(processed_start + len(events) + len(repeat))
        self.assertEqual([item["id"] for item in deduplicated["incidents"]], [incident["id"]])
        closed = self.assert_success(owner.request(path + "/close", "POST", {}))
        self.assertEqual(closed["status"], "resolved")

    def test_signed_stripe_webhook_plan_updates_and_replay(self):
        owner = Client(self.url)
        self.signup(owner, "billing", "Billing Tenant")
        workspace = self.assert_success(owner.request("/api/session"))["workspace"]
        self.assertEqual(workspace["plan"], "starter")
        stripe = Client(self.url)
        webhook = "/api/billing/webhook"
        subscription = "sub_fixture_" + self.run_id
        initial = int(time.time())
        metadata = {"workspace_id": workspace["id"], "plan": "growth"}
        checkout = {
            "id": "evt_checkout_" + self.run_id,
            "created": initial,
            "livemode": False,
            "type": "checkout.session.completed",
            "data": {"object": {"metadata": metadata, "mode": "subscription", "payment_status": "paid",
                                "subscription": subscription}},
        }
        ended = {
            "id": "evt_ended_" + self.run_id,
            "created": initial + 1,
            "livemode": False,
            "type": "customer.subscription.deleted",
            "data": {"object": {"metadata": metadata, "id": subscription, "status": "canceled"}},
        }

        def stripe_headers(event, timestamp=initial):
            signed = f"{timestamp}.".encode() + json.dumps(event).encode("utf-8")
            signature = hmac.new(WEBHOOK_TEST_SECRET.encode(), signed, hashlib.sha256).hexdigest()
            return {"Stripe-Signature": f"t={timestamp},v1={signature}"}

        def plan():
            return self.assert_success(owner.request("/api/session"))["workspace"]["plan"]

        self.assert_denied(stripe.request(webhook, "POST", checkout), 400)
        self.assert_denied(stripe.request(webhook, "POST", checkout, stripe_headers(checkout, initial - 400)), 400)
        live_event = {**checkout, "livemode": True}
        self.assert_denied(stripe.request(webhook, "POST", live_event, stripe_headers(live_event)), 400)
        self.assertEqual(plan(), "starter")

        self.assert_success(stripe.request(webhook, "POST", checkout, stripe_headers(checkout)))
        self.assertEqual(plan(), "growth")
        self.assert_success(stripe.request(webhook, "POST", ended, stripe_headers(ended)))
        self.assertEqual(plan(), "starter")
        self.assert_success(stripe.request(webhook, "POST", checkout, stripe_headers(checkout)))
        self.assertEqual(plan(), "starter")
        audits = self.assert_success(owner.request("/api/audit"))["entries"]
        self.assertEqual(sum(row["action"] == "billing.plan_changed" for row in audits), 2)

    def test_sandbox_approval_execution_rollback_and_tenant_isolation(self):
        owner = Client(self.url)
        self.assert_success(owner.request("/api/auth/demo", "POST", {}))
        owner_session = self.assert_success(owner.request("/api/session"))
        viewer = Client(self.url)
        viewer_credentials = self.signup(viewer, "read-only", "Viewer Tenant")

        response = self.assert_success(owner.request("/api/sandbox/inject", "POST", {"scenario": "database-exhaustion"}))
        path = f"/api/incidents/{response['incident_id']}"
        detail = self.assert_success(owner.request(path))
        self.assertEqual(detail["status"], "awaiting_approval")
        self.assert_denied(viewer.request(path), 403, 404)
        self.assert_denied(viewer.request(path + "/approve", "POST", {}), 403, 404)

        self.assert_success(owner.request("/api/settings/members", "POST", {
            "email": viewer_credentials["email"], "role": "viewer",
        }))
        self.assert_success(viewer.request("/api/session", "PATCH", {
            "workspace_id": owner_session["workspace"]["id"],
        }))
        self.assert_success(viewer.request(path))
        self.assert_denied(viewer.request(path + "/approve", "POST", {}), 403)
        self.assert_denied(owner.request(path + "/execute", "POST", {}), 400, 403, 409, 422)

        self.assert_success(owner.request(path + "/comments", "POST", {"body": "Reviewed sandbox telemetry."}))
        self.assert_success(owner.request(path + "/approve", "POST", {}))
        self.assertEqual(self.assert_success(owner.request(path))["status"], "approved")
        self.assert_success(owner.request(path + "/execute", "POST", {}))
        verified = self.assert_success(owner.request(path))
        self.assertEqual(verified["status"], "resolved")
        self.assertIs(verified["verification"]["healthy"], True)
        self.assertTrue(verified["postmortem"])
        self.assertGreaterEqual(len(verified["timeline"]), 3)
        self.assert_denied(viewer.request(path + "/rollback", "POST", {}), 403)
        self.assert_success(owner.request(path + "/rollback", "POST", {}))
        rolled_back = self.assert_success(owner.request(path))
        self.assertEqual(rolled_back["status"], "rolled_back")
        self.assertIs(rolled_back["rollback_verification"]["healthy"], False)

        audit = self.assert_success(owner.request("/api/audit"))
        self.assertIs(audit["verified"], True)
        actions = [entry["action"] for entry in reversed(audit["entries"])]
        outcomes = (
            "sandbox.injected", "incident.created", "incident.commented", "recovery.approved",
            "recovery.executed", "recovery.verified", "postmortem.generated", "recovery.rolled_back",
        )
        for outcome in outcomes:
            self.assertEqual(actions.count(outcome), 1, actions)
        recovery = ("recovery.approved", "recovery.executed", "recovery.verified", "recovery.rolled_back")
        self.assertEqual([action for action in actions if action in recovery], list(recovery))

        self.assert_audit_immutable(owner_session["workspace"]["id"])

    def assert_audit_immutable(self, workspace_id):
        if self.postgres_url:
            import psycopg

            with self.assertRaisesRegex(psycopg.errors.RaiseException, "audit records are append-only"):
                with psycopg.connect(self.postgres_url) as connection:
                    connection.execute("UPDATE audit SET actor=%s WHERE workspace_id=%s", ("altered", workspace_id))
        else:
            with closing(sqlite3.connect(self.database_path)) as connection, self.assertRaisesRegex(
                sqlite3.IntegrityError, "audit records are append-only"
            ):
                connection.execute("UPDATE audit SET actor=? WHERE workspace_id=?", ("altered", workspace_id))


if __name__ == "__main__":
    unittest.main()
