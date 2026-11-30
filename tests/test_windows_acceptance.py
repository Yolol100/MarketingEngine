from contextlib import ExitStack, redirect_stdout
import io
import json
import unittest
from unittest.mock import patch
from scripts import windows_acceptance as a
from marketing_engine.core import Blocked


class WindowsAcceptanceTests(unittest.TestCase):
    def test_pipeline_success_keeps_all_live_boundaries(self):
        with ExitStack() as stack:
            mocks = {name: stack.enter_context(patch.object(a, name)) for name in
                     ('_target', '_source', '_dependencies', '_profile', '_regression', '_chrome', '_watchdog')}
            for name in ('_regression', '_chrome', '_watchdog'):
                mocks[name].return_value = {'synthetic': True}
            report = a.assess('a' * 40)
            self.assertEqual(mocks['_source'].call_count, 2)
            mocks['_watchdog'].assert_called_once_with(mocks['_profile'].return_value)
        self.assertTrue(report['runtime_acceptance_pass'])
        self.assertEqual(set(report['steps'].values()), {'PASS'})
        self.assertEqual(report['provider_access'], 'NOT_RUN')
        self.assertEqual(report['dedicated_identity_isolation'], 'NOT_RUN')
        self.assertFalse(report['live_write_allowed'])
        self.assertEqual(report['production'], 'BLOCKED')

    def test_failure_stops_later_steps_and_redacts(self):
        with patch.object(a, '_target'), patch.object(a, '_source'), patch.object(a, '_dependencies'), \
                patch.object(a, '_profile', side_effect=Blocked('private path')), patch.object(a, '_regression') as run:
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(a.main(['--expected-commit', 'a' * 40]), 2)
            report = json.loads(out.getvalue())
        run.assert_not_called()
        self.assertEqual(report['steps']['profile'], 'BLOCKED')
        self.assertEqual(report['steps']['regression'], 'NOT_RUN')
        self.assertNotIn('private path', out.getvalue())

    def test_exact_clean_source_required(self):
        with patch.object(a, '_run') as run:
            with self.assertRaisesRegex(Blocked, 'EXACT_COMMIT_REQUIRED'):
                a._source('main')
            run.assert_not_called()
        with patch.object(a, '_run', return_value='b' * 40):
            with self.assertRaisesRegex(Blocked, 'COMMIT_MISMATCH'):
                a._source('a' * 40)
        with patch.object(a, '_run', side_effect=['a' * 40, ' M file']):
            with self.assertRaisesRegex(Blocked, 'CHECKOUT_NOT_CLEAN'):
                a._source('a' * 40)

    def test_profile_audit_never_prepares(self):
        with patch.object(a, '_run', return_value='{"Status":"NOT_PREPARED"}') as run:
            with self.assertRaisesRegex(Blocked, 'SYNTHETIC_PROFILE_NOT_READY'):
                a._profile()
        self.assertNotIn('-Prepare', run.call_args.args[0])
        self.assertEqual(run.call_count, 1)

    def test_required_tests_cannot_be_skipped(self):
        class Fixture(unittest.TestCase):
            @unittest.skip('not available')
            def test_case(self):
                pass
        case = Fixture('test_case')
        with patch.object(a, 'ACL_TESTS', {case.id()}), patch.object(a.crypto, 'REQUIRED', set()), \
                patch.object(a.unittest.defaultTestLoader, 'discover', return_value=unittest.TestSuite([case])):
            with self.assertRaisesRegex(Blocked, 'UNEXPECTED_SKIPPED_TEST'):
                a._regression()

    def test_browser_mismatch_blocks(self):
        with patch.object(a.browser_fixture, 'run_fixture', return_value={'fixture_pass': True, 'counts': {'MATCH': 30}}):
            with self.assertRaisesRegex(Blocked, 'SYNTHETIC_CHROME_NOT_ACCEPTED'):
                a._chrome()

    def test_watchdog_attention_blocks(self):
        with patch.object(a.watchdog, 'check', return_value={'watchdog_pass': False}):
            with self.assertRaisesRegex(Blocked, 'WATCHDOG_ATTENTION_REQUIRED'):
                a._watchdog('synthetic')
