import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import unittest

if __package__:
    from .simulator import Lab, Blocked, demo
else:
    from simulator import Lab, Blocked, demo


class Rehearsal(unittest.TestCase):
    def test_timeout_no_replay(self):
        report = json.loads(json.dumps(demo()))
        self.assertEqual(report["audit"], ["APPLIED", "READBACK_OK", "READBACK_OK", "RESTORE_VERIFIED"])
        self.assertEqual(report["synthetic_daily_cents"], [300, 250, 300])
        self.assertEqual(report["versions"], [1, 2, 3])

    def test_budget(self):
        lab = Lab()
        for cents in (401, 0, -5, True, 10.5, "90"):
            with self.assertRaisesRegex(Blocked, "BUDGET_BLOCKED"):
                lab.approve_fixture(cents, 0)
        self.assertEqual(lab.read().version, 1)

    def test_approval(self):
        lab = Lab()
        ticket = lab.approve_fixture(400, 1)
        for bad in (None, replace(ticket, cents=1), replace(ticket, before=replace(ticket.before, client="other"))):
            with self.assertRaisesRegex(Blocked, "UNAPPROVED"):
                lab.apply(bad, 2)
        with self.assertRaisesRegex(Blocked, "EXPIRED"):
            lab.apply(ticket, 61)

    def test_two_workers(self):
        lab = Lab()
        ticket = lab.approve_fixture(400, 0)
        def run(_):
            try:
                lab.apply(ticket, 1)
                return 1
            except Blocked:
                return 0
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(run, range(2))), 1)
        lab.rollback()
        with self.assertRaisesRegex(Blocked, "NO_PENDING_CHANGE"):
            lab.rollback()

    def test_conflict(self):
        lab = Lab()
        ticket = lab.approve_fixture(200, 0)
        lab.simulate_external_edit()
        with self.assertRaisesRegex(Blocked, "STALE"):
            lab.apply(ticket, 1)
        lab.apply(lab.approve_fixture(200, 1), 2)
        lab.simulate_external_edit()
        row = lab.read()
        with self.assertRaisesRegex(Blocked, "CONFLICT"):
            lab.rollback()
        self.assertEqual(row, lab.read())
        with self.assertRaisesRegex(Blocked, "PENDING_RECOVERY"):
            lab.approve_fixture(250, 3)

    def test_stop(self):
        lab = Lab()
        ticket = lab.approve_fixture(200, 0)
        lab.stop()
        with self.assertRaisesRegex(Blocked, "STOPPED"):
            lab.apply(ticket, 1)
        lab = Lab()
        lab.apply(lab.approve_fixture(200, 0), 1)
        lab.stop()
        with self.assertRaisesRegex(Blocked, "STOPPED"):
            lab.rollback()
        self.assertEqual(lab.verify().cents, 200)


if __name__ == "__main__":
    unittest.main()
