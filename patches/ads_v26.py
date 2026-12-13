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
        ('        sd, ed = _date_range(start_date, end_date, default_days=7)',
         '''        if type(row_limit) is not int or not 1 <= row_limit <= 10000:
            return json.dumps({"error": "row_limit must be an integer from 1 to 10000"})
        sd, ed = _date_range(start_date, end_date, default_days=7)
        try:
            start, end = date.fromisoformat(sd), date.fromisoformat(ed)
            if start.isoformat() != sd or end.isoformat() != ed:
                raise ValueError("noncanonical date")
        except (TypeError, ValueError):
            return json.dumps({"error": "dates must use YYYY-MM-DD"})
        today = date.today()
        if not today - timedelta(days=29) <= start <= end <= today:
            return json.dumps({"error": "change history requires an ordered date range within the last 30 calendar days"})'''),
        ("change_event.change_resource_operation","change_event.resource_change_operation"),
        ("ce.change_resource_operation.name","ce.resource_change_operation.name")])
    s=update(s,"google_ads_video_performance",[
        ("metrics.video_views, metrics.video_view_rate","metrics.video_trueview_views, metrics.video_trueview_view_rate"),
        ("metrics.average_cpv,","metrics.trueview_average_cpv,"),
        ("int(m.video_views)","int(m.video_trueview_views)"),
        ("_pct(m.video_view_rate)","_pct(m.video_trueview_view_rate)"),
        ("float(m.average_cpv)","float(m.trueview_average_cpv)")])
    # Bind the manager lookup cache to the selected OAuth credential, not
    # only the customer ID. Never cache or expose the raw refresh token.
    s=update(s,"_find_login_customer_id_for_customer",[
        ('    cached = _LOGIN_CUSTOMER_ID_CACHE.get(target_id)',
         '    from hashlib import sha256\n'
         '    config = _client_config(target_id)\n'
         '    scope = sha256(config["refresh_token"].encode("utf-8")).hexdigest()\n'
         '    cache_key = scope + ":" + target_id\n'
         '    cached = _LOGIN_CUSTOMER_ID_CACHE.get(cache_key)'),
        ('_LOGIN_CUSTOMER_ID_CACHE[target_id] =','_LOGIN_CUSTOMER_ID_CACHE[cache_key] ='),
        ('GoogleAdsClient.load_from_dict(_client_config(target_id))','GoogleAdsClient.load_from_dict(config)'),
        ('manager_client, manager_cid = _get_client(manager_id, manager_id)',
         'manager_client = GoogleAdsClient.load_from_dict({**config, "login_customer_id": manager_id})\n'
         '            manager_cid = manager_id')])
    verify_change_history(s)
    verify_connection_isolation(s)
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
    s=update(s,"google_ads_smart_bidding_report",[
        ("SELECT campaign.id, campaign.name, campaign.bidding_strategy_type,",
         """SELECT campaign.id, campaign.name, campaign.bidding_strategy_type,
               campaign.bidding_strategy, campaign.bidding_strategy_system_status,
               accessible_bidding_strategy.target_roas.target_roas,
               accessible_bidding_strategy.target_cpa.target_cpa_micros,
               accessible_bidding_strategy.maximize_conversion_value.target_roas,
               accessible_bidding_strategy.maximize_conversions.target_cpa_micros,"""),
        ('        target_roas = None\n        target_cpa = None',
         '        portfolio = bool(c.bidding_strategy)\n'
         '        bid = row.accessible_bidding_strategy if portfolio else c\n'
         '        target_roas = None\n        target_cpa = None'),
        ('target_roas = c.target_roas.target_roas','target_roas = bid.target_roas.target_roas'),
        ('target_roas = c.maximize_conversion_value.target_roas','target_roas = bid.maximize_conversion_value.target_roas'),
        ('t = c.target_cpa.target_cpa_micros','t = bid.target_cpa.target_cpa_micros'),
        ('t = c.maximize_conversions.target_cpa_micros','t = bid.maximize_conversions.target_cpa_micros'),
        ('            "strategy": strategy,',
         '            "strategy": strategy,\n'
         '            "bidding_scope": "portfolio" if portfolio else "standard",\n'
         '            "bidding_strategy_system_status": c.bidding_strategy_system_status.name,\n')])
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
                 bidding_strategy="", bidding_strategy_system_status=N(name="ENABLED"),
                 target_roas=N(target_roas=roas), target_cpa=N(target_cpa_micros=cpa),
                 maximize_conversion_value=N(target_roas=maxroas),
                 maximize_conversions=N(target_cpa_micros=maxcpa))

    def smart(c, m, portfolio=None):
        mocksearch([N(campaign=c, metrics=m, accessible_bidding_strategy=portfolio)])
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
    def portfolio_smart(strategy, **targets):
        c = campaign(strategy, roas=0, cpa=0)
        c.bidding_strategy = "customers/123/biddingStrategies/1"
        c.bidding_strategy_system_status = N(name="LEARNING_NEW")
        portfolio = campaign(strategy, **({"roas": 0} | targets))
        out = smart(c, metric(), portfolio)
        query = g["_search"].call_args.args[0]
        assert "campaign.bidding_strategy_system_status" in query
        assert "accessible_bidding_strategy." in query
        assert out["bidding_scope"] == "portfolio"
        assert out["bidding_strategy_system_status"] == "LEARNING_NEW"
        return out

    cases += [
        ("smart_fractional_roas", lambda: smart(campaign(), metric(5000000, 2, 6.17)), lambda x: x["actual_roas"] == 1.23),
        ("shopping_fractional_roas", lambda: shopping(5000000, 6.17), lambda x: x["roas"] == 1.23),
        ("shopping_clicks_impressions", shopping, lambda x: x["impressions"] == 100 and x["clicks"] == 10),
        ("standard_status", lambda: smart(campaign(), metric()), lambda x: x["bidding_scope"] == "standard" and x["bidding_strategy_system_status"] == "ENABLED"),
        ("portfolio_target_cpa", lambda: portfolio_smart("TARGET_CPA", cpa=2500000), lambda x: x["target_cpa"] == 2.5),
        ("portfolio_target_roas", lambda: portfolio_smart("TARGET_ROAS", roas=3.25), lambda x: x["target_roas"] == 3.25),
        ("portfolio_max_cpa", lambda: portfolio_smart("MAXIMIZE_CONVERSIONS", maxcpa=3500000), lambda x: x["target_cpa"] == 3.5),
        ("portfolio_max_roas", lambda: portfolio_smart("MAXIMIZE_CONVERSION_VALUE", maxroas=4.5), lambda x: x["target_roas"] == 4.5),
        ("portfolio_missing_target", lambda: portfolio_smart("TARGET_CPA"), lambda x: x["target_cpa"] is None),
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



def verify_change_history(source):
    """Check Google Change Event date and limit constraints without provider calls."""
    import json
    from datetime import date, timedelta
    from types import SimpleNamespace as N
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 14)
    queries = []
    def search(query, customer_id):
        queries.append(query)
        return [N(change_event=N(change_date_time="2026-12-10 12:00:00",
            changed_fields=N(paths=["name"]), change_resource_name="customers/123/campaigns/1",
            resource_change_operation=N(name="UPDATE"), client_type=N(name="GOOGLE_ADS_API"),
            user_email="qa@example.invalid"))]
    names = {"_date_range", "google_ads_change_history"}
    nodes = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert len(nodes) == 2
    for n in nodes:
        n.decorator_list = []
    g = {"date": FixedDate, "timedelta": timedelta, "json": json, "_search": search}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<history-qa>", "exec"), g)
    cases = [
        ("default", "", "", 25, True),
        ("max_limit", "2026-11-15", "2026-12-14", 10000, True),
        ("same_day", "2026-12-14", "2026-12-14", 1, True),
        ("too_old", "2026-11-14", "2026-12-14", 25, False),
        ("reversed", "2026-12-13", "2026-12-12", 25, False),
        ("future", "2026-12-14", "2026-12-15", 25, False),
        ("invalid_day", "2026-11-31", "2026-12-14", 25, False),
        ("bad_format", "20261210", "2026-12-14", 25, False),
        ("invalid_text", "invalid", "2026-12-14", 25, False),
        ("invalid_type", 123, "2026-12-14", 25, False),
        ("zero_limit", "", "", 0, False),
        ("negative_limit", "", "", -1, False),
        ("excess_limit", "", "", 10001, False),
        ("text_limit", "", "", "25", False),
        ("boolean_limit", "", "", True, False),
    ]
    for name, start, end, limit, valid in cases:
        before = len(queries)
        out = json.loads(g["google_ads_change_history"](start, end, "1234567890", limit))
        if valid:
            assert len(queries) == before + 1 and out["changes"][0]["operation"] == "UPDATE", name
            assert f"LIMIT {limit}" in queries[-1] and "change_event.resource_change_operation" in queries[-1], name
        else:
            assert "error" in out and len(queries) == before, name
    print("ADS_CHANGE_HISTORY_QA", len(cases), "/", len(cases), "passed", flush=True)



