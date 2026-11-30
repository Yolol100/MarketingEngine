# RC6: offline handoffs (NO-GO for production)

These five commands add offline preparation and owner-declared receipt checks to the seven partial routes. They never open a browser, retrieve credentials or send an HTTP request. The seven requirements remain partial. Main is the code baseline, not authorization to activate a runtime. Keep both transport release flags false and the owner STOP_ALL_READS.flag intact.

All examples use private `--config <config.json> --client <slug> --parameters <params.json>`; files must stay outside the source repository. JSON results contain hashes and aggregate counts rather than prompt, personal identifiers, raw payload or observations. Hash binding is not a signature or proof of provider identity.

## Native Google tools

`prepare-native-handoff --operation <operation>` creates a plan digest. `review-native-handoff --operation <operation> --capture <capture.json>` checks the same parameters and the owner-declared capture against the plan. For AEA both commands also require `--archive <file.aea>` and check the actual archive bytes. Parameter objects have these exact fields:

| Operation | Parameter object | Capture `data` object |
| --- | --- | --- |
| `ads.editor_aea` | `archive_sha256`, `scope` (FULL_ACCOUNT or SELECTED_SCOPE), `isolated_test_editor: true`, `no_post: true` | `archive_sha256`, `import_result` (IMPORTED, FAILED or NOT_RUN), `posted: false`, `isolated_test_editor: true`, `before_backup_sha256` |
| `ads.ad_preview` | `requests`: nonempty list of unique `query`, `location`, `language`, `device` objects | `observations`: same set of requests plus `result` (SHOWING, NOT_SHOWING or UNKNOWN), `diagnostic` (string or null) |
| `ads.transparency` | `advertiser_id` (AR plus digits), `region` (two uppercase letters), `maximum_observations` (1-1000) | `search_completed: true`, `observations`: list of `advertiser_id`, `creative_id`, `format`, `region` objects |

Capture envelope exact fields: `schema_version: 1`, `client`, `target` (configured Ads customer ID), `plan_sha256`, `source: GOOGLE_UI_MANUAL`, `data`. `source` and isolation/no-post attestations are not authenticated. AEA input bytes are verified, not archive format, native import, before-backup bytes or posting status. Only rehearse in a separately approved isolated test Editor, never import into an existing production profile or post changes. Ad Preview uses the official tool, not ordinary live Google searches; results are simulations. Transparency captures are bounded, not a full history or spend measurement. No undocumented RPCs or scraping. Google documents regional data access for EEA ads; that access is not a worldwide public search API and no credentials or regional dataset schema are verified here.

Official references: https://support.google.com/google-ads/editor/answer/38658 ; https://support.google.com/google-ads/answer/148778 ; https://adstransparency.google.com/ ; https://support.google.com/adspolicy/answer/13733850 .

## Gemini

`prepare-gemini-request` requires a configured `google_cloud_project_id`. Parameters: `prompt` (single line, public data only, at most 8000 characters), `public_data_only: true`, `max_output_tokens` (1-8192), `assumed_input_tokens` (1-1000000), `assumed_search_queries` (1-100), `budget_micros` (USD), and `pricing` with `as_of` (UTC YYYY-MM-DD no older than seven days), `input_per_million_micros`, `output_per_million_micros`, `search_per_query_micros` (positive USD micros). Owner must verify current standard-tier tariff; no automatic pricing authority or free allowance. The scenario rounds each estimated cost component up and blocks an over-budget scenario. It is NOT a hard spend cap: token and search usage may differ from estimates. Fixed Interactions REST request model gemini-3.6-flash, Google Search only, store=false, stream=false, low thinking and explicit output-token limit. No send command or API key is accepted. The plan digest binds the configured project, model, body and assumptions.

`review-gemini-usage --capture <capture.json>` accepts the same capture envelope with `target` equal to the configured project and `source: GEMINI_RESPONSE`, `data` equal to a recorded Interactions response with matching model, status completed or incomplete, steps, and numeric usage fields `total_input_tokens`, `total_output_tokens`, `total_thought_tokens`. It compares recorded token/query counts against the original budget scenario and output limit; costs are estimates using the owner's tariff, not a billing receipt. A missing count blocks rather than being treated as zero. Unauthenticated captures, even completed ones, cannot prove request identity, billable query count, model output quality or actual charge. Neither plan nor review executes a Gemini request.

Official references: https://ai.google.dev/gemini-api/docs/google-search ; https://ai.google.dev/gemini-api/docs/thinking ; https://ai.google.dev/gemini-api/docs/pricing ; https://ai.google.dev/gemini-api/docs/models .

## Provider mutation intent

`prepare-provider-intent --operation <ads.mutation_paused|datamanager.conversions|datamanager.audiences>` uses the existing provider validation parameter schema. It computes separate fingerprints of the proposed non-validation body and existing validateOnly plan; no raw body is exported or sent. These are correlation hashes, not approval envelopes. The existing Ads operator approval contract and independent Ed25519 issuer, exact budget/account/actor and actual provider validation remain required; Data Manager requires separately verified consent, ingestion authority and destination policy. No signer, durable replay store or real write executor is implemented. The only existing provider validation transport still rejects non-validateOnly requests and both release flags remain false. Any future execution requires a separate release, independent verification and readback; never lift flags to bypass it.
