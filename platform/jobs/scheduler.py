"""Tenant-specific read-only scheduler. A queue entry is not proof of completion."""
import argparse
import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TENANT = "qa_tenant"
ZONE = ZoneInfo("Europe/Amsterdam")


def due(now):
    """Return currently eligible task slots, valid for the entire quarter hour."""
    if now.utcoffset() is None:
        raise ValueError("Timezone required")
    instant = now.astimezone(timezone.utc)
    ts = instant.replace(minute=instant.minute // 15 * 15, second=0, microsecond=0)
    local = ts.astimezone(ZONE)
    tasks = {"15m": ts.isoformat()}
    if local.minute == 0:
        if local.hour == 7:
            tasks["daily"] = local.date().isoformat()
        if local.hour == 8 and local.weekday() == 0:
            tasks["weekly"] = local.date().isoformat()
        if local.hour == 9 and local.day == 1:
            tasks["monthly"] = local.strftime("%Y-%m")
    return tasks


def enqueue(db, now, change_id=None, *, changes_only=False):
    tasks = due(now)
    if changes_only:
        tasks.clear()
    if change_id is not None:
        uid = uuid.UUID(str(change_id))
        tasks["post-change"] = hashlib.sha256(uid.bytes).hexdigest()
    with closing(sqlite3.connect(db, timeout=15)) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS jobs(
            tenant TEXT NOT NULL, name TEXT NOT NULL, slot TEXT NOT NULL,
            stamp INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'queued'
            CHECK(state IN ('queued','running','done','blocked')),
            PRIMARY KEY(tenant, name, slot))""")
        con.executemany("""INSERT INTO jobs (tenant,name,slot,stamp)
            VALUES (?,?,?,?) ON CONFLICT(tenant,name,slot) DO NOTHING""",
            [(TENANT, k, v, int(now.timestamp())) for k, v in tasks.items()])
        return con.total_changes


def drain(db, handler, *, limit=32):
    """Claim before callback. Unknown outcomes stay running for manual reconciliation."""
    results = []
    with closing(sqlite3.connect(db, timeout=15)) as con:
        for _ in range(limit):
            with con:
                con.execute("BEGIN IMMEDIATE")
                job = con.execute("""SELECT tenant,name,slot FROM jobs
                    WHERE tenant=? AND state='queued'
                    ORDER BY (name='post-change') DESC, stamp, name LIMIT 1""",
                    (TENANT,)).fetchone()
                if not job:
                    break
                con.execute("""UPDATE jobs SET state='running'
                    WHERE tenant=? AND name=? AND slot=?""", job)
            try:
                state = "done" if handler(*job) is True else "blocked"
            except Exception:
                state = "blocked"
            with con:
                con.execute("""UPDATE jobs SET state=?
                    WHERE tenant=? AND name=? AND slot=? AND state='running'""",
                    (state, *job))
            results.append((*job, state))
    return results


def tick(db, now, handler, change_id=None):
    enqueue(db, now, change_id)
    return drain(db, handler)


def main():
    parser = argparse.ArgumentParser(description="Local queue only. No provider writes.")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--at", type=datetime.fromisoformat)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--change-id", type=uuid.UUID)
    opts = parser.parse_args()
    if opts.watch and (opts.at or opts.change_id):
        parser.error("watch requires real clock and no one-off event")
    while True:
        now = opts.at or datetime.now(timezone.utc)
        count = enqueue(opts.db, now, opts.change_id, changes_only=bool(opts.change_id))
        print(json.dumps({"newly_queued": count, "tenant": TENANT}), flush=True)
        if not opts.watch:
            return
        time.sleep(30)


if __name__ == "__main__":
    main()
