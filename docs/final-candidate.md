# Additional routes and release decision (2026-11-30)

All commands below are bounded candidate tools, not permission grants. Existing hard-disabled live transport remains unchanged. No customer or provider call was made. No Google Ads, Data Manager or billing write path is released. Local fixtures are not provider or native UI acceptance.

## Invocation

Supply `--config <private-config> --client <client>` to every command below. The configured Ads or GA4 target must belong to the selected client. Keep inputs and outputs outside Git. The configuration now optionally accepts `google_cloud_project_id` (one explicit project per client; same-client OAuth project binding when supplied). Use `auth-preflight --provider cloud` or `--provider datamanager`; the latter scope is not read-only. Never supply access tokens on the CLI.

| Requirement | Candidate command | Limit |
|---|---|---|
| Ads Editor AEA | `review-editor-archive --archive <file.aea> --receipt <receipt.json>` | Bound file bytes and SHA-256, maximum 8 MiB; opaque format, no native import. |
| Ad Preview | `review-final-evidence --operation ads.ad_preview --capture <private.json>` | Recorded diagnostic counts; no native browser action. |
| Ads Transparency | `review-final-evidence --operation ads.transparency --capture <private.json>` | Deduplicated manually observed creatives; no scraping or spend estimates. |
| Ads paused campaign | `prepare-paused-campaign --budget <existing-budget-id> --name <name> --confirm-nonpolitical` | Private validateOnly request body; no provider validation or actual write. Explicit nonpolitical attestation required; never use for political ads. |
| Gemini | `review-final-evidence --operation research.gemini_grounding --capture <private.json>` | GenerateContent or Interactions grounding metadata and citation-count checks; no request, cost or ranking claim. |
| Data Manager conversions/audiences | `review-final-evidence --operation datamanager.conversions` (or `datamanager.audiences`) `--capture <private.json>` | Recorded status, exact single destination and count review, no upload. |
| Data Manager status | `datamanager-status-plan --operation <as above> --request-id <id> --destination-id <id> --record-count <integer>` then `read-datamanager-status` with the same arguments and `--confirm-plan <digest>` | Fixed official GET, gated before credentials; requires same authorized access path and broad Data Manager scope. Not ingestion. |
| Looker / Data Studio | `looker-link --account <ga-account-id> --template <template-id> --alias <datasource-alias>` | Generates official GA4 Linking API URL, does not open URL, create report or alter sharing. Owner must verify template and underlying data access. |
| Google Cloud | `cloud-access-plan` then `read-cloud-access --confirm-plan <digest>` | Fixed testIamPermissions POST, non-mutating, gated before credentials; not API enablement, project ownership, Ads production access-level or billing proof. |

### Local capture schemas

AEA receipt exact keys: `customer_id`, `archive_sha256`, `scope` (`FULL_ACCOUNT` or `SELECTED_SCOPE`), `native_import_status` (`NOT_RUN`). Only hash identity is checked. AEA may contain unpublished edits and restores previous account state; never automatically import or post.

For `review-final-evidence`, use a JSON object with exact keys `schema_version` (1), `operation`, `client`, `target` (configured Ads customer ID for Ads/Data Manager; null for Gemini), `source` and `data`. These are owner declarations, not authenticated provider receipts. No raw diagnostic or search text is emitted.

- Ad Preview: source `GOOGLE_UI_MANUAL`; data `observations` list with exact keys `query`, `location`, `language` (e.g. nl-NL), `device` (MOBILE/DESKTOP/TABLET), `result` (SHOWING/NOT_SHOWING/UNKNOWN), `diagnostic` (string or null).
- Ads Transparency: source `GOOGLE_UI_MANUAL`; data `observations` list of `advertiser_id` (AR plus digits), `creative_id` (CR plus digits), `format` (TEXT/IMAGE/VIDEO/OTHER/UNKNOWN), `region` (two uppercase letters). A region-specific observation is not a complete advertising history.
- Gemini: source `GEMINI_RESPONSE`; data recorded JSON GenerateContent response (`candidates`, optional `usageMetadata`) or Interactions response (`steps`). Only aggregate metadata; no rendering search-suggestion HTML, no opening citation URLs, no model execution. No grounding data is not proof that searches were not billed.
- Data Manager: source `DATA_MANAGER_STATUS`; data exact keys `expected_destination_id`, `expected_record_count`, `response` (REST requestStatus response). Exactly one GOOGLE_ADS destination must match configured operating and login account plus expected destination ID. Linked partner access and removal operations are outside scope. PROCESSING is not success; terminal response requires record count. Counts include attempted records, not guaranteed successful matching. A status capture is not proof of consent, request identity or authenticated upload.

### Sources checked

- https://support.google.com/google-ads/editor/answer/38667
- https://support.google.com/google-ads/answer/148778
- https://developers.google.com/google-ads/api/docs/campaigns/create-campaigns
- https://developers.google.com/google-ads/api/docs/api-policy/developer-token (sunset 2026-09-09; project-based API access; no old token requirement reintroduced)
- https://developers.google.com/data-manager/api/reference/rest/v1/requestStatus/retrieve
- https://developers.google.com/data-manager/api/devguides/diagnostics
- https://ai.google.dev/gemini-api/docs/google-search
- https://developers.google.com/data-studio/integrate/linking-api
- https://docs.cloud.google.com/resource-manager/reference/rest/v3/projects/testIamPermissions

## RC4: separately gated provider validation

`prepare-provider-validation` and `validate-provider-request` accept `--config`, `--client`, `--operation` and a private `--parameters` JSON file. The second command additionally requires `--confirm-plan` equal to the prepared digest. Supported operations:

