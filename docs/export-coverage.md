# Export coverage candidate

This detached development worktree adds an offline 77-item capability catalog (47 checklist items, 30 extensions including additional service-business use cases) and 39 fixed first-request planners. These are not provider reads, complete exports, or import builders. The local inventory command hashes explicitly authorized files, identifies identical bytes, and outputs aggregate counts only. No account, period, content or completeness claim is made. No new operations are registered in live transport.

Commands:
- python -m marketing_engine inventory-files --directory <approved-client-export-directory> --recursive
- python -m marketing_engine export-coverage --start 2025-07-28 --end 2026-11-27
- python -m marketing_engine export-report-plan --config <private-config> --client example --operation ga4.traffic_acquisition --start 2026-10-01 --end 2026-10-31

Provider references:
- https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport
- https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/checkCompatibility
- https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema
- https://developers.google.com/analytics/devguides/config/admin/v1/rest
- https://developers.google.com/webmaster-tools/v1/api_reference_index
- https://developers.google.com/webmaster-tools/v1/searchanalytics/query
- https://developers.google.com/tag-platform/tag-manager/api/reference/rest
- https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.workspaces/quick_preview
- https://developers.google.com/google-ads/api/docs/keyword-planning/overview
- https://developers.google.com/google-ads/api/docs/keyword-planning/generate-forecast-metrics
- https://support.google.com/google-ads/editor/answer/38657
- https://developers.google.com/speed/docs/insights/v5/reference/pagespeedapi/runpagespeed
- https://developer.chrome.com/docs/crux/api

Next gates: independently verified provider identity, isolated read-only runtime release, request compatibility, pagination, response schema and target binding, complete versus partial status, locally authorized artifact storage and CSV safety, checksum and source receipts, import format round-trip validation. Keep STOP_ALL_READS present until separate approved release. GTM quick_preview requires edit.containerversions; do not call it with the read-only route. Workspace entity inventory is not native import-compatible JSON. GSC index reports and links require approved UI export; Search Analytics data is not guaranteed exhaustive. Date splitting does not imply additive metrics or retention. Keyword forecast requires separate future dates and approved simulation parameters, not historical report dates or a serving campaign.

Routes in the catalog are proposed and may need property/account-specific API compatibility verification. No source registers, existing production configuration, or other repositories have been changed.

Optional Windows CPython 3.11 keyring lock: explicit pins and PyPI SHA-256 metadata verification, no listed advisories at inspection; not a full supply-chain audit. Use only in an isolated venv. The import check does not access Credential Manager contents or prove secret isolation. Do not provision credentials or activate transport until independent runtime release.

Response presence: omitted rows are UNCONFIRMED_EMPTY_RESPONSE, not verified empty. Explicit zero and missing metrics differ. GTM omitted collections are unknown, not zero. These conservative interpretations require reconciliation with provider-specific default-value contracts before live release.

Inventory safety: bounded recursion, directory stamps and open-file handle-path verification on Windows/Linux reduce path races. This is not a race-free sandbox; scan only an owner-controlled directory with no concurrent untrusted writers. Windows symlink/junction and concurrent filesystem acceptance still require a separately authorized fixture. No raw file contents or names are output.
Offline check-export --file <authorized-private-file> [--delimiter ,|;|tab] parses bounded CSV/JSON or checks ZIP central directory metadata only. It does not extract files, check ZIP member CRC/content, validate provider import schemas, or verify account, report dates or completeness. Possible formula cells are a conservative warning. Use owner-controlled folders only. Hardlinks and reparse points are refused; concurrent untrusted filesystem changes still require isolation acceptance. GA4 quality flags can be unknown; GSC summary rejects unexpected pagination and invalid ranges; unverified PageSpeed redirect destinations do not receive a performance score.


