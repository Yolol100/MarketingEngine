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
