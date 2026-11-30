from importlib import metadata
import io
import unittest
from unittest.mock import patch
from scripts import crypto_acceptance as c


class CryptoAcceptanceTests(unittest.TestCase):
    def test_exact_versions_only(self):
        with patch.object(metadata, 'version', side_effect=lambda name: c.PINNED[name]):
            c.check_versions()
        with patch.object(metadata, 'version', return_value='0.0.0'):
            with self.assertRaisesRegex(RuntimeError, 'VERSION_MISMATCH'):
                c.check_versions()
        with patch.object(metadata, 'version', side_effect=metadata.PackageNotFoundError):
            with self.assertRaisesRegex(RuntimeError, 'DEPENDENCY_MISSING'):
                c.check_versions()

    def test_target_rejects_non_venv(self):
        with patch.object(c.sys, 'prefix', c.sys.base_prefix):
            with self.assertRaisesRegex(RuntimeError, 'UNSUPPORTED_OR_NOT_VENV'):
                c.check_target()

    def test_missing_or_duplicate_tests_block(self):
        fixture = unittest.FunctionTestCase(lambda: None)
        with self.assertRaisesRegex(RuntimeError, 'REQUIRED_TESTS_MISSING'):
            c.run_suite(unittest.TestSuite([fixture]))
        with patch.object(c, 'REQUIRED', {fixture.id()}):
            with self.assertRaisesRegex(RuntimeError, 'DUPLICATE'):
                c.run_suite(unittest.TestSuite([fixture, fixture]))

    def test_skipped_or_failed_tests_block(self):
        def skip():
            raise unittest.SkipTest('fixture')
        def fail():
            raise AssertionError('fixture')
        for fn in (skip, fail, lambda: None):
            fixture = unittest.FunctionTestCase(fn)
            runner = unittest.TextTestRunner(stream=io.StringIO())
            with patch.object(c, 'REQUIRED', {fixture.id()}):
                suite = unittest.TestSuite([fixture])
                if fn in (skip, fail):
                    with self.assertRaisesRegex(RuntimeError, 'FAILED_SKIPPED_OR_INCOMPLETE'):
                        c.run_suite(suite, runner)
                else:
                    self.assertEqual(c.run_suite(suite, runner), 1)