## Recorded report assembly
Offline command: export-recorded-report --config <private-config> --client example --operation ga4.events_report --start YYYY-MM-DD --end YYYY-MM-DD --capture <authorized-private-json> [--output <new-private-csv>].
Capture schema: schema_version=2, plan_sha256 matching the exact first-request plan, pages=[{offset,request_sha256,response}]. The owner supplies the capture; it is not authenticated provider evidence. GA4 uses offset and rowCount; GSC uses startRow and a short terminal page, never proof of exhaustive search data. All pages are bounded, duplicate keys rejected, formula-like dimensions neutralized, output staged in a temporary file, read back, published without overwrite and verified again. Without --output this is preview only. Do not use in shared or concurrently modified directories. CSV is review output, not an import file. No network or live reads are enabled. The 39 extra planners include 14 recorded-page assemblers covering ten catalog requirements; those are not verified live exports. Eight extra fixed first-request planners cover partial asset-link, shared-negative-list, budget and attribution snapshots. Asset performance, account-level exclusions and manager-owned list coverage still need separate verification.

Official contracts:
- https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/RunReportResponse
- https://developers.google.com/webmaster-tools/v1/searchanalytics/query
- https://developers.google.com/google-ads/api/fields/v26/customer_asset
- https://developers.google.com/google-ads/api/fields/v26/campaign_asset
- https://developers.google.com/google-ads/api/fields/v26/ad_group_asset
- https://developers.google.com/google-ads/api/fields/v26/shared_set
- https://developers.google.com/google-ads/api/fields/v26/shared_criterion
- https://developers.google.com/google-ads/api/fields/v26/campaign_shared_set
- https://developers.google.com/google-ads/api/fields/v26/campaign_budget
- https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties/getAttributionSettings

Capture v2 requires a separate declared request digest for each exact page offset, derived by report_pages.page_request_digest(plan,offset). This catches inconsistent labels, not forged labels or authenticated provenance. CSV neutralization collisions block export. Assembly enforces the actual UTF-8 output byte cap per row. GA4 omitted rows with explicit rowCount zero and valid headers are accepted only as recorded empty; GSC omitted rows remain unconfirmed. The 100000-row GSC cap allows a 101st terminal empty page. Windows rename and POSIX hardlink publication use owner-controlled, quiescent directories only. Windows ACLs, concurrent path mutation, crash durability and actual spreadsheet behavior remain outside verified scope.

If publication succeeds but final verification fails, REPORT_OUTPUT_PUBLISHED_UNCONFIRMED means the final CSV may already exist. Inspect and verify it locally before any retry; do not overwrite it or treat it as accepted evidence.


## Google Ads recorded reports and directory structure checks
Offline export-recorded-ads --config <private-config> --client <client> --operation <fixed-ads-report> --capture <private-json> [--start YYYY-MM-DD --end YYYY-MM-DD] [--output <new-private-csv>].
Capture schema v1 requires plan_sha256 and pages containing request_sha256 and response. Each declared page digest binds the planned request and page token, not authenticated response provenance. Fixed reports require a compatible response field mask, explicit resource-name target checks, no duplicate resource/segment keys, contiguous declared token chains, bounded rows and terminal evidence. Omitted metric fields are blank, not silently zero. Recorded total counts are optional and do not prove completeness or attribution fidelity. Manager-owned resources can be refused rather than misattributed. CSV is private review output only; no import or live acceptance. Adds 21 Ads recorded report candidates and a fixed recommendation-list request preview (not recommendation application). All network transport remains unchanged and blocked.
inventory-files --recursive --check-structure --verify-zip checks authorized owner-controlled directories locally. CSV delimiter defaults to comma; select semicolon or tab explicitly when appropriate. Nonuniform CSV widths may represent report metadata or parsing ambiguity, not automatically corruption. ZIP CRC verification streams bounded member bytes without extraction; it does not establish provider identity or member content validity. Partial and refused files are counted using fixed error categories, with no filenames or report values printed. Check ZIP naming/compression policy before any manual handling. No originals overwritten, extracted, or deleted.


