# MarketingEngine master register v1 (candidate)

**Roadmap and acceptance contract only. No provider access or release.**

The canonical, machine-readable register is
[`contracts/marketing-master-register.v1.json`](../contracts/marketing-master-register.v1.json).
It preserves all 129 original catalog rows (IDs, routes, builders and data kinds)
from main commit `ef5d427b0d93b34425d01bb96d6724f2b1f96efa` and adds
140 cross-service requirements in 13 domains. Total: 269 requirements.
The existing executable catalog remains unchanged. These are requirement groups,
not 269 implemented or independently verified API operations.

## Scope

Internal agency operation, delegated customer accounts, one controller
(Webactueel Workflow), and one accountable specialist per deliverable.
No externally accessible API proxy. Zero additional recurring charges is a
design constraint, not an assertion that all Google functionality is free.
Existing hardware, subscriptions and advertising spend are separate.
Unknown-cost or paid routes, including any required paid security assessment,
are blocked unless explicitly and separately approved.

## Implementation order and exit gates

| Phase | Deliverable | Exit evidence |
|---|---|---|
| 1 | Platform, authorization, cost and source governance | Exact account inventory, scope/roles, policy and method matrix; approved free access path |
| 2 | Shared execution and safety | Read-only canaries; typed plans, validation, approvals, idempotency, rollback rehearsals and audit evidence |
| 3 | Ads | Supported campaign/resource CRUD; paused test-account rehearsal; explicit approval and readback for publication/removal |
| 4 | GA4, GTM and Search Console | Finish existing GA4 pilot; verified read paths; isolated administration/measurement tests and GTM version rollback |
| 5 | Business Profile, Merchant and Data Manager | Actual access/registration, service-specific consent, retention and test-account or scoped acceptance |
| 6 | Reporting, research, Workspace, YouTube and optional cloud capabilities | Quota-bounded scheduling, dashboards, verified alerts and data policy checks; paid/unknown routes remain blocked |

Each phase has **per-operation** release gates. A later phase cannot waive an
earlier gate; phases may overlap only in offline development. The original GA4
stop remains active; the zero-cost signer candidate is a separate branch and
does not constitute an accepted security migration.

## Required method-level matrix

Before writing an adapter, decompose each applicable requirement into resource
and verb rows. Required fields are defined in the register policy.
Record the exact official method/version (or native UI workflow), checked date,
availability, OAuth scopes, account role, project entitlement, quota and cost,
side effects, approval class, restore/compensation, positive and negative tests,
provider acceptance and release state. Do not guess fields or scopes.

Availability: SUPPORTED / CONDITIONAL / MANUAL_ONLY / UNSUPPORTED / UNKNOWN.
An unmapped or unknown method is blocked. A manual-only route is not an
automated API integration. Unsupported functionality is documented, not
silently counted as implemented. A resource family may support reading while
creation, publishing or removal is unavailable. Distinguish irreversible removal
from reversible pause/trash and test the actual recovery path.

Suggested evidence progression: UNMAPPED → METHOD_VERIFIED → OFFLINE_TESTED →
TEST_ACCOUNT_ACCEPTED (where applicable) → AUTHORIZED_PROVIDER_ACCEPTED →
OWNER_RELEASED. Each transition requires evidence and explicit applicability.
A real provider validation request may transfer customer data; it is not an
authorization to perform the mutation. No implicit global release.

## Primary source constraints

