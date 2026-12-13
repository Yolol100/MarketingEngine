import unittest
from crm import arguments

KEY = bytes(range(32))
ROW = dict(client='qa_tenant', event_id='booking:123', kind='booking',
           occurred_at='2026-01-01T01:00:00+01:00', campaign_id='111', value_cents=None)


class CRM(unittest.TestCase):
    def test_stable_and_scoped(self):
        a = arguments('qa_tenant', ROW, KEY)
        self.assertEqual(a, arguments('qa_tenant', dict(ROW), KEY))
        self.assertNotIn('booking:123', repr(a))
        self.assertNotEqual(a[1], arguments('other', dict(ROW, client='other'), KEY)[1])

    def test_rejects_bad_inputs(self):
        for diff in [dict(email='x'), dict(client='other'), dict(value_cents=True),
                     dict(value_cents=-1), dict(occurred_at='2026-01-01'), dict(kind='bad')]:
            with self.assertRaises(ValueError):
                arguments('qa_tenant', dict(ROW, **diff), KEY)
        with self.assertRaises(ValueError):
            arguments('qa_tenant', ROW, b'')
