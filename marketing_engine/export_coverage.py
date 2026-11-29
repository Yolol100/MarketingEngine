"""Offline export coverage planning only; no provider access or file scanning."""
from datetime import date, datetime, timedelta, timezone
from .core import Blocked, OPERATIONS
from .report_plans import REPORTS
from .report_pages import REPORTS_WITH_PAGES
from .ads_report_plans import ADS_REPORTS
from .targeted_plans import TARGETED_REPORTS
from .planning import OPERATIONS as PLANNING_OPERATIONS

# id, intended route, existing partial request builder (if any), data kind.
# A builder does not establish a complete report or live access.
CHECKLIST = (
    ("ads.campaigns","API","ads.campaigns","period"),
    ("ads.settings","API","","snapshot"),
    ("ads.ad_groups","API","","period"),
    ("ads.ads","API","","period"),
    ("ads.assets","API","","period"),
    ("ads.keywords","API","","period"),
    ("ads.negative_keywords","API","","snapshot"),
    ("ads.search_terms","API","","period"),
    ("ads.auction_insights","UI_REQUIRED","","period"),
    ("ads.when_where","API_PARTIAL_UI","","period"),
    ("ads.conversions","API","ads.conversion_actions","snapshot"),
    ("ads.negative_lists","API","","snapshot"),
    ("ads.keyword_forecast","API","","forecast"),
    ("ads.editor_aea","EDITOR","","snapshot"),
    ("ads.editor_csv","EDITOR","","snapshot"),
    ("ga4.user_acquisition","API","","period"),
    ("ga4.traffic_acquisition","API","","period"),
    ("ga4.events_report","API","","period"),
    ("ga4.landing_pages","API","","period"),
    ("ga4.pages_screens","API","","period"),
    ("ga4.tech","API","","period"),
    ("ga4.demographics","API","","period"),
    ("ga4.streams","API","ga4.streams","snapshot"),
    ("ga4.enhanced_measurement","API","","snapshot"),
    ("ga4.events_settings","API_PARTIAL_UI","","snapshot"),
    ("ga4.key_events","API","ga4.key_events","snapshot"),
    ("ga4.retention","API","","snapshot"),
    ("ga4.filters","API_PARTIAL_UI","","snapshot"),
    ("ga4.attribution","API","","snapshot"),
    ("ga4.ads_links","API","ga4.ads_links","snapshot"),
    ("ga4.gsc_links","API_PARTIAL_UI","","snapshot"),
    ("gsc.performance","API","gsc.summary","period"),
    ("gsc.index_pages","UI_REQUIRED","","snapshot"),
    ("gsc.index_reasons","UI_REQUIRED","","snapshot"),
    ("gsc.sitemaps","API","","snapshot"),
    ("gsc.https","UI_REQUIRED","","snapshot"),
    ("gsc.cwv_mobile","UI_REQUIRED","","snapshot"),
    ("gsc.cwv_desktop","UI_REQUIRED","","snapshot"),
    ("gsc.breadcrumbs","UI_REQUIRED","","snapshot"),
    ("gsc.external_top_pages","UI_REQUIRED","","snapshot"),
    ("gsc.internal_top_pages","UI_REQUIRED","","snapshot"),
    ("gsc.top_sites","UI_REQUIRED","","snapshot"),
    ("gsc.top_link_text","UI_REQUIRED","","snapshot"),
    ("gsc.latest_links","UI_REQUIRED","","snapshot"),
    ("gsc.sample_links","UI_REQUIRED","","snapshot"),
    ("gtm.live_export","API_PARTIAL_UI","gtm.live_version","snapshot"),
    ("gtm.workspace_export","API_PARTIAL_UI","gtm.workspaces","snapshot"),
 )
EXTENSIONS = (
    ("ads.keyword_ideas","API","","snapshot"),
    ("ads.keyword_history","API","","historical_months"),
    ("ads.change_history","API","","recent_change_history"),
    ("ads.recommendations","API","","snapshot"),
    ("ads.budget_pacing","API","ads.summary","period"),
    ("ga4.ecommerce","API","","period"),
    ("ga4.funnel","API","","period"),
    ("gsc.url_inspection","API","","snapshot"),
    ("pagespeed.mobile","API","pagespeed.mobile","snapshot"),
    ("pagespeed.desktop","API","","snapshot"),
    ("crux.mobile","API","crux.mobile","snapshot"),
    ("crux.desktop","API","","snapshot"),
    ("website.consent","SPECIALIST","","snapshot"),
    ("website.conversion_qa","SPECIALIST","","snapshot"),
    ("local.export_inventory","LOCAL","","snapshot"),
    ("local.import_validation","LOCAL","","snapshot"),
    ("ops.monitoring","RUNTIME","","snapshot"),
    ("ads.account_settings","API","","snapshot"),
    ("ads.devices","API","","period"),
    ("ads.locations","API_PARTIAL_UI","","period"),
    ("ads.ad_schedule","API","","snapshot"),
    ("ads.impression_share","API","","period"),
    ("ga4.devices","API","","period"),
    ("ga4.booking_funnel","API","","period"),
    ("ga4.traffic_period_match","LOCAL","","period"),
    ("gsc.crawl_stats","UI_REQUIRED","","snapshot"),
    ("gsc.url_404_details","API_PARTIAL_UI","","snapshot"),
    ("gsc.url_nonindexed_details","API_PARTIAL_UI","","snapshot"),
    ("gtm.tag_assistant_test","SPECIALIST","","snapshot"),
    ("gtm.consent_test","SPECIALIST","","snapshot"),
)

