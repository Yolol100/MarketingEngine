"""Fixed Google Ads v26 read report subsets; no arbitrary GAQL or transport."""
from .core import Blocked, RequestPlan, valid_field, validate_dates

METRICS="metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions"
CHANNEL_REPORTS={"ads.performance_max":("PERFORMANCE_MAX",),
                 "ads.shopping":("SHOPPING",),
                 "ads.local_services":("LOCAL_SERVICES",),
                 "ads.video_display_demand_gen":("VIDEO","DISPLAY","DEMAND_GEN")}
# Explicit resource, selectable fields and fixed filter; provider compatibility
# and complete report parity remain unverified. No user-supplied GAQL.
ADS_REPORTS={
    "ads.conversion_inventory":("conversion_action","conversion_action.resource_name, conversion_action.name, conversion_action.type, conversion_action.status, conversion_action.category, conversion_action.primary_for_goal, conversion_action.counting_type","",False),
    "ads.hourly_performance":("campaign","campaign.id, segments.hour, segments.day_of_week, "+METRICS,"",True),
    "ads.customer_goals":("customer_conversion_goal","customer_conversion_goal.resource_name, customer_conversion_goal.category, customer_conversion_goal.origin, customer_conversion_goal.biddable","",False),
    "ads.campaign_goals":("campaign_conversion_goal","campaign_conversion_goal.resource_name, campaign_conversion_goal.campaign, campaign_conversion_goal.category, campaign_conversion_goal.origin, campaign_conversion_goal.biddable","",False),
    "ads.audiences":("audience","audience.resource_name, audience.id, audience.name, audience.scope, audience.status","",False),
    "ads.policy_diagnostics":("ad_group_ad","ad_group_ad.resource_name, ad_group_ad.ad.id, ad_group_ad.status, ad_group_ad.primary_status, ad_group_ad.policy_summary.approval_status, ad_group_ad.policy_summary.review_status","",False),
    "ads.experiments":("experiment","experiment.resource_name, experiment.name, experiment.status, experiment.type, experiment.start_date, experiment.end_date, "+METRICS+", metrics.control_impressions, metrics.control_clicks, metrics.control_cost_micros, metrics.control_conversions","",True),
    "ads.recommendations":("recommendation","recommendation.resource_name, recommendation.type","",False),
    "ads.customer_assets":("customer_asset","customer_asset.asset, customer_asset.field_type, customer_asset.status, customer_asset.primary_status","",False),
    "ads.campaign_assets":("campaign_asset","campaign_asset.campaign, campaign_asset.asset, campaign_asset.field_type, campaign_asset.status, campaign_asset.primary_status","",False),
    "ads.ad_group_assets":("ad_group_asset","ad_group_asset.ad_group, ad_group_asset.asset, ad_group_asset.field_type, ad_group_asset.status, ad_group_asset.primary_status","",False),
    "ads.shared_negative_sets":("shared_set","shared_set.resource_name, shared_set.name, shared_set.type, shared_set.status, shared_set.member_count","shared_set.type IN ('NEGATIVE_KEYWORDS', 'ACCOUNT_LEVEL_NEGATIVE_KEYWORDS')",False),
    "ads.shared_negative_members":("shared_criterion","shared_criterion.shared_set, shared_criterion.criterion_id, shared_criterion.keyword.text, shared_criterion.keyword.match_type","shared_criterion.type = 'KEYWORD'",False),
    "ads.shared_set_campaigns":("campaign_shared_set","campaign_shared_set.campaign, campaign_shared_set.shared_set, campaign_shared_set.status","",False),
    "ads.campaign_budgets":("campaign_budget","campaign_budget.resource_name, campaign_budget.amount_micros, campaign_budget.total_amount_micros, campaign_budget.period, campaign_budget.explicitly_shared, campaign_budget.status, campaign_budget.reference_count","",False),
    "ads.campaign_report":("campaign","campaign.id, campaign.name, campaign.status, "+METRICS,"",True),
    "ads.settings":("campaign","campaign.id, campaign.name, campaign.status, campaign.advertising_channel_type, campaign.bidding_strategy_type, campaign.campaign_budget","",False),
    "ads.account_settings":("customer","customer.id, customer.currency_code, customer.time_zone, customer.manager, customer.test_account","",False),
    "ads.ad_groups":("ad_group","campaign.id, ad_group.id, ad_group.name, ad_group.status, "+METRICS,"",True),
    "ads.ads":("ad_group_ad","campaign.id, ad_group.id, ad_group_ad.ad.id, ad_group_ad.status, ad_group_ad.ad.type, "+METRICS,"",True),
    "ads.keywords":("keyword_view","campaign.id, ad_group.id, ad_group_criterion.criterion_id, ad_group_criterion.keyword.text, ad_group_criterion.keyword.match_type, ad_group_criterion.status, "+METRICS,"",True),
    "ads.search_terms":("search_term_view","campaign.id, ad_group.id, search_term_view.search_term, "+METRICS,"",True),
    "ads.devices":("campaign","campaign.id, segments.device, "+METRICS,"",True),
    "ads.locations":("geographic_view","geographic_view.country_criterion_id, geographic_view.location_type, "+METRICS,"",True),
    "ads.ad_schedule":("campaign_criterion","campaign.id, campaign_criterion.criterion_id, campaign_criterion.ad_schedule.day_of_week, campaign_criterion.ad_schedule.start_hour, campaign_criterion.ad_schedule.start_minute, campaign_criterion.ad_schedule.end_hour, campaign_criterion.ad_schedule.end_minute","campaign_criterion.type = 'AD_SCHEDULE'",False),
    "ads.impression_share":("campaign","campaign.id, metrics.search_impression_share, metrics.search_budget_lost_impression_share, metrics.search_rank_lost_impression_share","",True),
    "ads.negative_campaign_keywords":("campaign_criterion","campaign.id, campaign_criterion.criterion_id, campaign_criterion.keyword.text, campaign_criterion.keyword.match_type, campaign_criterion.status","campaign_criterion.type = 'KEYWORD' AND campaign_criterion.negative = TRUE",False),
    "ads.negative_ad_group_keywords":("ad_group_criterion","campaign.id, ad_group.id, ad_group_criterion.criterion_id, ad_group_criterion.keyword.text, ad_group_criterion.keyword.match_type, ad_group_criterion.status","ad_group_criterion.type = 'KEYWORD' AND ad_group_criterion.negative = TRUE",False),
}

