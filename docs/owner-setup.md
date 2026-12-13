# Owner setup — Windows and Google (candidate only)

## 1A. Current Windows identity (offline alternative)

Use the existing non-elevated Windows session and existing project virtual environment if the owner does not want to switch Windows users. From the reviewed checkout, run:

    .\scripts\windows-current-profile.ps1 -Prepare

This creates a new synthetic-only data directory under the current user's LocalApplicationData, outside Git, with explicit current-user/SYSTEM/Administrators permissions, a disabled example config and STOP_ALL_READS.flag. It never overwrites existing data, changes an existing ACL, stores credentials or modifies the separate account. Run without -Prepare to audit the resulting setup. This is not an isolated executor: processes running under the same Windows identity can access the state. No live read or write release is authorized by this setup. Any future restricted-read architecture must separately establish the owner-approved authentication and access boundary; actual writes still require an independently isolated executor and signed approvals.

## 1B. Separate Windows identity (optional stronger isolation)
NovaCloud Commander is the designated supplemental execution route. Do not assume its session is an elevated administration session or grants general local shell access. Do not elevate the agent, change its permissions, or run an unreviewed script as administrator. The default script mode is read-only:

    powershell -NoProfile -File .\scripts\windows-runtime-setup.ps1

To provision, the owner must first review the exact script and copy it to an administrator-controlled location that the normal runtime user cannot edit. Run that trusted copy in a local administrator PowerShell with:

    .\windows-runtime-setup.ps1 -Provision

The owner enters a new password locally as a SecureString. Never use a password from chat or pipe it through NovaCloud Commander or any remote executor. This creates only a standard local account and an empty ACL-restricted runtime directory under ProgramData. It does not install a service, change existing accounts, switch the execution agent's identity, add administrator privileges or enable live execution. Existing targets block provisioning; on failure the script attempts to disable only the account it just created. Do not put secrets into the new directory until separate-account login, effective rights, parent ACLs, runtime code ownership and cross-user access denial are independently tested. A privileged parent or broad agent access defeats isolation. Configure a supported, explicitly authorized NovaCloud Commander device/action only after those checks; preserve the current session. If the exact action is unavailable, report NOT_RUN. Fixed QA readiness does not authorize local shell execution, account changes or Google login. Use a fresh code-only checkout and virtual environment under the new identity; do not run code from another user's writable checkout.

## 2. Google Cloud project
Open https://console.cloud.google.com/cloud-resource-manager and select an existing project controlled by the owner. If no suitable one exists, review creation permissions and costs first. No Cloud project, paid service, billing profile or IAM change is performed by these scripts.

Enable only the required APIs in the selected project through https://console.cloud.google.com/apis/library:
- Google Ads API: googleads.googleapis.com (Test access first)
- Google Analytics Data API: analyticsdata.googleapis.com
- Google Analytics Admin API: analyticsadmin.googleapis.com
- Tag Manager API: tagmanager.googleapis.com
- Search Console API: searchconsole.googleapis.com
- PageSpeed Insights API: pagespeedonline.googleapis.com
- Chrome UX Report API: chromeuxreport.googleapis.com

Verify current access and fees for the exact project. Do not enable billing or paid resources automatically. Google Ads developer tokens were sunset on 2026-09-09; project-level Test access is the first step, production access is separate. See https://developers.google.com/google-ads/api/docs/api-policy/developer-token and https://developers.google.com/google-ads/api/docs/api-policy/access-levels.