CATALOG = CHECKLIST + EXTENSIONS

PLAN_ALIASES = {
    "ads.assets": ("ads.customer_assets","ads.campaign_assets","ads.ad_group_assets"),
    "ads.negative_lists": ("ads.shared_negative_sets","ads.shared_negative_members","ads.shared_set_campaigns"),
    "ads.budget_pacing": ("ads.campaign_budgets","ads.campaign_report"),
    "ads.campaigns": ("ads.campaign_report",),
    "ads.negative_keywords": ("ads.negative_campaign_keywords","ads.negative_ad_group_keywords"),
    "ga4.devices": ("ga4.tech",),
    "ga4.traffic_period_match": ("ga4.traffic_acquisition",),
    "gsc.performance": tuple(sorted(x for x in REPORTS if x.startswith("gsc.") and x!="gsc.sitemaps")),
}
TARGETED_ALIASES={
    "ga4.enhanced_measurement":("ga4.enhanced_measurement",),
    "ga4.events_settings":("ga4.event_create_rules","ga4.event_edit_rules"),
    "ga4.funnel":("ga4.funnel",),
    "ga4.booking_funnel":("ga4.funnel",),
    "gsc.url_inspection":("gsc.url_inspection",),
    "gsc.url_404_details":("gsc.url_inspection",),
    "gsc.url_nonindexed_details":("gsc.url_inspection",),
}

def windows(start, end):
    try:
        if not isinstance(start,str) or not isinstance(end,str):
            raise ValueError()
        a,b = date.fromisoformat(start),date.fromisoformat(end)
        if a.isoformat()!=start or b.isoformat()!=end or a>b or b>datetime.now(timezone.utc).date() or (b-a).days>=366*5:
            raise ValueError()
    except (ValueError,TypeError):
        raise Blocked("INVALID_EXPORT_PERIOD") from None
    result=[]
    while a<=b:
        last=a+timedelta(days=min(365,(b-a).days))
        result.append({"start":a.isoformat(),"end":last.isoformat()})
        if last==b:
            break
        a=last+timedelta(days=1)
    return result

