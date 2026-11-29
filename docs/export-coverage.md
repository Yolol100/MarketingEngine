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
