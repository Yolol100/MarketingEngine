# MarketingEngine

Compact, local, API-first execution layer for Webactueel. The existing workflow remains the sole controller; this is not an AI, an orchestrator, a WordPress connector or a hosted service.

## v0.1 candidate: read-only foundation

Fixed request builders for Google Ads v26, GA4 Data/Admin, GTM, Search Console, PageSpeed and CrUX. No arbitrary shell, URLs, GAQL, mutations, browser actions, credential issuance, scheduler or automatic publishing. A request builder is not proof of provider access.

Python 3.11+; offline core has no third-party dependencies. Run from the checkout:

    python -m marketing_engine capabilities
    python -m unittest discover -s tests -v
    python -m marketing_engine plan --config C:\Private\MarketingEngine\clients.json --client example --operation ads.summary --start 2026-10-01 --end 2026-10-31

Use contracts/example-config.json as a synthetic example only. Copy it OUTSIDE any repository into an OS-access-controlled directory and register authorized targets there. Never commit actual client data, secrets, evidence, profiles, SQLite or configuration files. No public issue or Actions log should contain operational data.

The plan is an offline preview, not approval. For a separately authorized read, an operator must enable live reads in the private configuration, provision a **short-lived access token** (or restricted API key for PSI/CrUX) into Windows Credential Manager, and confirm the exact preview hash with the read command. See docs/operations.md. No live credentials are created by this package.

All live reads remain NOT_RUN until separately proven. Live writes are BLOCKED by design. No extra paid subscription is requested; access, quotas and billing eligibility require verification. Never use broad production write credentials here.

## Integration

See docs/integration.md for the controller, specialist owners, existing repositories, readback, milestones and non-goals. This candidate is not an installed Skill or registered live adapter.