def coverage(start,end):
    periods=windows(start,end)
    items=[]
    scope_by_id={row[0]:"checklist" for row in CHECKLIST}
    for name,route,builder,kind in CATALOG:
        partial=bool(builder and builder in OPERATIONS)
        planners=PLAN_ALIASES.get(name,(name,) if name in REPORTS else ())
        if any(p not in REPORTS for p in planners):
            raise Blocked("REPORT_CATALOG_DRIFT")
        targeted=TARGETED_ALIASES.get(name,())
        if any(p not in TARGETED_REPORTS for p in targeted):
            raise Blocked("REPORT_CATALOG_DRIFT")
        planning=(name,) if name in PLANNING_OPERATIONS else ()
        extended=bool(planners or targeted or planning)
        if name=="local.export_inventory":
            implementation="LOCAL_INVENTORY_ONLY"
        elif extended:
            implementation="EXTENDED_PLAN_ONLY"
        else:
            implementation="PARTIAL_BUILDER" if partial else "MISSING"
        notes=[]
        if planning:
            notes.append("Explicit offline planning preview only; provider responses and export are not implemented.")
        if name in ("gtm.live_export","gtm.workspace_export"):
            notes.append("Local same-declared-container export comparison available; current live state and workspace identity unverified.")
        if targeted:
            notes.append("Requires explicit owner-supplied parameters; offline request only, no provider acceptance.")
        if name in ("gsc.url_404_details","gsc.url_nonindexed_details"):
            notes.append("Individual indexed-state inspection only; UI issue discovery and live HTTP status still required.")
        if name=="ga4.ecommerce":
            notes.append("Item quantity subset only; revenue and transaction reconciliation missing.")
        if name=="ads.assets":
            notes.append("New planners cover asset-link snapshots only; asset content and historical performance remain missing.")
        if name=="ads.negative_lists":
            notes.append("Separate snapshots need verified joins and manager-owned list access; no complete exclusions claim.")
        if name=="ads.budget_pacing":
            notes.append("Current budget snapshot plus historical campaign spend are separate inputs; shared budgets, period and currency require reconciliation. No monitoring or spend guarantee.")
        if kind=="recent_change_history":
            notes.append("Change Event only supports the past 30 days and a maximum 10000 rows; account-timezone window and uncovered dates require verification.")
        if name.startswith("gsc.") and kind=="period":
            notes.append("Final data availability and top-row limits must be reconciled; requested dates do not guarantee coverage.")
        if name.startswith("ga4.") and kind=="period":
            notes.append("Check property compatibility and thresholding; non-additive metrics cannot be summed across windows.")
        if name=="ads.locations":
            notes.append("API candidate is country-level, not a complete city/region or targeting report.")
        if name=="local.export_inventory":
            notes.append("Only explicit directory bytes and duplicates; account, period, content and completeness are unverified.")
        if name=="ga4.booking_funnel":
            notes.append("Requires exact owner-confirmed event steps; event counts are not a booking funnel.")
        if name=="ga4.traffic_period_match":
            notes.append("A report plan does not reconcile the Ads period; compare timezone, exact dates and attribution separately.")
        purpose={
            "ads":"Paid-search account, targeting, spend or conversion evidence.",
            "ga4":"Acquisition, engagement, events and measurement evidence.",
            "gsc":"Organic visibility and index/link diagnostics.",
            "gtm":"Tag configuration and independent measurement evidence.",
            "pagespeed":"Lab performance diagnostics.",
            "crux":"Available real-user performance distributions.",
            "website":"Specialist consent and conversion QA.",
            "local":"Private local artifact validation and reuse.",
            "ops":"Operational alerting and stop-state evidence.",
        }[name.split(".")[0]]
        trigger={
            "period":"Requested report period is missing or not independently verified.",
            "snapshot":"No verified current configuration or diagnostic snapshot.",
            "forecast":"Approved future simulation inputs and a justified planning question.",
            "historical_months":"Approved keyword-history research and supported month range.",
            "recent_change_history":"Recent incident or account-change question within the supported history window.",
        }[kind]
        if name=="local.export_inventory":
            trigger="Explicit owner-authorized directory before any missing-export decision."
        if name=="ops.monitoring":
            trigger="Only after separate scheduler, heartbeat, alert and runtime acceptance."
        if name=="local.import_validation":
            trigger="Before any approved import; validate offline first, never publish."
        items.append({"id":name,"scope":scope_by_id.get(name,"extension"),
                      "route_candidate":route,"kind":kind,"purpose":purpose,"trigger":trigger,
                      "builder":builder or None,"existing_builder_present":partial,
                      "extended_planners":list(planners),"targeted_planners":list(targeted),"offline_keyword_change_planners":list(planning),"offline_targeted_reviewers":list(targeted),"implementation":implementation,
                      "offline_recorded_page_assemblers":[p for p in planners if p in REPORTS_WITH_PAGES or p in ADS_REPORTS],
                      "provider_status":"NOT_RUN","artifact_status":"UNVERIFIED",
                      "date_windows":periods if kind=="period" else [],"notes":notes})
    return {"status":"OFFLINE_COVERAGE_ONLY","live_read_allowed":False,
            "live_write_allowed":False,"items":items,
            "summary":{"requirements":len(items),
                       "checklist":sum(x["scope"]=="checklist" for x in items),
                       "partial_builders":sum(x["implementation"]=="PARTIAL_BUILDER" for x in items),
                       "existing_builder_references":sum(x["existing_builder_present"] for x in items),
                       "local_inventory_only":sum(x["implementation"]=="LOCAL_INVENTORY_ONLY" for x in items),
                       "extended_plan_only":sum(x["implementation"]=="EXTENDED_PLAN_ONLY" for x in items),
                       "missing":sum(x["implementation"]=="MISSING" for x in items),
                       "recorded_page_assembler_requirements":sum(bool(x["offline_recorded_page_assemblers"]) for x in items),
                       "targeted_planner_requirements":sum(bool(x["targeted_planners"]) for x in items),
                       "targeted_review_requirements":sum(bool(x["offline_targeted_reviewers"]) for x in items),
                       "keyword_change_plan_requirements":sum(bool(x["offline_keyword_change_planners"]) for x in items),
                       "verified_exports":0},
            "limitations":["Date windows are candidate engine chunks, not provider retention guarantees.",
                           "Never sum distinct users, CTR, average position, or rates across chunks.",
                           "Forecasts require separately approved future dates, bidding and geography.",
                           "No existing file is marked complete without target, period and completeness evidence.",
                           "UI routes, API schemas, pagination, privacy and import fidelity need provider-specific acceptance."]}
