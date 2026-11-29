"""Read-only CSV roundtrip comparison and bounded local audit snapshot inspection."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import csv
import hashlib
import io
import os
import re
import sqlite3
from .core import Blocked, stop_requested, load_config, private_path, OPERATIONS
from .export_check import _read_bound, _text, MAX_COLUMNS, MAX_ROWS, MAX_BYTES
from .local_exports import _unsafe, _identity, _same_open_file, _bound_path, _directory_stamp, _require_directory
from .transport import REAL_TRANSPORT_RELEASED


def _csv_table(raw, keys, delimiter):
    if not isinstance(keys,list) or not keys or len(keys)>MAX_COLUMNS or len(set(keys))!=len(keys):
        raise Blocked('IMPORT_KEY_REQUIRED')
    text=_text(raw)
    if '\x00' in text:
        raise Blocked('INVALID_CSV')
    reader=csv.reader(io.StringIO(text,newline=''),delimiter=delimiter,strict=True)
    try:
        header=next(reader,None)
        if (not header or len(header)>MAX_COLUMNS or any(not x.strip() for x in header)
                or len(set(header))!=len(header) or not set(keys)<=set(header)):
            raise Blocked('IMPORT_HEADER_MISMATCH')
        indexes=[header.index(k) for k in keys]; table={}
        for row in reader:
            if len(table)>=MAX_ROWS or len(row)!=len(header):
                raise Blocked('IMPORT_ROW_LIMIT_OR_WIDTH')
            key=tuple(row[i] for i in indexes)
            if any(not x.strip() for x in key) or key in table:
                raise Blocked('IMPORT_DUPLICATE_OR_EMPTY_KEY')
            table[key]=tuple(row)
    except (csv.Error,UnicodeError): raise Blocked('INVALID_CSV') from None
    return header,table


def compare_csv(left,right,keys,delimiter=','):
    if delimiter not in (',',';','\t'):
        raise Blocked('INVALID_EXPORT_DELIMITER')
    ls,a=_read_bound(left); rs,b=_read_bound(right)
    if (ls,rs)!=('.csv','.csv'): raise Blocked('IMPORT_CSV_REQUIRED')
    ha,ta=_csv_table(a,keys,delimiter); hb,tb=_csv_table(b,keys,delimiter)
    if set(ha)!=set(hb): raise Blocked('IMPORT_HEADER_MISMATCH')
    positions=[hb.index(x) for x in ha]
    common=ta.keys() & tb.keys(); changed=0; fields=Counter()
    for key in common:
        different=[i for i,j in enumerate(positions) if ta[key][i]!=tb[key][j]]
        changed+=bool(different); fields.update(different)
    missing=len(ta.keys()-tb.keys()); extra=len(tb.keys()-ta.keys())
    return {'status':'LOCAL_CSV_ROUNDTRIP_REVIEWED','left_sha256':hashlib.sha256(a).hexdigest(),
            'right_sha256':hashlib.sha256(b).hexdigest(),'expected_rows':len(ta),'observed_rows':len(tb),
            'missing_rows':missing,'extra_rows':extra,'changed_rows':changed,'unchanged_rows':len(common)-changed,
            'changed_field_count':sum(fields.values()),'column_order_changed':ha!=hb,
            'declared_table_equivalence':not (missing or extra or changed),'native_import':'NOT_RUN',
            'target_identity':'UNVERIFIED','live_write_allowed':False,'live_read_allowed':False}


def _audit_bytes(path):
    """Read the quiescent SQLite main file, refuse journals instead of ignoring them."""
    path=private_path(path); parent=_directory_stamp(path.parent)
    def no_sidecars():
        for suffix in ('-wal','-shm','-journal'):
            try: path.with_name(path.name+suffix).lstat()
            except FileNotFoundError: continue
            raise Blocked('AUDIT_DATABASE_NOT_QUIESCENT')
    no_sidecars(); expected=path.lstat()
    if _unsafe(expected) or expected.st_size>MAX_BYTES: raise Blocked('AUDIT_DATABASE_UNSAFE')
    flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)
    with os.fdopen(os.open(path,flags),'rb') as stream:
        first=os.fstat(stream.fileno())
        if _unsafe(first) or not _same_open_file(expected,first): raise Blocked('AUDIT_DATABASE_CHANGED')
        _bound_path(stream,path); raw=stream.read(MAX_BYTES+1); _bound_path(stream,path)
        if len(raw)!=expected.st_size or _identity(os.fstat(stream.fileno()))!=_identity(first) or _identity(path.lstat())!=_identity(expected):
            raise Blocked('AUDIT_DATABASE_CHANGED')
    no_sidecars(); _require_directory(path.parent,parent)
    if not raw.startswith(b'SQLite format 3\x00'): raise Blocked('AUDIT_DATABASE_INVALID')
    return raw


def _audit_summary(raw):
    from .report_collect import COLLECTABLE
    from .parameter_collect import OPERATIONS as PARAMETERIZED
    known=set(OPERATIONS)|set(COLLECTABLE)|set(PARAMETERIZED)|{"ops.google_cloud_access","datamanager.conversions","datamanager.audiences","ads.mutation_paused"}
    status_map={prefix+'_'+suffix:(prefix,suffix) for prefix in ('READ','REPORT','PARAMETERIZED_REPORT','VALIDATION') for suffix in ('STARTED','RETURNED','FAILED','BLOCKED')}
    with closing(sqlite3.connect(':memory:')) as con:
        if not hasattr(con,'deserialize'): raise Blocked('SQLITE_DESERIALIZE_UNAVAILABLE')
        con.deserialize(raw); con.execute('PRAGMA trusted_schema=OFF'); con.execute('PRAGMA query_only=ON')
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,MAX_BYTES)
        # Accept exactly the engine's own table; no views, virtual tables or arbitrary expressions.
        schema=con.execute("SELECT type,sql FROM sqlite_schema WHERE name='events'").fetchall()
        expected="CREATE TABLE events (id INTEGER PRIMARY KEY, utc TEXT NOT NULL, plan_sha256 TEXT NOT NULL, operation TEXT NOT NULL, status TEXT NOT NULL)"
        if len(schema)!=1 or schema[0][0]!='table' or schema[0][1]!=expected: raise Blocked('AUDIT_SCHEMA_INVALID')
        steps=[0]
        def limit():
            steps[0]+=1
            return int(steps[0]>5000)
        con.set_progress_handler(limit,1000)
        fields=con.execute('PRAGMA table_info(events)').fetchall()
        if [x[1] for x in fields]!=['id','utc','plan_sha256','operation','status']: raise Blocked('AUDIT_SCHEMA_INVALID')
        rows=con.execute('SELECT id,utc,plan_sha256,operation,status FROM events ORDER BY id LIMIT 100001').fetchall()
    if len(rows)>100000: raise Blocked('AUDIT_ROW_LIMIT')
    totals=Counter(); pending=Counter(); orphaned=0; last=None
    for ident,stamp,digest,operation,status in rows:
        if type(ident) is not int or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest) or operation not in known or status not in status_map:
            raise Blocked('AUDIT_RECORD_INVALID')
        try:
            t=datetime.fromisoformat(stamp)
            if t.tzinfo is None or t>datetime.now(timezone.utc): raise ValueError()
        except (ValueError,TypeError,OverflowError): raise Blocked('AUDIT_TIME_INVALID') from None
        if last is None or t>last: last=t
        prefix,action=status_map[status]; key=(prefix,digest,operation)
        totals[action]+=1
        if action=='STARTED':pending[key]+=1
        elif pending[key]:pending[key]-=1
        else:orphaned+=1
    return {'audit_records':len(rows),'counts':dict(totals),'unpaired_started_events':sum(pending.values()),
            'unpaired_terminal_events':orphaned,'latest_audit_event_utc':last.astimezone(timezone.utc).isoformat() if last else None,
            'audit_event_age_seconds':max(0,int((datetime.now(timezone.utc)-last).total_seconds())) if last else None,
            'audit_integrity':'LOCAL_SNAPSHOT_UNAUTHENTICATED'}


def runtime_health(config):
    path,cfg=load_config(config)
    stopped=stop_requested(path)
    db=path.parent/'audit.sqlite3'
    try:db.lstat()
    except FileNotFoundError: summary={'audit_records':None,'audit_integrity':'NOT_PRESENT'}
    else:summary=_audit_summary(_audit_bytes(db))
    return {'status':'LOCAL_RUNTIME_HEALTH','stop_file_present':stopped,'config_live_reads_enabled':cfg['live_reads_enabled'],
            'real_transport_released':REAL_TRANSPORT_RELEASED,'provider_access':'NOT_RUN','scheduler':'NOT_CONFIGURED',
            'heartbeat':'AUDIT_AGE_IS_NOT_HEARTBEAT','live_write_allowed':False,**summary}
