# V14 current-profile GA4 read candidate (NOT RELEASED)

Separate code-only candidate from the reviewed V14 production-pilot baseline.
The owner chooses the existing non-elevated Windows profile instead of a new
Windows user. This is an interactive, one-report pilot, not an isolated
background service. Same-user processes can access its memory and files.
No actual customer IDs, configuration, secrets or provider evidence are committed.

## Proposed narrow route

The new module marketing_engine.current_profile_ga4 uses the existing strict
GA4 summary planner and the existing owner-operated PKCE S256 loopback flow.
A private, owner-approved ga4-pilot.json would contain only schema_version (1),
client slug, Google Cloud project_id, one positive numeric property_id, fixed
start/end dates (at most 31 completed days, end at least two UTC days ago), and
the independently verified reporting_timezone. Keep it outside Git at the
existing private LocalApplicationData/Webactueel/MarketingEngine root.
The exact scope digest binds the policy and fixed report request.

Preview: python -m marketing_engine.current_profile_ga4
Run: python -m marketing_engine.current_profile_ga4 --run
Run is **blocked** in this candidate before reading local state or authenticating.
No configuration or command-line override releases it.

A subsequent independently reviewed release must verify exact approved property,
least-privilege GA4 read access, matching account/project, property timezone,
private ACLs, trustworthy source/interpreter/environment and explicit owner
acceptance of the same-user risk. The existing global stop marker remains
effective; its controlled transition is a separate release action, not part
of this candidate. Generic read transport and validation remain disabled.
The owner must explicitly authorize the precise scope in the local terminal
and select/consent to the authorized Google account. Only analytics.readonly
is requested; no unattended refresh, persistent token, arbitrary URL, retry,
Ads operation, or write. A stop or policy drift blocks continuation at the
checkpoints; an already in-flight request cannot be recalled.

The fixed runReport returns only sessions, activeUsers and keyEvents. Verify
response headers, single aggregate row, timezone and quality metadata. No
zero inferred from absent rows. Compare against exact UI totals with matching
dates, metrics, filters and reporting timezone before operational acceptance.
Numbers would be displayed only in the owner's local interactive terminal;
no report file or raw provider response is written by this code. Python does
not guarantee secure memory erasure; OAuth grants may remain in Google.
No OS egress isolation or independent security acceptance is established.

## Release gates

- Review exact commit and code-only diff; all synthetic tests must pass.
- Verify owner consent and exact property, timezone, rights, API project and
  quota/cost boundary. Separate independent security and release review.
- Decide whether the current-profile risk is acceptable for a limited read
  pilot. This is not approval of a general production runtime or any write.
- Separate explicit release action; never toggle the generic transport or
  validation flags. Keep STOP_ALL_READS until reviewed authorization.
- Compare real report with UI; test failures and stop/rollback. No live
  provider request, data reconciliation or release is claimed by this branch.
- Stop the pilot and return to the unchanged baseline if acceptance fails;
  owner can revoke the pilot OAuth grant when appropriate.

Official contracts reviewed: https://developers.google.com/identity/protocols/oauth2/native-app
https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport
https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/ResponseMetaData