Follow-up security review: strict same-customer v26 resource collection and component shapes, matching present ID/reference fields, bounded field masks, int64 and impression-share validation, and Decimal parsing for Ads capture JSON. Numeric review CSV is not a complete lossless provider response. Resource coverage remains conservative and provider compatibility NOT_RUN. Current catalog: 40 additional planners, 21 fixed Ads recorded-report candidates, 14 GA4/GSC recorded-report candidates. ZIP_MEMBER_READ_CRC_CHECKED means the bytes returned by the bounded archive reader matched declared length and CRC; compressed stream termination and member content semantics are not verified. Owner-controlled stable directories only.

Asset fieldType and geographic locationType must match symbolic resource suffixes when present. Numeric enum suffixes with unmatched symbolic fields are conservatively rejected pending verified mapping. Keyword view and present criterion resource tuples must agree even if scalar IDs are absent.


## Explicit target plans and recorded response review
Offline targeted-report-plan --config <private-config> --client <client> --operation <targeted-operation> --parameters <private-json> [--start YYYY-MM-DD --end YYYY-MM-DD].
Operations: ga4.enhanced_measurement, ga4.event_create_rules, ga4.event_edit_rules (parameters {"stream_id":"123"}), ga4.funnel (parameters {"event_names":["start","done"],"is_open":false,"direct":[false],"within_seconds":[3600]}; exactly one value per transition, null allows no time limit), gsc.url_inspection (parameters {"inspection_url":"https://example.com/page"}). Only the configured property/domain and explicit parameters are accepted. URL inspection deliberately refuses encoded paths, queries, fragments, ports and ambiguous paths; inspect only a canonical simple URL under the configured property. Funnel uses standard stepped visualization, exact event filters, no breakdown or segment. Booking funnel semantics require owner confirmation of actual events.
review-targeted-capture uses a private JSON capture with schema_version=1, parameters, plan_sha256 and pages=[{request_sha256,response}]. Pass --config, --client, --operation, --capture and dates for a funnel. A page digest is a declared request binding only, not authenticated provider provenance. Settings response resource name is checked, omitted boolean values remain unknown, and stream master switch is distinguished from configured settings. Rule-list review counts explicit lists, checks resource path, basic rule shapes, unique identities, optional processing orders and declared pagination; no rule semantics or full config parity. Funnel review checks fixed dimensions/metrics, step identities, numeric ranges and active-user agreement across two recorded subreports. Missing steps are unreported, not zero. Sampling metadata is reported conservatively. GSC review returns fixed indexed-state enums and exact canonical-string comparison only. GSC does not echo the inspected URL as identity proof; last recorded fetch state does not prove current HTTP status. No live access or imported/published changes.
ga4.ecommerce is a fixed item-quantity report candidate (itemId and viewed/cart/checkout/purchased quantities), supported by the existing GA4 recorded page assembler; revenue, refunds and transaction reconciliation remain missing.
No provider read is released. The catalog contains 41 fixed first-request planners, five targeted request planners and five targeted offline response reviewers. Seven requirements reference targeted plans/reviews (some aliases share one operation); verified live exports remain zero.
Official contracts:
- https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties.dataStreams/getEnhancedMeasurementSettings
- https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties.dataStreams.eventCreateRules/list
- https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties.dataStreams.eventEditRules/list
- https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1alpha/properties/runFunnelReport
- https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema
- https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect
- https://developers.google.com/webmaster-tools/v1/urlInspection.index/UrlInspectionResult


Follow-up review: validate documented matching-condition fields/comparison enums and parameter-mutation fields/uniqueness, without evaluating regexes or applying rules. Measurement name-only responses are explicitly NONE for flag evidence; query parameters are reported by presence only. GSC crawl timestamps and sitemap/referrer counts are validated and reported without raw URLs or coverage text. Funnel nonterminal rates and abandonment count consistency are checked to an absolute tolerance of 0.000001; final-step rate relationships are not asserted. Sampling metadata counts are preserved when reported, not a proof of sampling accuracy. Recorded item quantities must be nonnegative int64 values. Capture-file SHA-256 binds the local bytes only, not provider identity or integrity. Omitted rule lists remain conservatively unconfirmed. No live calls, imports, or runtime release.

