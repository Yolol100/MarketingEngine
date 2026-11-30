"""Candidate durable replay reservation component; never authorizes or sends mutations.

Only synthetic use is accepted at this release stage. A future isolated
executor must independently authenticate the signed envelope and own the
private database, pinned ledger identity and recovery policy. A reservation
is deliberately irrevocable, including after a failed or uncertain request.
"""
from contextlib import contextmanager, closing
import hashlib
import os
import re
import sqlite3
import stat
from .core import Blocked, private_path

APP_ID = 0x4D455247
SCHEMA_VERSION = 1
META = 'CREATE TABLE ledger (identity TEXT PRIMARY KEY NOT NULL)'
ROWS = ('CREATE TABLE reservations (approval_hash TEXT PRIMARY KEY NOT NULL, '
        'nonce_hash TEXT UNIQUE NOT NULL, payload_sha256 TEXT NOT NULL)')
MAX_BYTES = 64 * 1024 * 1024


def _token(value, pattern):
    if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
        raise Blocked('REPLAY_INVALID_IDENTIFIER')
    return value


def _keys(approval_id, nonce, payload_sha256):
    _token(approval_id, r'[A-Za-z0-9_-]{12,96}')
    _token(nonce, r'[a-f0-9]{32,64}')
    _token(payload_sha256, r'[a-f0-9]{64}')
    def digest(kind, value):
        return hashlib.sha256((kind + ':' + value).encode('ascii')).hexdigest()
    return digest('approval', approval_id), digest('nonce', nonce), payload_sha256


def _path(path):
    p = private_path(path, must_exist=False)
    if p.suffix != '.sqlite3':
        raise Blocked('REPLAY_DB_SUFFIX_REQUIRED')
    info = p.parent.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise Blocked('REPLAY_PRIVATE_DIRECTORY_REQUIRED')
    if os.name == 'posix' and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise Blocked('REPLAY_PRIVATE_DIRECTORY_REQUIRED')
    return p


def _file(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & 0x400
            or info.st_size > MAX_BYTES
            or (os.name == 'posix' and (info.st_uid != os.geteuid() or info.st_mode & 0o077))):
        raise Blocked('REPLAY_DB_UNSAFE')
    return info.st_dev, info.st_ino


def _sidecars(path):
    # The ordinary DELETE-mode rollback journal can exist during concurrent
    # transactions. Reject other journal modes and unsafe existing entries.
    for suffix in ('-wal', '-shm', '-journal'):
        p = path.with_name(path.name + suffix)
        try:
            p.lstat()
        except FileNotFoundError:
            continue
        if suffix != '-journal':
            raise Blocked('REPLAY_UNEXPECTED_SIDECAR')
        try:
            _file(p)
        except FileNotFoundError:
            # A legitimate concurrent writer can finish between the checks.
            continue


def _identity_check(con, identity):
    if (con.execute('PRAGMA application_id').fetchone()[0] != APP_ID
            or con.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION
            or con.execute('PRAGMA journal_mode').fetchone()[0] != 'delete'):
        raise Blocked('REPLAY_DB_FORMAT_MISMATCH')
    schema = con.execute("SELECT type,name,sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_autoindex_*' ORDER BY name").fetchall()
    if schema != [('table', 'ledger', META), ('table', 'reservations', ROWS)]:
        raise Blocked('REPLAY_DB_SCHEMA_MISMATCH')
    if con.execute('SELECT identity FROM ledger LIMIT 2').fetchall() != [(identity,)]:
        raise Blocked('REPLAY_DB_IDENTITY_MISMATCH')


@contextmanager
def _transaction(path, identity, *, initialize=False):
    _token(identity, r'[a-f0-9]{32}')
    try:
        p = _path(path)
        if initialize:
            # Never overwrite or recreate a missing runtime ledger implicitly.
            # A failed initialization leaves the file for owner reconciliation.
            _sidecars(p)
            if p.with_name(p.name + '-journal').exists():
                raise Blocked('REPLAY_UNEXPECTED_SIDECAR')
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
            os.close(fd)
        original = _file(p)
        _sidecars(p)
        with closing(sqlite3.connect(p.as_uri() + '?mode=rw', uri=True, timeout=3, isolation_level=None)) as con:
            con.execute('PRAGMA trusted_schema=OFF')
            con.execute('PRAGMA synchronous=FULL')
            con.execute('BEGIN IMMEDIATE')
            try:
                if _file(p) != original:
                    raise Blocked('REPLAY_DB_CHANGED')
                if initialize:
                    con.execute(META)
                    con.execute(ROWS)
                    con.execute(f'PRAGMA application_id={APP_ID}')
                    con.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
                    con.execute('INSERT INTO ledger(identity) VALUES (?)', (identity,))
                _identity_check(con, identity)
                yield con
                if _file(p) != original:
                    raise Blocked('REPLAY_DB_CHANGED')
                con.commit()
            except BaseException:
                if con.in_transaction:
                    con.rollback()
                raise
        if _file(p) != original:
            raise Blocked('REPLAY_DB_CHANGED')
    except (OSError, sqlite3.Error, ValueError):
        raise Blocked('REPLAY_DB_UNAVAILABLE_OR_UNCERTAIN') from None


def initialize(path, identity):
    """Explicit create-only provisioning of a synthetic ledger, no approval."""
    with _transaction(path, identity, initialize=True):
        pass
    return {'status': 'OFFLINE_REPLAY_LEDGER_INITIALIZED', 'live_write_allowed': False}


def reserve(path, identity, approval_id, nonce, payload_sha256):
    """Atomically consume both keys; a duplicate or uncertain result blocks.

    This component does not verify signatures, actor, expiry or budget. Do not
    feed it unverified live approvals. There is no release/delete/retry API.
    """
    keys = _keys(approval_id, nonce, payload_sha256)
    with _transaction(path, identity) as con:
        if con.execute('SELECT 1 FROM reservations WHERE approval_hash=? OR nonce_hash=?', keys[:2]).fetchone():
            raise Blocked('REPLAY_ALREADY_RESERVED_RECONCILE')
        con.execute('INSERT INTO reservations VALUES (?,?,?)', keys)
    return {'status': 'OFFLINE_RESERVATION_RECORDED', 'signed_approval': 'NOT_RUN',
            'mutation_execution': 'NOT_RUN', 'live_write_allowed': False}


def inspect(path, identity, approval_id, nonce, payload_sha256):
    """Read reservation binding, never infer execution or permission to retry."""
    keys = _keys(approval_id, nonce, payload_sha256)
    with _transaction(path, identity) as con:
        rows = con.execute('SELECT approval_hash,nonce_hash,payload_sha256 FROM reservations '
                           'WHERE approval_hash=? OR nonce_hash=? LIMIT 2', keys[:2]).fetchall()
        if rows and rows != [keys]:
            raise Blocked('REPLAY_BINDING_MISMATCH_RECONCILE')
    return {'status': 'RESERVED_RECONCILIATION_REQUIRED' if rows else 'NO_RESERVATION_NO_AUTHORITY',
            'mutation_execution': 'UNVERIFIED', 'live_write_allowed': False}