def verify_connection_isolation(source):
    """Exercise the original credential helpers with two isolated fake connections."""
    from contextvars import ContextVar
    from types import SimpleNamespace as N, ModuleType
    from unittest.mock import patch as mock_patch
    principal = ContextVar("qa_principal", default=None)
    override = ContextVar("qa_connection", default=None)
    target = "1234567890"
    managers = {"fixture-a": "1111111111", "fixture-b": "2222222222"}
    discoveries = []
    manager_queries = []
    now = [1000.0]
    clock = N(time=lambda: now[0])
    class Client:
        def __init__(self, config):
            self.identity = config["refresh_token"]
        @classmethod
        def load_from_dict(cls, config):
            return cls(config)
        def get_service(self, name):
            if name == "CustomerService":
                def accessible():
                    discoveries.append(self.identity)
                    ids = [target] if self.identity == "fixture-direct" else [managers[self.identity]]
                    return N(resource_names=["customers/" + i for i in ids])
                return N(list_accessible_customers=accessible)
            if name == "GoogleAdsService":
                def search(*, customer_id, query):
                    manager_queries.append((self.identity, customer_id))
                    return [N(customer_client=N(id=target))] if customer_id == managers.get(self.identity) else []
                return N(search=search)
            raise AssertionError(name)
    creds = ModuleType("credentials")
    creds.provider = lambda: N(google_token=lambda service, customer_id: principal.get())
    g = {"time": clock, "current_user_ctx": principal, "current_connection_token_ctx": override,
         "GOOGLE_ADS_DEVELOPER_TOKEN": "", "GOOGLE_CLIENT_ID": "fixture",
         "GOOGLE_CLIENT_SECRET": "fixture", "GoogleAdsClient": Client,
         "connect_hint": lambda: "test fixture", "_LOGIN_CUSTOMER_ID_CACHE": {},
         "_LOGIN_CUSTOMER_ID_CACHE_TTL": 3600}
    names = {"_normalize_customer_id", "_client_config", "_get_client", "_find_login_customer_id_for_customer"}
    nodes = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name in names]
    assert len(nodes) == len(names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<connection-qa>", "exec"), g)
    find = g["_find_login_customer_id_for_customer"]
    def refused(expected):
        try:
            find(target)
        except RuntimeError as exc:
            assert str(exc).startswith(expected)
        else:
            raise AssertionError("Unauthorized connection accepted")
    with mock_patch.dict(sys.modules, {"credentials": creds}):
        refused("Not authenticated.")
        principal.set("fixture-a")
        assert g["_client_config"](target)["developer_token"] == ""
        assert find(target) == managers["fixture-a"]
        assert find(target) == managers["fixture-a"] and discoveries == ["fixture-a"]
        principal.set("fixture-b")
        assert find(target) == managers["fixture-b"]
        assert find(target) == managers["fixture-b"] and discoveries == ["fixture-a", "fixture-b"]
        principal.set("fixture-a")
        change = override.set("fixture-direct")
        assert find(target) == "" and discoveries[-1] == "fixture-direct"
        override.reset(change)
        assert find(target) == managers["fixture-a"] and len(discoveries) == 3
        principal.set(None)
        refused("Not authenticated.")
        principal.set("fixture-a")
        now[0] += 3601
        assert find(target) == managers["fixture-a"] and len(discoveries) == 4
        # Disconnect an identity after it has cached a result.
        creds.provider = lambda: N(google_token=lambda service, customer_id: None)
        refused("Google Ads account not connected.")
        # A manager lookup must retain the target's selected OAuth connection,
        # even if the provider would resolve that manager to another connection.
        g["_LOGIN_CUSTOMER_ID_CACHE"].clear()
        creds.provider = lambda: N(google_token=lambda service, customer_id:
            "fixture-a" if customer_id == target else "fixture-b")
        assert find(target) == managers["fixture-a"], "manager discovery switched OAuth connection"
        assert manager_queries[-1] == ("fixture-a", managers["fixture-a"])
    assert all("fixture-" not in key for key in g["_LOGIN_CUSTOMER_ID_CACHE"])
    print("ADS_CONNECTION_ISOLATION_QA 12 / 12 passed", flush=True)


if __name__=="__main__":patch(pathlib.Path(sys.argv[1]))
