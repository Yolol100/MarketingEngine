# V14 current-profile GA4 read candidate (NOT RELEASED)

One interactive report on the owner's existing non-elevated Windows user.
The profile root is resolved with the Windows Known Folder API for the current
process token; LOCALAPPDATA environment overrides are ignored. If both the
modern and legacy Windows folder APIs fail, the run blocks rather than falling
back to an environment value. No background service, OS egress isolation, Ads
write, unattended refresh, persistent tokens or production release. Same-user
processes can access its files/memory. Do not commit actual OAuth documents,
account identifiers, approval records, runtime snapshots, report data, or
reviewer private keys.

## Start: one read-only status check

Use the existing reviewed absolute interpreter and launcher:

    <absolute reviewed venv python.exe> -I -S -B <checkout>\scripts\ga4_pilot_launcher.py --owner-release-check

The exact detached local commit is selected automatically; an explicit 40-hex
commit is still accepted. The checker compares it with the fixed PR, source,
CI and Codex evidence. No credentials, Google calls or activation. Follow
next_action in the JSON: verify the PR/checkout, check CI or review, or prepare
owner consent. Technical release and live_release_ready remain blocked/false,
even if automated code QA passes.

Only after clear automated QA, --owner-consent <exact commit> records local
consent preparation. It is not a live authorization. See the release gates
below for independent evidence still required. Keep STOP_ALL_READS.flag intact.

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

ga4-release.json schema version 2 is a private envelope signed with an
independently provisioned Ed25519 reviewer key, using core.canonical of every
field except signature_b64. Version 1 envelopes are rejected. The signature
binds the policy scope digest, exact config, client ID and OAuth document
digests, explicit Console-observed project_id and project_number, independent
project evidence digest, expected stable Google subject, exact commit and runtime
inventory, evidence digests and explicit approval of identity scope and
same-user risk. TTL <=30 minutes; max_reports=1; one unique approval ID.
See ga4_release_guard.FIELDS for the strict schema. No signer, actual trust
anchor, release record or release authority is installed. The reviewer must
verify evidence independently (Cloud Console client/project association,
authorized Google principal and GA4 property role, actual runtime contents,
review and consent); signing an arbitrary local self-attestation is not
acceptable. Evidence digests are references, not proof of those checks.
The verifier compares the signed project ID to the fixed policy and, for this
restricted desktop-client format, checks the signed positive decimal project
number against the exact client's numeric prefix. This consistency check is
not an authoritative Google association by itself: the reviewer must verify
the actual client in the selected project's Console client list and record
the project ID/number from independent Console evidence, not infer either
from the locally editable OAuth file or the prefix. No broader scope is
requested for project lookup. No trust-on-first-use and no local-file or CLI
override of the reviewer key.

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
failed or interrupted run. It is never automatically deleted. An outer live
attempt boundary now begins before policy loading, preview, ACL, approval,
runtime and lease checks. If the stop is already present at entry, the attempt
blocks without touching it. If it is absent following an authorized stop
transition, the outer finally path re-arms it on success, pre-lease failure,
cancellation, provider failure and postflight failure. Stop creation is
exclusive and never overwrites an operator-created marker. The inner lease
retains its own idempotent re-arm. A hard process kill or power failure may
still prevent Python finally from running. The exclusive private
ga4-pilot.attempted marker is reserved and flushed at live-attempt entry,
before policy reads and before the OAuth lease. Any existing attempt marker,
even empty, blocks reentry and re-arms the stop. The marker is never cleared
automatically. Restore the global stop manually after a hard crash and
preserve both attempt and consumed records; no automatic retry/reuse.
A future authorized stop transition must also address the interval before
the launcher enters this boundary. No activation or new release authority
is provided by this change.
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

## Owner-operated automated release preparation (alternative design, NOT ACTIVE)

