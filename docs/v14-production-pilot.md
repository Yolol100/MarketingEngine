# V14 production-pilot preparation (no live release)

This branch starts at RC14 `d163338673a35a621b4b7004b5e507a40fcb7d1f`. It is a code-only preparation branch, not a production deployment. The V14 engine and all live-read, validation and write blocks remain unchanged. Do not merge this branch into main as a production release.

## 1. Choose an authorized test environment

Use an existing owner-approved Windows x64 VPS/VM with a dedicated standard user, Python 3.11 x64, Git and installed Chrome. Do not purchase infrastructure or change billing automatically. Use a new, private, stable local checkout owned by that user, with no personal browser profile, unrelated credentials or customer data in Git. An interactive Windows session is required for the existing owner connectivity diagnostic. No inbound public web service is part of this CLI.

Clone this branch and pin the reviewed **pilot branch commit**, not a moving branch head. Compare the full SHA to the independently reviewed source before running any code. In a normal non-elevated PowerShell, from that checkout:

    .\scripts\windows-pilot-bootstrap.ps1 -ExpectedCommit <reviewed-pilot-commit> -PrepareSyntheticProfile

The switch authorizes only the existing create-only synthetic current-user profile setup. Omit it if that profile already exists. The script never replaces a profile or venv; a failed or partial setup requires inspection. It installs the exact hashed test wheels in a new local venv only, audits the synthetic profile, and invokes the existing strict acceptance runner. It does not install Chrome, change ACLs on existing profiles, store credentials, remove the stop marker or schedule tasks. Dependencies are downloaded from the fixed wheel URLs; this is not an air-gapped installation.

Require `OFFLINE_WINDOWS_ACCEPTANCE_PASS` and retain its sanitized receipt privately. CI syntax validation is not a bootstrap runtime test.

## 2. First real connectivity test (owner-operated)

Follow [owner-setup.md](owner-setup.md). Use the existing authorized Google Cloud project and a Desktop OAuth client JSON placed privately at the exact documented local path. Do not paste credentials or actual customer IDs into chat, Git or CI. In the same reviewed checkout:

    .\.venv\Scripts\python.exe -m marketing_engine.owner_connection_test --project <owner-approved-project-id>
    .\.venv\Scripts\python.exe -m marketing_engine.owner_connection_test --project <owner-approved-project-id> --only analytics_data

The owner must explicitly enter TEST READONLY and select/consent to the approved account. These check GA4 Admin, GTM, Search Console and optional universal GA4 Data metadata, not any customer's reports. They do not release engine transport or prove account-level customer authorization. Record only sanitized status receipts. No Ads, PSI, CrUX, Data Manager, WordPress, or write calls are made by these diagnostics.

## 3. Controlled single-client read pilot (blocked pending separate review)

Choose one expressly authorized staging website and one exact client/property mapping. Independently verify the dedicated runtime identity, ACL and cross-user denial, trusted runtime/code ownership, egress restrictions, permission scope and quota/cost boundaries. Review current API contracts and account roles. Ads begins with a non-serving test account and a separate effective read-only identity; broad OAuth scope is not a read-only role.

The first proposed report canary is GA4 summary for one approved property and a fixed completed reporting period. A subsequent release must implement and independently review a narrowly scoped operational read path and approved credential lifecycle before issuing any customer report request. Compare result to the same provider UI property, dates, metrics, reporting time zone and known data limitations; distinguish missing, empty, partial and permission-denied responses. Negative tests: wrong client, missing authorization, stop marker, expired credentials, timeout, quota, malformed response and pagination. No automatic retry/fallback or unreviewed broad enablement. Expand one provider at a time only after evidence.

## 4. Production gates and rollback

| Gate | Initial status |
| --- | --- |
| V14 base CI | Existing evidence; new branch must pass its own CI |
| Bootstrap execution on dedicated VM | NOT_RUN |
| Dedicated identity, effective ACL, egress and secret isolation | NOT_RUN |
| Owner connectivity and exact client permission | NOT_RUN |
| Operational read release and live report acceptance | BLOCKED |
| WordPress read-only bridge, staging tracking and consent | NOT_RUN |
| Ads mutations, publishing, spend and Data Manager ingestion | BLOCKED |
| Independent heartbeat, alert delivery and production monitoring | NOT_RUN |
| Independent security and release QA | NOT_RUN |
| Production decision | NO-GO |

For an incident, retain the stop marker, stop the pilot, revoke only the pilot's approved access if needed through its owner, retain private evidence, and return to the unchanged V14 baseline. Do not delete other files or tasks. Actual rollback and monitoring still require target-specific testing. No scheduler or paid resource is provisioned by this branch. A separate release and explicit approval are required for any live Ads mutation.

See [activation-checklist.md](activation-checklist.md), [operations.md](operations.md), [windows-acceptance.md](windows-acceptance.md) and [final-candidate.md](final-candidate.md). The original V14 source and V15 main remain available unchanged.
