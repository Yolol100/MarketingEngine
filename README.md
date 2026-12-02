# MarketingEngine

Local, API-first marketing tooling for Webactueel. One controller: Webactueel Workflow. Python 3.11+, no required third-party dependencies for offline use. Not a hosted service, WordPress connector or production release.

## Start here

From the already reviewed checkout and Python environment:

    python -m marketing_engine start

On Windows, this checks the standard current-profile private configuration using the existing read-only watchdog. Use --config <private-config> for another explicitly authorized configuration. It reports the local state and next step; it never sets up accounts, repairs files, reads credentials or calls Google. A green offline check is not live authorization.

| Goal | Existing command |
| --- | --- |
| Plan an account audit | audit-plan |
| Preview a fixed report | plan |
| Find supported exports | google-checklist --summary |
| Review zero-cost actions / build campaign links | zero-cost; zero-cost --help |
| Check a local export | check-export |
| See all routes and options | capabilities; command --help |
| Run technical acceptance | See [Windows acceptance](docs/windows-acceptance.md) and [crypto acceptance](docs/crypto-acceptance.md) |

Start with `python -m marketing_engine zero-cost` for the compact cost and action overview. The full registry is available with `zero-cost registry`. Existing specialist module commands remain supported; the zero-cost module delegates to the same CLI. Existing commands and JSON contracts remain available. Use contracts/example-config.json only as a synthetic example; keep actual config, profiles, credentials, audit databases and evidence outside Git. Ignore rules provide defense in depth, not a substitute for that separation. Private configuration, preflight input, measurement traces, exports and audit snapshots use checked regular-file reads. Linux and Windows are CI-tested; platforms without supported file-handle checks fail closed rather than bypass the check.

## Live access

The generic provider transports remain locked and live writes are not implemented. The separate V14 current-profile GA4 candidate is also NOT RELEASED. Never treat a plan, digest, local ACL observation or passing tests as account authorization. Do not disable the stop marker to resolve an error. No new installation, scheduler, paid resource or account permission is requested by start.

- Setup and owner OAuth diagnostic: [owner setup](docs/owner-setup.md).
- Current-profile GA4 pilot: the reviewed launcher accepts `--owner-release-check` without manually copying a commit hash. See [V14 GA4 candidate](docs/v14-current-profile-ga4.md). This is not live release approval. See [zero-cost signer diagnostics](docs/zero-cost-ga4-candidate.md) for isolated synthetic compatibility checks.
- Release requirements, rollback and monitoring: [activation checklist](docs/activation-checklist.md), [operator runbook](docs/operations.md), [V14 pilot](docs/v14-production-pilot.md), [offline monitoring](docs/offline-monitoring.md).
- Controller integration and request binding: [integration](docs/integration.md), [controller handoff](docs/controller-handoff.md).
- Report/validation/handoff details: [export coverage](docs/export-coverage.md), [candidate routes](docs/final-candidate.md), [offline handoffs](docs/offline-handoffs.md).

The repository hygiene test reads tracked Git files only and blocks ignored runtime/generated paths that enter the index. It does not scan private untracked data or substitute for secret scanning. Existing detailed documentation is retained for specialist use. CI still checks the fixed offline suite, pinned cryptographic tests and synthetic Chrome fixture; no actual Google data, credentials or deployment is involved.
