# MarketingEngine

Compact, local, API-first execution layer for Webactueel. The existing workflow remains the sole controller; this is not an AI, an orchestrator, a WordPress connector or a hosted service.

## v0.4 candidate: controller-bound planning, authorization preflight and synthetic measurement QA

Fixed request builders for Google Ads v26, GA4 Data/Admin, GTM, Search Console, PageSpeed and CrUX. No arbitrary shell, URLs, GAQL, mutations, authenticated browser actions, credential issuance, scheduler or automatic publishing. An optional browser fixture uses fixed synthetic HTML only. A request builder is not proof of provider access.

Python 3.11+; offline core has no third-party dependencies. Run from the checkout:

    python -m marketing_engine capabilities
    python -m unittest discover -s tests -v
    python -m marketing_engine doctor
    python -m marketing_engine audit-plan --config C:\Private\MarketingEngine\clients.json --client example --start 2026-10-01 --end 2026-10-31
    python -m marketing_engine browser-fixture
    python -m marketing_engine review-measurement --trace C:\Private\MarketingEngine\trace.json
    python -m marketing_engine plan --config C:\Private\MarketingEngine\clients.json --client example --operation ads.summary --start 2026-10-01 --end 2026-10-31

Use contracts/example-config.json as a synthetic example only. Copy it OUTSIDE any repository into an OS-access-controlled directory and register authorized targets there. Never commit actual client data, secrets, evidence, profiles, SQLite or configuration files. No public issue or Actions log should contain operational data.

The plan is an offline preview, not approval. Real network transport is deliberately locked in this candidate, even if a local configuration enables reads. The future operator setup, isolated execution release and required gates are documented in docs/operations.md and docs/activation-checklist.md. No live credentials are created. The optional synthetic browser test uses an already installed Chrome and the separately reviewed Python Playwright dependency; it never attaches to the daily Chrome profile.

All live reads remain NOT_RUN until separately proven. Live writes are BLOCKED by design. No extra paid subscription is requested; access, quotas and billing eligibility require verification. Never use broad production write credentials here.

## Integration

See docs/integration.md for the controller, specialist owners, existing repositories, readback, milestones and non-goals. This candidate is not an installed Skill or registered live adapter.

The new offline commands auth-preflight, fingerprint and controller-plan prepare a provider-specific consent checklist, compare local Desktop OAuth file format against the owner-selected project, and bind a controller request to the exact config and manifest bytes. See docs/controller-handoff.md. No tokens, credentials or API access are created; a matching hash is not authorization.

## Current Windows profile (offline)

For owners who prefer to keep their existing Windows session, the non-elevated
scripts/windows-current-profile.ps1 -Prepare command creates a separate local
synthetic-only state directory at %LOCALAPPDATA%\Webactueel\MarketingEngine.
The default command audits without creating or changing files. See docs/owner-setup.md.
This option does not grant same-user process isolation or release any provider
transport. The existing dedicated account and its directory remain untouched.

## Main development and acceptance

Development source changes go to main; the branch is not a production release.
CI runs offline regressions, pinned synthetic cryptographic acceptance, and
(on Windows Python 3.11) a fixed synthetic Chrome fixture. See
[activation checklist](docs/activation-checklist.md) and
[crypto acceptance](docs/crypto-acceptance.md). Independent review, dedicated
runtime isolation and authorized provider acceptance remain separate release
gates; missing evidence is not a pass. No operational credentials or live
Google actions are involved in these tests.

## RC4 validation hardening

Three separately gated provider-validation routes now prepare exact Ads/Data Manager `validateOnly` requests and process validation responses. They cannot perform live ingestion or create campaigns. Both runtime release constants remain false. See [the RC4 instructions](docs/final-candidate.md) for required private inputs, constraints and the NO-GO decision.
