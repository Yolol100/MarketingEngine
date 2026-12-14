# Google marketing coverage — candidate, 2026-12-14

Current four source revisions: Google Marketing Agent 298cded; MCP Ads d4ad32e; Ecommerce MCP 0711326; archived own Webactueel engine a84c051fb5363fe87de418e93df1d2b30d173d97.
The archived source is reused only as pure request construction in google_plans/. No legacy transport, credential store, database or file-based input is restored.

| Module | Existing and restored | Not live / remaining |
| --- | --- | --- |
| Google SEO | Search Console performance, URL Inspection, sitemap reads, keyword-page and search appearance; request templates for image, video, news, Discover, countries, devices | Technical site checks remain in Webactueel SEO; sitemap writes require approval |
| Google SEA | Primary agent; ad detail, recommendations, bids, schedules, conversion inventory, exclusions, PMax, Shopping, experiments; legacy v26 Ads request templates | Real account/field compatibility; forecast/keyword access; write executor and approval |
| AI SEO/GEO | New Search Console scope=generativeAi plans, text/multimodal/Discover; overall webMultimodal plan | No query-level or average position in AI scope; YouTube platform property report templates; actual access not verified |
| Local SEO/Maps | Legacy Business Profile profile, daily metrics, monthly keywords, reviews and action links | Account access, review read acceptance, updates; Maps/Places pricing separately |
| Research | Legacy KeywordPlanIdeaService ideas, history and v26 forecast | Trends alpha entitlement; no scraping or live volume claim |
| Shopping | Ecommerce product, feed, issue and performance reads; legacy shipping and return templates | Merchant authorization; promotions, local inventory and UCP eligibility; no writes |
| Video | Legacy YouTube metadata and channel analytics plans; GSC video reporting | Channel rights and actual YouTube platform property; exact property from Sites API |
| Technical SEO | PageSpeed tool; CrUX current/history templates, desktop/mobile | No fake CWV via engagement, no fake backlink data, no general indexing submissions |
| Analytics | Events, item reports, metadata, audiences, GA4 property list; legacy report, Admin, true funnel and event-rule plans | Funnel API acceptance, metadata compatibility, measured data quality |
| GTM/Consent/Data Manager | Inventory, workspace status and bounded tag audit | Browser-based Consent Mode validation, approved change plans, Data Manager import validation |
| Reports and monitoring | Existing parameterized read tools, legacy report templates; capability catalog | Actual scheduled reporting, n8n, dashboard setup and alert access |
| Specialist | Eligibility gaps listed in plan catalog | No claim that enterprise, hotel, app or partner products are implemented |

Added MCP Ads read candidates (28): `google_ads_ad_performance`, `google_ads_recommendations`, `google_ads_audience_segments`, `google_ads_bid_modifiers`, `google_ads_performance_max_asset_groups`, `google_ads_ad_schedule_report`, `google_ads_experiments`, `google_ads_smart_bidding_report`, `google_ads_shopping_product_groups`, `google_ads_dynamic_search_targets`, `google_ads_brand_safety_exclusions`, `google_ads_list_conversion_actions_full`, `google_ads_conversion_performance_by_action`, `google_ads_check_auto_tagging`, `google_ads_list_adgroup_keywords`, `google_ads_list_location_targets`, `google_ads_get_ad_schedule`, `google_ads_list_negative_keywords`, `google_ads_list_adgroup_negative_keywords`, `google_ads_list_shared_negative_keywords`, `google_ads_shared_list_campaign_assignments`, `ga4_events`, `ga4_ecommerce_items`, `ga4_available_metrics`, `ga4_audiences`, `gsc_search_appearance`, `gsc_page_keywords`, `gtm_audit_container`.
Added Ecommerce read candidates (3): `ga4_properties`, `gsc_sites`, `gtm_workspace_status`.
The original Indexing API status tool remains for compatibility; it reports notifications only and is restricted by Google's eligibility (jobs / livestreams), not general indexation.
Do not use Google Ads recommendations as automatic authority for spend. No automatic application, publishing or activation. No live credentials, customer accounts or write tools are enabled.

