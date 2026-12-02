# Zero-cost GA4 signer feasibility — offline only

The existing technical acceptance verifier, HSM key requirement, live-release flags and stop marker remain unchanged. The following diagnostics test compatibility only. They neither replace the production verifier nor establish an authorized account, hardware attestation, key provenance, independent owner control or spending entitlement.

## Read-only and synthetic checks

- `python -m marketing_engine.ga4_signer_probe challenge`: a fresh synthetic P-256 prehashed SHA-256 compatibility challenge.
- `python -m marketing_engine.ga4_signer_probe verify NONCE PUBLIC_PEM SIGNATURE_DER`: verify a public P-256 key and canonical DER signature. Use explicitly approved public-key/signature files outside Git; never supply a private key or an actual acceptance document.
- `python -m scripts.windows_signer_capabilities`: on Windows, query the existing platform crypto provider's implementation flags and algorithm support. No key is created, opened or used.
- `python -m unittest discover -s tests -p test_windows_hello_probe.py -v`: synthetic RSA challenge compatibility tests, not actual Windows Hello user authentication.
- `python -m scripts.crypto_acceptance`: mandatory pinned cryptographic suite, including existing Ads/GA4 acceptance and these offline probe tests.

The owner preparation path now checks that a pilot GA4 property is not mapped to another client alias, and blocks conflicts with the configured alias. It reports whether the property is separately scoped, unconfigured in that alias, or an exact registry match. This does not grant actual Google access or change the registry.

## Remaining release requirements

A suitable already-owned signer must be independently controlled, non-exportable and attestable; compatibility or a provider-reported hardware flag is insufficient. Windows Hello RSA and Apple attestation proposals use distinct protocols and do not satisfy the existing P-256 HSM verifier. Same-PC separation cannot defend against a compromised OS or administrator. No actual key, certificate, account, app, phone profile, CA, or native signing service is provisioned.

Before changing the trust model, obtain explicit design acceptance, verify exact hardware and trusted attestation, prove runtime/owner separation, bind the exact displayed scope, identity, expiry and nonce, validate all six protected evidence documents, test atomic replay/crash handling, and repeat provider, runtime, privacy and cost acceptance. No billing, hardware purchase, new service, automatic stop removal, or paid fallback. If any gate is missing, remain blocked; existing authorized manual exports are a distinct fallback.

The detailed earlier design alternatives and references remain in the [original reviewed candidate](https://github.com/Yolol100/MarketingEngine/blob/25174a3203f5415e0e69ecd95adcd6145f5ed6ff/docs/zero-cost-ga4-candidate.md). They are historical proposals, not current entitlement or cost evidence.
