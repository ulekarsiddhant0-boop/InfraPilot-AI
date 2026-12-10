"""Same-origin JSON routes, static UI and bounded HTTP request handling."""

import json
import hmac
import logging
import mimetypes
import os
import re
import threading
import time
from collections import defaultdict, deque
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import accounts, operations
from .core import ApiError, PLANS, audit, audit_chain, digest, dumps, string, usage


LOG = logging.getLogger(__name__)
STATIC = Path(__file__).resolve().parents[1] / "static"
COOKIE = "infrapilot_session"
MAX_BODY = 1_048_576


class RateLimiter:
    def __init__(self):
        self.lock = threading.Lock()
        self.hits = defaultdict(deque)
        self.sweep_at = 0

    def check(self, scope, key, maximum, seconds=60):
        at = time.monotonic()
        with self.lock:
            if at >= self.sweep_at:
                self.sweep_at = at + 60
                self.hits = defaultdict(deque, {k: v for k, v in self.hits.items() if v[-1] > at - 60})
            visits = self.hits[(scope, key)]
            while visits and visits[0] <= at - seconds:
                visits.popleft()
            if len(visits) >= maximum:
                raise ApiError(429, "Too many requests. Try again shortly.")
            visits.append(at)


class Server(ThreadingHTTPServer):
    request_queue_size = 64
    daemon_threads = False

    def __init__(self, address, db):
        self.db = db
        self.limits = RateLimiter()
        self.slots = threading.BoundedSemaphore(32)
        self.origin = (os.getenv("INFRAPILOT_ORIGIN") or os.getenv("RENDER_EXTERNAL_URL") or "").rstrip("/")
        self.secure_cookie = os.getenv("INFRAPILOT_SECURE_COOKIE", "0") == "1"
        self.ingest_limit = int(os.getenv("INFRAPILOT_INGEST_REQUESTS_PER_MINUTE", "720"))
        self.queue_limit = int(os.getenv("INFRAPILOT_QUEUE_MAX_EVENTS", "20000"))
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            try:
                request.settimeout(1)
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nRetry-After: 2\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(12)
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "InfraPilot"
    sys_version = ""

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.respond()

    def do_HEAD(self):
        self.respond()

    def do_POST(self):
        self.respond()

    def do_PATCH(self):
        self.respond()

    def respond(self):
        started = time.monotonic()
        status = 500
        self.response_cookie = None
        try:
            url = urlsplit(self.path)
            method = "GET" if self.command == "HEAD" else self.command
            if method == "GET" and not url.path.startswith("/api/"):
                status = self.read_public(url.path)
                return
            if method != "GET":
                self.check_origin()
                data = self.read_json()
            else:
                data = {}
            try:
                query = parse_qs(url.query, max_num_fields=8)
            except ValueError as error:
                raise ApiError(400, "Too many query fields.") from error
            status, payload = self.api(method, url.path, query, data)
            self.send_payload(status, dumps(payload).encode(), "application/json; charset=utf-8")
        except ApiError as error:
            status = error.status
            self.send_payload(status, dumps({"error": str(error)}).encode(), "application/json; charset=utf-8")
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            status = 499
        except Exception:
            LOG.exception("request_failed method=%s", self.command)
            self.send_payload(status, b'{"error":"The server could not complete this request."}', "application/json; charset=utf-8")
        finally:
            LOG.info("request method=%s status=%d elapsed_ms=%.1f", self.command, status, (time.monotonic() - started) * 1000)

    def check_origin(self):
        origin = self.headers.get("Origin")
        wanted = self.server.origin or f"{'https' if self.server.secure_cookie else 'http'}://{self.headers.get('Host', '')}"
        if self.headers.get("Sec-Fetch-Site") == "cross-site" or (origin and origin != wanted):
            raise ApiError(403, "Send workspace requests from the application origin.")

    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise ApiError(415, "Send a JSON request body.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size < 0 or size > MAX_BODY:
                raise ApiError(413, "This request body exceeds one MiB.")
            self.raw_body = self.rfile.read(size)
            data = json.loads(self.raw_body)
        except (ValueError, RecursionError) as error:
            raise ApiError(400, "Send a well-formed JSON object.") from error
        if not isinstance(data, dict):
            raise ApiError(400, "Send a JSON object.")
        return data

    def send_payload(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if self.server.secure_cookie:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        if self.response_cookie is not None:
            age = accounts.SESSION_SECONDS if self.response_cookie else 0
            secure = "; Secure" if self.server.secure_cookie else ""
            self.send_header("Set-Cookie", f"{COOKIE}={self.response_cookie}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax{secure}")
        if status in {429, 503}:
            self.send_header("Retry-After", "2")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def read_public(self, path):
        if path == "/healthz":
            with self.server.db.transaction() as tx:
                tx.one("SELECT 1 AS ready")
            self.send_payload(200, b'{"status":"ok"}', "application/json; charset=utf-8")
        elif path == "/metrics":
            token = os.getenv("INFRAPILOT_METRICS_TOKEN", "")
            supplied = self.headers.get("Authorization", "")
            if token and not hmac.compare_digest(supplied.encode(), ("Bearer " + token).encode()):
                raise ApiError(401, "Supply a metrics token.")
            if not token and (self.server.secure_cookie or self.client_address[0] not in {"127.0.0.1", "::1"}):
                raise ApiError(404, "Page unavailable.")
            with self.server.db.transaction() as tx:
                values = tx.one("SELECT coalesce(sum(events),0) AS accepted,coalesce(sum(processed_events),0) AS processed,coalesce(sum(investigations),0) AS investigations FROM usage")
                jobs = tx.one("SELECT coalesce(sum(pending),0) AS pending,coalesce(sum(failed),0) AS failed FROM jobs")
            metrics = [f"infrapilot_{key}_total {value}\n" for key, value in values.items()]
            metrics += [f"infrapilot_queue_{key} {value}\n" for key, value in jobs.items()]
            self.send_payload(200, "".join(metrics).encode(), "text/plain; version=0.0.4; charset=utf-8")
        else:
            filename = "index.html" if path == "/" else path.lstrip("/")
            if not re.fullmatch(r"[a-zA-Z0-9_-]+\.(?:html|css|m?js|svg|webp|png|ico|woff2)", filename):
                raise ApiError(404, "Page unavailable.")
            asset = STATIC / filename
            if not asset.is_file():
                raise ApiError(404, "Page unavailable.")
            content_type = mimetypes.guess_type(asset)[0] or "application/octet-stream"
            self.send_payload(200, asset.read_bytes(), content_type)
        return 200

    def session_token(self):
        try:
            token = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            token = None
        return token.value if token and len(token.value) <= 64 else None

    def api(self, method, path, query, data):
        db = self.server.db
        token = self.session_token()
        ip = self.client_address[0]
        if method == "POST" and path in {"/api/auth/signup", "/api/auth/login", "/api/auth/demo"}:
            maximum = 6 if path.endswith(("signup", "demo")) else 18
            self.server.limits.check(path, ip, maximum)
            if path == "/api/auth/login":
                result, self.response_cookie = accounts.login(db, data, token)
            else:
                result, self.response_cookie = accounts.register(db, data, token, operations.seed_sandbox, path.endswith("demo"))
            return 200, result
        if method == "POST" and path == "/api/ingest":
            return 202, self.ingest(data)
        if method == "POST" and path == "/api/billing/webhook":
            from .billing import webhook

            return 200, webhook(db, self.raw_body, self.headers.get("Stripe-Signature", ""), data)
        self.server.limits.check("workspace", digest(token) if token else ip, 300)
        with db.transaction(write=method != "GET") as tx:
            session = accounts.session_for(tx, token)
            if path == "/api/session" and method == "GET":
                return 200, accounts.present_session(tx, session)
            if path == "/api/auth/logout" and method == "POST":
                if token:
                    tx.execute("DELETE FROM sessions WHERE hash=?", digest(token))
                self.response_cookie = ""
                return 200, {"signed_out": True}
            if not session:
                raise ApiError(401, "Sign in to open a workspace.")
            workspace_id = session["workspace_id"]
            if method == "GET":
                return 200, self.query_workspace(tx, session, path, query)
            if path == "/api/session" and method == "PATCH":
                target = string(data.get("workspace_id"), "workspace ID", 48)
                return 200, accounts.switch_workspace(tx, session, token, target)
            workspace = tx.lock_workspace(workspace_id)
            if path in {"/api/billing/checkout", "/api/billing/portal"} and method == "POST":
                accounts.role_required(session, accounts.ADMIN)
            else:
                return 200, self.change_workspace(tx, workspace, session, method, path, data)
        from .billing import checkout_session, portal_session

        if path == "/api/billing/checkout":
            return 200, checkout_session(db, session, data, self.server.origin)
        return 200, portal_session(db, session, self.server.origin)

    def ingest(self, data):
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer ip_ingest_") or len(header) > 100:
            raise ApiError(401, "Supply a workspace telemetry key using Bearer authentication.")
        self.server.limits.check("ingest-ip", self.client_address[0], self.server.ingest_limit * 2)
        key_hash = digest(header[7:])
        with self.server.db.transaction(write=True) as tx:
            membership = tx.one("SELECT workspace_id FROM ingest_keys WHERE hash=?", key_hash)
            if not membership:
                raise ApiError(401, "This telemetry key is invalid or was rotated.")
            workspace_id = membership["workspace_id"]
            tx.lock_workspace(workspace_id)
            if not tx.one("SELECT hash FROM ingest_keys WHERE hash=?", key_hash):
                raise ApiError(401, "This telemetry key was rotated.")
            self.server.limits.check("ingest-tenant", workspace_id, self.server.ingest_limit)
            return operations.add_telemetry(tx, workspace_id, data, self.server.queue_limit)

    def query_workspace(self, tx, session, path, query):
        workspace_id = session["workspace_id"]
        if path == "/api/overview":
            row = tx.one("SELECT * FROM workspaces WHERE id=?", workspace_id)
            return operations.overview(tx, row)
        if path == "/api/events":
            service = query.get("service", [None])[0]
            kind = query.get("kind", [None])[0]
            try:
                limit = min(max(1, int(query.get("limit", ["100"])[0])), 500)
            except ValueError as error:
                raise ApiError(400, "Enter a numeric telemetry limit.") from error
            return {"events": operations.event_feed(tx, workspace_id, service=service, kind=kind, limit=limit)}
        if path == "/api/audit":
            return audit_chain(tx, workspace_id)
        if path == "/api/settings":
            from .billing import billing_status, enabled

            subscription = billing_status(tx, workspace_id)
            billing_allowed = enabled() and session["role"] in accounts.ADMIN and not session["email"].endswith("@sandbox.invalid")
            return {"workspace": accounts.workspace(session), "usage": usage(tx, workspace_id), "plans": list(PLANS.values()),
                    "billing_enabled": bool(billing_allowed and not subscription),
                    "billing_portal": bool(billing_allowed and subscription and subscription["customer_id"]),
                    "members": tx.all("""SELECT u.email,m.role FROM memberships m
                        JOIN users u ON u.id=m.user_id WHERE m.workspace_id=? ORDER BY u.email""", workspace_id),
                    "notifications": tx.all("""SELECT created_at AS at,title,id AS incident_id FROM incidents
                        WHERE workspace_id=? ORDER BY created_at DESC LIMIT 20""", workspace_id)}
        match = re.fullmatch(r"/api/incidents/([0-9a-f]{24})", path)
        if match:
            row = operations.get_incident(tx, workspace_id, match[1])
            return operations.present_incident(tx, row)
        raise ApiError(404, "Endpoint unavailable.")

    def change_workspace(self, tx, workspace, session, method, path, data):
        workspace_id = workspace["id"]
        if method == "PATCH" and path == "/api/settings":
            accounts.role_required(session, accounts.ADMIN)
            name = string(data.get("name"), "workspace name", 70)
            tx.execute("UPDATE workspaces SET name=? WHERE id=?", name, workspace_id)
            audit(tx, workspace_id, session["email"], "workspace.renamed", name)
            return {"workspace": accounts.workspace(session) | {"name": name}}
        if method == "POST":
            if path == "/api/settings/members":
                return accounts.add_member(tx, session, data)
            if path == "/api/keys":
                return accounts.create_key(tx, session)
            if path == "/api/sandbox/inject":
                return operations.inject_fault(tx, workspace, session, data.get("scenario"))
            if path == "/api/sandbox/reset":
                return operations.reset_sandbox(tx, workspace, session)
            if path == "/api/services":
                return operations.register_service(tx, workspace, session, data)
            if path == "/api/edges":
                return operations.register_edge(tx, workspace_id, session, data)
            match = re.fullmatch(r"/api/incidents/([0-9a-f]{24})/(approve|execute|rollback|close|comments)", path)
            if match:
                row = operations.get_incident(tx, workspace_id, match[1])
                return operations.transition(tx, workspace, session, row, match[2], data)
        raise ApiError(404, "Endpoint unavailable.")