Official references:
- https://developers.google.com/search/blog/2026/12/search-console-api-ai-platforms
- https://developers.google.com/webmaster-tools/v1/searchanalytics/query
- https://developers.google.com/google-ads/api/docs/keyword-planning/overview
- https://developers.google.com/google-ads/api/docs/keyword-planning/generate-forecast-metrics
- https://developers.google.com/my-business/reference/performance/rest
- https://developer.chrome.com/docs/crux/history-api
- https://developers.google.com/merchant/api/reference/rest
- https://developers.google.com/youtube/analytics/reference/reports/query
- https://developers.google.com/search/apis/trends
- https://developers.google.com/search/apis/indexing-api/v3/quickstart

- https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1alpha/properties/runFunnelReport
- https://developers.google.com/my-business/reference/rest/v4/accounts.locations.reviews/list
- https://developers.google.com/webmaster-tools/v1/sites

## Central authorization preparation (2026-12-14)

The existing `google_request_plan` catalog describes 12 service-level authorization profiles, linked to all 95 fixed read/forecast plans. GTM and Indexing status are listed separately because their existing runtime tools are not request-plan entries. The MCP tool count is unchanged. No live requests are enabled.

Use one suitable Google Cloud project where compatible. Select only the needed APIs and OAuth scopes, progressively. The primary upstream desktop OAuth implementation already supports state and PKCE; its default scope list also requests GA4 edits and GTM edit/publish scopes. Do not run that default authorization for the read-only Webactueel integration. A separately approved protected runtime must use the selected narrower scopes and bind verified grants to exact resource identities. Reuse existing credential management and official OAuth libraries rather than introducing a new secret store or arbitrary-URL executor.

The pure `google_plans.authorization.prepare_consent` helper deduplicates selected scopes and rejects broader scopes without explicit selection-specific approval. It cannot authenticate a user, create a project, grant permissions, access credentials, exchange tokens or prove account access. Ads, Merchant and Business Profile require broad provider scopes even for reads; enforce independent application read-only restrictions and use read-only account roles where available. Ads project access and keyword-planning entitlement, Merchant developer registration and Business Profile project approval remain prerequisites. Indexing is separate and eligibility-restricted (notification metadata only). CrUX requires an API key; PageSpeed can use a restricted key for automation. The existing non-monetary YouTube report uses both selected read scopes. Keep keys and OAuth secrets out of MCP chat, source control, and logs.

The existing plan tests cover every one of the 95 authorization mappings, scope selection, deduplication, broad scope approval, separate credentials and mismatched services. Successful local test run: 13/13, using synthetic arguments; zero Google requests.

Next live stage (NOT_RUN): choose the authorized project and test identity, configure consent with a secure callback and owner-controlled secret storage, then prove the smallest read for each selected service against its exact resource. Do not request all scopes at once or enable writes, public listeners, customer-data access or billing automatically. Trends, Data Manager and specialist APIs retain separate prerequisites and NOT_RUN scope.

Official authorization references:
- https://developers.google.com/identity/protocols/oauth2/scopes
- https://developers.google.com/identity/protocols/oauth2/web-server
- https://developers.google.com/identity/protocols/oauth2/resources/best-practices
- https://developers.google.com/google-ads/api/docs/oauth/access-model
- https://developers.google.com/google-ads/api/docs/api-policy/access-levels
- https://developers.google.com/merchant/api/guides/authorization/access-client-accounts
- https://developers.google.com/my-business/content/prereqs
- https://developers.google.com/youtube/analytics/reference/reports/query
- https://developers.google.com/speed/docs/insights/v5/get-started
- https://developer.chrome.com/docs/crux/api
- https://developers.google.com/search/apis/indexing-api/v3/using-api
