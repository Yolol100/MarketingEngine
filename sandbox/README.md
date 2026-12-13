# Webactueel Google Sandbox 0.1.0

A separate Linux/amd64 QA container for the existing MarketingEngine. It uses only synthetic data and loopback HTTP/gRPC. No production authorization, credentials, client data, budgets, published ports, Google provider requests, or proxy routes. Build-time access is limited to public package/release downloads.

## Run

From the repository root, build the normal development image with `./build.sh`, then:

```sh
podman build --pull=missing -f sandbox/Containerfile -t localhost/webactueel-google-sandbox:0.1.0 sandbox
sh sandbox/run.sh
```

The runner starts five disposable containers with network none, a read-only filesystem, uid 65532, dropped capabilities and bounded resources. It stops on a test failure. Linux/amd64 Podman is proven. Docker can be selected using CONTAINER_ENGINE=docker (not yet tested). No external services are required at test time.

## Ten steps and stop condition

1. Understand: preserve 99 public MCP tools and 95 offline request plans.
2. Research: upstream FauxRPC and Mockingbird, public Google Discovery, official SDKs.
3. Analyze: Mockingbird covers a bounded Ads v25 and GA4 subset; FauxRPC covers typed API transport.
4. Decide: use a separate sandbox only; no production gateway, account or egress changes.
5. Plan: independent schema matching, deterministic synthetic fixtures, stateful mutation/readback/restore, negative checks, exact MCP plan comparison.
6. Execute: pinned FauxRPC v0.30.0 amd64 release (SHA-256 checked), pinned Mockingbird 1.25.1 npm lock; public Discovery snapshot; existing SDKs in the verified engine image.
7. Test: 47 gRPC plan calls, 48 REST plan calls, 6 extra GTM requests, 13 stateful checks, 95 exact MCP plan matches.
8. Improve: corrected SDK reserved-word aliases and v26 forecast fixture; handled documented REST enum/query aliases and schema fixture spelling; reduced the generated OpenAPI routing document to fit FauxRPC's 64 KiB schema detection; container exit cleans the isolated subprocess when signal permission is denied.
9. Retest: self-contained NovaCloud sandbox passed all four test stages.
10. Finish only when exact test counts pass, errors are blocked, no real provider calls are made, and temporary containers are removed. This version meets the local contract/transport scope. Real provider parity remains NOT_RUN; subsequent individual route acceptance is described below.

## Evidence (2026-12-14)

Base engine commit baa72f7e648bd9c960579af0a563159703965e95, exact local sandbox image c9ef802bda1b2f7a84b2128edc2121d2b57dabb9f67700110cf836abe8af483f, 1576498328 bytes, non-root. Self-contained local run: 13 stateful checks, 47 gRPC plans and one negative, 48 REST plans plus 6 extra GTM calls and one negative, 95 exact MCP plan matches plus two negatives. No schema findings or transport errors. Mockingbird's 13 production-package dependency installation reported 0 npm advisories at build time, not a comprehensive container vulnerability scan. The sandbox is separate from the active MarketingEngine dev image.

## Scope and limits

FauxRPC gRPC descriptors use the installed official v26/Analytics request and response messages and generated transport method names. The stub builder checks selected GAQL row fields, not Google-side field/segment compatibility. REST contracts are a stripped snapshot of public Discovery methods and schemas, plus the documented v4 review-list subset. The original source URLs, revisions and hashes are in contracts.json. Explicit documented enum/query spelling aliases are supported. The OpenAPI router uses synthetic headers to select deterministic responses; full request and response schema checks are performed separately in the runner. It does not compute real SEO rankings, Ads forecasts, financial outcomes, or real Google report semantics. The Mockingbird Ads service is v25, not an unverified v26 alias; v26 is tested separately against FauxRPC. GA4 events and v25 budgets/conversions are stored only in ephemeral emulator state.

All 95 request templates are exercised; the 99-tool catalog is checked, and google_request_plan is exercised with all plans. Individual sandbox-backed route tests are documented in the section below. No production gateway endpoint substitution or write exposure is enabled. GTM tests exercise six independent documented list endpoints, not a GTM publish. These tests are not real Google account access or production acceptance. Official test accounts and the separately authorized provider transport remain necessary.

