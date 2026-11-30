# V14 current-profile GA4 read candidate (NOT RELEASED)

One interactive report on the owner's existing non-elevated Windows user.
No background service, OS egress isolation, Ads write, unattended refresh,
persistent tokens or production release. Same-user processes can access its
files/memory. Do not commit actual OAuth documents, account identifiers,
approval records, runtime snapshots, report data, or reviewer private keys.

## Reviewed-scope candidate

The fixed GA4 summary plan is unchanged: exactly sessions, activeUsers,
keyEvents, one approved property, at most 31 completed days, end at least two
UTC days ago. Private ga4-pilot.json schema remains version 1. Preview with
the existing module; no actual provider data or independent acceptance is
implied. Scope digest binds exactly analytics.readonly, openid and email.
Google requires openid plus email or profile; email is the narrower choice.
An email claim may be returned but only the stable subject is used; email
and profile claims are neither stored nor displayed. Accept only the exact
scope set, including the documented URI alias for the same email permission.
The earlier consent for a narrower scope does not approve this added email
scope: obtain explicit consent before any actual grant. If Google will not
issue the exact grant or required ID-token claims, block. Real OAuth
compatibility is NOT_RUN. Prior scope approvals and preparation dossiers
are not valid for the changed scope or commit.

### Signed independent release record

ga4-release.json is a private envelope signed with an independently
provisioned Ed25519 reviewer key, using core.canonical of every field except
signature_b64. The signature binds the policy scope digest, exact config,
client ID and OAuth document digests, independently verified Cloud project
association, expected stable Google subject, exact commit and runtime
inventory, evidence digests and explicit approval of identity scope and
same-user risk. TTL <=30 minutes; max_reports=1; one unique approval ID.
See ga4_release_guard.FIELDS for the strict schema. No signer, actual trust
anchor, release record or release authority is installed. The reviewer must
verify evidence independently (Cloud Console client/project association,
authorized Google principal and GA4 property role, actual runtime contents,
review and consent); signing an arbitrary local self-attestation is not
acceptable. Evidence digests are references, not proof of those checks.
No trust-on-first-use and no local-file or CLI override of the reviewer key.

### Runtime and ACL

Use a separately reviewed exact Windows CPython 3.11 x64 venv executable
and a detached clean checkout outside the runtime venv. Before launch, the
reviewer/owner must verify interpreter and launcher from a trusted source,
Git commit and clean tracked tree, all runtime inventory content including
pinned dependencies and importable bytecode, OS trust and runtime file ACLs.
The signed runtime digest binds that inventory to the specific paths and
commit. No self-issued runtime receipt. Runtime snapshotting is review-only;
the runtime verifier must see an exact match. Do not sign a snapshot until
the independent pre-start checks have passed. In-process checks cannot
establish that a compromised interpreter or same-user process is trustworthy.

Future approved invocation, from a normal owner terminal:
    <absolute reviewed venv python.exe> -I -S -B <absolute reviewed checkout>\scripts\ga4_pilot_launcher.py --run

For offline review only, use the same launcher with --runtime-review followed
by the exact 40-hex commit instead of --run. This emits only a candidate
inventory digest; it does not prove independent runtime acceptance or read
any credentials. Verify the source and runtime against independent trusted
references before signing that digest.

No ambient PATH-selected Python, .pth processing, sitecustomize or user
site, no bare module live execution. The launcher and runtime digest gate
verify the exact import layout; source tree, detached HEAD, base runtime,
venv and fixed OS PowerShell binary inventory are bound. Reviewers must
verify the complete runtime trust boundary before signing; this is not an
OS sandbox. The read-only operational Windows ACL audit is run before
private live reads and at checkpoints. It checks the actual profile and
required files, rejects unexpected owner/ACL principals, null DACL,
non-Allow/conditional ACEs, unsafe links and reparse points. No ACL repair.
A normal Windows system executable may have OS-managed hardlinks; its
specific content remains bound. Do not interpret this as permission to
accept hardlinked private inputs.

### Principal and one-shot lifecycle

After owner types READ plus the signed approval digest, PKCE S256 and
state-protected loopback with a fresh nonce obtain only the exact grant.
Google's discovery and fixed JWKS endpoints are used over TLS without
redirects or proxies. Verify RS256 signature, issuer, audience/presenter,
expiry/issued-at, nonce, access-token hash, and expected stable subject.
No tokeninfo, unverified JWT claims or account-picker identity assumptions.
No token persistence or refresh exchange. Raw identity/credential data is
never returned. The existing separate connectivity diagnostic is unchanged.

The global STOP_ALL_READS flag must be absent only following a separate
reviewed authorized transition; this candidate never removes it. An
exclusive private permanent consumed marker is created before opening the
OAuth browser; concurrent and repeated runs are rejected, even after a
failed or interrupted run. It is never automatically deleted. On success,
denial, cancellation, exception or provider failure, re-arm the global stop
without overwriting any operator stop. A hard kill/power failure may prevent
finally; a present consumed marker blocks every subsequent attempt and the
generic transports stay disabled. Restore the global stop manually after a
crash and review the consumed record; no automatic retry/reuse. Do not
clear it without a new independent release decision and preserved evidence.
A stop cannot recall an already in-flight request. Check ACL, signed
approval, lease, config and stop throughout, runtime before and after.
Return summary only after the stop is re-armed and post-run checks succeed.

## Remaining release gates

CURRENT_PROFILE_GA4_RELEASED=False and TRUSTED_REVIEWER_KEY=None in this
review candidate. Generic transport and validation remain false. No new
credentials, scope or actual API access is authorized by this change.
Complete independent review of exact new code, pinned synthetic tests,
operational ACL and runtime proof, independent project/account/property
role evidence, identity-scope consent and signature provisioning before a
separate reviewed release and controlled stop transition. Real report,
response quality and timezone, exact UI reconciliation and crash/recovery
on the operational runtime remain NOT_RUN. No general production GO.

Official contracts: https://developers.google.com/identity/openid-connect/openid-connect
https://openid.net/specs/openid-connect-core-1_0.html
https://developers.google.com/identity/protocols/oauth2/native-app
https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport