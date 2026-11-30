"""Synthetic lifecycle and evidence boundary checks, no browser dependency."""
import sys
import types
import unittest
from unittest.mock import MagicMock, patch
from marketing_engine import browser_fixture as b
from marketing_engine.core import Blocked
from test_measurement import fixture


class BrowserFixtureBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.pw = MagicMock()
        self.browser = self.pw.chromium.launch.return_value
        self.context = self.browser.new_context.return_value
        self.page = self.context.new_page.return_value
        self.page.evaluate.return_value = fixture()
        module = types.ModuleType('playwright.sync_api')
        module.sync_playwright = MagicMock()
        module.sync_playwright.return_value.__enter__.return_value = self.pw
        modules = {'playwright': types.ModuleType('playwright'), 'playwright.sync_api': module}
        p = patch.dict(sys.modules, modules)
        p.start(); self.addCleanup(p.stop)

    def test_sandbox_fresh_offline_context_and_scoped_observations(self):
        r = b.run_fixture()
        self.assertTrue(r['fixture_pass'])
        self.assertEqual(r['counts'], {'MATCH': 31, 'MISMATCH': 0, 'NOT_RUN': 0})
        self.assertEqual(r['page_requests_observed'], 0)
        self.assertEqual(r['routed_requests_observed'], 0)
        self.assertFalse(r['browser_process_egress_verified'])
        self.assertEqual(r['production'], 'BLOCKED')
        self.assertFalse(r['live_write_allowed'])
        kw = self.pw.chromium.launch.call_args.kwargs
        self.assertTrue(kw['chromium_sandbox'])
        self.assertEqual(kw['channel'], 'chrome')
        self.assertIn('--host-resolver-rules=MAP * ~NOTFOUND', kw['args'])
        self.browser.new_context.assert_called_once_with(offline=True, service_workers='block')
        self.assertEqual(self.context.route.call_args.args[0], '**/*')
        self.context.close.assert_called_once(); self.browser.close.assert_called_once()

    def test_any_context_request_blocks_even_without_route(self):
        self.page.evaluate.side_effect = lambda _: (self.context.on.call_args.args[1](object()), fixture())[1]
        with self.assertRaisesRegex(Blocked, 'BROWSER_FIXTURE_BOUNDARY_FAILED'):
            b.run_fixture()
        self.context.close.assert_called_once(); self.browser.close.assert_called_once()

    def test_routed_request_aborted_and_blocks(self):
        route = MagicMock()
        self.page.evaluate.side_effect = lambda _: (self.context.route.call_args.args[1](route), fixture())[1]
        with self.assertRaisesRegex(Blocked, 'BROWSER_FIXTURE_BOUNDARY_FAILED'):
            b.run_fixture()
        route.abort.assert_called_once()

    def test_incomplete_invalid_or_wrong_mode_block(self):
        incomplete = fixture(); incomplete['cases'].pop('revoke')
        for trace in (None, [], incomplete, fixture('advanced')):
            self.page.evaluate.return_value = trace
            with self.subTest(trace_type=type(trace).__name__), self.assertRaisesRegex(Blocked, 'BROWSER_FIXTURE_BOUNDARY_FAILED'):
                b.run_fixture()

    def test_mismatch_not_pass_and_launch_errors_sanitized(self):
        wrong = fixture(); wrong['cases']['lead_retry']['primary_leads'] = 1
        self.page.evaluate.return_value = wrong
        self.assertFalse(b.run_fixture()['fixture_pass'])
        self.pw.chromium.launch.side_effect = RuntimeError('private diagnostic')
        with self.assertRaisesRegex(Blocked, '^ISOLATED_BROWSER_FIXTURE_FAILED$'):
            b.run_fixture()
