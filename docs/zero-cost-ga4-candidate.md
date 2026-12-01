# Zero additional recurring cost GA4 candidate — NOT RELEASED

Baseline: ef5d427b0d93b34425d01bb96d6724f2b1f96efa.
This branch adds an offline synthetic external-signer probe. It does not
modify the existing HSM acceptance gate, provision an owner key, enable
any live flag, change STOP_ALL_READS, or authorize any provider operation.

## Cost and trust policy

Use the existing desktop OAuth/PKCE/OIDC read-only GA4 route, subject to
Google project entitlements and quotas. KMS/HSM is an application-level
technical acceptance signer, not a GA4 authentication prerequisite.
Cloud KMS requires billing and has recurring active-key fees. Do not
enable billing, order hardware or buy other services. Existing suitable
hardware is a candidate only if its actual cost, trust boundary and
capabilities can be verified. No budget alert is a hard spending cap.

Prefer an already-owned independently controlled hardware-backed P-256
signer with a non-exportable key, owner-controlled signing authorization,
and verified attestation. Microsoft's Windows enterprise certificate
TPM key-attestation feature is RSA-only; a TPM's presence or provider
name cannot establish P-256 attestation or same-user isolation.
A software key in the GA4 runtime profile is not an HSM equivalent.

## Offline compatibility test

Run in an approved existing Python environment with cryptography installed:

    python -m marketing_engine.ga4_signer_probe challenge

Generate a fresh challenge for each check. An independently controlled
signer signs the displayed SHA-256 digest with P-256 ECDSA (prehashed);
export only a PUBLIC SPKI PEM and canonical DER signature.

    python -m marketing_engine.ga4_signer_probe verify NONCE PUBLIC_PEM SIGNATURE_DER

A match establishes interoperability only, not key provenance,
non-exportability, hardware attestation, user presence, or live approval.
The probe uses a separate signature domain. Never transfer private
keys, real approval documents, account IDs, tokens or GA4 results into
this public repository. A successful synthetic test is NOT a live release.

## Required migration and release evidence

1. Verify existing owner-controlled hardware, algorithm and attestation
   chain, key isolation from the runtime, and owner-controlled authorization.
   Establish a trusted pinned key without accepting an editable local
   key or publishing actual owner material. Resolve the exact-public-source
   versus private provisioning boundary before release.
2. Implement a versioned signer profile bound to the signed acceptance
   and exact source. Retain all six protected evidence observations,
   hashes, expiry, scope, CI, runtime, and risk bindings. Never relabel
   non-HSM evidence as HSM. Reject cross-profile substitution and missing
   attestation. Keep old HSM verifier unchanged until migration is reviewed.
3. Update ACL checks, acceptance/execution schema and mandatory crypto
   tests together. Verify tamper, missing/wrong key, expiry, profile drift,
   replay, stop behavior, and crypto dependency failures. Run full pinned
   Windows/Linux regression and exact local operational runtime QA.
4. Verify the actual Google project, OAuth client, principal, property role,
   runtime and owner risk decision. Only after technical acceptance and an
   explicit separate owner release decision may the single read be enabled.
   Keep all other transports and writes disabled.
5. If the zero-cost trust path cannot be established, remain blocked.
   Rollback: retain original main HSM verifier and active stop.

Other potential costs (Gemini grounding, BigQuery, cloud hosting, paid
search APIs and advertising spend) remain separate optional decisions.
This candidate is not a full provider cost audit.

## Primary references

- https://developers.google.com/analytics/devguides/reporting/data/v1/quotas
- https://developers.google.com/identity/protocols/oauth2/native-app
- https://cloud.google.com/kms/pricing
- https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/component-updates/tpm-key-attestation


## Windows read-only provider discovery

Run from the reviewed candidate checkout:

    python -m scripts.windows_signer_capabilities
    python -m unittest discover -s tests -p test_windows_signer_capabilities.py -v