- [Ads access levels](https://developers.google.com/google-ads/api/docs/api-policy/access-levels):
  cloud-project access levels, Explorer restrictions (including planning and
  account linking), Standard permissible use, quota and actual entitlement.
- [Ads RMF](https://developers.google.com/google-ads/api/docs/api-policy/rmf):
  internal-only agency usage is exempt; reassess if the tool becomes externally
  accessible, especially under Standard access.
- [OAuth policies](https://developers.google.com/identity/protocols/oauth2/policies):
  applicable sensitive/restricted scopes require review; check verification and
  potential security-assessment costs before activation.
- [Ads Scripts limits](https://developers.google.com/google-ads/scripts/docs/limits)
  and [Apps Script quotas](https://developers.google.com/apps-script/guides/services/quotas):
  quotas and runtime cutoffs are not 24/7 guarantees.
- [GA4 Admin methods](https://developers.google.com/analytics/devguides/config/admin/v1/rest)
  and [GTM methods](https://developers.google.com/tag-platform/tag-manager/api/reference/rest):
  verify resource-specific methods, scopes, versions, side effects and readback.
- [Business Profile policy](https://developers.google.com/my-business/content/policies):
  prior specific express consent, direct owner verification request, no proxy,
  GoogleLocations restrictions, limited temporary caching and termination duties.
- [Merchant registration](https://developers.google.com/merchant/api/guides/quickstart/registration):
  production account, verified homepage, project linkage and developer registration.
- [YouTube developer policies](https://developers.google.com/youtube/terms/developer-policies):
  authorized channels, aggregation, retention, rights and quota restrictions.

Other URLs in the register are research starting points, not verified support
for every listed method. Check all current service documentation before
implementation and deployment. Platform rules override general architecture.

## Definition of done

For every applicable method: documented source and cost, exact account
authorization, supported operation, successful offline and appropriate actual
provider tests, safe failure/timeout behavior, correct readback, recorded rollback
or explicitly approved irreversibility, privacy controls, and owner acceptance.
For every excluded/blocked method: reason, evidence, safe alternative if any.
Preserve version history and require regression checks for changed APIs.
Do not count a plan, template, fixture, CI result or documentation as live proof.

## Validation

```sh
python -m unittest discover -s tests -p test_marketing_master_register.py -v
```

The offline tests compare the snapshot against the original executable catalog,
check unique IDs, fields and ownership, and ensure candidate declarations keep
live access blocked and the zero-cost policy intact. They are not a runtime
security enforcement layer. Do not change live flags or approval contracts to
satisfy these tests. Actual account rights, methods, pricing, integrations and
production QA remain unverified.

## API method-matrix candidate

The companion [method matrix](../contracts/marketing-method-matrix.v1.json)
maps all 269 requirements to 110 reusable route groups across 22 profiles.
There are 423 requirement-to-route links and 324 method/workflow work items
after expanding simple slash-separated method families.

Run from the reviewed repository checkout:

```sh
python -m scripts.marketing_master_status --summary
python -m scripts.marketing_master_status --requirement master.ads.activation
python -m scripts.marketing_master_status --worklist
python -m unittest discover -s tests -p test_marketing_method_matrix.py -v
```

This is a **candidate decomposition**, not an exhaustive API inventory or a
provider capability grant. A route may contain several verbs, different
versions, or a native workflow. Its scope list and risk label are planning
hints only. For each individual work item, resolve the exact method/version,
field mask, least-privilege scope, target, actual account role, entitlement,
quota and cost; split any remaining compound labels; verify positive and
negative tests, rollback, and provider readback before implementation and
release. Source observations refer to group-level method lists, not a
verification of every row. Existing legacy code coverage is read from the
original catalog; no legacy or new live capability is promoted.

The diagnostic checks the master Git blob, complete requirement coverage,
route links, mandatory evidence fields and fail-closed candidate declarations.
It runs without contacting providers, reading credentials or changing state.
It is not the runtime approval verifier. All candidate work items are blocked;
the existing GA4 owner pilot and independent authorization remain required.

## First executable offline Search candidate

`marketing_engine/ads_search_candidate.py` implements bounded, test-declared
offline request construction and redacted review receipts. It is not registered
with a provider transport. The synthetic signed-intent bridge below covers
three actions under the existing approval contract.

Actions:
- CREATE_PAUSED_SEARCH: one paused Search campaign, existing dedicated daily
  budget, manual CPC, paused groups/keywords/responsive search ads, explicit
  location criteria and negative keywords. No new budget. Manual Search
  language criteria are unsupported; the legacy language_ids input must be
  empty. Language matching is based on creative/landing-page language and
  user preferences. Existing incompatible signed bundles are not reusable.
- RENAME_PAUSED: one explicit name update; the non-shared budget name can
  follow the campaign.
- PAUSE: an enabled Search campaign status proposal.
- ENABLE_REVIEW: a paused campaign status proposal only, not publication.
  The child resources created by the bundle remain paused; enabling the parent
  is not a complete launch workflow.
- REMOVE_PAUSED_REVIEW: a paused campaign removal proposal only; Google also
  removes its non-shared budget. There is no automatic undo.

The exact client/customer/manager mapping, declared TEST environment, dedicated
budget baseline, integer micros, daily/monthly planning limits, nonpolitical
attestation and fixed operation set are checked locally. The budget limits
are not a hard spend cap. Baselines are owner-declared, not authenticated;
reference count alone cannot prove historical or complete budget dependencies.
All request bodies use validateOnly=true and partialFailure=false. No provider
validation, actual identity check, cryptographic authorization, replay
reservation or external change is performed. Real publication requires a
separate approval for each exact action and verified campaign/child readiness,
consent, budget, runtime, provider readback, reconciliation and recovery.

Run from the reviewed checkout with private files outside Git:

```sh
python -m marketing_engine.ads_search_candidate --config PRIVATE_CONFIG --client CLIENT --parameters PRIVATE_PARAMS --baseline PRIVATE_BASELINE
python -m unittest discover -s tests -p test_ads_search_candidate.py -v
```

Fixture shapes and conservative limits are defined by the module and synthetic
tests. The review prints only fingerprints, counts and explicit blocked
statuses. Do not put real customer inputs or receipts in this public repository.

Official v26 references used for the design:
- [Bulk mutations](https://developers.google.com/google-ads/api/docs/mutating/bulk-mutate):
  temporary resource names, operation order, atomicity and validation-only.
- [CampaignOperation](https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignOperation):
  create/update/remove and explicit update mask.
- [CampaignBudget](https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignBudget):
  daily amount, budget type, shared-budget status/name side effects and
  reference count.
- [Campaign budget restrictions](https://developers.google.com/google-ads/api/docs/campaigns/budgets/restrictions-errors):
  shared-budget and removal constraints.

Progress: offline implementation candidate for a subset of master.ads.search,
master.ads.activation and related lifecycle/targeting requirements. The
master matrix intentionally does not promote any method to individually verified
or released. Other campaign types, child-resource lifecycle changes, full
approval integration and actual test-account validation remain open.

## Search approval and replay candidate

`marketing_engine/ads_search_approval.py` reconstructs a private canonical
intent for the complete paused Search bundle and campaign-status proposals.
The existing Ed25519 verification primitive is reused without a new signing
service, key provisioning or production approval. The exact request, config,
baseline, action, customer, target, amount, currency, limits, and TEST
environment are bound to the external v1.0 envelope; the old single-campaign
payload and new bundle payload cannot be interchanged.

Supported envelope actions: CREATE_PAUSED_SEARCH -> CREATE_PAUSED,
PAUSE -> PAUSE, ENABLE_REVIEW -> ACTIVATE. The latter is only an
activation intent; child readiness and separate provider/release acceptance
are still required. RENAME_PAUSED and REMOVE_PAUSED_REVIEW are deliberately
rejected because the authoritative v1.0 schema lacks corresponding actions.
Do not widen the schema or reuse an unrelated action type to bypass this.
The stricter signed-envelope budget maximum is enforced.

The fixture integration checks signature, actor/role, issuer, expiry, exact
payload and atomic one-time approval/nonce reservation using the existing
private replay database component. Fixture trust inputs and TEST account
identity are not authenticated. There is no live approval issuance,
validation request, mutation executor, real identity readback or replay
recovery authorization. Provider transports and the existing stop remain
unchanged. This is a test-only component, not operational approval.

```sh
python -m unittest discover -s tests -p test_ads_search_approval.py -v
python -m scripts.crypto_acceptance
```

All seven Search approval tests are required in the pinned cryptographic
acceptance suite; skipped crypto cases fail that suite. Production remains
blocked. A future runtime must independently verify the actual account,
identity, owner authority, pinned trusted key, live baseline, quotas and cost,
provider validation, one-time reservation, exact write, reconciliation and
readback. The existing GA4 security pilot and its separate candidate remain
unchanged.


## Retail and visual campaign candidates

Additional offline request builders:
- `marketing_engine/ads_retail_candidate.py`: standard Shopping with
  manual CPC and a product ad; feed-only retail Performance Max with
  an asset group and included listing group. One declared linked merchant,
  one explicitly selected feed label, and acknowledged whole eligible-feed
  scope. No custom PMax assets or local inventory.
- `marketing_engine/ads_visual_candidate.py`: one responsive Display ad
  with explicit placement targeting and manual CPC; one Demand Gen static
  multi-asset image ad limited to the Discover channel with an existing
  declared eligible Audience. No new image uploads, budget creation or
  general video implementation. App and non-retail PMax use the separate candidate below.

All four candidates require a declared TEST account, an existing dedicated
daily budget, an exact client/customer mapping and nonpolitical declaration.
Campaigns, groups and ads are paused; eligible criteria may be enabled within
the paused hierarchy. Creative and audience metadata, merchant linking,
inventory, placements, account rights and conversion measurement are
owner-declared and unverified. For Demand Gen, the local comparison against
the declared currency floor is not proof of Google's actual current minimum.
Obtain the real v26 currency_constant.demand_gen_info.minimum_budget_per_day_micros
value and verify budget/goal compatibility before any future provider validation.
A synthetic fixture value is not a real currency minimum.

References checked during design:
- [Demand Gen campaign creation](https://developers.google.com/google-ads/api/docs/demand-gen/create-campaign)
- [v26 Demand Gen creative](https://developers.google.com/google-ads/api/reference/rpc/v26/DemandGenMultiAssetAdInfo)
- [v26 responsive Display creative](https://developers.google.com/google-ads/api/reference/rpc/v26/ResponsiveDisplayAdInfo)
- [Audience configuration](https://developers.google.com/google-ads/api/docs/remarketing/audiences)
- [Targeting and observation settings](https://developers.google.com/google-ads/api/docs/targeting/targeting-settings)
- [Budget restrictions](https://developers.google.com/google-ads/api/docs/campaigns/budgets/restrictions-errors)

Run the synthetic tests:
```sh
python -m unittest discover -s tests -p test_ads_retail_candidate.py -v
python -m unittest discover -s tests -p test_ads_visual_candidate.py -v
```

All bodies remain validateOnly=true with partialFailure=false; the new
operations are not in the live or validation transport allowlists. The
existing Search approval bridge must not be used to approve these different
payloads. Before introducing a signed-intent bridge, verify individual
channel-specific API support and dependencies, exact budget and targeting,
creative rights and readiness, real test-account identity, provider validation,
approval, replay protection and readback. The matrix remains a candidate
inventory, not an accepted production capability list. No Google account
change or paid service activation is authorized by this implementation.

## App install and standard non-retail Performance Max candidates

`marketing_engine/ads_app_pmax_candidate.py` adds two bounded TEST-only
builders, using the existing account/budget and text/image checks:

- APP_INSTALL: Android Google Play package or numeric Apple App Store ID,
  an owner-declared published app and matching same-customer DOWNLOAD
  conversion action, target CPI using targetCpa, explicit location/language
  criteria, one ad group and one App ad with inline text assets. The campaign
  and ad group are paused; the App ad is enabled because App ads cannot
  subsequently be paused or removed individually. Pause the parent group.
  No engagement, pre-registration, in-app action/value bidding, user-list
  targeting, image/video uploads or unsupported subtype is accepted.
- STANDARD_PMAX: non-retail lead or purchase goal, a declared existing
  account-default primary goal set, maximizeConversions, explicit geographic
  and language targeting, one paused asset group and one approved same-origin
  final URL. Create text assets with unique temporary IDs, link BUSINESS_NAME
  and LOGO at campaign level, and link minimum HEADLINE, LONG_HEADLINE,
  DESCRIPTION, MARKETING_IMAGE and SQUARE_MARKETING_IMAGE assets at group
  level in the same atomic bulk request. Require at least one short
  description and existing approved image declarations. No shopping feed,
  product listing groups, conversion-goal mutations, asset uploads or new
  budget. The declared goal set does not set or prove actual campaign goals.

PMax URL expansion compatibility: v22 removed `url_expansion_opt_out`.
Retail and standard builders now use
`FINAL_URL_EXPANSION_TEXT_ASSET_AUTOMATION: OPTED_OUT` instead. The standard
builder also requests opting out of other documented campaign asset
automations. This is not proof that all automated asset creation is disabled;
Google may generate additional video/other assets. Actual settings and
creative behavior require native readback. App creatives may also use store
assets. Explicit owner declarations acknowledge these limitations.

Primary design references:
- https://developers.google.com/google-ads/api/docs/app-campaigns/create-campaign
- https://developers.google.com/google-ads/api/docs/app-campaigns/create-ad-group
- https://developers.google.com/google-ads/api/reference/rpc/v26/AppAdInfo
- https://developers.google.com/google-ads/api/performance-max/standard
- https://developers.google.com/google-ads/api/performance-max/asset-requirements
- https://developers.google.com/google-ads/api/performance-max/structure-requests
- https://developers.google.com/google-ads/api/performance-max/create-campaign
- https://developers.google.com/google-ads/api/performance-max/optimizations
- https://developers.google.com/google-ads/api/docs/assets/asset-automation-settings
- https://developers.google.com/google-ads/api/diff-tool/v22/versus-v21/diffs/resources/campaign

```sh
python -m marketing_engine.ads_app_pmax_candidate --config PRIVATE_CONFIG --client CLIENT --parameters PRIVATE_PARAMS --baseline PRIVATE_BASELINE
python -m unittest discover -s tests -p test_ads_app_pmax_candidate.py -v
```

This remains offline request construction. No provider validation, authenticated
account/goal/asset proof, signed owner approval for these new payloads, actual
execution, monitoring or readback. Both candidate actions remain excluded from
all provider transport allowlists. Do not equate offline fixture results with
API schema or provider compatibility. The master register and runtime stop
remain unchanged.


## Shared campaign creation approval candidate

`marketing_engine/ads_campaign_approval.py` is the fixed-dispatch, offline
approval entry point for the seven supported campaign-builder variants:
Search, standard Shopping, feed-only retail PMax, standard Display,
Discover-image Demand Gen, App install (Android/iOS), and standard PMax.
Search keeps its existing exact signed payload and supported lifecycle
actions; the six new builder variants support CREATE_PAUSED intents only.

The existing Ed25519 v1.0 envelope and replay database are reused. No new
signer, key or provider credential is provisioned. The new payload domain
binds the exact client, account, budget, TEST environment, configuration,
baseline, declared parameters (including non-transmitted asset metadata),
merchant declaration when applicable, and hypothetical mutation request.
Validation-only and partial-failure flags, a single paused campaign, an
existing dedicated budget, fixed create-operation families and paused
parent groups are checked again before constructing the signed candidate.
App install ads are enabled only inside the paused campaign/group hierarchy.
The builder is never chosen from an arbitrary module, callback, request
body, URL or method supplied by a caller.

The signature and one-time reservation tests cover each builder, both app
stores, changed declarations, cross-type/cross-account substitution,
unsupported types, budget limits, invalid signatures, expired or untrusted
approval and replay across the old Search and new shared approval routes.
All seven test methods are mandatory in the pinned cryptographic suite.

```sh
python -m unittest discover -s tests -p test_ads_campaign_approval.py -v
python -m scripts.crypto_acceptance
```

Synthetic trust inputs, declarations and baseline are not authenticated;
actual account/role/eligibility, exact Google validation, budget authority,
independent owner approval issuance, isolated runtime, real replay
reservation, actual write and reconciliation remain release requirements.
The private hypothetical mutation is never sent by this module. There is
no general campaign-activation or removal authority. Rename and removal
still lack v1.0 approval actions; Video creation and unsupported campaign
subtypes are not covered. Google Ads bulk mutations are documented at
https://developers.google.com/google-ads/api/docs/mutating/bulk-mutate .
The master method matrix is not promoted by this change.


## Parent campaign lifecycle candidate

`marketing_engine/ads_campaign_lifecycle.py` reuses the bounded existing
campaign baseline and lifecycle builder for Search, standard Shopping, retail
PMax, standard PMax, Display, Discover-image Demand Gen and App install.
It targets one existing parent campaign, with an owner-declared TEST baseline,
one dedicated daily budget, no active experiment or declared dependent
campaigns, exact client/account/manager and campaign-channel matching, and a
declared snapshot fingerprint. The variant and dependency observation is
owner-declared, not an independently verified subtype or account inventory.

Four separate proposal actions:
- CAMPAIGN_PAUSE: ENABLED -> PAUSED; status-only update mask.
- CAMPAIGN_RESUME_REVIEW: PAUSED -> ENABLED; requires declared eligible
  creatives, at least one enabled child group, policy, conversion, destination,
  targeting, budget/schedule review, and QA manifest fingerprint. No child
  resources are automatically activated. Serving and spend may start.
- CAMPAIGN_RENAME_REVIEW: paused only; name-only update mask; explicitly
  acknowledge that the dedicated budget name can change with the campaign.
- CAMPAIGN_REMOVE_REVIEW: paused only; one remove operation, explicitly
  acknowledge non-shared budget removal, irreversibility, dependency review
  and a backup manifest fingerprint. A backup does not restore the same
  resource identity, historical state or budget.

Existing shared/dedicated budget rules remain conservative; no budget amount,
bid, goal, targeting, child resource or experiment mutation is added.
All provider request candidates have validateOnly=true, partialFailure=false.
No new operation is registered with any transport. There is no emergency
pause guarantee, actual provider validation or mutation dispatch.

The shared approval entry point dispatches the new actions explicitly.
PAUSE and ACTIVATE reuse the existing external v1.0 contract, binding the
exact request, action, variant, baseline, declarations, config and budget.
Rename/remove remain review-only, because the authoritative approval schema
lacks these action types. The legacy Search payload format remains unchanged;
its removal risk disclosure is corrected. All seven lifecycle test methods
are mandatory in the pinned cryptographic suite. Synthetic fixture
signatures and replay reservations are not operational approval.

Official sources reviewed for this implementation:
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/MutateCampaignsRequest
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignStatusEnum.CampaignStatus
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignExperimentTypeEnum.CampaignExperimentType
- https://developers.google.com/google-ads/api/docs/campaigns/budgets/remove-budgets
- https://developers.google.com/google-ads/api/fields/v26/campaign_budget
- https://developers.google.com/google-ads/api/docs/app-campaigns/overview

```sh
python -m marketing_engine.ads_campaign_lifecycle --config PRIVATE_CONFIG --client CLIENT --parameters PRIVATE_PARAMS --baseline PRIVATE_BASELINE
python -m unittest discover -s tests -p test_ads_campaign_lifecycle.py -v
python -m scripts.crypto_acceptance
```

Real account identity, provider state, actual cost and quota, current child
resource eligibility, complete dependencies, authenticated pre-state and
owner approval, replay isolation, validation, actual execution and readback
are still required. The master matrix and release flags are not promoted.


## Existing Search campaign edit candidate

`marketing_engine/ads_search_edit_candidate.py` adds thirteen strictly
single-operation offline proposals against one owner-declared paused TEST
Search campaign, one dedicated daily budget and a declared complete snapshot.
No new Google transport, approval action or production release is added.

| Group | Actions |
|---|---|
| Positive keywords | Add paused exact/phrase keyword; pause; resume review; remove paused keyword review |
| Campaign negatives | Add or remove exact/phrase negative keyword |
| Location targeting | Add positive/negative criterion or remove reviewed criterion; never remove the last declared positive target |
| Assets | Link existing same-account SITELINK/CALLOUT or unlink advertiser-created link; never delete underlying asset |
| Manual CPC | Change one Search ad group's CPC within declared budget |
| Standard bidding | Propose MANUAL_CPC to MAXIMIZE_CONVERSIONS with explicit nested target CPA, declared conversion QA and spend/learning acknowledgment |
| Budget | Propose one existing dedicated daily budget amount change, within declared daily/monthly planning limits and declared minimum |

Each plan checks the exact resource and parent, rejects extra fields,
non-TEST scope, enabled parent campaign, experiments, unknown dependencies,
shared/aligned budgets, unsupported strategies or actions, and invalid/no-op
state transitions as applicable. A declared inventory, conflict review,
asset rights and eligibility or QA fingerprint is NOT verified evidence.
Read actual account/parent/child state and dependencies before future
provider validation. Budget proposals never enforce actual spend, provider
minimums or remaining monthly exposure; a real budget change requires
separate specific authority. No broad-match expansion, shared lists,
creative edits/uploads, arbitrary bid strategies, shared budgets, or
non-Search editing is included in this increment.

Current Search-language compatibility correction: Google's Search campaign
documentation and targeting matrix explicitly reject creation/update of
manual language criteria. The existing Search builder now rejects nonempty
language_ids rather than silently dropping a requested targeting option;
synthetic tests require no language operation. Other supported channel
language settings remain unchanged. No earlier signed Search bundle may be
treated as valid for the changed request.

Official references:
- https://developers.google.com/google-ads/api/docs/campaigns/search-campaigns/getting-started
- https://developers.google.com/google-ads/api/docs/targeting/criteria
- https://developers.google.com/google-ads/api/reference/rpc/v26/AdGroupCriterionOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignCriterionOperation
- https://developers.google.com/google-ads/api/docs/assets/overview
- https://developers.google.com/google-ads/api/fields/v26/campaign_asset
- https://developers.google.com/google-ads/api/docs/campaigns/bidding/assign-strategies
- https://developers.google.com/google-ads/api/docs/campaigns/bidding/strategy-types
- https://developers.google.com/google-ads/api/reference/rpc/v26/MaximizeConversions
- https://developers.google.com/google-ads/api/docs/client-libs/java/field-masks
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignBudgetOperation
- https://developers.google.com/google-ads/api/fields/v26/campaign_budget

```sh
python -m marketing_engine.ads_search_edit_candidate --config PRIVATE_CONFIG --client CLIENT --parameters PRIVATE_PARAMS --baseline PRIVATE_BASELINE
python -m unittest discover -s tests -p test_ads_search_edit_candidate.py -v
```

Eight synthetic test methods cover all thirteen candidate actions, exact
masks, ownership, budget/targeting guards, redaction, declaration binding,
and rejection by the existing approval and both transport entry points.
The v1.0 approval contract has no actions for these edits. All edit proposals
remain review-only; no signed approval issuance, provider validation, actual
account acceptance, writes or release. The master matrix remains a candidate
inventory. No customer data, live snapshots or receipts belong in this repo.


## Cross-channel child-resource edit candidate

`marketing_engine/ads_cross_channel_edit_candidate.py` extends existing
Search edit proposals without broadening the provider transport or the
external v1.0 approval contract.

| Variant | Group status/removal | Individual ad status/removal | Mutable text proposal | Daily budget proposal |
|---|---|---|---|---|
| Search | AdGroup | AdGroupAd | RSA | Yes |
| Standard Shopping | AdGroup | AdGroupAd | Not included | Yes |
| Retail PMax | AssetGroup | Not applicable | Not included | Yes |
| Standard PMax | AssetGroup | Not applicable | Not included | Yes |
| Display | AdGroup | AdGroupAd | Not included | Yes |
| Discover-image Demand Gen | AdGroup | AdGroupAd | Not included | Yes |
| App install | AdGroup | Unsupported | App ad | Yes |

All entries are offline candidates, not verified account or API execution.
The module checks one declared paused TEST parent, channel, variant, exact
customer and manager scope, existing dedicated daily budget, declared complete
inventory, absence of experiments and dependent campaigns, and bounded
resource IDs. For removal it requires a paused resource, reviewed dependencies,
at least one declared remaining sibling, irreversibility acknowledgment and a
backup manifest fingerprint. None of these declarations is authenticated.
A remaining sibling does not prove eligibility or complete dependency coverage.

Group operations use AdGroup for Search, Shopping, Display, Demand Gen and App;
PMax uses AssetGroup. Status or removal of a conventional individual ad uses
AdGroupAd, whereas RSA/App text content uses AdOperation for the underlying
Ad resource. App ads cannot individually be paused or removed after creation;
pause their parent AdGroup instead. RSA and App text edits replace only
the headline/description lists using explicit field masks; pinned or dynamic
text is excluded, and one declared association, paused group and claims
review are required. RSA must also be paused. Other ad formats, image or video
replacement, asset uploads, PMax asset-link editing, arbitrary URL/field edits,
cross-channel targeting and shared budgets are not included.

Dedicated daily budget proposals reuse existing limit checks for all seven
variants. Demand Gen additionally requires a declared v26 currency-constant
minimum and evidence fingerprint; no numeric minimum in a fixture is real
provider evidence. Other types also require a declared applicable minimum.
Actual current budget, provider minimum, past spend and remaining monthly
exposure remain unverified. No budget increase or decrease is executed.

Official references used in this increment:
- https://developers.google.com/google-ads/api/docs/responsive-search-ads/mutate-ads
- https://developers.google.com/google-ads/api/docs/app-campaigns/create-ad-group
- https://developers.google.com/google-ads/api/reference/rpc/v26/AdGroupAdOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/AdGroupOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/AssetGroupOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/MutateOperation
- https://developers.google.com/google-ads/api/docs/campaigns/budgets/restrictions-errors

```sh
python -m marketing_engine.ads_cross_channel_edit_candidate --config PRIVATE_CONFIG --client CLIENT --parameters PRIVATE_PARAMS --baseline PRIVATE_BASELINE
python -m unittest discover -s tests -p test_ads_cross_channel_edit_candidate.py -v
```

Seven synthetic test methods cover exact requests for supported variants,
resource and state guards, unsupported App/PMax ad lifecycle, content field
masks, declared minimums, removal impact, redaction, and rejection by both
existing transport paths and shared approval. Every generated request is
validateOnly=true and partialFailure=false. The module prints only redacted
review fingerprints and blocked statuses. No corresponding v1.0 approval
action is added. Existing release flags and master-register acceptance remain
unchanged; real provider validation and explicit authority are mandatory.


## Targeting, assets, conversion goals and optimization review

Two additional offline modules reuse the existing narrow campaign/child scope
checks. No credential lookup, Google call, new budget or account-wide goal
mutation is added.

`marketing_engine/ads_target_asset_goal_candidate.py` includes eleven
review-only actions:

| Scope | Candidate actions |
|---|---|
| Upgraded-targeting Demand Gen | Add/remove group-level location or language criteria; do not remove the last declared positive criterion; no negative language |
| Retail and standard PMax | Add/remove search-theme signal; no hard keyword targeting; local conservative 25-theme/40-character ceiling |
| Standard PMax | Link/unlink existing optional portrait image (4:5, at least 480 x 600, bounded file size, at most 20); never remove required assets or underlying asset |
| Search | Link/unlink existing group-level sitelinks and callouts |
| Search, Shopping, retail/standard PMax | Review a complete set of existing campaign goals; atomic diff of biddable flags only |

All proposals require a paused TEST parent and, for child edits, a paused
group, an owner-declared complete inventory, exact target, dedicated budget,
no active experiment or dependent campaign, and applicable impact/eligibility
declarations. Do not assume these declarations are authenticated. PMax
feed-only retail groups are excluded from the optional portrait operation:
adding custom assets to a feed-only group may require the complete minimum
creative set. Search themes are guidance signals, not reach restrictions.
The local theme limits intentionally do not claim the full provider maxima.

Conversion-goal changes use only the existing CampaignConversionGoal
resources and biddable field masks. The declared conversion customer must
match the operating customer, and custom goals are excluded. The complete
declared goal list must retain at least one supported selected category/origin
pair with an enabled primary action. The selected-goal allowlist is narrower
than the full Google matrix. The operator must acknowledge that campaign
goals cease inheriting account defaults and that bidding can change.
No creation/deletion of generated goals, custom goals, cross-account
conversion actions, account-level changes or App selective optimization.
Validate actual primary actions, provider restrictions and the complete
goal set before a real request; a claimed inventory is not evidence.

`marketing_engine/ads_optimization_review.py` is a deterministic offline
analysis function. It accepts a separately prepared, owner-declared
campaign aggregate and explicit policy thresholds, not raw provider
responses. It compares consecutive equal-duration periods, checks declared
snapshot age and lag (account-local dates), metric basis (interaction-date
primary conversions), tracking, goal/attribution comparability and learning.
Conversion counts use millionths; costs and values use integer micros,
ROAS and CTR thresholds use basis points. Unsupported negative metrics,
missing data, invalid dates, invalid thresholds and malformed inputs are
rejected, not imputed as zero. The review can flag:

- Spend without primary conversions, insufficient sample, CPA above
  declared target, ROAS below declared target when value is reviewed.
- Declining primary conversions and Search CTR below a declared threshold.
- Tracking/data quality uncertainty, recent changes/learning, policy issues
  and declared budget limitations.
- Google recommendation types classified for fresh manual review (budget,
  bids, targeting, assets or other); never apply/dismiss/subscribe.

The output consists of redacted findings and hashes; thresholds must be
chosen for each business goal. These are heuristic review flags, not
causal conclusions, statistically validated forecasts or spend limits.
Actual provider provenance, currency, date freshness, attribution,
measurement and completeness require external verification. No scheduler,
GAQL aggregation adapter, authenticated source, approval contract extension
or live optimization executor is included. The caller must normalize
metrics to the exact declared schema; report/export ingestion and end-to-end
acceptance are separate work.

Primary references:
- https://developers.google.com/google-ads/api/docs/targeting/criteria
- https://developers.google.com/google-ads/api/reference/rpc/v26/Campaign.DemandGenCampaignSettings
- https://developers.google.com/google-ads/api/reference/rpc/v26/AssetGroupSignalOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/SearchThemeInfo
- https://developers.google.com/google-ads/api/performance-max/asset-requirements
- https://developers.google.com/google-ads/api/performance-max/assets
- https://developers.google.com/google-ads/api/reference/rpc/v26/AdGroupAssetOperation
- https://developers.google.com/google-ads/api/reference/rpc/v26/AssetGroupAssetOperation
- https://developers.google.com/google-ads/api/docs/conversions/goals/campaign-goals
- https://developers.google.com/google-ads/api/docs/conversions/goals/overview
- https://developers.google.com/google-ads/api/reference/rpc/v26/CampaignConversionGoal
- https://developers.google.com/google-ads/api/reference/rpc/v26/MutateOperation
- https://developers.google.com/google-ads/api/docs/conversions/reporting
- https://developers.google.com/google-ads/api/docs/recommendations

```sh
python -m marketing_engine.ads_target_asset_goal_candidate --config PRIVATE_CONFIG --client CLIENT --parameters PRIVATE_PARAMS --baseline PRIVATE_BASELINE
python -m marketing_engine.ads_optimization_review --config PRIVATE_CONFIG --client CLIENT --report PRIVATE_REPORT --policy PRIVATE_POLICY
python -m unittest discover -s tests -p test_ads_target_asset_goal_candidate.py -v
python -m unittest discover -s tests -p test_ads_optimization_review.py -v
```

Sixteen new test methods cover request shapes, scope, goal and asset
restrictions, exact ratios/thresholds, data-quality blocks, redaction and
the absence of authorization/network dispatch. The earlier master matrix
remains a candidate inventory. No provider validation or production
release is granted; both transport release flags remain false.


## Recorded Ads reports and daily optimization overview

The existing `marketing_engine/ads_optimization_pipeline.py` joins explicitly
selected recorded current and previous campaign reports, account settings and
campaign settings through the existing fixed report assemblers. The review
is limited to one client/account and at most 100 selected campaigns. It
checks account/campaign scope, equal adjacent periods, declared measurement
QA, metric availability and account-local snapshot dates. Source captures,
measurement manifests and local review receipts remain unauthenticated.
Missing report rows are not zero activity; absent conversion value is not
zero revenue or verified ROAS.

The daily command records a create-only receipt per UTC day in an explicitly
selected private directory outside the checkout. The status command observes
current and previous slots, checks the receipt binding, and flags missing
slots or required review. This is not a running scheduler, authenticated
heartbeat, provider ingestion or alert delivery. No automatic application,
mutation, budget change or provider transport is included.

```sh
python -m marketing_engine.ads_optimization_pipeline run --config PRIVATE_CONFIG --client CLIENT --directory PRIVATE_DIRECTORY --bundle PRIVATE_BUNDLE
python -m marketing_engine.ads_optimization_pipeline status --config PRIVATE_CONFIG --client CLIENT --directory PRIVATE_DIRECTORY
python -m unittest discover -s tests -p test_ads_optimization_pipeline.py -v
```

The new nine synthetic test methods exercise actual fixed report assembly,
priority ordering, unavailable rows/metrics, conversion rounding, measurement
failure, scope tampering, private create-only daily receipts, duplicate runs,
missing slots, receipt integrity and UTC rollover. Test success, if confirmed
by CI, establishes only offline behavior. A real collection pipeline,
authenticated account/measurement provenance, deployment of a separately
authorized scheduler, monitoring delivery, and provider/release acceptance
remain open.


## Daily capture handoff and local notification preparation

The fixed recorded-input route is now connected end to end:
`report_collect._collect_with_capture` -> `ads_daily_handoff.prepare_inbox` ->
`ads_daily_job.run` -> `ads_daily_job.observe` ->
`ads_daily_handoff.prepare_notice`. Existing collector callers still receive
their original two-value return; no transport allowlist or permission changed.

The handoff replays only the four exact, request-bound recorded reports,
validates them using the existing collectors/assemblers, retains decimal metric
precision (Decimal values serialize as exact decimal strings), and publishes
four capture files followed by the manifest in a new empty private inbox.
It rejects mismatched/missing/extra pages, changed scope, unsafe local state,
and overlapping paths. Publication is create-only, not a multi-file atomic
transaction: if interrupted, retain the incomplete inbox for review and use
a separately approved fresh empty inbox. Do not delete or overwrite evidence
to force a successful run.

The notification preparer accepts only the fixed local issue codes and
current UTC notice with consistent digest and blocked-state declarations.
It emits static Dutch notification text without account identifiers,
campaign values, paths, customer details or recipient. It does not create a
mailbox draft, send a message or authorize delivery. A hash is not proof of
the notice's origin. Sender identity, exact authorized recipient, delivery
policy, deduplication, transport and independently observed delivery remain
separate gates.

```sh
python -m marketing_engine.ads_daily_handoff prepare --config PRIVATE_CONFIG --client CLIENT --source PRIVATE_RECORDED_BUNDLE --inbox NEW_PRIVATE_EMPTY_INBOX
python -m marketing_engine.ads_daily_handoff notice --file PRIVATE_NOTICE_JSON
python -m unittest discover -s tests -p test_ads_daily_handoff.py -v
```

This candidate integrates recorded inputs only, not live Google collection.
The installed synthetic 15-minute Windows monitoring pilot is a separate
workflow pinned to its reviewed commit. Do not update that checkout or
alter its tasks in place. Deployment of the new daily review schedule,
actual authorized collection, and off-host notification delivery remain open.
No provider cost, credential provisioning or production release is authorized.

## Additional zero-cost action candidates

See [zero-cost additions](zero-cost-additions.md) and [the additive action register](../contracts/zero-cost-additions.v1.json). Three offline URL builders and 37 blocked external actions; this supplement does not grant provider rights, add a live route, alter billing or replace the pinned master matrix.
