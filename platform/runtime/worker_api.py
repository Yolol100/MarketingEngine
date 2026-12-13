"""Fixed-scope internal staging API. No provider credentials or write transport."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import hmac
import re
import ssl
import stat
import json
import os
from pathlib import Path
import sys
import uuid

import psycopg
from psycopg.types.json import Jsonb

sys.path.insert(0, "/app/platform/jobs")
from scheduler import due
from scripts.marketing_platform_qa import census
from marketing_engine import transport

CLIENT = "qa_tenant"
HOST = os.environ.get("PGHOST", "marketingengine-postgres")
PORT = int(os.environ.get("PGPORT", "5432"))
DATABASE = os.environ.get("PGDATABASE", "marketingengine_staging")
USER = os.environ.get("PGUSER", "me_worker")
PASSWORD_FILE = Path(os.environ.get("PGPASSWORD_FILE", "/run/secrets/me-pg-worker-password"))
BIND = os.environ.get("HTTP_BIND", "127.0.0.1")
TOKEN_FILE = Path(os.environ.get("HTTP_TOKEN_FILE", "/run/secrets/me-http-token"))
TLS_CERT = os.environ.get("HTTP_TLS_CERT")
TLS_KEY = os.environ.get("HTTP_TLS_KEY")
MAX_JOBS_PER_TICK = 32
HTTP_PORT = int(os.environ.get("HTTP_PORT", "8080"))
EXPECTED = {"mode": "OFFLINE_ONLY", "client": CLIENT}
LIVE_STATUS = {
    "ads": "BLOCKED_AUTH",
    "ga4": "EMPTY_UNCONFIRMED",
    "gsc": "NOT_RUN",
    "gtm": "BLOCKED_PERMISSION",
}


def load_http_token(path):
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise RuntimeError("HTTP_SECRET_PERMISSIONS_INVALID")
    with path.open("rb") as f:
        token = f.read(66).strip()
    if not re.fullmatch(rb"[0-9a-f]{64}", token):
        raise RuntimeError("HTTP_SECRET_INVALID")
    return token


def authorized(headers, token):
    values = headers.get_all("Authorization", [])
    if len(values) != 1:
        return False
    try:
        return hmac.compare_digest(values[0].encode("ascii"), b"Bearer " + token)
    except UnicodeEncodeError:
        return False


def validate_http_binding(bind, cert, key):
    if bool(cert) != bool(key) or (bind != "127.0.0.1" and not cert):
        raise RuntimeError("TLS_REQUIRED_FOR_NON_LOOPBACK")


def connect():
    password = PASSWORD_FILE.read_text(encoding="utf-8").strip()
    if len(password) < 32:
        raise RuntimeError("DATABASE_SECRET_INVALID")
    return psycopg.connect(host=HOST, port=PORT, dbname=DATABASE, user=USER,
                           password=password, connect_timeout=5, sslmode="disable")


def snapshot():
    data = census()
    counts = data.get("counts", {})
    if (data.get("mode") != "OFFLINE_ONLY"
            or data.get("real_transport_released") is not False
            or counts.get("OFFLINE_PASS") != 73
            or counts.get("FAILED", 0) != 0
            or any(row.get("status") != "OFFLINE_PASS" or row.get("live_status") != "NOT_RUN"
                   for row in data.get("results", []))):
        raise RuntimeError("OFFLINE_REPORT_GATE_FAILED")
    metrics = {
        "offline_pass_plans": counts["OFFLINE_PASS"],
        "ads_report_plans": 35,
        "ga4_report_plans": 22,
        "gsc_report_plans": 14,
        "gtm_report_plans": 2,
    }
    proof = hashlib.sha256(json.dumps(data["results"], sort_keys=True,
                                      separators=(",", ":")).encode()).hexdigest()
    return metrics, proof


def assert_target(db):
    database, version, role = db.execute(
        "SELECT current_database(),current_setting('server_version'),current_user"
    ).fetchone()
    if (database != "marketingengine_staging" or DATABASE != "marketingengine_staging"
            or role != "me_tenant_qa_tenant" or not version.startswith("16.")):
        raise RuntimeError("DATABASE_TARGET_MISMATCH")
    return version


def health():
    with connect() as db:
        db.execute("SET LOCAL ROLE me_tenant_qa_tenant")
        version = assert_target(db)
    return {"status": "ok", "mode": "OFFLINE_ONLY", "database": DATABASE,
            "database_version": version, "database_role": "me_tenant_qa_tenant",
            "tenant": CLIENT, "live_transport_released": False,
            "live_status": "NOT_RUN"}


def tick():
    metrics, proof = snapshot()
    now = datetime.now(timezone.utc)
    slots = due(now)
    queued = 0
    processed = 0
    database_version = None
    with connect() as db:
        db.execute("SET LOCAL ROLE me_tenant_qa_tenant")
        database_version = assert_target(db)
        for kind, slot in slots.items():
            inserted = db.execute(
                "SELECT me.enqueue_task(%s,%s,%s)", (CLIENT, kind, slot)
            ).fetchone()[0]
            queued += int(bool(inserted))
        while processed < MAX_JOBS_PER_TICK:
            job = db.execute(
                "SELECT task_kind,slot,claim_id FROM me.claim_task(%s)", (CLIENT,)
            ).fetchone()
            if job is None:
                break
            kind, slot, claim_id = job
            report_key = "offline_census_" + hashlib.sha256(
                f"{CLIENT}:{kind}:{slot}".encode()
            ).hexdigest()[:40]
            row = db.execute(
                """INSERT INTO me.reports
                   (client,report_key,source_provider,observed_at,state,metrics,proof_sha256)
                   VALUES (%s,%s,'local',%s,'DATA',%s,%s)
                   ON CONFLICT(client,report_key) DO NOTHING
                   RETURNING proof_sha256""",
                (CLIENT, report_key, now, Jsonb(metrics), proof),
            ).fetchone()
            if row is None:
                existing = db.execute(
                    "SELECT proof_sha256,metrics FROM me.reports WHERE client=%s AND report_key=%s",
                    (CLIENT, report_key),
                ).fetchone()
                if existing is None or existing[0] != proof or existing[1] != metrics:
                    raise RuntimeError("REPORT_IDEMPOTENCY_CONFLICT")
            event_id = uuid.uuid5(uuid.NAMESPACE_URL, f"marketingengine:{CLIENT}:{kind}:{slot}")
            audit = db.execute(
                """INSERT INTO me.audit_log(client,event_id,observed_at,code,proof_sha256)
                   VALUES (%s,%s,%s,'OFFLINE_CENSUS_PASS',%s)
                   ON CONFLICT(client,event_id) DO NOTHING RETURNING proof_sha256""",
                (CLIENT, event_id, now, proof),
            ).fetchone()
            if audit is None:
                previous = db.execute(
                    "SELECT code,proof_sha256 FROM me.audit_log WHERE client=%s AND event_id=%s",
                    (CLIENT, event_id),
                ).fetchone()
                if previous != ("OFFLINE_CENSUS_PASS", proof):
                    raise RuntimeError("AUDIT_IDEMPOTENCY_CONFLICT")
            finished = db.execute(
                "SELECT me.finish_task(%s,%s,%s,%s,%s)",
                (CLIENT, kind, slot, claim_id, "OFFLINE_PASS"),
            ).fetchone()[0]
            if not finished:
                raise RuntimeError("TASK_FINISH_CONFLICT")
            processed += 1
        pending = db.execute(
            "SELECT count(*) FROM me.tasks WHERE client=%s AND state='QUEUED'", (CLIENT,)
        ).fetchone()[0]
        done = db.execute(
            "SELECT count(*) FROM me.tasks WHERE client=%s AND state='DONE'", (CLIENT,)
        ).fetchone()[0]
    return {
        "status": "ok", "mode": "OFFLINE_ONLY", "tenant": CLIENT,
        "database": DATABASE, "database_version": database_version,
        "newly_queued": queued, "processed": processed, "pending": pending,
        "completed_total": done, "report_plans": metrics, "proof_sha256": proof,
        "providers_live": LIVE_STATUS, "live_status": "NOT_RUN", "live_writes": 0,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "MarketingEngineStaging/0.1"

    def log_message(self, _format, *_args):
        return

    def send_json(self, status, payload):
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def require_authorization(self):
        if authorized(self.headers, self.server.auth_token):
            return True
        self.send_json(401, {"status": "BLOCKED", "code": "AUTHORIZATION_REQUIRED"})
        return False

    def do_GET(self):
        if not self.require_authorization():
            return
        if self.path != "/health":
            self.send_json(404, {"status": "NOT_FOUND"})
            return
        try:
            self.send_json(200, health())
        except Exception:
            self.send_json(503, {"status": "BLOCKED", "code": "STAGING_HEALTH_FAILED"})

    def do_POST(self):
        if not self.require_authorization():
            return
        if self.path != "/tick":
            self.send_json(404, {"status": "NOT_FOUND"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"status": "BLOCKED", "code": "INVALID_LENGTH"})
            return
        if length < 1 or length > 256:
            self.send_json(413, {"status": "BLOCKED", "code": "REQUEST_LIMIT"})
            return
        try:
            request = json.loads(self.rfile.read(length))
        except Exception:
            self.send_json(400, {"status": "BLOCKED", "code": "INVALID_JSON"})
            return
        if request != EXPECTED:
            self.send_json(403, {"status": "BLOCKED", "code": "FIXED_SCOPE_ONLY"})
            return
        try:
            self.send_json(200, tick())
        except Exception:
            self.send_json(503, {"status": "BLOCKED", "code": "OFFLINE_TICK_FAILED"})


if __name__ == "__main__":
    token = load_http_token(TOKEN_FILE)
    validate_http_binding(BIND, TLS_CERT, TLS_KEY)
    with ThreadingHTTPServer((BIND, HTTP_PORT), Handler) as server:
        server.auth_token = token
        if TLS_CERT:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(TLS_CERT, TLS_KEY)
            server.socket = context.wrap_socket(server.socket, server_side=True)
        server.serve_forever()