The probe opens only the Microsoft Platform Crypto Provider, reads its
implementation flags, queries ECDSA_P256 and RSA availability, and releases the
provider handle. It does not create, open, export or use keys. The native
capability query uses flags=0 because some implementations reject the silent
flag even for this query. Failed or conflicting hardware/provider observations
are reported as unavailable. Provider-reported capability is not an
authenticated attestation, proof of a TPM-protected key, or independent owner
control. The existing signer, trust, release and stop conditions remain intact.
The six synthetic tests verify the discovery/reporting boundaries; actual
hardware observations belong only in the private runtime evidence record.

Official references:
- https://learn.microsoft.com/en-us/windows/win32/api/ncrypt/nf-ncrypt-ncryptisalgsupported
- https://learn.microsoft.com/en-us/windows/win32/seccng/key-storage-property-identifiers
- https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/component-updates/tpm-key-attestation

A next-stage test must use an explicitly authorized independently controlled
signing environment, verify a non-exportable P-256 key and trusted attestation,
and test owner authorization and challenge interoperability. Do not change
the owner acceptance verifier or provision a persistent key on the runtime
profile merely because this discovery succeeds.

## Independent signer and agency registry reconciliation

A hardware-provider capability check on the reporting runtime is not an
independent signing environment. The zero-additional-cost option remains
an already-owned, independently controlled signer with a non-exportable,
attested P-256 key. Verify the appropriate trusted vendor attestation chain,
exact public key, fresh challenge, usage/export policy, independent access
control and a negative test from the reporting identity. The owner provisions
the trust anchor through a separately controlled release process; an editable
local key or request must not select its own trust anchor. The enterprise CA
TPM attestation route documented by Microsoft is RSA-only. Do not create a
key, substitute software signing, incur charges or relabel local evidence as
Cloud HSM attestation merely to satisfy the existing verifier. An unavailable
independent environment remains a release blocker.

The private pilot and the general clients.json registry are distinct.
Report SEPARATE_PILOT_ONLY, REGISTRY_GA4_NOT_CONFIGURED or REGISTRY_TARGET_MATCHED.
A property assigned to another alias or a conflicting property on the same
alias now blocks the owner context. Local matching is not proof of Google
permissions or ownership. The check does not register customers. Any later
authorized registry edit changes the config digest and requires a fresh
private scope binding and acceptance. Existing release flags, HSM verifier
and stop are unchanged. No actual client identities or runtime evidence
are stored in this public repository.


## Apple iPhone signer feasibility (2026-12-01)

Status: CANDIDATE_ONLY / NOT_PROVISIONED / LIVE_RELEASE_BLOCKED.
An iPhone 16 is hardware-capable, not yet an accepted signing device.
Do not conflate possession of the phone, Face ID, or a successful signature
with attestation of the exact independently controlled key.

| Option | Evidence and limits | Decision |
|---|---|---|
| Native CryptoKit Secure Enclave P-256 with a device-only access-control item and explicit biometric authorization | Can sign a digest directly and produce a DER signature. Ordinary key creation alone does not provide a verified remote attestation of the arbitrary signing key. Free Xcode Personal Team testing requires a Mac and reprovisioning every seven days. | Compatibility experiment only; no assumed production or zero-recurring-maintenance solution. |
| Apple App Attest | Apple certifies its app-specific Secure Enclave key. Its assertions bind clientDataHash to authenticator data, not the existing raw prehashed ECDSA protocol. App ID, provisioning, actual capability and cost must be checked. App integrity is not evidence of per-operation owner presence. | Separate protocol candidate only; no paid membership and no false HSM claim. |
| Apple ACME hardware-bound client certificate and open-source step-ca | Apple documents manual installation on iOS of com.apple.security.acme, with HardwareBound=true, Attest=true, ECSECPrimeRandom and 256-bit key. Open-source step-ca documents Apple device-attest-01 validation. A supported payload and CA do not establish that manual enrollment and the intended client-certificate use work on the exact personal phone. | Preferred feasibility investigation under zero additional cost; not a replacement verifier or provisioned service. |
| Safari/iCloud passkey | WebAuthn user verification is useful for interactive approval; ordinary Apple passkeys may sync and do not establish a specific device-bound attested signing key. WebAuthn assertions have a different signed format. | Not equivalent to the current independent hardware signer requirement. Any revised trust model needs separate explicit design acceptance. |

