# Candidate activation checklist

A separate runtime release must pass these gates. Code alone, a valid plan digest,
a synthetic trace or a successful browser fixture cannot authorize an account.

| Gate | Current boundary | Responsible party |
| --- | --- | --- |
| Code-only checkout, synthetic tests | Main is the code baseline; repeat on exact SHA | Engineering / independent QA |
| Browser fixture | Fresh offline browser, fixed local HTML only; Windows 3.11 hosted CI plus actual target acceptance | Engineering / QA |
| Windows isolation | NOT_RUN; verify dedicated non-admin identity, private ACLs, no personal profiles or unrelated credentials | Owner / Windows administrator |
| Google project & access | NOT_RUN; inventory existing project; no billing enablement, new accounts or API scopes without explicit owner approval | Google account owner |
| Read credentials | NOT_RUN; independently authorized least-privilege identities; provider test-account/read canary | Account owner |
| Live read release | BLOCKED by code until reviewed isolation/access contract | Controller + independent QA |
| WordPress bridge | NOT_RUN; existing connector, exact site identity and read-only canary; never duplicate connector | WordPress owner |
| Site tracking | NOT_RUN; real authorized staging, owner-defined consent policy, Tag Assistant, GA4 DebugView, backend verification, no production test events | QA / Ads / WordPress |
| Write executor | BLOCKED; no mutating operation, signing service or rollback executor implemented; offline replay and signature bridge only (see replay-guard.md and approval-bridge.md) | Controller + engineering |
| Scheduled monitoring | One-shot watchdog, UTC slot receipts and bounded Windows task definitions available (see offline-monitoring.md and windows-monitoring-pilot.md); actual owner registration, execution, independent heartbeat, alert delivery and spend monitoring NOT_RUN; no spend guarantee | Owner / operations |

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

## Local reproducibility

From a reviewed code-only checkout on Windows x64 / CPython 3.11, use a fresh
project-local virtual environment. Never install globally or attach to an existing
Chrome session. The optional lock is specific to this platform and interpreter.

    python -m venv .venv
    .venv\Scripts\python.exe -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --no-deps -r requirements-browser-win-py311.lock
    .venv\Scripts\python.exe -m pip check
    .venv\Scripts\python.exe -m unittest discover -s tests -v
    .venv\Scripts\python.exe -m marketing_engine doctor
    .venv\Scripts\python.exe -m marketing_engine browser-fixture

Use already installed Chrome. The fixture does not install browser binaries.
The pinned wheels were obtained from official PyPI metadata and the Playwright
release was checked against the Microsoft release notes. Hash pinning is
integrity verification, not a full supply-chain audit.
GitHub Actions runs the synthetic Python suite and strict pinned crypto tests
on standard Windows/Linux hosted runners, plus the synthetic Chrome fixture
on Windows CPython 3.11 x64 with pinned wheel dependencies and installed Chrome.
A fixture mismatch or launch failure fails that job. No customer credentials,
self-hosted runner, publishing or provider requests. Page/context request
observation, blocked service workers, DNS restrictions and a fresh browser
sandbox are defense in depth, not proof of OS-level browser-process egress
isolation. Hosted CI does not establish local MSI acceptance or real tracking.

## Owner-operated Windows acceptance

Use the combined read-only acceptance runner in [windows-acceptance.md](windows-acceptance.md)
after provisioning the synthetic current-user profile and pinned project-local
virtual environment separately. The runner verifies the exact reviewed commit,
local root ACL, required regression tests, Chrome fixture and watchdog; it does
not prove dedicated identity, scheduler, or provider access.

## Current-profile alternative

A current-user synthetic-only setup can satisfy offline development readiness.
It does not satisfy the dedicated identity or live credential isolation gate.
The existing dedicated-account directory and its ACL remain unchanged. The
current-profile setup script creates only new local synthetic state, leaves
live_reads_enabled=false and adds STOP_ALL_READS.flag. No production or actual
provider access is released by this alternative.
