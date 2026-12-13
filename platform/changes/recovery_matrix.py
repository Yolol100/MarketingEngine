"""In-memory recovery protocol tests. Never contacts a provider or changes a real budget."""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import sqlite3
from threading import RLock


class Blocked(Exception):
    pass


def require(ok, code):
    if not ok:
        raise Blocked(code)


@dataclass(frozen=True)
class State:
    client: str = "qa_tenant"
    campaign: str = "fixture-only"
    budget_cents: int = 300
    version: int = 1


@dataclass(frozen=True)
class Ticket:
    client: str
    campaign: str
    cents: int
    fingerprint: str
    run_id: str
    expires: int


class RecoveryLab:
    """Synthetic single-campaign model with optional durable local SQLite state."""
    def __init__(self, db_path=None, *, cap=400, auth_expires_at=100):
        self._lock = RLock()
        self.db_path = db_path
        self.cap = cap
        self.auth_expires_at = auth_expires_at
        self.db_available = True
        self.network_available = True
        self.fail_rollback = False
        self.readback_mismatch = False
        self.stopped = False
        self.ticket = None
        self.readback_override = None
        self.state = State()
        self.pending = None
        self.run_ids = set()
        if db_path:
            self._load()

    @staticmethod
    def digest(state):
        raw = json.dumps(asdict(state), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()

    def _load(self):
        with sqlite3.connect(self.db_path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS lab_state (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
            row = db.execute("SELECT payload FROM lab_state WHERE id=1").fetchone()
        if not row:
            self._persist()
            return
        data = json.loads(row[0])
        self.state = State(**data["state"])
        self.pending = None if data["pending"] is None else (
            State(**data["pending"][0]), State(**data["pending"][1]), data["pending"][2])
        self.run_ids = set(data["run_ids"])
        self.stopped = data["stopped"]

    def _persist(self):
        if not self.db_path:
            return
        payload = {
            "state": asdict(self.state),
            "pending": None if self.pending is None else
                [asdict(self.pending[0]), asdict(self.pending[1]), self.pending[2]],
            "run_ids": sorted(self.run_ids),
            "stopped": self.stopped,
        }
        with sqlite3.connect(self.db_path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS lab_state (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
            db.execute("INSERT OR REPLACE INTO lab_state(id,payload) VALUES(1,?)",
                       (json.dumps(payload, sort_keys=True),))

    def read(self):
        with self._lock:
            return self.readback_override or self.state

    def prepare(self, client, campaign, cents, fingerprint, run_id, now):
        with self._lock:
            require(self.db_available, "DB_DOWN")
            require(not self.stopped, "STOPPED")
            require(self.pending is None, "PENDING_RECOVERY")
            require(client == self.state.client and campaign == self.state.campaign, "WRONG_TARGET")
            require(fingerprint is not None and isinstance(fingerprint, str), "FINGERPRINT_REQUIRED")
            require(fingerprint == self.digest(self.state), "FINGERPRINT_MISMATCH")
            require(type(cents) is int and 0 < cents <= self.cap, "BUDGET_BLOCKED")
            require(isinstance(run_id, str) and 8 <= len(run_id) <= 80, "RUN_ID_INVALID")
            require(run_id not in self.run_ids, "DUPLICATE_RUN")
            require(type(now) is int and now < self.auth_expires_at, "AUTH_EXPIRED")
            self.ticket = Ticket(client, campaign, cents, fingerprint, run_id, now + 30)
            return self.ticket

    def apply(self, ticket, now, *, timeout_before=False, unknown_after=False,
              break_network_after=False):
        with self._lock:
            require(not self.stopped, "STOPPED")
            require(ticket is self.ticket and ticket is not None, "TICKET_INVALID")
            require(type(now) is int and now < ticket.expires, "TICKET_EXPIRED")
            require(now < self.auth_expires_at, "AUTH_EXPIRED")
            require(self.db_available, "DB_DOWN")
            require(self.network_available, "NETWORK_DOWN")
            require(self.pending is None, "PENDING_RECOVERY")
            require(ticket.client == self.state.client and ticket.campaign == self.state.campaign,
                    "WRONG_TARGET")
            require(ticket.fingerprint == self.digest(self.state), "FINGERPRINT_MISMATCH")
            if timeout_before:
                self.ticket = None
                raise TimeoutError("PRECOMMIT_TIMEOUT")
            before = self.state
            after = replace(before, budget_cents=ticket.cents, version=before.version + 1)
            self.state = after
            self.pending = (before, after, ticket.run_id)
            self.run_ids.add(ticket.run_id)
            self.ticket = None
            self._persist()
            if break_network_after:
                self.network_available = False
            if unknown_after or break_network_after:
                raise TimeoutError("UNKNOWN_OUTCOME")
            return "APPLIED"

    def reconcile(self):
        with self._lock:
            require(self.db_available, "DB_DOWN")
            require(self.network_available, "NETWORK_DOWN")
            require(self.pending is not None, "NO_PENDING")
            before, after, _ = self.pending
            current = self.read()
            if self.digest(current) == self.digest(after):
                return "APPLIED_VERIFIED"
            restored = replace(before, version=after.version + 1)
            if self.digest(current) == self.digest(restored):
                self.pending = None
                self._persist()
                return "RESTORED_VERIFIED"
            if self.digest(current) == self.digest(before):
                return "NOT_APPLIED"
            raise Blocked("STATE_CONFLICT")

    def rollback(self):
        with self._lock:
            require(self.db_available, "DB_DOWN")
            require(self.network_available, "NETWORK_DOWN")
            require(self.pending is not None, "NO_PENDING")
            before, after, _ = self.pending
            require(self.digest(self.read()) == self.digest(after), "ROLLBACK_FINGERPRINT_MISMATCH")
            if self.fail_rollback:
                raise Blocked("ROLLBACK_FAILED")
            restored = replace(before, version=after.version + 1)
            self.state = restored
            self._persist()
            if self.readback_mismatch:
                self.readback_override = replace(restored, budget_cents=restored.budget_cents + 1)
            require(self.digest(self.read()) == self.digest(restored), "RESTORE_READBACK_MISMATCH")
            self.pending = None
            self._persist()
            return "RESTORE_VERIFIED"

    def stop(self):
        with self._lock:
            self.stopped = True
            self.ticket = None
            self._persist()


def prepare(lab, *, run_id="fixture-run-0001", now=1, cents=250,
            client="qa_tenant", campaign="fixture-only", fingerprint=None):
    return lab.prepare(client, campaign, cents,
                       fingerprint if fingerprint is not None else lab.digest(lab.state),
                       run_id, now)
