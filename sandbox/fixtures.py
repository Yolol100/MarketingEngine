"""Synthetic, deterministic inputs. No user/customer data."""
from datetime import date, timedelta
from google_plans.coverage import ALL_OPERATIONS, is_dated, make_plan
from google_plans.targeted_plans import STREAM_ROUTES

TARGETS = {"ads":"1234567890", "ga4":"123456789", "gsc":"sc-domain:example.com",
    "gbp":"123456789", "crux":"https://example.com", "pagespeed":"https://example.com",
    "merchant":"123456789", "youtube":"UC"+"a"*22}

def all_arguments():
    today=date.today()
    common={"geo_ids":["2528"],"language_id":"1010","keywords":["fixture taxi airport"],"network":"GOOGLE_SEARCH"}
    parameters={
        "ads.keyword_ideas":common,
        "ads.keyword_history":{**common,"start_month":"2026-01","end_month":"2026-10"},
        "ads.keyword_forecast":{"geo_ids":["2528"],"language_id":"1010",
            "ad_groups":[[{"text":"fixture taxi airport","match_type":"EXACT"}]],
            "daily_budget_micros":5000000,"max_cpc_bid_micros":1000000,
            "start_date":(today+timedelta(days=3)).isoformat(),"end_date":(today+timedelta(days=30)).isoformat(),"currency":"EUR"},
        "ads.change_history":{"window_days":7,"account_today":today.isoformat()},
        "ga4.funnel":{"event_names":["view_item","purchase"],"is_open":False,"direct":[False],"within_seconds":[3600]},
        "gbp.reviews":{"account_id":"123"},
        "gsc.url_inspection":{"inspection_url":"https://example.com/"},
        **{op:{"stream_id":"123"} for op in STREAM_ROUTES},
    }
    out={}
    for operation in sorted(ALL_OPERATIONS):
        args={"start":"2026-11-01","end":"2026-11-30"} if is_dated(operation) else {}
        if operation in parameters:args["parameters"]=parameters[operation]
        out[operation]={"operation":operation,"target":TARGETS[operation.split(".")[0]],**args}
    assert len(out)==95
    return out

def all_plans():
    out={}
    for operation,args in all_arguments().items():
        p=make_plan(**args)
        assert p["provider_access"]=="NOT_RUN" and not p["live_read_allowed"] and not p["live_write_allowed"]
        out[operation]=p["request_template"]
    return out
