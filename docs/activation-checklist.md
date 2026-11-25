# Candidate activation checklist

A separate runtime release must pass these gates. Code alone, a valid plan digest,
a synthetic trace or a successful browser fixture cannot authorize an account.

| Gate | Current boundary | Responsible party |
| --- | --- | --- |
| Code-only checkout, synthetic tests | Candidate branch; repeat on exact SHA | Engineering / independent QA |
| Browser fixture | Fresh offline browser, fixed local HTML only | Engineering / QA |
| Windows isolation | NOT_RUN; verify dedicated non-admin identity, private ACLs, no personal profiles or unrelated credentials | Owner / Windows administrator |
| Google project & access | NOT_RUN; inventory existing project; no billing enablement, new accounts or API scopes without explicit owner approval | Google account owner |
| Read credentials | NOT_RUN; independently authorized least-privilege identities; provider test-account/read canary | Account owner |
| Live read release | BLOCKED by code until reviewed isolation/access contract | Controller + independent QA |
| WordPress bridge | NOT_RUN; existing connector, exact site identity and read-only canary; never duplicate connector | WordPress owner |
| Site tracking | NOT_RUN; real authorized staging, owner-defined consent policy, Tag Assistant, GA4 DebugView, backend verification, no production test events | QA / Ads / WordPress |
| Write executor | BLOCKED; no mutating operation, signing service, replay store or rollback executor implemented | Controller + engineering |
| Scheduled monitoring | NOT_RUN; scheduler, heartbeat, read-only alerts, no spend guarantee | Owner / operations |

## Reuse instead of policy duplication

Google Ads project 03, 04, 05, 07 and 09 and the existing google-ads-operator
and website-qa-checklist own strategy, actual measurement setup, signed intent,
the 80-scenario acceptance matrix and independent release acceptance. Use
the controller's verified current manifest and source hashes at execution time.
This public code contains no private Drive file identifiers, policy copies,
or operational customer evidence. No Skills or Drive files are changed here.

The measurement helper accepts normalized counts and four consent signals,
not raw payloads or HTML. Its results are MATCH/MISMATCH/NOT_RUN rather than
an independent PASS, a 1-10 score or consent compliance certification. The
all-denied / all-granted synthetic scenarios are an explicit test profile,
not a universal policy. Advanced-mode cookieless pings are not counted as a
failure by themselves; actual network/storage evidence is required. The
fixture simulates events, not Google services. No live submissions or tag calls.

References: https://developers.google.com/tag-platform/security/guides/consent
and https://developers.google.com/tag-platform/security/concepts/consent-mode
(checked 2026-11-26); https://playwright.dev/python/docs/intro.
