import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from recovery_matrix import Blocked, RecoveryLab, prepare


class FailureMatrix(unittest.TestCase):
    def test_01_timeout_before_commit(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        with self.assertRaisesRegex(TimeoutError, "PRECOMMIT_TIMEOUT"):
            lab.apply(ticket, 2, timeout_before=True)
        self.assertEqual(lab.read(), RecoveryLab().read())
        self.assertIsNone(lab.pending)

    def test_02_unknown_write_outcome_reconciled(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        with self.assertRaisesRegex(TimeoutError, "UNKNOWN_OUTCOME"):
            lab.apply(ticket, 2, unknown_after=True)
        self.assertEqual(lab.reconcile(), "APPLIED_VERIFIED")
        self.assertEqual(lab.read().budget_cents, 250)
        self.assertEqual(lab.rollback(), "RESTORE_VERIFIED")

    def test_03_concurrent_writes_only_one_wins(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        def run(_):
            try:
                return lab.apply(ticket, 2)
            except Blocked:
                return "BLOCKED"
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(run, range(2)))
        self.assertEqual(results.count("APPLIED"), 1)
        self.assertEqual(results.count("BLOCKED"), 1)
        self.assertEqual(lab.rollback(), "RESTORE_VERIFIED")

    def test_04_expired_authorization(self):
        lab = RecoveryLab(auth_expires_at=2)
        ticket = prepare(lab, now=1)
        with self.assertRaisesRegex(Blocked, "AUTH_EXPIRED"):
            lab.apply(ticket, 2)
        self.assertEqual(lab.read().budget_cents, 300)

    def test_05_missing_fingerprint(self):
        lab = RecoveryLab()
        with self.assertRaisesRegex(Blocked, "FINGERPRINT_REQUIRED"):
            prepare(lab, fingerprint=None) if False else lab.prepare(
                "qa_tenant", "fixture-only", 250, None, "fixture-run-0001", 1)
        self.assertEqual(lab.read().version, 1)

    def test_06_duplicate_run_id(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        lab.apply(ticket, 2)
        lab.rollback()
        with self.assertRaisesRegex(Blocked, "DUPLICATE_RUN"):
            prepare(lab)
        self.assertEqual(lab.read().budget_cents, 300)

    def test_07_budget_exceeded(self):
        lab = RecoveryLab(cap=400)
        with self.assertRaisesRegex(Blocked, "BUDGET_BLOCKED"):
            prepare(lab, cents=401)
        self.assertEqual(lab.read().budget_cents, 300)

    def test_08_wrong_customer_or_campaign(self):
        lab = RecoveryLab()
        for client, campaign in (("other_tenant", "fixture-only"),
                                 ("qa_tenant", "other-campaign")):
            with self.assertRaisesRegex(Blocked, "WRONG_TARGET"):
                prepare(lab, client=client, campaign=campaign,
                        run_id="different-run-0001")
        self.assertEqual(lab.read().version, 1)

    def test_09_database_failure_before_write(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        lab.db_available = False
        with self.assertRaisesRegex(Blocked, "DB_DOWN"):
            lab.apply(ticket, 2)
        self.assertEqual(lab.read().budget_cents, 300)
        self.assertIsNone(lab.pending)

    def test_10_network_break_unknown_outcome(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        with self.assertRaisesRegex(TimeoutError, "UNKNOWN_OUTCOME"):
            lab.apply(ticket, 2, break_network_after=True)
        with self.assertRaisesRegex(Blocked, "NETWORK_DOWN"):
            lab.reconcile()
        lab.network_available = True
        self.assertEqual(lab.reconcile(), "APPLIED_VERIFIED")
        self.assertEqual(lab.rollback(), "RESTORE_VERIFIED")

    def test_11_process_restart_recovers_pending_change(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ledger.sqlite"
            lab = RecoveryLab(path)
            ticket = prepare(lab)
            with self.assertRaisesRegex(TimeoutError, "UNKNOWN_OUTCOME"):
                lab.apply(ticket, 2, unknown_after=True)
            restarted = RecoveryLab(path)
            self.assertEqual(restarted.reconcile(), "APPLIED_VERIFIED")
            self.assertEqual(restarted.rollback(), "RESTORE_VERIFIED")
            self.assertEqual(RecoveryLab(path).read().budget_cents, 300)

    def test_12_emergency_stop_blocks_new_write_but_allows_safe_restore(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        lab.stop()
        with self.assertRaisesRegex(Blocked, "STOPPED"):
            lab.apply(ticket, 2)
        lab = RecoveryLab()
        ticket = prepare(lab)
        lab.apply(ticket, 2)
        lab.stop()
        self.assertEqual(lab.rollback(), "RESTORE_VERIFIED")
        self.assertEqual(lab.read().budget_cents, 300)

    def test_13_failed_rollback_requires_reconciliation(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        lab.apply(ticket, 2)
        lab.fail_rollback = True
        with self.assertRaisesRegex(Blocked, "ROLLBACK_FAILED"):
            lab.rollback()
        self.assertEqual(lab.reconcile(), "APPLIED_VERIFIED")
        lab.fail_rollback = False
        self.assertEqual(lab.rollback(), "RESTORE_VERIFIED")

    def test_14_restore_readback_mismatch_stays_pending(self):
        lab = RecoveryLab()
        ticket = prepare(lab)
        lab.apply(ticket, 2)
        lab.readback_mismatch = True
        with self.assertRaisesRegex(Blocked, "RESTORE_READBACK_MISMATCH"):
            lab.rollback()
        self.assertIsNotNone(lab.pending)
        lab.readback_override = None
        self.assertEqual(lab.reconcile(), "RESTORED_VERIFIED")
        self.assertIsNone(lab.pending)
        self.assertEqual(lab.read().budget_cents, 300)


if __name__ == "__main__":
    unittest.main()