Final follow-up distinguishes omitted and explicitly empty coverageState; link context counts are reported list entries, not unique validated URLs. Both nonterminal rates are compared directly against the abandonment count ratio within 0.000001; cross-step consistency and final-step rate relationships are not asserted. The new CLI receipt includes the local capture byte hash. No previous public CLI release contract exists for this new targeted reviewer.


## Keyword planning and local GTM comparison
planning-preview --config <private-config> --client <client> --operation <operation> --parameters <private-json>.
Explicit keyword ideas and history use keywords, geo_ids, language_id, network; history adds start_month/end_month. Forecast uses explicit ad_groups (lists of text/match_type records), geo_ids, language_id, daily_budget_micros, max_cpc_bid_micros, currency, start_date/end_date. Inline manual-CPC simulation only; no campaign creation, no forecast result or spend guarantee. Currency is a requested conversion currency from a conservative locally supported subset of documented codes (EUR USD GBP CHF CAD AUD NZD DKK SEK NOK PLN CZK JPY SGD VND). v26 forecast supports a reduced metric set and does not take the legacy network field. Local caps are deliberately conservative. Recent change preview accepts window_days 1-28 plus explicit account_today (within one day of current UTC date), binds dated query bounds excluding today, LIMIT 10000, and excludes actor email and old/new resource payloads. This is a conservative preview, not verified account timezone/retention or full history. No provider response parser or live access.
compare-gtm-exports --left <private-json> --right <private-json> --expected-container <accounts/id/containers/id>.
Read-only local declared identity comparison of format v2 exports, validates account/container IDs, public ID agreement, version ID/path and present entity paths. Reports added/removed/changed/unchanged counts for known sections by ID, ignoring top-level fingerprint/path/workspace/UI URL metadata; preserves nested list order. Missing sections are unknown, not empty. Unknown version fields counted, not validated. Reports version metadata differences, workspace declaration differences/mixedness, consent settings presence/nonempty count, and unresolved trigger reference occurrences and distinct IDs (which may be built-in or omitted). Built-in-variable identifiers are accepted in documented camelCase or export uppercase syntax without assuming equivalence. No tag execution, consent acceptance, semantic equivalence, import compatibility, workspace identity or current provider version claim. Owner-controlled quiescent private directories only. Both tools remain outside live transport.
Official contracts:
- https://developers.google.com/google-ads/api/docs/keyword-planning/generate-keyword-ideas
- https://developers.google.com/google-ads/api/reference/rpc/v26/GenerateKeywordHistoricalMetricsRequest
- https://developers.google.com/google-ads/api/docs/keyword-planning/generate-forecast-metrics
- https://developers.google.com/google-ads/api/docs/change-event
- https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.versions

Change Event RequestPlan.start and RequestPlan.end are the first and last INCLUDED account calendar days. The GAQL upper bound is exclusive at account_today, the day after RequestPlan.end. A missing trigger section is explicitly TRIGGER_SECTION_UNREPORTED; an explicit empty list is different.


## Central fixed report collection (2026-11-30 candidate)

The current catalog contains 55 fixed report collection routes (21 Ads, 8 GA4 dated, 12 GSC dated, 14 optional/snapshot). Use:
- `export-report-plan --config <private-config> --client <client> --operation <operation> [--start YYYY-MM-DD --end YYYY-MM-DD]` to obtain the fixed plan digest.
- `read-report --config <private-config> --client <client> --operation <operation> [--start YYYY-MM-DD --end YYYY-MM-DD] --confirm-plan <digest> [--output <new-private.csv>]`.
- `export-recorded-optional --config <private-config> --client <client> --operation <optional-operation> [--start YYYY-MM-DD --end YYYY-MM-DD] --capture <private.json> [--output <new-private.csv>]`.