### Narrow ACME experiment prerequisites

1. Verify the exact phone OS and available independent owner-controlled trust
   path. Select an already authorized, isolated, zero-additional-cost host
   for a pinned and reviewed open-source CA release. No external hosting
   purchase, account registration, software installation, network exposure,
   firewall/DNS change, MDM enrollment, or personal-device configuration
   without specific authority and rollback.
2. First validate only synthetic configurations offline. A future real
   ACME payload must be narrowly scoped to the intended device and purpose.
   Apple documents manual install availability, not proof of successful
   attestation in every enrollment mode. Prefer a short-lived one-time test;
   no general device management, broad trust certificate or unnecessary
   serial/UDID logging. Never publish real device identifiers, certificates,
   tokens, CA keys or private evidence. Restrict the provisioner to the
   exact authorized device before any issuance; trusting the Apple root
   by itself admits unrelated genuine devices.
3. Verify Apple's trusted attestation chain, challenge freshness, exact
   attested key/CSR match, device binding, and the issuing CA and enrollment
   policy. A certificate or mTLS session alone is not a signed approval
   of a specific MarketingEngine payload. Independently verify that the
   runtime cannot authorize in the owner's place. Define and test a
   versioned transaction-approval protocol with explicit owner action,
   exact displayed scope, challenge, expiry, audience, replay protection,
   and a separately provisioned immutable trust binding. Do not pretend
   that an mTLS client certificate can sign the current raw digest from
   JavaScript or that App Attest signs arbitrary CryptoKit keys.
4. Only after the exact protocol and its trust assumptions have been
   accepted, adapt the existing six-evidence-document verifier without
   weakening it, perform negative and real-device tests, verify costs,
   record fresh evidence, and request separate owner release. No live
   Google access or modification to the existing HSM acceptance path.

References checked 2026-12-01:
- https://developer.apple.com/documentation/cryptokit/secureenclave/p256/signing/privatekey
- https://developer.apple.com/documentation/security/protecting-keys-with-the-secure-enclave
- https://developer.apple.com/help/account/basics/about-your-developer-account/
- https://developer.apple.com/documentation/devicecheck/validating-apps-that-connect-to-your-server
- https://developer.apple.com/documentation/devicemanagement/acmecertificate
- https://support.apple.com/en-euro/guide/security/sec8a37b4cb2/web
- https://smallstep.com/docs/step-ca/provisioners/
- https://support.apple.com/en-us/109016
- https://www.w3.org/TR/webauthn/

No device has been enrolled, no profile generated or installed, no keys
created, no CA deployed, no attestation verified, and no live grant issued
by this feasibility decision.


## Windows-only signer candidate: separate users and Windows Hello

Status: DESIGN_AND_SYNTHETIC_COMPATIBILITY_ONLY. No production grant.

The existing Cloud HSM P-256 acceptance profile is unchanged. Windows Hello's
KeyCredential API uses RSA with SHA-256 and PKCS#1 v1.5 signatures; do not
reinterpret an RSA signature as the existing prehashed P-256 signature.
The alternate same-PC model has a narrower trust boundary: it can separate
two Windows user identities under a trusted OS and administrator, but it
cannot provide equivalent independence against a compromised administrator
or a compromised OS. Even an unelevated token from an administrator-group
member is not a genuinely separate standard-user boundary.

Proposed scope: the existing one-report, interactive, read-only GA4 pilot,
not general Ads administration, background OAuth, publication, CRM upload
or customer-wide access. Adoption requires explicit approval of this distinct
threat model and separately verified technical acceptance.

