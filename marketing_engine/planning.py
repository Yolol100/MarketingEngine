"""Offline keyword and recent-change request plans. No provider access."""
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from .core import Blocked, RequestPlan, valid_field, bounded_json_loads
from .export_check import _read_bound

OPERATIONS=frozenset({"ads.keyword_ideas","ads.keyword_history","ads.keyword_forecast","ads.change_history"})
METHODS={"ads.keyword_ideas":"generateKeywordIdeas","ads.keyword_history":"generateKeywordHistoricalMetrics",
         "ads.keyword_forecast":"generateKeywordForecastMetrics"}
FORECAST_CURRENCIES=frozenset({"EUR","USD","GBP","CHF","CAD","AUD","NZD","DKK","SEK","NOK","PLN","CZK","JPY","SGD","VND"})
MONTHS=("JANUARY","FEBRUARY","MARCH","APRIL","MAY","JUNE","JULY","AUGUST","SEPTEMBER","OCTOBER","NOVEMBER","DECEMBER")

def _id(x):
    if not isinstance(x,str) or not re.fullmatch(r"[1-9][0-9]{0,18}",x) or int(x)>2**63-1:
        raise Blocked("INVALID_PLANNING_ID")
    return x

def _text(x):
    if (not isinstance(x,str) or not 1<=len(x)<=80 or x!=x.strip() or len(x.split())>10
        or any(unicodedata.category(c).startswith("C") for c in x)):
        raise Blocked("INVALID_PLANNING_KEYWORD")
    return x

def _keywords(items,limit):
    if not isinstance(items,list) or not 1<=len(items)<=limit:
        raise Blocked("INVALID_PLANNING_KEYWORDS")
    values=[_text(x) for x in items]
    keys=[unicodedata.normalize("NFKC",x).casefold() for x in values]
    if len(set(keys))!=len(keys):
        raise Blocked("DUPLICATE_PLANNING_KEYWORD")
    return values

def _month(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])",value):
        raise Blocked("INVALID_PLANNING_MONTH")
    year,month=map(int,value.split("-"))
    if not 1<=year<=9999:
        raise Blocked("INVALID_PLANNING_MONTH")
    return year*12+month-1,{"year":str(year),"month":MONTHS[month-1]}

def _day(value):
    try:
        if not isinstance(value,str):
            raise ValueError()
        result=date.fromisoformat(value)
        if result.isoformat()!=value:
            raise ValueError()
    except ValueError:
        raise Blocked("INVALID_FORECAST_PERIOD") from None
    return result

def _micros(value):
    # Conservative local simulation input cap, not a provider guarantee.
    if type(value) is not int or not 1<=value<=10**12:
        raise Blocked("INVALID_SIMULATION_MICROS")
    return str(value)