The real transport remains hard-disabled; the CLI fails before credential access, and does not release account writes. Do not change STOP_ALL_READS.flag or REAL_TRANSPORT_RELEASED to work around isolation or authorization. Each request is reconstructed from the approved fixed plan; pagination changes only the documented cursor, not arbitrary response URLs. The collector enforces per-response and aggregate size, row and page limits, rejects repeated tokens, checks the stop gate between pages, and uses existing bounded validators and exclusive local CSV output. A fixed projection is not equivalent to a complete UI export or proof of provider identity.

Optional recorded captures use schema_version=1, plan_sha256, and pages=[{request_sha256,response}]. Request digests are derived from the fixed plan and its protocol-specific cursor by derive_page. Declared digests are not authenticated provider evidence. GBP keyword suppression/thresholds and missing monthly observations must not be interpreted as zero. CrUX historical collection periods must be retained. Merchant issue counts and product/offer identifiers are limited review projections; they are not complete product issue details or feed validation. No live account/period/completeness proof is claimed.

Run `google-checklist --summary` for the current catalog counts; `google-checklist` for item-level coverage. COLLECTION_IMPLEMENTED_RUNTIME_BLOCKED denotes fixed executable collection code, not acceptance of the entire requirement. Existing historical counts earlier in this document apply to their earlier checkpoints only. Keyword/change planners, separate targeted live collection, UI export workflows and write execution require further work. New independent review and Windows/Linux CI are prerequisites to release.


## Parameterized collection, manual intake and extra fixed reports (current candidate)

The current registry supersedes earlier checkpoint counts: 129 requirements; 63 requirements mapped to 72 collection operations (63 fixed and 9 parameterized); 17 manual export review workflows; 6 partial builders; 1 local inventory requirement; 42 missing. No plan-only requirements remain in this registry, but no provider report has been verified. A collection operation is not a complete requirement or released integration.

- Use planning-preview or targeted-report-plan to derive the exact approved plan digest.
- read-parameterized --config <private-config> --client <client> --operation <operation> --parameters <private-json> --confirm-plan <digest> [--start YYYY-MM-DD --end YYYY-MM-DD] [--output <new-private.csv>]. Dates apply to the funnel only for targeted collection; planning dates are explicit parameters. Targeted routes return a bounded summary, not CSV. Live execution is still blocked before credentials.
- export-recorded-planning --config <private-config> --client <client> --operation <operation> --capture <private-json> [--output <new-private.csv>]. Capture schema v1 includes parameters, plan_sha256, and pages with request_sha256 and response; the declaration binds the input but does not authenticate its provider origin. Keyword results validate metrics, variants, monthly identities and pagination; forecasts are restricted to documented v26 projections; change history excludes actor emails and validates customer/date/order/row cap. No campaign execution or spend.

For approved native UI downloads, run manual-export-plan --config <private-config> --client <client> --operation <operation> --selection <explicit-scope> [--start YYYY-MM-DD --end YYYY-MM-DD]. Use the returned scope_sha256 and the SHA-256 of the original file in a private schema v1 manifest with exact keys schema_version, operation, target, start, end, selection, scope_sha256, export_sha256, tables. target is the configured property/customer/container or null for Trends; snapshot dates are null. For CSV, tables has one empty-string key; for ZIP it has every exact CSV member name; for GTM JSON it is empty. Each table spec contains header_row (1-based logical CSV row), end_row (inclusive), headers (exact ordered header labels), delimiter (comma, semicolon or tab), and key_columns (explicit labels). Excluded row counts are reported, not silently treated as validated. Run review-manual-export --config <private-config> --client <client> --operation <operation> --manifest <private-json> --export <original-private-file> [--output <new-private.csv>]. ZIP and GTM JSON support summaries only. No browser automation, native import validation or proof that the original file actually came from the declared Google account. Do not use CSV review output as an import file.

