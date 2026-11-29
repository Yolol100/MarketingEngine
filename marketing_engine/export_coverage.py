"""Offline export coverage planning only; no provider access or file scanning."""
from datetime import date, datetime, timedelta, timezone
from .core import Blocked, OPERATIONS
from .report_plans import REPORTS, GSC_WEB, GSC_CHANNELS, EXTRA_REPORTS, EXTRA_DATED
from .report_pages import REPORTS_WITH_PAGES
from .report_collect import COLLECTABLE, OPTIONAL_REPORTS
from .ads_report_plans import ADS_REPORTS
from .targeted_plans import TARGETED_REPORTS
from .planning import OPERATIONS as PLANNING_OPERATIONS
from .parameter_collect import OPERATIONS as PARAMETERIZED_OPERATIONS
from .manual_export import OPERATIONS as MANUAL_OPERATIONS
from .evidence_review import OPERATIONS as EVIDENCE_OPERATIONS
from .final_routes import ROUTES as FINAL_ROUTES, PARTIAL as FINAL_PARTIAL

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

# Additional Google marketing capabilities, not a second execution catalog.
EXTENSIONS += tuple((name, "API", "", "period") for name in sorted(GSC_CHANNELS))
EXTENSIONS += tuple((name, "OPTIONAL_API", "",
                    "historical_months" if name=="gbp.search_keywords" else
                    "period" if name in EXTRA_DATED else "snapshot")
                   for name in sorted(EXTRA_REPORTS))
EXTENSIONS += (
    ("ads.performance_max","API_PARTIAL_UI","","period"),
    ("ads.shopping","API_PARTIAL_UI","","period"),
    ("ads.video_display_demand_gen","API_PARTIAL_UI","","period"),
    ("ads.bidding_goals","API","","snapshot"),
    ("ads.audiences","API","","snapshot"),
    ("ads.policy_diagnostics","API_PARTIAL_UI","","snapshot"),
    ("ads.experiments","API","","period"),
    ("ads.local_services","OPTIONAL_API_UI","","period"),
    ("ads.ad_preview","UI_REQUIRED","","snapshot"),
    ("ads.transparency","UI_REQUIRED","","snapshot"),
    ("ads.mutation_paused","SEPARATE_APPROVAL","","snapshot"),
    ("ga4.realtime","API","","snapshot"),
    ("ga4.custom_definitions","API","","snapshot"),
    ("ga4.debugview","UI_REQUIRED","","snapshot"),
    ("ga4.measurement_protocol_validation","SPECIALIST","","snapshot"),
    ("ga4.bigquery_export","OPTIONAL_API","","snapshot"),
    ("gtm.server_side","SPECIALIST","","snapshot"),
    ("gsc.ai_search","UI_REQUIRED","","period"),
    ("gsc.ai_discover","UI_REQUIRED","","period"),
    ("gsc.insights","UI_REQUIRED","","period"),
    ("gsc.bulk_export","OPTIONAL_API_UI","","snapshot"),
    ("gsc.ai_readiness","SPECIALIST","","snapshot"),
    ("gsc.rich_results","UI_REQUIRED","","snapshot"),
    ("gsc.lighthouse","SPECIALIST","","snapshot"),
    ("gbp.reviews","OPTIONAL_API_UI","","snapshot"),
    ("gbp.place_actions","OPTIONAL_API","","snapshot"),
    ("merchant.data_sources","OPTIONAL_API","","snapshot"),
    ("merchant.shipping_returns","OPTIONAL_API_UI","","snapshot"),
    ("youtube.channel_metadata","OPTIONAL_API","","snapshot"),
    ("research.autocomplete","UI_REQUIRED","","snapshot"),
    ("research.people_also_ask","UI_REQUIRED","","snapshot"),
    ("research.related_searches","UI_REQUIRED","","snapshot"),
    ("research.trends","LIMITED_ACCESS_UI","","historical_months"),
    ("research.gemini_grounding","OPTIONAL_API","","snapshot"),
    ("datamanager.conversions","SEPARATE_APPROVAL","","snapshot"),
    ("datamanager.audiences","SEPARATE_APPROVAL","","snapshot"),
    ("reporting.looker","OPTIONAL_UI","","snapshot"),
    ("ops.google_cloud_access","SPECIALIST","","snapshot"),
)
CATALOG = CHECKLIST + EXTENSIONS