Public sources and licenses:
- https://github.com/sudorandom/fauxrpc (MIT; exact v0.30.0 release includes LICENSE)
- https://mockingbird.codes/services/google-ads (MIT npm package @crvouga/mockingbird-service-google-ads 1.25.1; Hono override 4.13.26)
- https://developers.google.com/discovery/v1/using (public API schema documents, source metadata in contracts.json)
- https://developers.google.com/webmaster-tools/v1/searchanalytics/query
- https://developers.google.com/my-business/reference/rest/v4/accounts.locations.reviews/list

To refresh the public schema snapshot intentionally, run fetch_discovery.py and contracts.py in an isolated checkout with network access, then review the differences and rerun tests. Tests do not fetch schema changes at runtime.

## Individual MCP route acceptance (2026-12-14)

The separate route_qa runner executes a copy of the actual gateway with only its three subprocess entrypoints redirected to test-only adapters. These adapters substitute the SDK/provider boundary, not the original report handlers. A local HTTP fixture broker serves explicitly selected synthetic API responses and validates Ads row fields and Analytics Data message structures with the installed Google SDK types. It does not forward requests to Google, execute provider writes, or expose a public listener. Existing FauxRPC typed transport and Mockingbird stateful tests remain independent. The runner uses a synthetic read-only account, no real tokens, and network none.

Initial run: 92/99 routes passed, 7 failed (4 mutually exclusive fixture-field combinations and 3 outdated Ads v26 report definitions). A narrowly scoped build-time overlay in patches/ads_v26.py verifies the upstream file hashes before correcting the three affected handlers: change_event.resource_change_operation; TrueView video fields; experiment.experiment_id, valid status filters and traffic splits from experiment_arm. The public output names remain stable; a treatment split is null unless there are exactly two complementary arms. Source submodule commits and permission gates remain unchanged.

Verified final local run: 99/99 routes (94 fixture-backed and 5 local), 122 synthetic requests, 8/8 negative checks, zero real provider calls, zero failed routes. Explicit value assertions include budget pacing, account summary, TrueView CPV, experiment arm splits, GA4 period changes, inflated conversion flags, Search Console CTR, Merchant product price/issues and GTM live-script expected strings. This is one successful input scenario per exposed function, with selected semantic assertions and negative tests, not exhaustive verification of all inputs or actual Google-side field compatibility. The broker is a test fixture, not a complete Google implementation. The production/development gateway still requires authorized provider access for live results.

Follow-up candidate: three additional reporting assertions address previously undetected ROAS rounding and impressions/clicks substitutions. Change history rejects malformed, reversed, future or out-of-window dates and limits outside 1–10,000 before a provider call. Its conservative 30-calendar-day window uses the runtime date; real account timezone boundaries remain unverified. Smart Bidding reads shared portfolio targets through AccessibleBiddingStrategy and reports the current bidding strategy system status. The new focused tests use synthetic rows, not live provider GAQL acceptance.

Authentication review: Google Ads access levels are attached to Google Cloud projects since the developer-token sunset on 2026-09-09. The pinned Python SDK is newer than 32.0, which removed the developer-token presence requirement. The manager selection cache is scoped by a SHA-256 fingerprint of the selected OAuth refresh credential and customer ID, with no raw refresh token stored in the cache. The patch verifies two synthetic connections, cache reuse, direct access, expired cache, disconnected identity and unauthenticated denial. Manager discovery also retains the target account's selected OAuth credential rather than resolving an alternate connection for the manager. Twelve focused synthetic account-isolation checks cover these cases. Live OAuth, Node credential setup, real account identity isolation and production access remain NOT_RUN. No provider connection or access level is changed.

Official v26 references:
- https://developers.google.com/google-ads/api/reference/rpc/v26/ChangeEvent
- https://developers.google.com/google-ads/api/reference/rpc/v26/Metrics
- https://developers.google.com/google-ads/api/fields/v26/experiment
- https://developers.google.com/google-ads/api/fields/v26/experiment_arm
- https://developers.google.com/google-ads/api/reference/rpc/v26/ExperimentStatusEnum.ExperimentStatus

- https://developers.google.com/google-ads/api/docs/change-event
- https://developers.google.com/google-ads/api/fields/v26/accessible_bidding_strategy
- https://developers.google.com/google-ads/api/docs/campaigns/bidding/strategy-status

- https://developers.google.com/google-ads/api/docs/api-policy/developer-token
- https://github.com/googleads/google-ads-python/blob/main/ChangeLog