New channel reports cover Performance Max, Shopping and Video/Display/Demand Gen at campaign level only. GA4 revenue_daily reports date-level property-currency purchases, transaction events, revenue and refunds; it requires valid currency metadata for populated responses, rejects metric restrictions, and does not reconcile orders or prove net sales. Realtime totals cover the requested last 30 minutes only. Custom dimensions/metrics and Merchant data sources use resource-bound list projections and pagination; no data source credentials or file transfer settings are exported.

Keep STOP_ALL_READS.flag and REAL_TRANSPORT_RELEASED unchanged until separately authorized release. All outputs containing customer data remain outside Git. Provider availability, API field compatibility, quotas, exact UI layouts, imported-file parity, independently verified identity, secret scan, isolated runtime acceptance and fresh Windows/Linux candidate CI remain release gates.

## Expanded fixed collection and local evidence (2026-11-30 candidate)

Supersedes earlier historical counts: 129 requirements; 80 mapped to 91 collection operations (81 fixed, 10 parameterized); 20 manual export workflows; 8 local evidence reviewers; 1 local inventory requirement; 20 wholly missing. No live provider acceptance or complete provider/UI parity is claimed.

Additional fixed projections: Ads conversion inventory, hour-of-day/day-of-week performance, customer/campaign standard conversion goals, audiences, ad policy states, experiments and Local Services campaign totals; GA4 stream/key-event/Ads-link inventory and BigQuery link configuration; mobile PageSpeed/CrUX; GBP place action links; Merchant shipping settings and return policies; YouTube channel metadata. Legacy partial builders remain available for compatibility; the registry links requirements to expanded collection routes. Cross-account conversion ownership and numerical enum suffixes without a verified mapping are conservatively blocked. Experiments are not a significance analysis. GBP place action URLs, reviewer identities/comments and creator emails are not exported. Hidden YouTube subscriber counts stay unreported. Local Services excludes lead contacts and PMax extension detail.

For GBP reviews, use targeted-report-plan and read-parameterized with operation gbp.reviews and private parameters containing only account_id. The configured location is mandatory. Recorded review checks page resource names, IDs, ratings, counts, repeated tokens and declared average consistency; output contains aggregate ratings and reply-presence counts only. The source/account authorization and current provider response remain unverified.

Search Console crawl stats and generative AI Search/Discover reports use existing manual-export-plan and review-manual-export where native download is offered. AI impressions measure appearance, not ranking or complete visibility; missing values, truncation and filter scope require separate review.

Local evidence: review-local-evidence --config <private-config> --client <client> --operation <operation> --capture <private.json> [--output <new-private.csv>]. Schema v1 exact keys: schema_version, operation, client, target, source, observed_at (timezone-aware ISO datetime, not future), data. Sources/targets:
- research.autocomplete, research.people_also_ask, research.related_searches: GOOGLE_SEARCH_MANUAL, null target; data keys query, language (e.g. nl-NL), country (NL), device (mobile/desktop), results (up to 200 strings). Explicit manual observations only; normalized duplicates removed, first-observed order retained, spreadsheet text neutralized. Optional new private CSV; no search-volume or ranking estimate.
- ga4.measurement_protocol_validation: MP_DEBUG_RESPONSE, configured GA4 property ID; data is the recorded validationMessages response from the official debug validation server or Event Builder. Summary-only counts of known validation codes and unknowns; descriptions and field paths not echoed. Empty messages do not verify credentials, delivery, or tracking. No debug request is sent.
- website.consent / website.conversion_qa: BROWSER_TRACE, configured public origin; gtm.tag_assistant_test / gtm.consent_test: TAG_ASSISTANT, configured GTM container path. Data uses existing normalized measurement trace schema (schema_version=1, mode, cases). Summary-only checks distinguish matches, mismatches, absent observations; owner-declared source, not automatic capture or live acceptance.

Official references:
- https://developers.google.com/search/blog/2026/06/gen-ai-performance-reports
- https://developers.google.com/analytics/devguides/collection/protocol/ga4/validating-events
- https://developers.google.com/my-business/reference/rest/v4/accounts.locations.reviews/list
- https://developers.google.com/google-ads/api/fields/v26/overview