# Scope decisions: excluded is not a claim that code was removed.
CLEANUP = (
    ("Legacy Universal Analytics, Google Optimize and obsolete Ads/Shopping API routes",
     "EXCLUDE", "Use current GA4, Merchant API and supported Google Ads contracts."),
    ("Deprecated developer-token requirement", "ALREADY_ABSENT",
     "Do not reintroduce obsolete credentials."),
    ("Unofficial autocomplete, PAA or SERP scraping endpoints", "EXCLUDE",
     "Use authorized Google UI observations; no automated ranking queries."),
    ("Generic Indexing API submissions and artificial clicks", "EXCLUDE",
     "Indexing API is limited to eligible content; no ranking manipulation."),
    ("Automatic recommendation application, unbounded GAQL or campaign activation",
     "EXCLUDE", "Only fixed reads; mutations need separately approved bounded contracts."),
    ("Non-Google marketing connectors and a second workflow controller", "EXCLUDE",
     "Keep Google marketing only; central workflow remains the controller."),
    ("Customer exports, credentials, private receipts and raw user identifiers in Git",
     "EXCLUDE", "Keep evidence private, with explicit account and retention boundaries."),
    ("Duplicate CLI argument definitions and implicit execution fallback", "SIMPLIFIED",
     "Reuse common arguments; dispatch live-read command explicitly."),
    ("Historical duplicate export instructions", "SIMPLIFIED",
     "Use current compact reference and Git history."),
    ("Emergency stop, identity, quota, consent and response validation", "KEEP_SECURITY",
     "Never remove safety gates to reduce code size."),
)
OPTIONAL_GROUPS = frozenset({"gbp","merchant","youtube","research","datamanager","reporting"})
SPECIAL_NOTES = {
    "gsc.ai_search": "Dedicated Search Console generative AI report is a UI route until a supported API contract is verified; do not infer citations from aggregate web metrics.",
    "gsc.ai_discover": "Check availability of the applicable Search Console generative AI report; no assumed API parity.",
    "gsc.ai_readiness": "Follow Google Search Central: indexability, helpful content and normal SEO; no special AI schema or ranking promise.",
    "research.autocomplete": "Manual Google Search observation; suggestions are not search volumes or guaranteed stable.",
    "research.people_also_ask": "Manual observation of related questions; no supported bulk extraction route established.",
    "research.related_searches": "Manual observations; record language, market, date and source.",
    "research.trends": "Relative interest, not absolute volume; public UI or specifically granted official API access only.",
    "research.gemini_grounding": "Optional approved paid API; generated answers and grounding sources are not independent visibility metrics.",
    "datamanager.conversions": "Official Data Manager integration, not legacy upload assumptions; consent, deduplication and separate approval required.",
    "datamanager.audiences": "Consent, purpose limitation and separate approval required; never upload customer lists automatically.",
    "ads.mutation_paused": "No write route released. Only explicitly approved test-account PAUSED plan after security acceptance.",
    "gbp.reviews": "Authorized owned profile only; no review generation, manipulation or automatic replies.",
    "merchant.issues": "First report request only; issue detail completeness and eligibility unverified.",
    "reporting.looker": "Optional dashboard; reuse existing reports and avoid duplicate storage.",
    "ops.google_cloud_access": "Project identity, API enablement, scopes, quotas and cost controls before live use.",
}


