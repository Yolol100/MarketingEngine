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