All new routes remain inside the existing local/private or hard-disabled read paths. No live account writes, no credential lookup and no change to the emergency stop. Current unit results do not authorize a release or certify complete requirements. Separate independent review and exact-candidate Windows/Linux CI remain required.

## Integrated source-snapshot candidate (2026-11-30)

The owner-exported 73 source files were verified against the included SHA-256 manifest. Three omitted generic contract files were restored from base commit b2b95d8e9d234571e626b858fc4e9435f576515a and verified against their Git blob IDs. No customer files, credentials, runtime logs or Git metadata were requested. This is a local candidate, not a new GitHub commit.

The 129-requirement registry now records 80 requirements mapped to 91 fixed/parameterized report operations, 20 manual export workflows, 17 local evidence review requirements, two local evidence tools, one inventory and nine wholly missing requirements. None of these counts is a certification of full Google feature parity. All provider acceptance remains NOT_RUN.

Additional owner-recorded evidence (same private `review-local-evidence` envelope and command as above):

- `gsc.lighthouse` (configured `public_origin`, source `LIGHTHOUSE_NAVIGATION`): data keys `url`, `device` (mobile/desktop), `report` (original Lighthouse navigation LHR object). Category and audit identity, device, timestamps and same-origin navigation are validated. Reported scores and lab metrics only; not field CWV.
- `gsc.rich_results` / `gsc.ai_readiness` (configured `public_origin`, source `HTML_SOURCE`): data keys `schema_version` (1), `url`, `observed_at`, `html`, `http_status` (integer or null), `x_robots_tag` (array or null). Parses source-level JSON-LD syntax, selected type labels, microdata/RDFa markers, canonical/robots directives, duplicate attributes, title and description observations. No remote JSON-LD context resolution, eligibility rules, rendered DOM, official Rich Results Test, Google indexing, AI ranking or visibility proof.
- `ga4.filters` (`ga4_property_id`, `GA4_ADMIN_FILTERS`): `filters` list of exact `name,type,state,action` records; normalized types DEVELOPER/INTERNAL/WEB_HOSTNAME/CUSTOM_CONDITION, states TESTING/ACTIVE/INACTIVE, actions EXCLUDE/INCLUDE_ONLY. Only declared status/type counts and irreversible collection-change risk. Actual conditions or activation not verified.
- `ga4.gsc_links` (`ga4_property_id`, `GA4_ADMIN_GSC_LINK`): `links` list (0 or 1) with `gsc_property,stream_resource,stream_type`; checks both configured property identities and WEB_DATA_STREAM. No linkage or website alignment proof.
- `ga4.debugview` (`ga4_property_id`, `GA4_DEBUGVIEW_MANUAL`): `stream_resource,expected_events,observed_events`; counts missing expected names, repeats and unexpected events without exposing names or parameters. No actual event submission/delivery.
- `gtm.server_side` (`gtm_container_path`, `GTM_SERVER_PREVIEW`): `container_type` (SERVER), `tagging_health_http`, `preview_health_http`, `preview_request_seen`, `client_claimed`, `outgoing_ga4_seen`, `same_origin_or_subdomain`; null means not observed. Checks causal consistency and declared health/preview results. No Cloud Run provisioning, configuration secret handling or billing change.
- `gsc.bulk_export` (`gsc_property`, `GSC_BIGQUERY_SITE_AGGREGATES`): `start,end,rows,export_log`. One already-aggregated site-level WEB row per date with `data_date,site_url,search_type,impressions,clicks,sum_top_position`; `export_log` one latest epoch per date with `data_date,namespace` (searchdata_site_impression), `epoch_version`. Sum raw counts, calculate CTR and one-based weighted average position, expose missing dates and rows without export log. No BigQuery jobs; no URL-table mixing or inferred completeness. Pacific calendar dates.
- `gsc.insights` (`gsc_property`, `GSC_PERIOD_OBSERVATIONS`): `dimension` page or query, `previous,current`, each containing `start,end,site_url,search_type` (web), `rows` list of unique `key,clicks,impressions`. Non-overlapping equal-length periods required. Missing keys are not assumed zero. Optional `--output` creates a new private CSV with both/previous-only/current-only coverage and differences. This is independent period comparison, not proprietary Insights grouping or provider UI parity.