PLAN_ALIASES = {
    "ads.assets": ("ads.customer_assets","ads.campaign_assets","ads.ad_group_assets"),
    "ads.negative_lists": ("ads.shared_negative_sets","ads.shared_negative_members","ads.shared_set_campaigns"),
    "ads.budget_pacing": ("ads.campaign_budgets","ads.campaign_report"),
    "ads.campaigns": ("ads.campaign_report",),
    "ads.negative_keywords": ("ads.negative_campaign_keywords","ads.negative_ad_group_keywords"),
    "ga4.devices": ("ga4.tech",),
    "ads.conversions": ("ads.conversion_inventory",),
    "ads.bidding_goals": ("ads.customer_goals","ads.campaign_goals"),
    "ads.when_where": ("ads.hourly_performance","ads.locations","ads.devices"),
    "ga4.streams": ("ga4.stream_inventory",),
    "ga4.key_events": ("ga4.key_event_inventory",),
    "ga4.ads_links": ("ga4.ads_link_inventory",),
    "pagespeed.mobile": ("pagespeed.mobile_report",),
    "crux.mobile": ("crux.mobile_report",),
    "merchant.shipping_returns": ("merchant.shipping_settings","merchant.return_policies"),
    "ga4.ecommerce": ("ga4.ecommerce","ga4.revenue_daily"),
    "ga4.custom_definitions": ("ga4.custom_dimensions","ga4.custom_metrics"),
    "ga4.traffic_period_match": ("ga4.traffic_acquisition",),
    "gsc.performance": tuple(sorted(GSC_WEB)),
}
TARGETED_ALIASES={
    "gbp.reviews":("gbp.reviews",),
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
        elif planners or targeted or planning:
            implementation="COLLECTION_IMPLEMENTED_RUNTIME_BLOCKED"
        elif name in MANUAL_OPERATIONS:
            implementation="MANUAL_EXPORT_REVIEW_IMPLEMENTED"
        elif name in ("local.import_validation","ops.monitoring"):
            implementation="LOCAL_EVIDENCE_TOOL_IMPLEMENTED"
        elif name in EVIDENCE_OPERATIONS:
            implementation="OFFLINE_EVIDENCE_REVIEW_IMPLEMENTED"
        elif name in FINAL_ROUTES:
            implementation="ADDITIONAL_PARTIAL_IMPLEMENTATION" if name in FINAL_PARTIAL else "ADDITIONAL_ROUTE_IMPLEMENTED"
        elif extended:
            implementation="EXTENDED_PLAN_ONLY"
        else:
            implementation="PARTIAL_BUILDER" if partial else "MISSING"
        notes=[SPECIAL_NOTES[name]] if name in SPECIAL_NOTES else []
        if name in FINAL_ROUTES:
            notes.append("Limited candidate route: "+FINAL_ROUTES[name]+"; native/provider acceptance and full requirement parity unverified. No live writes.")
        if name in MANUAL_OPERATIONS:
            notes.append("Official owner-operated export workflow; private manifest binds scope and file bytes, table review or GTM diagnostics. Actual UI capture and report completeness unverified.")
        if name=="local.import_validation":
            notes.append("Private CSV keyed exact-value roundtrip comparison; GTM JSON compare separately. No native import or account acceptance.")
        if name=="ops.monitoring":
            notes.append("Bounded local audit snapshot and stop-file status; no scheduler, live heartbeat, authenticated log or alert delivery.")
        if name in EVIDENCE_OPERATIONS:
            notes.append("Local owner-declared evidence processing only; no actual browser capture, Google request, source authentication or independent QA.")
        if planning:
            notes.append("Explicit planning inputs, bounded response collection and private review CSV; provider acceptance not verified.")
        if name in ("gtm.live_export","gtm.workspace_export"):
            notes.append("Local same-declared-container export comparison available; current live state and workspace identity unverified.")
        if targeted:
            notes.append("Requires explicit owner-supplied parameters; bounded collection and summary review, no provider acceptance.")
        if name in ("gsc.url_404_details","gsc.url_nonindexed_details"):
            notes.append("Individual indexed-state inspection only; UI issue discovery and live HTTP status still required.")
        if name=="ga4.ecommerce":
            notes.append("Item quantities plus daily property-currency revenue/refunds and transaction-event counts; order-level reconciliation missing.")
        if name in ("ads.performance_max","ads.shopping","ads.video_display_demand_gen"):
            notes.append("Campaign-level channel report only; product, asset-group, audience and placement detail not equivalent to the UI.")
        if name=="ads.when_where":
            notes.append("Separate hour/day, country and device views; not all placement/location detail.")
        if name=="ads.bidding_goals":
            notes.append("Customer and campaign standard conversion goals; custom goals and bidding strategy settings require additional review.")
        if name=="ads.audiences":
            notes.append("Audience configuration inventory only; no audience member data, inferred demographics or list upload.")
        if name=="ads.policy_diagnostics":
            notes.append("Ad policy approval/review status; detailed policy topic remediation and other asset types remain outside this projection.")
        if name=="ads.experiments":
            notes.append("Control and treatment aggregate metrics; no causal or statistical significance conclusion.")
        if name in ("gsc.ai_search","gsc.ai_discover"):
            notes.append("Owner-operated native generative AI performance export where available; not an API, complete impression census or ranking report.")
        if name=="gsc.crawl_stats":
            notes.append("Owner-operated Crawl stats native export only where offered; Google report sampling and limits remain.")
        if name=="ads.local_services":
            notes.append("Local Services campaign-level aggregate metrics only; excludes lead contact details and PMax local-service extension.")
        if name=="gbp.reviews":
            notes.append("Owned verified location review count, ratings and reply presence only; account authorization and review completeness unverified.")
        if name=="ads.conversions":
            notes.append("Same-customer conversion action configuration; cross-account ownership and bidding-goal binding still require verification.")
        if name=="ga4.bigquery_export":
            notes.append("Linked-project configuration only; no BigQuery queries, event export or billing.")
        if name=="merchant.shipping_returns":
            notes.append("Shipping service and return-policy summary only; no full rate/website reconciliation.")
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
            "gbp":"Owned Google Business Profile and local search visibility.",
            "merchant":"Merchant Center products, eligibility and Shopping evidence.",
            "youtube":"Owned YouTube channel performance.",
            "research":"Google search demand and discovery evidence.",
            "datamanager":"Consent-bound first-party conversion and audience data.",
            "reporting":"Optional Google reporting and dashboard delivery.",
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
                      "offline_recorded_page_assemblers":[p for p in planners if p in REPORTS_WITH_PAGES or p in ADS_REPORTS or p in OPTIONAL_REPORTS],
                      "collection_routes":[p for p in planners if p in COLLECTABLE],
                      "parameterized_collection_routes":[p for p in (*targeted,*planning) if p in PARAMETERIZED_OPERATIONS],
                      "collection_command":"read-report" if planners else "read-parameterized" if targeted or planning else None,
                      "collection_runtime":"BLOCKED_PENDING_RELEASE" if planners or targeted or planning else None,
                      "manual_export_review_command":"review-manual-export" if name in MANUAL_OPERATIONS else None,
                      "local_evidence_review_command":"review-local-evidence" if name in EVIDENCE_OPERATIONS else "compare-csv-roundtrip" if name=="local.import_validation" else "runtime-health" if name=="ops.monitoring" else None,
                      "additional_candidate_command":FINAL_ROUTES.get(name),
                      "provider_status":"NOT_RUN","artifact_status":"UNVERIFIED",
                      "optional":name.split(".")[0] in OPTIONAL_GROUPS or route.startswith("OPTIONAL") or route=="LIMITED_ACCESS_UI",
                      "date_windows":periods if kind=="period" else [],"notes":notes})
    return {"status":"OFFLINE_COVERAGE_ONLY","live_read_allowed":False,
            "live_write_allowed":False,"items":items,
            "summary":{"requirements":len(items),
                       "checklist":sum(x["scope"]=="checklist" for x in items),
                       "partial_builders":sum(x["implementation"]=="PARTIAL_BUILDER" for x in items),
                       "existing_builder_references":sum(x["existing_builder_present"] for x in items),
                       "local_inventory_only":sum(x["implementation"]=="LOCAL_INVENTORY_ONLY" for x in items),
                       "extended_plan_only":sum(x["implementation"]=="EXTENDED_PLAN_ONLY" for x in items),
                       "collection_implemented_runtime_blocked":sum(x["implementation"]=="COLLECTION_IMPLEMENTED_RUNTIME_BLOCKED" for x in items),
                       "collection_operation_count":len(COLLECTABLE)+len(PARAMETERIZED_OPERATIONS),
                       "fixed_collection_operation_count":len(COLLECTABLE),
                       "parameterized_collection_operation_count":len(PARAMETERIZED_OPERATIONS),
                       "manual_export_review_requirements":sum(x["implementation"]=="MANUAL_EXPORT_REVIEW_IMPLEMENTED" for x in items),
                       "manual_export_review_operation_count":len(MANUAL_OPERATIONS),
                       "offline_evidence_review_requirements":sum(x["implementation"]=="OFFLINE_EVIDENCE_REVIEW_IMPLEMENTED" for x in items),
                       "local_evidence_tool_requirements":sum(x["implementation"]=="LOCAL_EVIDENCE_TOOL_IMPLEMENTED" for x in items),
                       "missing":sum(x["implementation"]=="MISSING" for x in items),
                       "additional_partial_requirements":sum(x["implementation"]=="ADDITIONAL_PARTIAL_IMPLEMENTATION" for x in items),
                       "additional_route_requirements":sum(x["implementation"]=="ADDITIONAL_ROUTE_IMPLEMENTED" for x in items),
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


def google_checklist(summary_only=False):
    """One local capability checklist; derive implementation status from existing catalog."""
    today=datetime.now(timezone.utc).date().isoformat()
    result=coverage(today,today)
    groups={}
    for item in result["items"]:
        group=item["id"].split(".")[0]
        counts=groups.setdefault(group,{"total":0,"missing":0,"offline_or_partial":0})
        counts["total"]+=1
        counts["missing"]+=item["implementation"]=="MISSING"
        counts["offline_or_partial"]+=item["implementation"]!="MISSING"
        item.pop("date_windows")
    result["status"]="GOOGLE_MARKETING_SCOPE_AUDIT"
    result["groups"]=groups
    result["cleanup"]=[{"item":name,"decision":decision,"reason":reason} for name,decision,reason in CLEANUP]
    if summary_only:
        result.pop("items")
    return result
