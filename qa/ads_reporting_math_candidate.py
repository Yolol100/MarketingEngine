"""Isolated candidate for Ads reporting arithmetic; no Google calls.

Source: RoyAzran/mcp-ads at d4ad32ea7e575edc4110bb0d1a1e58798c15b0fb.
No mutation of the pinned upstream checkout. Default mode tests the original
and patched function bodies against deterministic synthetic search adapters.
Use --output with a NEW path to generate a candidate source copy for later
development-image integration. This is not a full SDK or provider test.
"""
import argparse
import ast
import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import Mock

REPLACEMENTS = (
    (
        "actual_roas = round(m.conversions_value / max(spend, 0.01), 2)",
        "actual_roas = round(m.conversions_value / spend, 2) if spend > 0 else None",
    ),
    (
        "actual_cpa = round(spend / max(m.conversions, 0.001), 2)",
        "actual_cpa = round(spend / m.conversions, 2) if m.conversions > 0 else None",
    ),
    (
        '        if "ROAS" in strategy:\n'
        '            target_roas = c.target_roas.target_roas or c.maximize_conversion_value.target_roas\n'
        '        if "CPA" in strategy:\n'
        '            t = c.target_cpa.target_cpa_micros or c.maximize_conversions.target_cpa_micros\n'
        '            target_cpa = round(t / 1_000_000, 2) if t else None',
        '        if strategy == "TARGET_ROAS":\n'
        '            target_roas = c.target_roas.target_roas or None\n'
        '        elif strategy == "MAXIMIZE_CONVERSION_VALUE":\n'
        '            target_roas = c.maximize_conversion_value.target_roas or None\n'
        '        if strategy == "TARGET_CPA":\n'
        '            t = c.target_cpa.target_cpa_micros\n'
        '            target_cpa = round(t / 1_000_000, 2) if t else None\n'
        '        elif strategy == "MAXIMIZE_CONVERSIONS":\n'
        '            t = c.maximize_conversions.target_cpa_micros\n'
        '            target_cpa = round(t / 1_000_000, 2) if t else None',
    ),
    (
        '"roas": round(m.conversions_value / max(spend, 0.01), 2),\n        })\n    return {"product_groups": groups,',
        '"roas": round(m.conversions_value / spend, 2) if spend > 0 else None,\n        })\n    return {"product_groups": groups,',
    ),
)

def patched_source(source):
    for old, new in REPLACEMENTS:
        if source.count(old) != 1:
            raise ValueError("Pinned source context changed; review instead of applying")
        source = source.replace(old, new, 1)
    ast.parse(source)
    return source

