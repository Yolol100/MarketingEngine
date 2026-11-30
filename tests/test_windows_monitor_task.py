from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from marketing_engine.core import Blocked
from scripts import windows_monitor_task as m

ROOT = r'C:\Users\example\Webactueel Code'
SID = 'S-1-5-21-111-222-333-1001'
COMMIT = 'a' * 40
ID = 'b' * 32
NOW = 1800000000
FIRST = (NOW // m.INTERVAL + 2) * m.INTERVAL
NS = {'t': m.NS}


class WindowsMonitorTaskTests(unittest.TestCase):
    def test_fixed_bounded_task_definitions(self):
        plan = m.build_plan(ROOT, SID, COMMIT, ID, NOW)
        self.assertEqual(plan['scheduler'], 'NOT_REGISTERED')
        self.assertFalse(plan['live_write_allowed'])
        self.assertEqual([x['kind'] for x in plan['tasks']], ['sample', 'observe'])
        for item in plan['tasks']:
            task = ET.fromstring(item['xml'])
            def val(path): return task.findtext(path, namespaces=NS)
            self.assertEqual(task.attrib['version'], '1.3')
            self.assertEqual(item['task_name'], 'MarketingEngine-Offline-' + item['kind'] + '-' + ID)
            self.assertEqual(val('.//t:UserId'), SID)
            self.assertEqual(val('.//t:LogonType'), 'InteractiveToken')
            self.assertEqual(val('.//t:RunLevel'), 'LeastPrivilege')
            self.assertEqual(val('.//t:StartBoundary'), m._timestamp(FIRST + m.OFFSETS[item['kind']]))
            self.assertEqual(val('.//t:EndBoundary'), m._timestamp(FIRST + m.DURATION))
            self.assertEqual(val('.//t:Interval'), 'PT15M')
            self.assertEqual(val('.//t:Duration'), 'P7D')
            self.assertEqual(val('.//t:MultipleInstancesPolicy'), 'IgnoreNew')
            self.assertEqual(val('.//t:StartWhenAvailable'), 'false')
            self.assertEqual(val('.//t:AllowStartOnDemand'), 'false')
            self.assertEqual(val('.//t:WakeToRun'), 'false')
            self.assertEqual(val('.//t:ExecutionTimeLimit'), 'PT3M')
            self.assertEqual(val('.//t:Command'), ROOT + r'\.venv\Scripts\python.exe')
            self.assertEqual(val('.//t:WorkingDirectory'), ROOT)
            self.assertIn('scripts.windows_monitor_task run --kind ' + item['kind'], val('.//t:Arguments'))
            self.assertIn('--expected-commit ' + COMMIT, val('.//t:Arguments'))
            self.assertEqual(len(task.findall('.//t:Exec', NS)), 1)
            self.assertIsNone(task.find('.//t:RestartOnFailure', NS))

    def test_reject_unsafe_target_inputs(self):
        for root in (r'\\server\share\repo', r'C:repo', r'C:\a\..\b', 'C:\\a%TEMP%', 'C:\\a\n', r'C:\a:stream'):
            with self.subTest(root=root), self.assertRaises(Blocked):
                m.build_plan(root, SID, COMMIT, ID, NOW)
        for sid, commit, mid in [('S-1-5-18', COMMIT, ID), (SID, 'main', ID), (SID, COMMIT, '../x')]:
            with self.assertRaises(Blocked): m.build_plan(ROOT, sid, commit, mid, NOW)
        with self.assertRaises(Blocked): m.build_plan(ROOT, SID, COMMIT, ID, True)

    def test_windows_are_bounded_and_no_catch_up(self):
        for kind, offset in m.OFFSETS.items():
            self.assertEqual(m._window(kind, FIRST, FIRST + offset), FIRST // m.INTERVAL)
            for now in (FIRST-1, FIRST+offset-1, FIRST+offset+m.START_WINDOW, FIRST+m.DURATION):
                with self.assertRaises(Blocked): m._window(kind, FIRST, now)
        with self.assertRaises(Blocked): m._window('sample', FIRST+1, FIRST+120)

    def test_plan_has_no_scheduler_calls(self):
        directory = Mock(); directory.iterdir.return_value = iter(())
        with patch.object(m, '_stable_checkout', return_value=ROOT), patch.object(m, '_sid', return_value=SID), \
                patch.object(m.acceptance, '_source') as source, patch.object(m.acceptance, '_profile', return_value='profile'), \
                patch.object(m.monitoring, '_context', return_value=('profile', directory, (1, 1))) as context, patch.object(m.time, 'time', return_value=NOW), \
                patch.object(m.subprocess, 'run') as os_call:
            plan = m.plan(COMMIT, ID)
        self.assertEqual(len(plan['tasks']), 2)
        self.assertEqual(source.call_count, 2); context.assert_called_once_with('profile', ID)
        os_call.assert_not_called()

    def test_plan_rejects_existing_receipts(self):
        directory = Mock(); directory.iterdir.return_value = iter(('receipt',))
        with patch.object(m, '_stable_checkout', return_value=ROOT), patch.object(m, '_sid', return_value=SID), \
                patch.object(m.acceptance, '_source'), patch.object(m.acceptance, '_profile', return_value='profile'), \
                patch.object(m.monitoring, '_context', return_value=('profile', directory, (1, 1))):
            with self.assertRaisesRegex(Blocked, 'EMPTY_DIRECTORY_REQUIRED'): m.plan(COMMIT, ID)

    def test_run_binds_identity_commit_and_time(self):
        with patch.object(m, '_stable_checkout'), patch.object(m, '_sid', return_value=SID), \
                patch.object(m.acceptance, '_source') as source, patch.object(m.acceptance, '_profile', return_value='profile'), \
                patch.object(m.time, 'time', return_value=FIRST+120), \
                patch.object(m.monitoring, 'sample', return_value={'monitor_pass': True}) as sample, \
                patch.object(m.monitoring, 'status') as observe:
            self.assertTrue(m.run('sample', COMMIT, ID, SID, FIRST)['monitor_pass'])
            sample.assert_called_once_with('profile', ID); observe.assert_not_called()
            self.assertEqual(source.call_count, 2)
        with patch.object(m, '_stable_checkout'), patch.object(m, '_sid', return_value=SID+'9'), \
                patch.object(m.time, 'time', return_value=FIRST+120), patch.object(m.monitoring, 'sample') as sample:
            with self.assertRaisesRegex(Blocked, 'USER_MISMATCH'): m.run('sample', COMMIT, ID, SID, FIRST)
            sample.assert_not_called()

    def test_late_run_never_samples_and_failure_is_redacted(self):
        with patch.object(m.time, 'time', return_value=FIRST+500), patch.object(m.monitoring, 'sample') as sample:
            with self.assertRaises(Blocked): m.run('sample', COMMIT, ID, SID, FIRST)
            sample.assert_not_called()
        with patch.object(m, 'plan', side_effect=Blocked('private path')), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(m.main(['plan','--expected-commit',COMMIT,'--monitor-id',ID]), 2)
        self.assertNotIn('private path', out.getvalue())
        self.assertEqual(json.loads(out.getvalue())['production'], 'BLOCKED')