Local tools:
- `compare-csv-roundtrip --expected <private.csv> --observed <private.csv> --key <column> [--key <another>] [--delimiter ,|;|tab]`: bounded exact-value comparison, explicit keys, detects changed/absent/extra rows and column order, no key or value echo. Compare after owner-operated native import/export; it never executes an import or proves account identity. Existing GTM JSON comparison remains separate.
- `runtime-health --config <private-config>`: reads stop-file presence, local read-enable flag and a quiescent bounded SQLite audit snapshot. Rejects sidecars, unexpected schema and unknown statuses, reports event totals and unmatched starts/terminals. Audit-event age is not a heartbeat. Scheduler, independent log authenticity, alert delivery and provider access are not implemented by this command. `watchdog-check --config <private-config>` adds a one-shot offline safety observation and exits 2 on gate drift, audit anomalies or unreadable local state. It never treats audit age as a heartbeat.

Official references consulted: https://support.google.com/webmasters/answer/12917991 ; https://support.google.com/webmasters/answer/12917174 ; https://support.google.com/webmasters/answer/16308503 ; https://support.google.com/analytics/answer/13296761 ; https://support.google.com/analytics/answer/10737381 ; https://developers.google.com/tag-platform/tag-manager/server-side/manual-setup-guide ; https://developers.google.com/search/docs/appearance/ai-features .

Remaining wholly missing: Ads Editor AEA native roundtrip; Ads preview and transparency; specifically approved paused mutation execution; Gemini grounding; Data Manager conversion and audience ingestion; Looker Studio integration; Google Cloud access verification. Existing evidence routes still have provider-specific and completeness gaps. Independent Codex review, exact-candidate Windows/Linux hosted CI, real provider identity and customer acceptance are mandatory release gates. No live calls or writes; transport remains hard-disabled. Keep owner emergency stop active.

## Subsequent nine-route candidate

See [final candidate](final-candidate.md) for invocation, scope, explicit partial statuses and NO-GO release decision. The 129-item catalog now separates additional partial implementations from additional limited executable routes. Zero wholly missing rows does not mean all requirements are fully implemented or accepted. The hard-disabled network boundary remains unchanged.

## Offline product contribution evidence

Use the existing `review-local-evidence` command with operation `commerce.product_contribution`, source `OWNER_PRODUCT_COST_AGGREGATES`, and target equal to the configured client public_origin. No provider connection is used.

Supply one unique opaque product_key per row, a single declared currency and minor_unit_scale (0–3), and an explicit start/end (up to 366 calendar days, no later than observed_at). Each row contains nonnegative integer minor-unit amounts, or explicit null for unknown: sales_before_refunds_minor (after discounts, excluding VAT, including only allocated shipping income), refunds_minor (excluding VAT), product_cost_minor (net cost after recorded inventory recoveries, nonnegative), shipping_handling_minor, payment_fees_minor, return_handling_minor, allocated_ads_minor. Allocate shared expenses once only; avoid double-counting refunds, shipping, fees, ad spend or inventory credits. The owner must reconcile data source totals, period and allocation before using the result for decisions. Refunds may exceed current sales.

The review calculates net revenue, gross profit, contribution before ads, and contribution after ads. Unknown amounts propagate to all dependent results; totals are null if any included product lacks the necessary data. Known-product counts describe coverage, not reconciliation. An optional new private CSV contains per-product results; no product IDs in the summary. No customer/order-level data, overhead, corporate tax, verified net profit or attribution claim. It does not create campaigns, collect data or change live transport.
