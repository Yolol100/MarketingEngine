"""Strictly in-memory QA. All money is synthetic EUR cents per day."""
from dataclasses import dataclass, replace
from threading import RLock


class Blocked(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


@dataclass(frozen=True)
class Snapshot:
    client: str = "qa_tenant"
    campaign: str = "fixture-only"
    status: str = "PAUSED"
    cents: int = 300
    version: int = 1


@dataclass(frozen=True)
class Approval:
    before: Snapshot
    cents: int
    expires: int


class Lab:
    """One synthetic campaign. An approval is a local capability, never a Google grant."""
    def __init__(self, cap=500, allocated_elsewhere=100):
        require(type(cap) is int and type(allocated_elsewhere) is int
                and 0 <= allocated_elsewhere <= cap - Snapshot().cents, "INVALID_POLICY")
        self._lock = RLock()
        self._row = Snapshot()
        self._limit = cap - allocated_elsewhere
        self._allowed = None
        self._pending = None
        self._stopped = False
        self.audit = []

    def read(self):
        with self._lock:
            return self._row

    def stop(self):
        with self._lock:
            self._stopped = True
            self._allowed = None
            self.audit.append("STOP")

    def _policy(self, cents):
        require(not self._stopped, "STOPPED")
        require(self._pending is None, "PENDING_RECOVERY")
        require(type(cents) is int and 0 < cents <= self._limit, "BUDGET_BLOCKED")
        require(cents != self._row.cents, "NO_CHANGE")

    def approve_fixture(self, cents, now):
        with self._lock:
            self._policy(cents)
            require(type(now) is int and now >= 0, "BAD_CLOCK")
            self._allowed = Approval(self._row, cents, now + 60)
            return self._allowed

    def apply(self, approval, now, *, lost_response=False):
        with self._lock:
            require(not self._stopped, "STOPPED")
            require(approval is not None and approval is self._allowed, "UNAPPROVED")
            self._allowed = None
            require(type(now) is int and approval.expires - 60 <= now < approval.expires,
                    "EXPIRED")
            require(approval.before == self._row, "STALE")
            self._policy(approval.cents)
            after = replace(self._row, cents=approval.cents, version=self._row.version + 1)
            self._pending = (self._row, after)
            self._row = after
            self.audit.append("APPLIED")
            if lost_response:
                raise TimeoutError("UNKNOWN_OUTCOME")
            return self.verify()

    def verify(self):
        with self._lock:
            require(self._pending is not None, "NO_PENDING_CHANGE")
            require(self.read() == self._pending[1], "CONFLICT")
            self.audit.append("READBACK_OK")
            return self._row

    def rollback(self):
        with self._lock:
            require(not self._stopped, "STOPPED")
            self.verify()
            before, after = self._pending
            self._row = replace(before, version=after.version + 1)
            restored = self.read()
            require(restored.version > after.version
                    and replace(restored, version=before.version) == before, "RESTORE_FAILED")
            self._pending = None
            self.audit.append("RESTORE_VERIFIED")
            return restored

    def simulate_external_edit(self):
        with self._lock:
            self._row = replace(self._row, version=self._row.version + 1)
            self.audit.append("EXTERNAL_EDIT")


def demo():
    lab = Lab()
    before = lab.read()
    approval = lab.approve_fixture(250, 100)
    try:
        lab.apply(approval, 101, lost_response=True)
    except TimeoutError:
        observed = lab.verify()
    else:
        raise AssertionError("Expected injected timeout")
    restored = lab.rollback()
    return dict(mode="SIMULATION", client=before.client, live_writes=0,
                versions=[before.version, observed.version, restored.version],
                synthetic_daily_cents=[before.cents, observed.cents, restored.cents],
                restored=True, audit=lab.audit)


if __name__ == "__main__":
    import json
    print(json.dumps(demo()))
