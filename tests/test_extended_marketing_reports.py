import copy
import csv
import io
import unittest

from marketing_engine.core import Blocked
from marketing_engine.ads_pages import _fields
from marketing_engine.ads_report_plans import CHANNEL_REPORTS
from marketing_engine.report_plans import GA4
from marketing_engine.report_collect import collect, derive_page
import test_report_collect as fixtures
from test_ads_pages import row


def run(op, data, start=None, end=None):
    blob, receipt = collect(fixtures.CFG, "example", op, start, end, lambda p, c: data)
    return list(csv.reader(io.StringIO(blob.decode()))), receipt


def revenue():
    dims, metrics = GA4["ga4.revenue_daily"]
    return {"dimensionHeaders": [{"name": x} for x in dims],
            "metricHeaders": [{"name": x} for x in metrics],
            "rows": [{"dimensionValues": [{"value": "20261001"}],
                      "metricValues": [{"value": x} for x in ("1", "2", "-1.50", "3.00", "-1.50")]}],
            "rowCount": 1, "metadata": {"currencyCode": "EUR"}}


class ExtendedMarketingTests(unittest.TestCase):
    def test_channels(self):
        for op, channels in CHANNEL_REPORTS.items():
            for channel in channels:
                with self.subTest(operation=op, channel=channel):
                    r = row()
                    r["campaign"]["advertisingChannelType"] = channel
                    data = {"fieldMask": ",".join(_fields(op)[1]), "results": [r], "totalResultsCount": "1"}
                    table, e = run(op, data, fixtures.A, fixtures.B)
                    self.assertIn(channel, table[1])
                    self.assertEqual(e["rows"], 1)
                    r["campaign"]["advertisingChannelType"] = "SEARCH"
                    with self.assertRaisesRegex(Blocked, "ADS_CHANNEL_MISMATCH"):
                        run(op, data, fixtures.A, fixtures.B)

    def test_revenue_currency_and_signed_amount(self):
        table, e = run("ga4.revenue_daily", revenue(), fixtures.A, fixtures.B)
        self.assertEqual(table[0][-1], "report_currency")
        self.assertEqual(table[1][-1], "EUR")
        self.assertIn("-1.50", table[1])
        self.assertEqual(e["rows"], 1)

    def test_revenue_validation(self):
        mutations = [
            lambda x: x["metadata"].pop("currencyCode"),
            lambda x: x["metadata"].update(currencyCode="eur"),
            lambda x: x["metadata"].update(schemaRestrictionResponse={"activeMetricRestrictions":[{}]}),
            lambda x: x["metadata"].update(schemaRestrictionResponse={"activeMetricRestrictions":False}),
            lambda x: x["rows"][0]["dimensionValues"][0].update(value="20261101"),
            lambda x: x["rows"][0]["metricValues"][0].update(value="1.5"),
            lambda x: x["rows"][0]["metricValues"][3].update(value="-1"),
        ]
        for i, mutate in enumerate(mutations):
            with self.subTest(case=i):
                data = revenue()
                mutate(data)
                with self.assertRaises(Blocked):
                    run("ga4.revenue_daily", data, fixtures.A, fixtures.B)

    def test_optional_targets_and_realtime_count(self):
        for op, key, value in [
            ("ga4.custom_dimensions", "customDimensions", "properties/999/customDimensions/1"),
            ("ga4.custom_metrics", "customMetrics", "properties/999/customMetrics/1"),
            ("merchant.data_sources", "dataSources", "accounts/999/dataSources/1")]:
            data = copy.deepcopy(fixtures.FIXTURES[op][2])
            data[key][0]["name"] = value
            with self.subTest(op=op), self.assertRaises(Blocked):
                run(op, data)
        data = copy.deepcopy(fixtures.FIXTURES["ga4.realtime"][2])
        data["rowCount"] = 2
        with self.assertRaises(Blocked):
            run("ga4.realtime", data)

    def test_custom_dimension_pagination(self):
        first = copy.deepcopy(fixtures.FIXTURES["ga4.custom_dimensions"][2])
        first["nextPageToken"] = "x&y"
        second = copy.deepcopy(first)
        del second["nextPageToken"]
        second["customDimensions"][0]["name"] = "properties/123/customDimensions/2"
        calls = []
        pages = iter([first, second])
        def fetch(plan, cursor):
            calls.append(derive_page(plan, cursor).url)
            return next(pages)
        _, e = collect(fixtures.CFG, "example", "ga4.custom_dimensions", None, None, fetch)
        self.assertEqual(e["rows"], 2)
        self.assertIn("pageToken=x%26y", calls[1])


if __name__ == "__main__":
    unittest.main()