## 3. OAuth and private credentials
In the selected Google project, configure the consent screen and Desktop app OAuth client (https://console.cloud.google.com/auth/clients). The authorized account owner must choose the account and consent to each scope. Use the official installed-app flow with PKCE and a loopback redirect, not deprecated copy/paste authentication. See https://developers.google.com/identity/protocols/oauth2/native-app.
- GA4: https://www.googleapis.com/auth/analytics.readonly
- GTM: https://www.googleapis.com/auth/tagmanager.readonly
- Search Console: https://www.googleapis.com/auth/webmasters.readonly
- Ads: https://www.googleapis.com/auth/adwords (not a read-only scope; independently verify a genuinely read-only account role and test-account access before use).
- PSI/CrUX: API-restricted key, only after project cost/quotas verified.

Never share OAuth client secrets, API keys, authorization codes, access or refresh tokens, browser profiles or real account IDs in chat, public Git or CI. The future credential provisioning must run locally under the dedicated runtime identity. This candidate does not issue or refresh tokens and intentionally blocks real API calls. The owner can complete project and consent preparation without lifting that gate. Do not use broad production credentials.

## 4. Pilot and readback
Choose one authorized non-serving Ads test account and one explicitly authorized test/staging website. Verify exact client mapping, test-only permission and independent readback. A successful connector discovery demonstrates only that one connected surface's read capability; it does not prove the local engine integration, OIDC, or write access. Use the existing WordPress Connector only, not a second connector. No production test leads/orders or tag publication.

After each step: keep the actual customer data outside Git, return only sanitized statuses, and continue with the separately approved runtime release. All actual live writes remain BLOCKED. No account or project is assumed to exist merely because this runbook exists.

## Offline authorization preflight (v0.4)

After owner selection, use auth-preflight to check the downloaded Desktop app JSON locally, under the dedicated identity and outside Git. A local format match is not proof of ownership, enabled APIs, billing eligibility, Google consent or a read-only Ads role. The engine does not issue tokens in this release. See controller-handoff.md for commands and boundaries.

## Owner-operated read-only connectivity diagnostic (review candidate)

This separate, interactive one-shot diagnostic is for the account owner who has chosen the current Windows profile. It is not the MarketingEngine's operational read transport, does not override or remove STOP_ALL_READS.flag, and does not approve live execution. Same-user process isolation is not provided. Before use, review the exact checkout and confirm the account and project. From a local non-elevated interactive console, run:

    .venv\Scripts\python.exe -m marketing_engine.owner_connection_test --project YOUR_PROJECT_ID

The owner types TEST READONLY, selects the approved Google account and grants only analytics.readonly, tagmanager.readonly and webmasters.readonly. The PKCE S256 loopback flow uses a short-lived in-memory online access token. Unexpected scopes are rejected. Google may return a refresh token for Desktop clients; it is discarded in memory, never saved, logged, used or automatically revoked. No token is written to disk, passed to the agent, or displayed; the authorization grant itself may remain in Google and is revocable by the owner. No retries or arbitrary endpoints. The three fixed GET requests test account-level connectivity only and request limited response fields; they do not read property reports, retrieve client names for the operator, or verify actual client access. Only a sanitized create-only status receipt remains in the local profile directory. Google Ads, PageSpeed and CrUX are not tested by this tool. Analytics Data is available only as the explicitly selected common-metadata check below. All engine live reads and writes remain blocked; independent acceptance and explicit client mapping are still required.

Official references checked 2026-11-26: https://developers.google.com/identity/protocols/oauth2/native-app ; https://developers.google.com/analytics/devguides/config/admin/v1/rest/v1beta/accounts/list ; https://developers.google.com/tag-platform/tag-manager/api/reference/rest/v2/accounts/list ; https://developers.google.com/webmaster-tools/v1/sites/list .

For a single-provider re-test, append `--only tag_manager` (or `analytics_admin` or `search_console`). The requested and accepted scopes are narrowed to that check. No previously successful check is repeated. Tag Manager uses a single 30-second request timeout and returns a sanitized failure category (timeout, network, TLS, invalid JSON, response limit, blocked redirect or HTTP status). This is a diagnostic improvement, not proof of the original failure's cause or of provider recovery. Earlier receipts remain separate. No automatic retries, tokens, or operational release.

For the Analytics Data connectivity check, use `--only analytics_data`. This uses the existing analytics.readonly scope and the documented universal metadata resource `properties/0/metadata`; it requests common metric and dimension names, not a customer's property or report. The response must match this resource and contain both lists. Reference: https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/getMetadata . No extra scopes, production access, account identifiers, or persistent credentials. Default three-check behavior is unchanged.
