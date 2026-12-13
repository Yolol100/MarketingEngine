"""Single invocation of the synthetic scheduler and offline report worker.

No persistent timer, customer data, credentials, network or provider writes.
n8n may become the only timer after a separately authorized private adapter.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from marketing_engine.core import private_path
from scripts.marketing_platform_qa import census
from scheduler import TENANT, tick

SLOTS = frozenset({'15m','daily','weekly','monthly','post-change'})


def run_once(db, now, change_id=None):
    db = private_path(db, must_exist=False)
    snapshot = None

    def handler(tenant, name, slot):
        nonlocal snapshot
        if tenant != TENANT or name not in SLOTS:
            return False
        if snapshot is None:
            snapshot = census()
        if (snapshot['mode'] != 'OFFLINE_ONLY' or snapshot['real_transport_released']
                or not snapshot['results'] or any(r['status'] != 'OFFLINE_PASS'
                    or r['live_status'] != 'NOT_RUN' for r in snapshot['results'])):
            return False
        evidence = hashlib.sha256(json.dumps(snapshot['results'],sort_keys=True,
                    separators=(',',':')).encode()).hexdigest()
        with closing(sqlite3.connect(db,timeout=15)) as con, con:
            con.execute("""CREATE TABLE IF NOT EXISTS fixture_receipts(
                tenant TEXT NOT NULL, name TEXT NOT NULL, slot TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status='OFFLINE_PASS'),
                evidence_sha256 TEXT NOT NULL, operation_count INTEGER NOT NULL,
                PRIMARY KEY(tenant,name,slot))""")
            con.execute("""INSERT INTO fixture_receipts VALUES(?,?,?,?,?,?)
                ON CONFLICT(tenant,name,slot) DO NOTHING""",
                (tenant,name,slot,'OFFLINE_PASS',evidence,len(snapshot['results'])))
            return con.execute("""SELECT status,evidence_sha256,operation_count
                FROM fixture_receipts WHERE tenant=? AND name=? AND slot=?""",
                (tenant,name,slot)).fetchone() == ('OFFLINE_PASS',evidence,len(snapshot['results']))

    jobs = tick(db,now,handler,change_id)
    with closing(sqlite3.connect(db,timeout=15)) as con:
        exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fixture_receipts'").fetchone()
        count = con.execute("SELECT count(*) FROM fixture_receipts WHERE tenant=?",(TENANT,)).fetchone()[0] if exists else 0
    return {'mode':'OFFLINE_FIXTURE','live_status':'NOT_RUN','processed':len(jobs),
            'done':sum(row[-1]=='done' for row in jobs),'blocked':sum(row[-1]=='blocked' for row in jobs),
            'receipts':count,'observed_at':now.astimezone(timezone.utc).isoformat()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',required=True,type=Path)
    parser.add_argument('--at',type=datetime.fromisoformat,help='Synthetic test clock only')
    parser.add_argument('--change-id',type=uuid.UUID)
    args = parser.parse_args()
    os.umask(0o077)
    result = run_once(args.db,args.at or datetime.now(timezone.utc),args.change_id)
    print(json.dumps(result,sort_keys=True))
    return 1 if result['blocked'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