for _op,_channels in CHANNEL_REPORTS.items():
    ADS_REPORTS[_op]=("campaign","campaign.id, campaign.name, campaign.status, campaign.advertising_channel_type, "+METRICS,
        "campaign.advertising_channel_type IN ("+", ".join("'"+v+"'" for v in _channels)+")",True)

def ads_plan(cfg,client,operation,start=None,end=None):
    if operation not in ADS_REPORTS:
        raise Blocked("UNSUPPORTED_REPORT")
    if client not in cfg["clients"]:
        raise Blocked("UNKNOWN_CLIENT")
    mapping=cfg["clients"][client]
    if "ads_customer_id" not in mapping:
        raise Blocked("TARGET_NOT_CONFIGURED")
    target=mapping["ads_customer_id"]
    valid_field("ads_customer_id",target)
    login=mapping.get("ads_login_customer_id")
    if login is not None:
        valid_field("ads_login_customer_id",login)
    resource,fields,fixed,dated=ADS_REPORTS[operation]
    validate_dates(start,end,dated)
    conditions=[fixed] if fixed else []
    if dated:
        conditions.append(f"segments.date BETWEEN '{start}' AND '{end}'")
    query=f"SELECT {fields} FROM {resource}"
    if conditions:
        query+=" WHERE "+" AND ".join(conditions)
    # No status filter: paused rows are not deliberately excluded. Historical
    # metric availability and account/API row suppression still apply.
    return RequestPlan(operation,"ads",client,target,"POST",
                       f"https://googleads.googleapis.com/v26/customers/{target}/googleAds:search",
                       {"query":query},start,end,login)