No external human reviewer or signing key is needed for the **preparation**
workflow. Code QA and owner permission are distinct. The machine independently
reads the fixed public GitHub repository over TLS (no token or redirects).
The verifier pins the repo/PR/base/head, Codex app and bot numeric identities,
summary comment, exact commit and workflow blob, newest exact-head push run,
all four matrix jobs and mandatory steps. It requires the genuine bot's
completed exact-head no-findings state and refuses unknown, running, stale,
failed, missing or modified evidence. This is automated code QA, not a
separate security-review certification or operational runtime acceptance.
The bot's current machine-readable comment format is not a standard stable
public release contract: changes or deleted comments fail closed.

Use a fresh detached checkout with core.autocrlf=false from the fixed repo.
No ignored bytecode, extra files, symlinks, or worktree indirection.
The verifier compares the entire checkout (except .git metadata) byte for
byte with the GitHub tree's blob identities, including the fixed CI workflow.
An owner-approved source hash alone is not accepted.

The start command above includes separate PR, source, CI and Codex states.
A pass is **automated code QA only**, using public GitHub endpoints.

The local non-elevated owner-consent preparation binds the displayed private
scope, exact commit, review/CI evidence, client/config digests and runtime
inventory to a fresh typed CONSENT challenge with 30-minute validity.
The program rechecks all evidence and creates only a private, create-only
ga4-owner-consent-<commit-prefix>.json receipt. Never share it publicly.
It does not create ga4-release.json or sign an independent-review assertion.
The existing live gate and all transport flags stay disabled.

### Migration and acceptance boundary

The consent receipt is not proof of technical release. Before a separately
reviewed owner-operated live route replaces the old signer architecture,
complete authoritative Google project/client and authorized-principal/property
binding, trusted pre-start interpreter/dependency provenance (not just an
in-process inventory), and controlled one-shot stop transition with rollback.
Code must verify authoritative evidence, not accept an editable PASS field.
Re-read independent QA at release/checkpoints. Preserve exact grant scope,
PKCE/OIDC signature and subject verification, private ACL, expiry, replay
protection, global stop, response quality, and no-write guarantees. The owner
may approve the operation and accept same-user risk; the owner cannot
manufacture independent QA or Google identity evidence. The separate human
signing-key requirement remains in the disabled legacy --run route until
that reviewed migration is complete. No activation is implemented here.

## Owner-operated offline pilot candidate (Python 3.14.10)

The separate scripts/ga4_owner_pilot_launcher.py --check path uses the
pinned public GitHub source and CI checks, without a Codex/reviewer
signature prerequisite. It labels review NOT_REQUIRED_OWNER_POLICY,
not an independent security review. The private scope binding references
the owner's risk-acceptance record by SHA-256 and binds the exact
GA4 plan, local config and OAuth document. It is NOT an authorization.
A fresh interactive challenge binds exact candidate, scope, QA and
runtime; the offline reservation primitive persists the attempt and
one-time lease while the global stop is still present. It never removes
the stop. An operator stop remains effective and is restored on ordinary
exit; crash/replay requires a new expressly authorized recovery decision.
A report claim is also create-only. No provider operation is wired into
this candidate and no live flags are changed. A separate actual launch
decision requires patched OpenSSL runtime, authoritative Google
project/client and principal binding, and final owner consent. Existing
signed legacy route remains disabled. Same-user process isolation is not
provided. Neither a local PASS record nor risk acceptance is a release.

## Owner-operated single-report execution candidate (NOT RELEASED)

The Windows 3.14 launcher now recognizes a separate --run candidate. It
blocks before profile reads, prompts, or Google access unless the separate
live release gate is provisioned. The technical acceptance authority is
intentionally unprovisioned; flipping the candidate flag alone does not
authorize a report. No second reviewer signature or new Codex review is a
prerequisite for this owner-operated design.

A future trusted acceptance source must establish actual runtime provenance
and live-risk acceptance, plus authoritative Google Console project/client
association, expected stable subject, and GA4 property role evidence. The
candidate checks exact commit/CI/runtime/scope/config/OAuth/risk bindings,
positive numeric project number and a short validity interval. A local
editable PASS receipt or an OAuth client ID prefix alone is insufficient.
The owner personally confirms the fresh challenge in a non-elevated local
terminal. The lease and attempt records are created while the stop exists.

No code automatically removes the stop. An explicit operator transition
after reservation and a second challenge are required before the first
Google call. A premature or changed stop, missing consent, expiration,
record tampering or context drift blocks. The stop is polled during the
browser wait and before identity discovery/key requests; an already
in-flight request cannot be recalled. The candidate uses one PKCE S256
authorization code exchange, exact OIDC/read-only scopes, signed ID token
verification with the expected subject, and a fixed one-row GA4 summary.
The report claim is persisted before its sole request; no retry, refresh
exchange, token persistence or other provider transport is allowed. Stop
and permanent records are rechecked before any aggregate output. A hard
kill cannot run finally; permanent reservations prevent replay and any
recovery requires a new explicit authorized decision.

Synthetic tests use only temporary profiles, fake browser/provider
responses, and real RSA signature verification with generated test keys.
They do not establish actual Google-side binding or production acceptance.
The technical authority remains absent, all live flags stay false, and
the existing global stop is not altered by offline testing.

## Main-branch owner preflight policy

After the offline owner candidate was merged, the preparation gate now
verifies the exact detached main commit, the recorded PR #4 merge and
ancestry, the exact source tree and the push-triggered main CI run. It
pins the merged main workflow separately from the original pilot workflow
and requires the RC15 native Task Scheduler validate-only CI step as well
as the pilot bootstrap and synthetic Chrome checks. This is automated
owner-only code QA, not an independent review and not a live release.
It does not provision the missing technical acceptance source, establish
Google project/client/principal/property roles, remove the global stop,
or enable OAuth/provider transport.

## Owner-signed live technical acceptance

The live single-report route accepts a canonical owner envelope signed
by a Cloud KMS HSM key using ECDSA P-256 with SHA-256
(EC_SIGN_P256_SHA256). Cloud KMS Ed25519 is software-only and must not be
used where HSM protection is required. The private key is generated and
retained by Cloud HSM, never by MarketingEngine. The source-pinned public
key is a 65-byte X9.62 uncompressed P-256 point. The signed message is
SHA-256 hashed before the Cloud KMS asymmetricSign operation; the returned
DER ECDSA signature is encoded as lowercase hex in the envelope.

Six separately protected owner-observation documents bind the Google
Cloud project/OAuth client, verified stable Google subject, read-only GA4
property role, exact live runtime/security disposition, and explicit
same-user/live-risk decision. Every document has a source-artifact SHA-256,
observation time, exact claims and is itself SHA-256-bound into the signed
envelope. Observations expire after 24 hours; the signed envelope expires
within 30 minutes. The existing validation additionally binds the exact
main commit, CI evidence, runtime fingerprint, OAuth document, config,
risk record, report scope, property and maximum one report.

These are owner attestations of observed evidence, not Google-signed
attestations. The application verifies the signed evidence hash and the
owner's explicit HSM-attestation verification claim; it does not itself
validate Google's HSM attestation certificate chain. The public key and
six evidence documents are not yet provisioned. Therefore
OWNER_TECHNICAL_ACCEPTANCE remains fail-closed.
The helper scripts/ga4_owner_key_export.py accepts only a P-256 public PEM
and emits the 65-byte uncompressed point as hex; it rejects private PEM
and other curves.

Use an owner-managed Google Cloud project and a dedicated key ring in
europe-west4 (Netherlands), with purpose ASYMMETRIC_SIGN, algorithm
EC_SIGN_P256_SHA256 and protection HSM. Keep project IDs, OAuth client IDs,
key resource names and public-key bytes out of this public repository.
The owner needs roles/cloudkms.publicKeyViewer on the key to export the
public point and roles/cloudkms.signer to sign the owner envelope. The
application only verifies signatures and does not need KMS credentials.
Cloud KMS API enablement, billing verification and key creation are
owner-controlled prerequisites. No key, API, IAM binding, OAuth grant,
live transport or stop transition is created by this code change.

HSM P-256 key versions are currently priced at USD 2.50/month per active
version for the first 2,000 active versions. The published USD 0.03 per
10,000 operations rate on the Cloud KMS price table applies to KMS
Encrypt/Decrypt operations; it is not listed as an HSM signing fee.
Confirm current pricing and billing treatment before provisioning.
