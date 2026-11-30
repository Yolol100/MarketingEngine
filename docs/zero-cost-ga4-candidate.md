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