def plan(cfg,client,operation,params):
    if operation not in OPERATIONS or not isinstance(params,dict):
        raise Blocked("INVALID_PLANNING_REQUEST")
    if client not in cfg["clients"]:
        raise Blocked("UNKNOWN_CLIENT")
    mapping=cfg["clients"][client]
    target=mapping.get("ads_customer_id")
    valid_field("ads_customer_id",target)
    login=mapping.get("ads_login_customer_id")
    if login is not None:
        valid_field("ads_login_customer_id",login)
    base=f"https://googleads.googleapis.com/v26/customers/{target}"
    if operation=="ads.change_history":
        if (set(params)!={"window_days","account_today"} or type(params["window_days"]) is not int
            or not 1<=params["window_days"]<=28):
            raise Blocked("INVALID_CHANGE_WINDOW")
        # Explicit date labels; account-local date still requires provider verification.
        local_day=_day(params["account_today"])
        utc_day=datetime.now(timezone.utc).date()
        if abs((local_day-utc_day).days)>1:
            raise Blocked("INVALID_CHANGE_ACCOUNT_DATE")
        a=(local_day-timedelta(days=params["window_days"])).isoformat()
        b=(local_day-timedelta(days=1)).isoformat()
        query=("SELECT change_event.resource_name, change_event.change_date_time, "
               "change_event.change_resource_type, change_event.resource_change_operation, "
               "change_event.client_type FROM change_event WHERE "
               f"change_event.change_date_time >= '{a}' AND change_event.change_date_time < '{local_day.isoformat()}' "
               "ORDER BY change_event.change_date_time DESC LIMIT 10000")
        return RequestPlan(operation,"ads",client,target,"POST",base+"/googleAds:search",{"query":query},a,b,login)
    common={"geo_ids","language_id"}
    expected=(common|{"keywords","network"} if operation=="ads.keyword_ideas" else
              common|{"keywords","network","start_month","end_month"} if operation=="ads.keyword_history" else
              common|{"ad_groups","daily_budget_micros","max_cpc_bid_micros","start_date","end_date","currency"})
    if set(params)!=expected:
        raise Blocked("INVALID_PLANNING_PARAMETERS")
    geos=params["geo_ids"]
    if not isinstance(geos,list) or not 1<=len(geos)<=10:
        raise Blocked("INVALID_PLANNING_GEOGRAPHY")
    geo=["geoTargetConstants/"+_id(x) for x in geos]
    if len(geo)!=len(set(geo)):
        raise Blocked("INVALID_PLANNING_GEOGRAPHY")
    language="languageConstants/"+_id(params["language_id"])
    today=datetime.now(timezone.utc).date()
    if operation=="ads.keyword_forecast":
        a,b=_day(params["start_date"]),_day(params["end_date"])
        # Avoid assuming customer timezone. Exclude UTC +/- one day edges.
        if a<today+timedelta(days=2) or b>today+timedelta(days=364) or a>b:
            raise Blocked("INVALID_FORECAST_PERIOD")
        currency=params["currency"]
        if not isinstance(currency,str) or currency not in FORECAST_CURRENCIES:
            raise Blocked("INVALID_FORECAST_CURRENCY")
        groups=params["ad_groups"]
        if not isinstance(groups,list) or not 1<=len(groups)<=20:
            raise Blocked("INVALID_FORECAST_GROUPS")
        rendered=[]
        count=0
        for group in groups:
            if not isinstance(group,list) or not 1<=len(group)<=100:
                raise Blocked("INVALID_FORECAST_GROUPS")
            seen=set()
            keywords=[]
            for item in group:
                if not isinstance(item,dict) or set(item)!={"text","match_type"}:
                    raise Blocked("INVALID_FORECAST_KEYWORD")
                value=_text(item["text"])
                match=item["match_type"]
                if not isinstance(match,str) or match not in ("EXACT","PHRASE","BROAD"):
                    raise Blocked("INVALID_FORECAST_KEYWORD")
                key=(unicodedata.normalize("NFKC",value).casefold(),match)
                if key in seen:
                    raise Blocked("DUPLICATE_PLANNING_KEYWORD")
                seen.add(key)
                keywords.append({"text":value,"matchType":match})
            count+=len(keywords)
            if count>500:
                raise Blocked("INVALID_FORECAST_GROUPS")
            rendered.append({"keywords":keywords})
        body={"currencyCode":currency,"forecastPeriod":{"startDate":a.isoformat(),"endDate":b.isoformat()},
              "campaign":{"geoTargetConstants":geo,"languageConstants":[language],"adGroups":rendered,
                "biddingStrategy":{"manualCpcBiddingStrategy":{"dailyBudgetMicros":_micros(params["daily_budget_micros"]),
                    "maxCpcBidMicros":_micros(params["max_cpc_bid_micros"])}}}}
        return RequestPlan(operation,"ads",client,target,"POST",base+":"+METHODS[operation],body,a.isoformat(),b.isoformat(),login)
    network=params["network"]
    if not isinstance(network,str) or network not in ("GOOGLE_SEARCH","GOOGLE_SEARCH_AND_PARTNERS"):
        raise Blocked("INVALID_PLANNING_NETWORK")
    keywords=_keywords(params["keywords"],20 if operation=="ads.keyword_ideas" else 1000)
    body={"geoTargetConstants":geo,"language":language,"keywordPlanNetwork":network,"includeAdultKeywords":False}
    if operation=="ads.keyword_ideas":
        body.update({"keywordSeed":{"keywords":keywords},"pageSize":1000})
    else:
        a,first=_month(params["start_month"]); b,last=_month(params["end_month"])
        current=today.year*12+today.month-1
        if not current-48<=a<=b<current:
            raise Blocked("INVALID_PLANNING_MONTH_RANGE")
        body.update({"keywords":keywords,"historicalMetricsOptions":{"yearMonthRange":{"start":first,"end":last}}})
    return RequestPlan(operation,"ads",client,target,"POST",base+":"+METHODS[operation],body,None,None,login)

def preview_from_file(cfg,client,operation,filename):
    suffix,raw=_read_bound(filename)
    if suffix!=".json" or len(raw)>256*1024:
        raise Blocked("PLANNING_PARAMETERS_JSON_REQUIRED")
    try:
        params=bounded_json_loads(raw)
    except (ValueError,UnicodeError,RecursionError):
        raise Blocked("INVALID_PLANNING_PARAMETERS") from None
    result=plan(cfg,client,operation,params)
    return {**result.preview(),"status":"KEYWORD_OR_CHANGE_PLAN_ONLY","provider_access":"NOT_RUN",
            "collection_command":"read-parameterized","collection_runtime":"BLOCKED_PENDING_RELEASE",
            "live_read_allowed":False,"live_write_allowed":False,"export_status":"NOT_RUN",
            "limitations":["Explicit input only; target, currency, geography, language and API rights not verified.",
                           "Forecast is an inline manual-CPC simulation, not a campaign or spend guarantee.",
                           "Keyword results can be deduplicated or partial; bounded ideas pagination is implemented, provider quotas unverified.",
                           "Change Event binds explicitly supplied account-local calendar dates, excludes today, and caps the preview at 28 days and 10000 rows; provider timezone, retention and full UI history are unverified.",
                           "No actor email or old/new change payload requested. Forecast currency is a conservative locally supported subset of documented conversion codes, not proof of account currency."]}
