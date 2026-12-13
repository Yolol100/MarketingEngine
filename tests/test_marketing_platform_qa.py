"""Run the imported fixture suites as isolated discovery roots."""
from pathlib import Path
import subprocess
import sys
import unittest
from scripts.marketing_platform_qa import census, STATUSES

ROOT = Path(__file__).resolve().parents[1]


class MarketingPlatformQA(unittest.TestCase):
    def test_fixture_suites(self):
        for area, count in [('db',2),('jobs',5),('changes',20)]:
            with self.subTest(area=area):
                result = subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',
                    str(ROOT/'platform'/area),'-p','test_*.py','-v'], capture_output=True,
                    text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertIn(f'Ran {count} tests',result.stderr)

    def test_fixed_report_census_never_reads(self):
        result = census()
        self.assertEqual(result['mode'],'OFFLINE_ONLY')
        self.assertFalse(result['real_transport_released'])
        self.assertGreaterEqual(len(result['results']),50)
        self.assertEqual(result['counts'],{'OFFLINE_PASS':len(result['results'])})
        for row in result['results']:
            self.assertIn(row['status'],STATUSES)
            self.assertEqual(row['live_status'],'NOT_RUN')
