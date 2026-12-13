# Operator runbook — candidate, not production approval

**Current gate:** real provider transport is blocked in this release. Steps below describe a future independently approved isolated read runtime, not permission to configure or run a live account today. See activation-checklist.md.

1. Keep the source checkout code-only. Create a private local data directory with independently verified OS ACLs, outside Git; copy the synthetic config there and replace targets with explicitly authorized account/property IDs. No client names or values belong in public Git.
2. Verify current API access, OAuth scopes and billing eligibility against provider docs. Never enable paid services automatically. Ads access is associated with the OAuth project's API access level after September 9, 2026; old REST authentication docs may still mention a developer token. Verify actual access with a test account first.
3. Install the optional, audited keyring dependency in a dedicated virtual environment only after version/supply-chain review. Use Windows Credential Manager (WinVault) directly; do not supply tokens in chat, command arguments, Git, shell history or JSON. A trusted operator provisions a short-lived OAuth access token under service marketingengine-read/<client>/<provider>, username access-token; PSI and CrUX use username api-key. Tokens must come from independently authorized read identities. GA4 analytics.readonly, GTM tagmanager.readonly and GSC webmasters.readonly are appropriate; Ads adwords scope is NOT read-only, so use the Google Ads account's actual read-only role. No refresh flow is implemented. The CLI is not a sandbox or an OAuth issuance service.
4. Run the plan command with the exact client, operation and dates. Confirm the mapping privately, enable live_reads_enabled in the private config only when approved, then run the same arguments using read and --confirm-plan <plan hash>. The hash detects changed parameters, not authority or proof of authorization. Do not run against real accounts until isolation and permission checks pass. Local STOP_ALL_READS.flag blocks new reads, not in-flight requests.
5. Compact numeric output is returned; the SQLite journal in the private config directory stores status, operation and plan hash only. It is not tamper-proof and does not provide a write replay store. Do not send raw provider responses or account IDs to chat. A successful response still needs independent comparison. Partial pages and no data are explicitly marked. No retries, redirects or alternative access path after denial.

This build has no mutations, approval signer, live browser automation, test-order submission, live monitoring or rollback executor. The browser fixture is synthetic only. The next write release needs separate signed-intent verification, privileged executor isolated from the general desktop tool, durable replay reconciliation, provider validation, baseline and independent QA. Do not use a checksum as write approval.

## Official endpoint references (reviewed 2026-11-26)
- Ads: https://developers.google.com/google-ads/api/docs/api-policy/developer-token and https://developers.google.com/google-ads/api/rest/common/search
- GA4: https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport and https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/properties.dataStreams/list
- GTM: https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts.containers.workspaces/list
- GSC: https://developers.google.com/webmaster-tools/v1/searchanalytics/query
- PSI: https://developers.google.com/speed/docs/insights/v5/reference/pagespeedapi/runpagespeed
- CrUX: https://developer.chrome.com/docs/crux/api

No quota or availability guarantees. GSC summaries are subject to reporting limitations; GA4 has latency/thresholding; PSI is a lab observation, not field proof; CrUX can have missing field data. Date ranges are bounded to 366 days by this client, not a claim about provider retention.

## Daily start

Use python -m marketing_engine start from the reviewed environment. This combines the existing local inventory and watchdog observation, with a compact next step. It uses the standard current Windows profile when no explicit --config is supplied. No setup or repair is attempted. For planning and exports, use the README task table; advanced commands and machine contracts are unchanged.

## Local offline watchdog

For detailed diagnostics from a reviewed checkout, using the existing private synthetic profile, run:

    python -m marketing_engine watchdog-check --config <private-config>

It checks both hard-disabled transport flags, the disabled config setting,
observed regular stop marker, and the existing bounded quiescent audit
snapshot. Exit 0 means no drift observed; exit 2 means attention is required
(e.g. missing or unsafe stop marker, changed flags, unavailable local state,
unpaired audit events or recorded failures). It does not create or repair
anything, read secrets, call providers or deliver alerts. Missing audit data
and old completed audit events do not establish scheduler liveness. A historic
failure stays visible until independently reconciled; do not delete or reset
an audit to obtain a green result. The observation is not atomic or proof of
OS isolation. A separately authorized scheduler and alert channel must be
installed and tested before claiming monitoring. No automatic campaign pause
or actual spend monitoring is implemented by this command.

## Offline monitoring interface

The synthetic-only `monitor-sample` and `monitor-status` commands are documented
in [offline-monitoring.md](offline-monitoring.md). No scheduler is installed.

## Current-profile offline mode

For current-user development, use scripts/windows-current-profile.ps1 and the
synthetic config in %LOCALAPPDATA%\Webactueel\MarketingEngine. Keep the stop
flag and disabled live reads intact. Do not treat an ACL within the same user's
profile as isolation from NovaCloud Commander, another remote executor or other processes under that identity.
No live credentials are provisioned in this mode.