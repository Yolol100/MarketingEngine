"""Owner-operated synthetic Windows acceptance. No provisioning or provider access."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import importlib.metadata
import io
import json
import re
import subprocess
import sys
import unittest

from marketing_engine import browser_fixture, core, provider_validation, transport, watchdog
from scripts import crypto_acceptance as crypto

ROOT = core.ROOT
ACL_TESTS = {
    'test_windows_profile.WindowsProfileTests.' + name for name in (
        'test_missing_parent_audit_prepare_repeat', 'test_existing_parent_untouched',
        'test_unsafe_parent_file', 'test_unsafe_existing_root', 'test_reparse_parent')
}
# Only these exact cases can be skipped in the supported non-elevated target.
OPTIONAL_SKIPS = {
    'test_windows_profile.WindowsElevationGateTests.test_elevation_rejected_before_profile_access': 'Elevated Windows only',
    'test_local_exports.LocalExportsTests.test_symlink_not_read': 'symlink not permitted',
}
STEPS = ('target', 'source_before', 'dependencies', 'profile', 'regression', 'chrome', 'watchdog', 'source_after')


def _require(condition, code):
    if not condition:
        raise core.Blocked(code)


def _run(args, timeout=45):
    # Fixed executable/arguments only. Never return or print raw child diagnostics.
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=timeout)
    _require(result.returncode == 0, 'LOCAL_COMMAND_FAILED')
    _require(len(result.stdout) <= 65536, 'LOCAL_COMMAND_OUTPUT_LIMIT')
    return result.stdout


def _target():
    _require(sys.platform == 'win32' and sys.version_info[:2] == (3, 11), 'WINDOWS_PY311_REQUIRED')
    import ctypes
    _require(not ctypes.windll.shell32.IsUserAnAdmin(), 'NON_ELEVATED_WINDOWS_REQUIRED')
    crypto.check_target()
    _require(transport.REAL_TRANSPORT_RELEASED is False and
             provider_validation.VALIDATION_TRANSPORT_RELEASED is False, 'TRANSPORT_NOT_DISABLED')


def _source(expected):
    _require(isinstance(expected, str) and re.fullmatch('[0-9a-f]{40}', expected) is not None,
             'EXACT_COMMIT_REQUIRED')
    _require(_run(['git', '-c', 'core.fsmonitor=false', 'rev-parse', '--verify', 'HEAD']).strip() == expected,
             'COMMIT_MISMATCH')
    _require(not _run(['git', '-c', 'core.fsmonitor=false', 'status', '--porcelain', '--untracked-files=all']).strip(),
             'CHECKOUT_NOT_CLEAN')


def _dependencies():
    crypto.check_versions()
    for package, version in (('playwright', '1.65.2'), ('greenlet', '3.5.6')):
        _require(importlib.metadata.version(package) == version, 'BROWSER_DEPENDENCY_VERSION_MISMATCH')
    _run([sys.executable, '-m', 'pip', '--isolated', '--disable-pip-version-check', 'check'])


def _profile():
    # The existing profile auditor has no -Prepare here. No ACL or profile changes.
    ps = ['powershell.exe', '-NoProfile', '-NonInteractive']
    raw = _run(ps + ['-File', str(ROOT / 'scripts/windows-current-profile.ps1')])
    report = core.bounded_json_loads(raw.lstrip('\ufeff'))
    _require(isinstance(report, dict) and report.get('Status') == 'CURRENT_PROFILE_READY_OFFLINE'
             and report.get('ExplicitDirectoryACL') == 'PASS' and report.get('SyntheticConfig') == 'PASS'
             and report.get('StopReadsFlag') == 'PRESENT' and report.get('LiveReadReleased') is False
             and report.get('LiveWriteAllowed') is False, 'SYNTHETIC_PROFILE_NOT_READY')
    local = _run(ps + ['-Command', "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); [Environment]::GetFolderPath('LocalApplicationData')"]).strip()
    _require(bool(local) and '\n' not in local and '\r' not in local, 'PROFILE_LOCATION_UNAVAILABLE')
    from pathlib import Path
    root = Path(local)
    _require(root.is_absolute() and re.fullmatch('[A-Za-z]:', root.drive) is not None, 'LOCAL_PROFILE_REQUIRED')
    config = core.private_path(root / 'Webactueel' / 'MarketingEngine' / 'clients.json')
    _, cfg = core.load_config(config)
    example = json.loads((ROOT / 'contracts/example-config.json').read_text(encoding='utf-8'))
    _require(cfg == example and cfg['live_reads_enabled'] is False, 'SYNTHETIC_CONFIG_MISMATCH')
    return config


def _regression():
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'))
    ids = list(crypto.test_ids(suite))
    _require(len(ids) == len(set(ids)) and (ACL_TESTS | crypto.REQUIRED).issubset(ids), 'REQUIRED_TESTS_MISSING')
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
    _require(result.wasSuccessful() and not result.expectedFailures and result.testsRun == len(ids),
             'REGRESSION_FAILED_OR_INCOMPLETE')
    for test, reason in result.skipped:
        _require(OPTIONAL_SKIPS.get(test.id()) == reason and test.id() not in (ACL_TESTS | crypto.REQUIRED),
                 'UNEXPECTED_SKIPPED_TEST')
    return {'total': result.testsRun, 'passed': result.testsRun - len(result.skipped),
            'skipped': len(result.skipped), 'required_acl_tests': len(ACL_TESTS),
            'required_approval_tests': len(crypto.REQUIRED)}


def _chrome():
    r = browser_fixture.run_fixture()
    _require(r.get('fixture_pass') is True and r.get('counts') == {'MATCH': 31, 'MISMATCH': 0, 'NOT_RUN': 0}
             and r.get('page_requests_observed') == 0 and r.get('routed_requests_observed') == 0,
             'SYNTHETIC_CHROME_NOT_ACCEPTED')
    return {'matched': 31, 'page_requests_observed': 0, 'browser_process_egress_verified': False}


def _watchdog(config):
    r = watchdog.check(config)
    _require(r.get('watchdog_pass') is True, 'WATCHDOG_ATTENTION_REQUIRED')
    return {'status': r['status'], 'scheduler': 'NOT_CONFIGURED', 'heartbeat': 'NOT_VERIFIED'}


def assess(expected):
    report = {'status': 'OFFLINE_WINDOWS_ACCEPTANCE_BLOCKED', 'runtime_acceptance_pass': False,
              'steps': dict.fromkeys(STEPS, 'NOT_RUN'), 'commit': None,
              'dedicated_identity_isolation': 'NOT_RUN', 'same_user_process_isolation': 'NOT_PROVIDED',
              'provider_access': 'NOT_RUN', 'scheduler': 'NOT_CONFIGURED', 'production': 'BLOCKED',
              'live_write_allowed': False}
    step = 'target'
    try:
        _target(); report['steps'][step] = 'PASS'
        step = 'source_before'; _source(expected); report['commit'] = expected; report['steps'][step] = 'PASS'
        step = 'dependencies'; _dependencies(); report['steps'][step] = 'PASS'
        step = 'profile'; config = _profile(); report['steps'][step] = 'PASS'
        step = 'regression'; report['regression'] = _regression(); report['steps'][step] = 'PASS'
        step = 'chrome'; report['chrome'] = _chrome(); report['steps'][step] = 'PASS'
        step = 'watchdog'; report['watchdog'] = _watchdog(config); report['steps'][step] = 'PASS'
        step = 'source_after'; _source(expected); report['steps'][step] = 'PASS'
    except (core.Blocked, OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError):
        # Do not echo paths, exception text or subprocess diagnostics.
        report['steps'][step] = 'BLOCKED'
        report['blocked_step'] = step
        return report
    report.update(status='OFFLINE_WINDOWS_ACCEPTANCE_PASS', runtime_acceptance_pass=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-commit', required=True)
    args = parser.parse_args(argv)
    result = assess(args.expected_commit)
    print(json.dumps(result, sort_keys=True))
    return 0 if result['runtime_acceptance_pass'] else 2


if __name__ == '__main__':
    sys.exit(main())
