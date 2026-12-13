"""Narrow compatibility overlay for pinned MCP Ads source; no credential/write changes."""
import ast, hashlib, pathlib, sys
PINS={"google_ads.py":"e7717bf06f5bbd33de2b838141f72fb130dca462aeacfc38421dcf056921c81d",
      "google_ads_advanced.py":"99656bb5a5156bfb37ada51ed0233c95204b1bb3394c37c4597d9e77bb57415f"}
def update(text,name,changes):
    n=next(n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef) and n.name==name)
    lines=text.splitlines(keepends=True)
    original="".join(lines[n.lineno-1:n.end_lineno]); new=original
    for old,replacement in changes:
        if new.count(old)!=1:raise RuntimeError("patch anchor changed: "+name+" "+old)
        new=new.replace(old,replacement)
    return "".join(lines[:n.lineno-1])+new+"".join(lines[n.end_lineno:])
def patch(root):
    files={}
    for file,sha in PINS.items():
        p=root/"tools"/file
        raw=p.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=sha:raise RuntimeError("upstream pin changed: "+file)
        files[file]=raw.decode("utf-8")
    s=files["google_ads.py"]
    s=update(s,"google_ads_change_history",[
        ("change_event.change_resource_operation","change_event.resource_change_operation"),
        ("ce.change_resource_operation.name","ce.resource_change_operation.name")])
    s=update(s,"google_ads_video_performance",[
        ("metrics.video_views, metrics.video_view_rate","metrics.video_trueview_views, metrics.video_trueview_view_rate"),
        ("metrics.average_cpv,","metrics.trueview_average_cpv,"),
        ("int(m.video_views)","int(m.video_trueview_views)"),
        ("_pct(m.video_view_rate)","_pct(m.video_trueview_view_rate)"),
        ("float(m.average_cpv)","float(m.trueview_average_cpv)")])
    files["google_ads.py"]=s
    s=files["google_ads_advanced.py"]
    s=update(s,"google_ads_experiments",[
        ('    where_clause = ""','    if status_filter not in ("active", "ended", "all"):\n        return {"error": "invalid status_filter; use active, ended or all"}\n    where_clause = ""'),
        ("('INITIATED', 'PROMOTED', 'RUNNING')","('SETUP', 'INITIATED', 'ENABLED', 'PROMOTED')"),
        ("experiment.status = 'ENDED'","experiment.status IN ('HALTED', 'GRADUATED', 'REMOVED')"),
        ("SELECT experiment.id, experiment.name, experiment.description,","SELECT experiment.experiment_id, experiment.name, experiment.description,"),
        ("experiment.end_date, experiment.traffic_split_percent","experiment.end_date"),
        ('        experiments.append({','''        experiment_id = int(exp.experiment_id)
        arms = _search(f"""
            SELECT experiment_arm.name, experiment_arm.control, experiment_arm.traffic_split
            FROM experiment_arm
            WHERE experiment.experiment_id = {experiment_id}
            LIMIT 100
        """, customer_id)
        splits = [{"name": a.experiment_arm.name, "control": bool(a.experiment_arm.control),
                   "traffic_split_pct": int(a.experiment_arm.traffic_split)} for a in arms]
        treatments = [a["traffic_split_pct"] for a in splits if not a["control"]]
        treatment_split = treatments[0] if len(splits) == 2 and len(treatments) == 1 and sum(a["traffic_split_pct"] for a in splits) == 100 else None
        experiments.append({'''),
        ('"id": str(exp.id),','"id": str(experiment_id),'),
        ('"traffic_split_pct": exp.traffic_split_percent,','"traffic_split_pct": treatment_split,\n            "arms": splits,')])
    # Apply the independently verified reporting-math changes to the same
    # pinned handlers, without altering the public response keys.
    s=update(s,"google_ads_smart_bidding_report",REPORTING_MATH_CHANGES[:3])
    s=update(s,"google_ads_shopping_product_groups",REPORTING_MATH_CHANGES[3:])
    verify_reporting_math(s)
    files["google_ads_advanced.py"]=s
    for file,text in files.items():
        ast.parse(text)
        (root/"tools"/file).write_text(text,encoding="utf-8")
REPORTING_MATH_CHANGES = (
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

def verify_reporting_math(source):
    """Build-time arithmetic regressions using the original handlers and synthetic rows."""
    from datetime import date, timedelta
    from types import SimpleNamespace as N
    from unittest.mock import Mock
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
    failed = [name for name, ok in results if not ok]
    if failed:
        raise RuntimeError("Ads reporting regression: " + ", ".join(failed))
    print("ADS_REPORTING_MATH_QA", len(results), "/", len(results), "passed", flush=True)


if __name__=="__main__":patch(pathlib.Path(sys.argv[1]))