- `ads.mutation_paused`: `budget_id`, `name`, `nonpolitical` (must be true). Only an existing budget and a paused Search campaign validation; no actual creation.
- `datamanager.conversions`: `destination_id`, `records`. Each record has `transaction_id`, `gclid`, UTC `timestamp` (within the conservative local 90-day window), `currency`, integer `value_micros`, `event_source`, and `consent`. GCLID only; no other identifier or raw personal information accepted.
- `datamanager.audiences`: `destination_id`, `records`, `customer_match_terms_accepted` (must be true). Each record has `email_sha256` (64 hexadecimal characters, already normalized and hashed by the authorized owner) and `consent`.

Consent uses exact fields `adUserData` and `adPersonalization`, with documented consent enum values. Ad user data consent must be granted; audiences also require personalization consent. These fields and the terms attestation are owner declarations, not legal or provider proof. Payloads are account-bound, duplicate-checked, bounded, always `validateOnly: true` and not printed by the new CLI. Both the existing read-runtime release and separate validation-runtime release remain **false**. No live validation, credential lookup, uploads, or writes have occurred. Real validation can disclose data even when it does not mutate provider state; separate authorization and independent runtime release are required. Do not manually turn on flags to work around these gates.

The ordinary read transport now rejects mutating POST endpoints and non-read methods; every existing fixed report path has a synthetic regression test. The stop file is checked using directory-entry presence, including dangling links, and permission errors fail closed. The old read command now checks it again after response. Audit summaries recognize validation events without storing raw payloads. These are in-process checks, not an OS sandbox. Native AEA, Ad Preview, Transparency and Gemini execution are unchanged in this release.

Contract references (verified for this work):
- https://developers.google.com/data-manager/api/reference/rest/v1/events/ingest
- https://developers.google.com/data-manager/api/reference/rest/v1/audienceMembers/ingest
- https://developers.google.com/data-manager/api/reference/rest/v1/Destination
- https://developers.google.com/data-manager/api/reference/rest/v1/Consent
- https://developers.google.com/data-manager/api/reference/rest/v1/UserData

## Release decision: NO-GO

The central 129-item catalog has no item with *zero* implementation, but this is not complete functional coverage: seven newly added requirements are explicitly partial, two have limited candidate routes, and previous requirements may also be partial in scope. Ninety-one existing report collection operations plus three distinct status/permission reads are not 94 verified provider integrations. No verified exports. AEA native import, native Ad Preview and Transparency acquisition, Gemini request/cost control, actual Data Manager ingestion and signed approval/replay/runtime implementation for Ads mutation are still missing. RC4 has executable but unreleased provider-validation routes for the latter three; no real provider validation is claimed. Cloud IAM probe does not validate billing or Ads API access level; Looker report creation remains owner-operated. Earlier customer acceptance and the independent Codex audit are not established for this exact candidate. Fresh Windows/Linux CI on the actual GitHub commit, comprehensive independent secret review, isolated Windows identity, account OAuth/permissions, quotas and provider acceptance remain release gates. Do not merge main or change runtime flags before these are proven. Use the exact source manifest and retain the previous candidate for rollback.

## RC5: contract and release-boundary source audit

RC4 baseline: 88 source files matched the recorded SHA-256 manifest; 357 tests collected, 350 passed and seven Windows-only tests skipped in Linux. The RC5 source review found and corrected the following issues:

- The GA4 BigQueryLinks list response is `bigqueryLinks`, whereas the resource collection path is `bigQueryLinks`. Separate these names and reject a response using the wrong key. See https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties.bigQueryLinks/list and https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1alpha/properties.bigQueryLinks.
- Previously, the internal GET helper accepted a caller-supplied host and the lower HTTP primitive relied on the wrapper's checks. Both layers now enforce the same provider/method/path allowlist, structural target binding, no duplicate query fields (except repeated daily metrics), and no caller-supplied credential query fields. Fixed-plan reconstruction remains mandatory. An opaque Data Manager status request ID must still be reconciled with the destination in its response.
- Provider validation now uses an independent `marketingengine-validate/<client>/<provider>` WinVault namespace, not the read namespace. It remains disabled by both release flags. Only the bounded validation operation is accepted, with checks for the paused Search campaign budget scope or the single Data Manager operating account. This is an in-process guard, not a substitute for isolated identity, external signed approval, verified consent or a network egress policy.
- Ads and Data Manager validation responses have separate shapes. Ads accepts empty mutation results only; Data Manager accepts bounded documented field warnings, without emitting field descriptions, paths or ingestion IDs. Unexpected nonempty request IDs fail closed pending authenticated provider validation. See https://developers.google.com/google-ads/api/docs/concepts/api-structure and https://developers.google.com/data-manager/api/devguides/concepts/understand-errors. A successful validation cannot establish subsequent ingestion or actual mutation acceptance.

The regression suite verifies 106 structurally fixed read request variants (12 legacy, 81 fixed report, 10 parameterized and 3 additional status/permission routes) with mocked transport, not 106 independent provider integrations. The eight new tests exercise the corrected response key, pagination, unknown hosts/paths, cross-account requests, duplicate and credential query fields, separate credentials and direct low-level transport calls. All external socket connects and DNS resolution were blocked during the isolated Linux regression, with zero recorded external attempts. Seven Windows-only cases remain unexecuted. Search Console's arbitrary tie ordering and top-row limitations remain explicit: https://developers.google.com/webmaster-tools/v1/searchanalytics/query.

Release decision remains NO-GO. The earlier GitHub Codex reviews were for older commits, not this source tree. Windows CI, independent review, dedicated runtime and authenticated provider/native UI acceptance remain unverified. The seven partial requirements are not promoted to complete. No approval is issued, no real provider credential is acquired and no Google setting, account, budget or dataset is changed. No GitHub branch or main change in this audit round.
