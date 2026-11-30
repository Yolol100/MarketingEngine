"""One-shot read-only safety observation, not a scheduler or pause executor."""
import stat
import sqlite3

from . import core, transport, provider_validation
from .local_validation import runtime_health


def _stop_marker(path):
    try:
        info = (path.parent / core.CANCEL).lstat()
    except FileNotFoundError:
        return 'MISSING'
    except OSError:
        return 'UNAVAILABLE'
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & 0x400):
        return 'UNSAFE_ENTRY'
    return 'REGULAR_FILE_OBSERVED'


def check(config):
    """Report offline gate drift and audit anomalies; never infer live readiness.

    Intended for the disabled runtime only. No credential lookup, writes,
    scheduler registration, alert delivery or provider operations. Observations
    are not atomic, authenticated or evidence of an OS security boundary.
    """
    issues = []
    read_disabled = transport.REAL_TRANSPORT_RELEASED is False
    validation_disabled = provider_validation.VALIDATION_TRANSPORT_RELEASED is False
    if not read_disabled:
        issues.append('READ_TRANSPORT_NOT_DISABLED')
    if not validation_disabled:
        issues.append('VALIDATION_TRANSPORT_NOT_DISABLED')
    marker = 'NOT_RUN'
    config_disabled = None
    audit = {'state': 'NOT_RUN'}
    try:
        path = core.private_path(config)
        marker = _stop_marker(path)
        if marker != 'REGULAR_FILE_OBSERVED':
            issues.append('STOP_MARKER_' + marker)
        health = runtime_health(path)
        config_disabled = health['config_live_reads_enabled'] is False
        if not config_disabled:
            issues.append('CONFIG_LIVE_READS_NOT_DISABLED')
        # A second observation can detect some changes, not prove race freedom.
        if _stop_marker(path) != marker or (marker == 'REGULAR_FILE_OBSERVED'
                                           and health['stop_file_present'] is not True):
            issues.append('STOP_MARKER_OBSERVATION_CHANGED')
        if health['audit_integrity'] == 'NOT_PRESENT':
            audit = {'state': 'NO_AUDIT_DATABASE'}
        else:
            audit = {'state': 'LOCAL_UNAUTHENTICATED_SNAPSHOT',
                     'records': health['audit_records'],
                     'counts': health['counts'],
                     'unpaired_started': health['unpaired_started_events'],
                     'unpaired_terminal': health['unpaired_terminal_events'],
                     'event_age_seconds': health['audit_event_age_seconds']}
            if audit['unpaired_started'] or audit['unpaired_terminal']:
                issues.append('AUDIT_RECONCILIATION_REQUIRED')
            # Historical failures need review; never treat audit age as a heartbeat.
            if audit['counts'].get('FAILED', 0):
                issues.append('AUDIT_RECORDED_FAILURES')
    except (core.Blocked, OSError, ValueError, sqlite3.Error):
        issues.append('LOCAL_CONFIG_OR_AUDIT_UNAVAILABLE')
        audit = {'state': 'UNAVAILABLE'}
    return {'status': 'OFFLINE_WATCHDOG_ATTENTION' if issues else 'OFFLINE_WATCHDOG_NO_DRIFT_OBSERVED',
            'watchdog_pass': not issues, 'issues': issues, 'stop_marker': marker,
            'config_live_reads_disabled': config_disabled,
            'read_transport_disabled': read_disabled, 'validation_transport_disabled': validation_disabled,
            'audit': audit, 'scheduler': 'NOT_CONFIGURED', 'heartbeat': 'NOT_VERIFIED',
            'alert_delivery': 'NOT_RUN', 'provider_access': 'NOT_RUN',
            'emergency_pause': 'NOT_RUN', 'spend_monitoring': 'NOT_RUN',
            'os_isolation': 'NOT_RUN', 'live_write_allowed': False, 'production': 'BLOCKED'}
