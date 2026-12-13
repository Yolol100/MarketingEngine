import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

if __package__:
    from .scheduler import due, tick, enqueue, drain
else:
    from scheduler import due, tick, enqueue, drain

dt = datetime.fromisoformat


class TestJobs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name, "queue.sqlite")
        self.at = dt("2026-12-14T06:02:00+00:00")

    def test_clock(self):
        self.assertEqual(set(due(self.at)), {"15m", "daily"})
        self.assertEqual(set(due(dt("2026-12-14T07:14:59Z"))), {"15m", "weekly"})
        self.assertEqual(set(due(dt("2026-07-01T07:00:00Z"))), {"15m", "monthly"})
        self.assertEqual(set(due(dt("2026-12-14T07:15:00Z"))), {"15m"})
        with self.assertRaises(ValueError):
            due(dt("2026-12-14T07:15:00"))

    def test_dst_repeat(self):
        self.assertNotEqual(due(dt("2026-10-25T02:00:00+02:00")),
                            due(dt("2026-10-25T02:00:00+01:00")))

    def test_concurrent_claim(self):
        uid = uuid.uuid4()
        def run(_):
            return tick(self.db, self.at, lambda *_: True, uid)
        with ThreadPoolExecutor(8) as pool:
            results = sum(pool.map(run, range(12)), [])
        self.assertEqual(len(results), 3)
        self.assertEqual({r[1] for r in results}, {"15m","daily","post-change"})
        self.assertTrue(all(r[3] == "done" for r in results))
        self.assertEqual(run(None), [])

    def test_no_blind_replay(self):
        def fail(*args):
            raise TimeoutError()
        results = tick(self.db, self.at, fail)
        self.assertEqual([row[-1] for row in results], ["blocked","blocked"])
        self.assertEqual(tick(self.db, self.at, fail), [])

    def test_change_event_only(self):
        with self.assertRaises(ValueError):
            enqueue(self.db, self.at, "invalid", changes_only=True)
        self.assertEqual(enqueue(self.db, self.at, uuid.uuid4(), changes_only=True), 1)
        rows = drain(self.db, lambda *_: None)
        self.assertEqual(rows[0][1], "post-change")
        self.assertEqual(rows[0][3], "blocked")


if __name__ == "__main__":
    unittest.main()