| Requirement | Required evidence before acceptance |
|---|---|
| Zero additional cost | Existing Windows installation and hardware; no subscription, CA service, paid API, new hardware or billing change. |
| Separate runtime identity | Actual standard Windows user, distinct SID from the signing owner, no effective or latent administrator-group membership, no access to owner's credentials, profile or signing app. Verify the full token and local/group membership; an unelevated administrator is insufficient. |
| Trusted owner identity and app | Owner-controlled signing identity and trusted app deployment. The runtime cannot create, replace or invoke the owner's credential or modify approval display, trusted public key, executable, configuration or release rules. Verify access controls and negative cross-user tests with both real identities. |
| Hardware evidence | Read-only capability discovery first; then an explicitly authorized new credential, trusted attestation of the exact RSA key and nonexportability, vendor chain validation and fresh proof. Do not accept software fallback or an attestation-success enum alone. |
| Personal transaction approval | Display the exact client/property, report period, metrics, operation, purpose and expiry in the trusted owner app; require an actual Windows Hello interaction for that exact challenge. Reject canceled, password-fallback, unavailable or cached-only user interaction. A UserConsentVerifier result alone is not a signature or proof of key isolation. |
| Trusted verifier | Establish a separately controlled public-key pin and versioned signature profile, with canonical transaction binding, fresh challenge, expiry, durable atomic one-time use, negative tests and no cross-profile substitution. Keep all six technical evidence bindings and exact source/runtime verification. |
| Restricted Google access | Existing desktop OAuth PKCE S256 and verified principal, exact property, analytics.readonly plus existing identity scopes, one report only, no token persistence, no refresh, no retries, no writes. Verify actual provider entitlements and cost separately. |
| Release and recovery | Preserve stop, exact commit, independent owner decision, protected runtime, readback, replay, crash/recovery and isolated real-device tests. No automatic stop removal, live request, registry change or security-policy relaxation. |

### Tested offline compatibility component

`marketing_engine/windows_hello_probe.py` creates a separate-purpose
five-minute synthetic challenge with a random nonce and intent digest, and
verifies a canonical DER RSA public key against a caller-supplied expected
fingerprint and a PKCS#1 v1.5 SHA-256 signature over the full expected
challenge message. The probe uses a separate domain; the fingerprint is
a compatibility input, not a provisioned production trust anchor. It does
not consume nonces, provision credentials, verify attestation, authenticate
an owner, or authorize a report. Tests cover exact binding, expiration,
tampering, wrong pins, wrong algorithms, accidental double hashing, invalid
inputs and missing cryptography. All seven tests are included in the
mandatory pinned crypto suite.

    python -m unittest discover -s tests -p test_windows_hello_probe.py -v
    python -m scripts.crypto_acceptance

Actual native discovery is separate: KeyCredentialManager.IsSupportedAsync
and UserConsentVerifier.CheckAvailabilityAsync report capability only. A
read-only account membership check must include administrator-group membership,
not merely current token elevation. A successful capability observation is
not proof of key creation, fresh user approval, actual separate account
isolation or hardware attestation.

### Operational next gate

Prepare the dedicated standard account and private runtime only after
explicit local account/setup authorization, with the administrator password
and personal Hello interaction handled exclusively by the owner. Do not
alter the existing Windows account, scheduled monitoring pilot, profile,
credentials, stop or client configuration in place. Validate the native
Hello signing app and attestation path before adopting this alternative.
If the required attestation or trusted same-PC separation cannot be proven,
remain blocked; manual GA4 exports remain a separate zero-additional-cost
fallback. Do not call this equivalent to an independent hardware HSM.

Official references:
- https://learn.microsoft.com/en-us/windows/apps/develop/security/windows-hello
- https://learn.microsoft.com/en-us/uwp/api/windows.security.credentials.keycredentialmanager.issupportedasync
- https://learn.microsoft.com/en-us/uwp/api/windows.security.credentials.keycredential.getattestationasync
- https://learn.microsoft.com/en-us/uwp/api/windows.security.credentials.keycredential.requestsignasync
- https://learn.microsoft.com/en-us/uwp/api/windows.security.credentials.ui.userconsentverifier.checkavailabilityasync
- https://learn.microsoft.com/en-us/windows/security/identity-protection/access-control/local-accounts
- https://developers.google.com/identity/protocols/oauth2/native-app

No new native account, owner key or credential has been provisioned by
this candidate. No actual local user identities, device observations or
private account material are published.