def tests(source):
    names = {"google_ads_smart_bidding_report", "google_ads_shopping_product_groups",
             "google_ads_dynamic_search_targets"}
    selected = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert len(selected) == 3
    for n in selected:
        n.decorator_list = []
    g = {"date": date, "timedelta": timedelta}
    exec(compile(ast.Module(body=selected, type_ignores=[]), "<pinned-upstream>", "exec"), g)

    def mocksearch(rows):
        g["_search"]=Mock(return_value=rows)
        return g["_search"]

    def metric(cost=5000000, conv=2, val=20):
        return N(cost_micros=cost, conversions=conv, conversions_value=val, clicks=10, impressions=100)

    def campaign(strategy="TARGET_ROAS", roas=3.0, cpa=0, maxroas=0, maxcpa=0):
        return N(id=1, name="Synthetic", bidding_strategy_type=N(name=strategy),
                 target_roas=N(target_roas=roas), target_cpa=N(target_cpa_micros=cpa),
                 maximize_conversion_value=N(target_roas=maxroas),
                 maximize_conversions=N(target_cpa_micros=maxcpa))

    def smart(c, m):
        mocksearch([N(campaign=c, metrics=m)])
        return g["google_ads_smart_bidding_report"]("1234567890", "2026-11-01", "2026-11-30")["smart_bidding_campaigns"][0]

    def shopping(cost=5000000, val=20):
        lg = N(type_=N(name="UNIT"), case_value=N(product_brand=N(value="Fixture"), product_type=N(value="Synthetic")))
        mocksearch([N(ad_group_criterion=N(listing_group=lg, cpc_bid_micros=250000),
                      campaign=N(name="Fixture"), metrics=metric(cost, 2, val))])
        return g["google_ads_shopping_product_groups"]("1234567890", "123", "2026-11-01", "2026-11-30")["product_groups"][0]

    def dsa():
        m = mocksearch([N(ad_group_criterion=N(criterion_id=2, webpage=N(criterion_name="Fixture",
             conditions=[N(operand="URL", argument="/fixture")]), cpc_bid_micros=250000,
             status=N(name="ENABLED")), ad_group=N(name="Fixture"), campaign=N(name="Fixture"))])
        out = g["google_ads_dynamic_search_targets"]("1234567890", "123")
        return out, m.call_args.args[0]

    cases = [
        ("smart_normal", lambda: smart(campaign(), metric()), lambda x: x["actual_roas"] == 4 and x["actual_cpa"] == 2.5 and x["target_roas"] == 3),
        ("smart_max_value_target", lambda: smart(campaign("MAXIMIZE_CONVERSION_VALUE", roas=0, maxroas=3.5), metric()), lambda x: x["target_roas"] == 3.5),
        ("smart_max_conversions_target", lambda: smart(campaign("MAXIMIZE_CONVERSIONS", roas=0, maxcpa=2500000), metric()), lambda x: x["target_cpa"] == 2.5),
        ("smart_zero_conversions", lambda: smart(campaign(), metric(5000000, 0, 0)), lambda x: x["actual_cpa"] is None and x["actual_roas"] == 0),
        ("smart_zero_cost", lambda: smart(campaign(), metric(0, 2, 20)), lambda x: x["actual_roas"] is None and x["actual_cpa"] == 0),
        ("shopping_normal", shopping, lambda x: x["roas"] == 4 and x["cost"] == 5 and x["cpc_bid"] == 0.25),
        ("shopping_zero_cost", lambda: shopping(0, 20), lambda x: x["roas"] is None),
        ("dsa_normal_and_filter", dsa, lambda x: x[0]["count"] == 1 and x[0]["dsa_targets"][0]["conditions"][0]["argument"] == "/fixture" and "AND campaign.id = 123" in x[1]),
    ]
    for name, key in (("google_ads_smart_bidding_report", "smart_bidding_campaigns"),
                      ("google_ads_shopping_product_groups", "product_groups"),
                      ("google_ads_dynamic_search_targets", "dsa_targets")):
        def empty(n=name, k=key):
            mocksearch([])
            return g[n]("1234567890")[k]
        cases.append((name + "_empty", empty, lambda x: x == []))
    cases += [
        ("legacy_target_cpa", lambda: smart(campaign("TARGET_CPA", roas=0, cpa=2500000), metric()), lambda x: x["target_cpa"] == 2.5),
        ("no_optional_roas_target", lambda: smart(campaign("MAXIMIZE_CONVERSION_VALUE", roas=0), metric()), lambda x: x["target_roas"] is None),
        ("no_optional_cpa_target", lambda: smart(campaign("MAXIMIZE_CONVERSIONS", roas=0), metric()), lambda x: x["target_cpa"] is None),
        ("small_positive_spend", lambda: smart(campaign(), metric(5000, 2, 1)), lambda x: x["actual_roas"] == 200),
        ("fractional_conversions", lambda: smart(campaign(), metric(5000000, 0.0005, 20)), lambda x: x["actual_cpa"] == 10000),
        ("shopping_small_positive_spend", lambda: shopping(5000, 1), lambda x: x["roas"] == 200),
        ("both_zero", lambda: smart(campaign(), metric(0, 0, 0)), lambda x: x["actual_roas"] is None and x["actual_cpa"] is None),
    ]
    results = []
    for name, fn, predicate in cases:
        try:
            ok = bool(predicate(fn()))
        except Exception:
            ok = False
        results.append((name, ok))
    return results

def summary(results):
    return {"total": len(results), "passed": sum(ok for _, ok in results),
            "failed": [name for name, ok in results if not ok]}

def evaluate(source):
    original = tests(source)
    revised = patched_source(source)
    after = tests(revised)
    print(json.dumps({"original": summary(original), "candidate": summary(after)}))
    assert all(ok for _, ok in after), "Candidate regression failed"
    try:
        patched_source(source.replace(REPLACEMENTS[0][0], "unrecognized source", 1))
    except ValueError:
        print("SOURCE_CONTEXT_GUARD_PASS")
    else:
        raise AssertionError("Source guard failed")
    return revised

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1] / "ads/tools/google_ads_advanced.py")
    parser.add_argument("--output", type=Path, help="Optional new candidate file; never overwrite existing files")
    args = parser.parse_args()
    revised = evaluate(args.source.read_text(encoding="utf-8"))
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            output.write(revised)
