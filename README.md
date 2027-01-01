# Webactueel MarketingEngine

This repository provides one local development MCP endpoint. Google Marketing Agent is the primary implementation; selected Google Ads reports from MCP Ads and ecommerce/SEO reports from Google Ecommerce MCP supplement it. Selected pure request templates from the archived Webactueel engine supplement the three upstream projects.

## Source and licensing

The three complete upstream source trees are pinned Git submodules, not copied forks:
- [Google Marketing Agent](https://github.com/omarmfouad25/google-marketing-agent), `298cdedbc7b73658a9c04f207fe098b2097e912a`, MIT.
- [MCP Ads](https://github.com/RoyAzran/mcp-ads), `d4ad32ea7e575edc4110bb0d1a1e58798c15b0fb`, MIT.
- [Google Ecommerce MCP](https://github.com/MoonEyes/google-ecommerce-mcp), `0711326ae8ace9f77c54562c5f0e01d6f5fde679`, MIT.

All original licenses, notices and documentation remain in the submodules. Build images isolate incompatible MCP SDK versions. The thin gateway uses original tool implementations, exposes the primary agent's no-credential catalog and explicit supplemental read-tool allowlists, and prefixes supplemental tool names.

## Local development

```sh
git clone --recurse-submodules https://github.com/Yolol100/MarketingEngine.git
cd MarketingEngine
./build.sh
./run.sh
```

Requires Podman and access to dependency registries at build time. The runtime is stdio only, non-root, read-only, network-disabled, without credential mounts, public endpoints or provider access. `run.sh` is a local MCP client command, not a public HTTP service. The complete upstream sources include write tools, but this development gateway does not enable live execution. No existing owner credentials or release locks are migrated or bypassed.

## Release status

**Repository runtime:** the checked-in `run.sh` and synthetic QA sandbox are development-only. Their network and credential isolation is intentional. Real Google access, tenant isolation with real credentials, ChatGPT connection, n8n scheduling, Qwen integration, and any writes or budgets require separate authorized implementation and acceptance.

**Separately deployed service (status as of 1 January 2027):** an operator reports that a MarketingEngine Google OAuth service is deployed and active on a VPS. A separate status check observed an HTTP 200 response from its start route, which establishes reachability only. The running artifact's correspondence to this repository, restart persistence, and successful Google owner authorization have not been independently established here. The development image and QA results do not establish those facts. Do not equate the separately deployed service with the checked-in development runtime.

**Operational scope:** Google Ads work was stopped on 1 January 2027; MarketingEngine continues independently. Ads-related source, offline plans, QA artifacts and manually dispatched workflows are retained as historical or development capabilities, not evidence of an active Ads integration or authorization to operate Ads. No provider or deployment settings are changed by this documentation update.

Missing responses are not zero. Do not expose an unauthenticated upstream HTTP server. The software is not a claim of support for every Google product.

## Legacy archive

- [Former main](https://github.com/Yolol100/MarketingEngine/tree/archive/legacy-main-20261214)
- [Former development](https://github.com/Yolol100/MarketingEngine/tree/archive/legacy-development-20261214)

## Quality and supported runtime

Linux Podman is the supported combined runtime. The primary engine is exercised with its complete upstream suite on Linux. Windows checks verify pinned sources and portable upstream behavior; seven upstream tests that specifically assume POSIX permissions or a Unix launcher are not Windows runtime claims. They remain required in the Linux suite. The gateway imports only the selected Google-specific MCP Ads modules (not the entire multi-platform registry), retains all original 67 exposed input schemas, bounds upstream waits and detects pagination loops. Explicit error envelopes are returned as MCP errors. Nine supplemental Ads reads convert only the known no-account exception into an explicit authorization error; unexpected failures remain errors. Provider egress and credentials remain disabled in the checked-in development runtime. See [QA master prompt](qa/MASTER-PROMPT.md).

## Google-only coverage expansion

The original 67 routes remain. Additional read candidates: 28 MCP Ads routes and 3 Ecommerce routes. One `google_request_plan` tool reuses the archived Webactueel v26 planners (81 report templates, 4 keyword/change templates and 6 targeted templates), with 4 new Search Console AI/multimodal templates: **95 offline request templates**, not 95 verified API calls. Total development catalog: **99 tools**. Source implementations are not rewritten and non-Google tools, write tools, account permissions and provider egress remain disabled. The fixed legacy request definitions are preserved, but each must undergo real API acceptance and schema validation before use with customers. See [Google coverage](docs/GOOGLE-COVERAGE.md).

## Primary Node dependency security update

The upstream Git submodule remains pinned and unchanged. The build and primary CI tests use the exact workspace manifest and npm lock under `locks/agent-mcp-package.json` and `locks/agent-package-lock.json`, with `google-ads-api` 26.1.0 and `googleapis` 191.0.0. A December 14, 2026 isolated candidate audit reported 0 npm production advisories (previously 18); the TypeScript build and all 244 primary tests passed with those files. This is not a claim of zero vulnerabilities in the entire container or of live Google API compatibility. No Google credentials, provider egress or live mutation permissions are enabled in this development build. The original upstream source, licenses and previous main remain available for rollback.

## Isolated Google Sandbox

A separate synthetic API QA runtime is available in [sandbox/](sandbox/README.md). It tests the 95 plan contracts and their simulated transport, additional GTM requests, and a bounded stateful Ads v25/GA4 scenario. The development gateway and real account permissions remain unchanged.

## Staging Google Ads hierarchy check

Historical staging diagnostic (not part of the active operational scope). The manually dispatched WIF check uses Google Cloud project API access and Google Ads account authorization. It does not require a developer-token secret or send that header after the [developer token sunset](https://developers.google.com/google-ads/api/docs/api-policy/developer-token).
