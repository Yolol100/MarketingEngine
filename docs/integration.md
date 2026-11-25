# Integration and release gates

The Webactueel Workflow remains the sole controller. This repository owns typed local execution only. Domain specialists own interpretation and acceptance. The controller selects current, authorized project sources and the smallest capability; no duplicated Drive policy or private source content is stored here.

| Result | Owner / existing capability |
| --- | --- |
| Ads strategy and tracking | google-ads-operator; direct Ads API for fixed reads, Editor for reviewed offline preparation |
| SEO/GSC | seo; existing Ahrefs for market evidence, SEO Checker for technical SEO |
| WordPress tracking changes | wordpressqualityarchitect; existing authorized per-site WordPress Connector |
| Elementor and UX | elementor/design; existing specialist repositories |
| Independent verification | website-qa-checklist / Designchecker; independent readback |
| Reporting | Data when applicable |
| Transport | Desktop Commander on verified local machine; Orchestrator only for an independently registered multi-repository request |

Do not duplicate WordPress/SEO/Designchecker logic. Do not register this candidate as an Orchestrator adapter or modify Skills/source manifests until code/readback/QA and exact owner contracts are reviewed. No customer identifiers in public GitHub, branches, PRs, issues or CI.

Workflow: authorized target -> specialist -> authoritative source and scope -> offline plan -> owner-approved read access -> compact provider result -> independent check -> acceptance. Provider error or unavailable runtime: BLOCKED/NOT_RUN; no fallback bypass.

## Build gates
- Phase 1: offline fixed operations, tests, private runtime directory, local Windows isolation and credential path. Code tests do not establish isolation.
- Phase 2: real read canaries on test/authorized targets, compare to provider UI. Add one adapter at a time; no actual account is connected by this candidate.
- Phase 3: isolated browser tracking/consent QA, reuse existing Designchecker when possible; consent reject/accept/revoke, successful lead vs error, dedupe, no PII, mobile, WooCommerce test checkout. No daily Chrome profile.
- Phase 4: reviewed Ads Editor export and GTM workspace dry plans; later restricted test writes, independent signed approval and replay store; separate activation.
- Phase 5: one pilot, independent QA, rollback and exact permission gates. Clarity and CRM/Data Manager later after provider review. Monitoring requires scheduler, heartbeat and alert tests; local stop is never a spend cap.

Current status: candidate code only. External credentials, live APIs, OS isolation, browser QA, production, monitoring, source/Skill registration: NOT_RUN. All live write operations: BLOCKED. No automatic source changes.

## Candidate v0.2 additions

- doctor inventories local dependencies without reading credentials or profiles.
- review-measurement evaluates bounded normalized consent/event counts; owner QA retains acceptance authority.
- browser-fixture exercises only fixed synthetic HTML in a fresh offline Chrome context.
- Real network transport locked pending separately approved runtime release; exact fixed-plan reconstruction prevents alternate endpoint/method/body use in the transport.
- See activation-checklist.md for user-required vs engineering work.
