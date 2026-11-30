"""Create-only synthetic watchdog receipts and bounded heartbeat observation.

No scheduler, provider, alert transport, automatic deletion or pause executor.
A local receipt is not authenticated proof of scheduler liveness or OS isolation.
"""
import json
import os
import re
import stat
import time

from . import core, watchdog
from .export_check import _read_bound
from .report_pages import _write_new_artifact

INTERVAL_SECONDS = 900
MAX_RECEIPT = 4096
ISSUES = frozenset({
    'READ_TRANSPORT_NOT_DISABLED', 'VALIDATION_TRANSPORT_NOT_DISABLED',
    'STOP_MARKER_MISSING', 'STOP_MARKER_UNAVAILABLE', 'STOP_MARKER_UNSAFE_ENTRY',
    'STOP_MARKER_OBSERVATION_CHANGED', 'CONFIG_LIVE_READS_NOT_DISABLED',
    'AUDIT_RECONCILIATION_REQUIRED', 'AUDIT_RECORDED_FAILURES',
    'LOCAL_CONFIG_OR_AUDIT_UNAVAILABLE',
})
FIELDS = {'schema_version', 'monitor_id', 'slot', 'started_utc_epoch',
          'completed_utc_epoch', 'watchdog_pass', 'issues'}


def _clock():
    now = int(time.time())
    if not 0 < now < 253402300799:
        raise core.Blocked('MONITOR_CLOCK_INVALID')
    return now


def _context(config, monitor_id):
    if not isinstance(monitor_id, str) or not re.fullmatch(r'[a-f0-9]{32}', monitor_id):
        raise core.Blocked('MONITOR_ID_REQUIRED')
    path, cfg = core.load_config(config)
    example = json.loads((core.ROOT / 'contracts/example-config.json').read_text(encoding='utf-8'))
    if cfg != example:
        raise core.Blocked('MONITOR_SYNTHETIC_PROFILE_REQUIRED')
    directory = core.private_path(path.parent / 'monitoring')
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or (os.name == 'posix' and
            (info.st_uid != os.geteuid() or info.st_mode & 0o077)):
        raise core.Blocked('MONITOR_PRIVATE_DIRECTORY_REQUIRED')
    return path, directory, (info.st_dev, info.st_ino)


def _filename(directory, slot):
    return directory / f'heartbeat-{slot}.json'


def _validate(receipt, monitor_id, slot, now):
    if (type(receipt) is not dict or set(receipt) != FIELDS or
            type(receipt['schema_version']) is not int or receipt['schema_version'] != 1 or
            receipt['monitor_id'] != monitor_id or type(receipt['slot']) is not int or receipt['slot'] != slot or
            type(receipt['started_utc_epoch']) is not int or type(receipt['completed_utc_epoch']) is not int or
            not slot * INTERVAL_SECONDS <= receipt['started_utc_epoch'] <= receipt['completed_utc_epoch'] <= now or
            receipt['completed_utc_epoch'] >= (slot + 1) * INTERVAL_SECONDS or
            type(receipt['watchdog_pass']) is not bool or type(receipt['issues']) is not list):
        raise core.Blocked('MONITOR_RECEIPT_INVALID')
    issues = receipt['issues']
    if (len(issues) > len(ISSUES) or any(type(x) is not str or x not in ISSUES for x in issues) or
            len(set(issues)) != len(issues) or receipt['watchdog_pass'] != (not issues)):
        raise core.Blocked('MONITOR_RECEIPT_INVALID')
    return receipt


def _result(status, passed, **extra):
    return {'status': status, 'monitor_pass': passed, 'interval_seconds': INTERVAL_SECONDS,
            'scheduler': 'NOT_VERIFIED', 'heartbeat_authority': 'LOCAL_UNAUTHENTICATED_RECEIPTS',
            'alert_delivery': 'NOT_RUN', 'provider_access': 'NOT_RUN',
            'spend_monitoring': 'NOT_RUN', 'emergency_pause': 'NOT_RUN',
            'live_write_allowed': False, 'production': 'BLOCKED', **extra}


def sample(config, monitor_id):
    """Record one fixed UTC slot, without replacement, in a prepared directory."""
    path, directory, identity = _context(config, monitor_id)
    started = _clock()
    slot = started // INTERVAL_SECONDS
    observed = watchdog.check(path)
    completed = _clock()
    if (path, directory, identity) != _context(config, monitor_id):
        raise core.Blocked('MONITOR_CONTEXT_CHANGED')
    receipt = {'schema_version': 1, 'monitor_id': monitor_id, 'slot': slot,
               'started_utc_epoch': started, 'completed_utc_epoch': completed,
               'watchdog_pass': observed['watchdog_pass'], 'issues': observed['issues']}
    _validate(receipt, monitor_id, slot, completed)
    _write_new_artifact(_filename(directory, slot), core.canonical(receipt), suffix='.json')
    return _result('OFFLINE_MONITOR_SAMPLE_RECORDED', receipt['watchdog_pass'],
                   slot=slot, issues=receipt['issues'], receipt='CREATE_ONLY_RECORDED')


def _read_slot(directory, slot, monitor_id, now):
    filename = _filename(directory, slot)
    try:
        info = filename.lstat()
    except FileNotFoundError:
        return None
    if info.st_size > MAX_RECEIPT:
        raise core.Blocked('MONITOR_RECEIPT_INVALID')
    _, raw = _read_bound(filename, allowed_suffixes=('.json',))
    if len(raw) > MAX_RECEIPT:
        raise core.Blocked('MONITOR_RECEIPT_INVALID')
    receipt = core.bounded_json_loads(raw)
    return _validate(receipt, monitor_id, slot, now)


def status(config, monitor_id):
    """Check last completed slot and any current receipt; missing never means OK."""
    path, directory, identity = _context(config, monitor_id)
    now = _clock()
    current = now // INTERVAL_SECONDS
    if current < 1:
        raise core.Blocked('MONITOR_CLOCK_INVALID')
    prior = _read_slot(directory, current - 1, monitor_id, now)
    latest = _read_slot(directory, current, monitor_id, now)
    observed = watchdog.check(path)
    ended = _clock()
    if ((path, directory, identity) != _context(config, monitor_id) or ended < now
            or ended // INTERVAL_SECONDS != current):
        raise core.Blocked('MONITOR_CONTEXT_CHANGED')
    issues = []
    if prior is None:
        issues.append('PREVIOUS_SLOT_MISSING')
    elif not prior['watchdog_pass']:
        issues.append('PREVIOUS_SLOT_ATTENTION')
    if latest is not None and not latest['watchdog_pass']:
        issues.append('CURRENT_SLOT_ATTENTION')
    if not observed['watchdog_pass']:
        issues.append('CURRENT_WATCHDOG_ATTENTION')
    return _result('OFFLINE_MONITOR_ATTENTION' if issues else 'OFFLINE_MONITOR_SLOT_OBSERVED',
                   not issues, expected_slot=current - 1,
                   previous_slot='MISSING' if prior is None else 'OBSERVED',
                   current_slot='PENDING' if latest is None else 'OBSERVED',
                   issues=issues, previous_watchdog_issues=[] if prior is None else prior['issues'],
                   current_watchdog_issues=[] if latest is None else latest['issues'],
                   observed_watchdog_issues=observed['issues'])
