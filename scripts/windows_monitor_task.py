"""Owner-operated, seven-day synthetic Task Scheduler pilot. No task registration."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path, PureWindowsPath
import re
import stat
import subprocess
import sys
import tempfile
import time
from xml.etree import ElementTree as ET

from marketing_engine import core, monitoring
from scripts import windows_acceptance as acceptance

INTERVAL = monitoring.INTERVAL_SECONDS
DURATION = 7 * 86400
OFFSETS = {'sample': 120, 'observe': 420}
START_WINDOW = 180
NS = 'http://schemas.microsoft.com/windows/2004/02/mit/task'


def require(condition, code):
    if not condition:
        raise core.Blocked(code)


def _tokens(commit, monitor_id, sid):
    require(type(commit) is str and re.fullmatch('[a-f0-9]{40}', commit), 'EXACT_COMMIT_REQUIRED')
    require(type(monitor_id) is str and re.fullmatch('[a-f0-9]{32}', monitor_id), 'MONITOR_ID_REQUIRED')
    # Reject common system/service SID forms; the wrapper binds the actual user SID.
    require(type(sid) is str and re.fullmatch(r'S-1-(?:5-21-\d+-\d+-\d+-\d+|12-1-\d+-\d+-\d+-\d+)', sid),
            'MONITOR_INTERACTIVE_USER_REQUIRED')


def _win_path(value):
    require(type(value) is str and 0 < len(value) <= 240 and
            not re.search(r'[\x00-\x1f\x7f%"<>|?*]', value), 'MONITOR_LOCAL_PATH_REQUIRED')
    path = PureWindowsPath(value)
    require(path.is_absolute() and re.fullmatch(r'[A-Za-z]:', path.drive) and
            '..' not in path.parts and all(':' not in p for p in path.parts[1:]),
            'MONITOR_LOCAL_PATH_REQUIRED')
    return path


def _timestamp(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _child(parent, name, value=None, **attrs):
    item = ET.SubElement(parent, name, attrs)
    if value is not None:
        item.text = value
    return item


def build_plan(root, sid, commit, monitor_id, now):
    """Pure definition generation; never consults or registers OS tasks."""
    _tokens(commit, monitor_id, sid)
    root = _win_path(root)
    python = _win_path(str(root / '.venv' / 'Scripts' / 'python.exe'))
    require(type(now) is int and 0 < now < 253402300799 - DURATION - 2*INTERVAL,
            'MONITOR_CLOCK_INVALID')
    # Leave one full quarter for local review/import; no historical catch-up.
    first = (now // INTERVAL + 2) * INTERVAL
    end = first + DURATION
    definitions = []
    for kind, offset in OFFSETS.items():
        name = f'MarketingEngine-Offline-{kind}-{monitor_id}'
        task = ET.Element('Task', {'version': '1.3', 'xmlns': NS})
        info = _child(task, 'RegistrationInfo')
        _child(info, 'Description', 'MarketingEngine synthetic offline monitoring pilot; no provider access.')
        trigger = _child(_child(task, 'Triggers'), 'TimeTrigger')
        _child(trigger, 'Enabled', 'true')
        _child(trigger, 'StartBoundary', _timestamp(first + offset))
        _child(trigger, 'EndBoundary', _timestamp(end))
        repeat = _child(trigger, 'Repetition')
        _child(repeat, 'Interval', 'PT15M')
        _child(repeat, 'Duration', 'P7D')
        _child(repeat, 'StopAtDurationEnd', 'false')
        principal = _child(_child(task, 'Principals'), 'Principal', id='Owner')
        _child(principal, 'UserId', sid)
        _child(principal, 'LogonType', 'InteractiveToken')
        _child(principal, 'RunLevel', 'LeastPrivilege')
        settings = _child(task, 'Settings')
        for key, value in {
            'MultipleInstancesPolicy': 'IgnoreNew', 'DisallowStartIfOnBatteries': 'false',
            'StopIfGoingOnBatteries': 'false', 'AllowHardTerminate': 'true',
            'StartWhenAvailable': 'false', 'RunOnlyIfNetworkAvailable': 'false',
            'AllowStartOnDemand': 'false', 'Enabled': 'true', 'Hidden': 'false',
            'RunOnlyIfIdle': 'false', 'WakeToRun': 'false', 'ExecutionTimeLimit': 'PT3M',
        }.items():
            _child(settings, key, value)
        action = _child(_child(task, 'Actions', Context='Owner'), 'Exec')
        _child(action, 'Command', str(python))
        args = ['-E', '-s', '-B', '-m', 'scripts.windows_monitor_task', 'run',
                '--kind', kind, '--expected-commit', commit, '--monitor-id', monitor_id,
                '--sid', sid, '--first-slot', str(first)]
        _child(action, 'Arguments', subprocess.list2cmdline(args))
        _child(action, 'WorkingDirectory', str(root))
        definitions.append({'kind': kind, 'task_name': name, 'xml': ET.tostring(task, encoding='unicode')})
    return {'status': 'OFFLINE_TASK_DEFINITIONS_ONLY', 'first_slot_utc': _timestamp(first),
            'end_utc': _timestamp(end), 'tasks': definitions, 'scheduler': 'NOT_REGISTERED',
            'alert_delivery': 'NOT_RUN', 'provider_access': 'NOT_RUN', 'production': 'BLOCKED',
            'live_write_allowed': False}


def _sid():
    return acceptance._run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                            '[Security.Principal.WindowsIdentity]::GetCurrent().User.Value']).strip()


def _stable_checkout():
    acceptance._target()
    root = core.ROOT
    exe = root / '.venv' / 'Scripts' / 'python.exe'
    _win_path(str(root)); _win_path(str(exe))
    require(Path(sys.executable) == exe and Path(sys.prefix) == root / '.venv', 'MONITOR_PROJECT_VENV_REQUIRED')
    temp = Path(tempfile.gettempdir()).resolve()
    require(not root.is_relative_to(temp), 'MONITOR_STABLE_CHECKOUT_REQUIRED')
    for path in (exe, *exe.parents):
        info = path.lstat()
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400,
                'MONITOR_REPARSE_PATH_BLOCKED')
    return root


def _window(kind, first, now):
    require(kind in OFFSETS and type(first) is int and type(now) is int and
            first > 0 and first % INTERVAL == 0 and first <= now < first + DURATION,
            'MONITOR_PILOT_OUTSIDE_WINDOW')
    offset = now % INTERVAL
    require(OFFSETS[kind] <= offset < OFFSETS[kind] + START_WINDOW, 'MONITOR_MISSED_EXECUTION_WINDOW')
    return now // INTERVAL


def plan(commit, monitor_id):
    root = _stable_checkout()
    sid = _sid()
    _tokens(commit, monitor_id, sid)
    acceptance._source(commit)
    config = acceptance._profile()
    _, directory, _ = monitoring._context(config, monitor_id)
    require(next(directory.iterdir(), None) is None, 'MONITOR_EMPTY_DIRECTORY_REQUIRED')
    acceptance._source(commit)
    return build_plan(str(root), sid, commit, monitor_id, int(time.time()))


def run(kind, commit, monitor_id, sid, first):
    _tokens(commit, monitor_id, sid)
    slot = _window(kind, first, int(time.time()))
    _stable_checkout()
    require(_sid() == sid, 'MONITOR_USER_MISMATCH')
    acceptance._source(commit)
    config = acceptance._profile()
    require(_window(kind, first, int(time.time())) == slot, 'MONITOR_SLOT_CHANGED')
    result = (monitoring.sample if kind == 'sample' else monitoring.status)(config, monitor_id)
    acceptance._source(commit)
    require(int(time.time()) // INTERVAL == slot, 'MONITOR_SLOT_CHANGED')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    for mode in ('plan', 'run'):
        p = modes.add_parser(mode)
        p.add_argument('--expected-commit', required=True)
        p.add_argument('--monitor-id', required=True)
        if mode == 'run':
            p.add_argument('--kind', choices=tuple(OFFSETS), required=True)
            p.add_argument('--sid', required=True)
            p.add_argument('--first-slot', type=int, required=True)
    args = parser.parse_args(argv)
    try:
        result = (plan(args.expected_commit, args.monitor_id) if args.mode == 'plan' else
                  run(args.kind, args.expected_commit, args.monitor_id, args.sid, args.first_slot))
    except (core.Blocked, OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError):
        result = {'status': 'OFFLINE_TASK_ATTENTION', 'monitor_pass': False,
                  'provider_access': 'NOT_RUN', 'production': 'BLOCKED', 'live_write_allowed': False}
    print(json.dumps(result, sort_keys=True))
    return 2 if result.get('monitor_pass') is False else 0


if __name__ == '__main__':
    sys.exit(main())
