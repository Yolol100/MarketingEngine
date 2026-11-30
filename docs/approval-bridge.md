# RC9: external signed approval bridge (offline only)

The Google Ads operator approval contract v1.0 remains authoritative. The
internal `marketing_engine.approval_bridge` adapter supports only the existing
`ads.mutation_paused` plan, `CREATE_PAUSED`, and `TEST`. It does not issue
approvals, authenticate an external principal, fetch account/budget state, or
execute a provider request. No CLI, new transport or operational credentials.

`payload(cfg, client, params, baseline)` reconstructs an internal signing
payload from the fixed planner. The baseline must match the exact Ads account
and existing campaign-budget resource; it declares the amount, daily/monthly
caps in integer micros, currency and TEST environment. The signed payload
also binds the client, config digest, validateOnly plan digest, HTTP method,
URL, login customer ID and proposed non-validation request body. It is not the
same digest as the raw provider body or the earlier RC6 intent fingerprint.
The external contract canonicalizes UTF-8 JSON without ASCII escaping or floats.
The canonical payload is not emitted by an engine CLI.

`review(..., trusted_public_keys=..., authenticated_actor_id=...,
expected_approver_role=..., now=...)` accepts the exact external v1.0 envelope,
checks the reconstructed payload, scope, budget limits, actor, role, expiry
(maximum 30 minutes), pinned 32-byte issuer public key and canonical Ed25519
signature. Trust inputs must be provided by a future independently trusted
runtime, not selected by the envelope or an untrusted caller. The returned
`SIGNED_INTENT_CHECK_ONLY` never authenticates that runtime context or grants
permission to execute. An unavailable cryptography backend blocks.

`reserve_fixture(...)` verifies the signature/context before recording a
reservation in the RC8 temporary replay ledger. Duplicate approval IDs or
nonces block. The reservation is irrevocable and no result can dispatch a
request. Use only synthetic approvals and temporary databases. This is not an
operational replay/approval workflow and does not solve database rollback.

Tests use ephemeral synthetic signing keys, never an actual issuer or stored
private key. The base environment remains dependency-free; signature tests
require an already available reviewed `cryptography` installation and are
explicitly skipped if absent. The remaining tests verify plan binding, budget
validation and fail-closed behavior without it. The RC10 pinned synthetic acceptance environment is documented in
[crypto-acceptance.md](crypto-acceptance.md). CI must run all seven approval
bridge tests without skips in that environment. A hash-pinned test dependency
set is not a production runtime release or a full supply-chain audit. Actual
target acceptance and current vulnerability review remain required.

Still required: external human approval service with separately pinned and
rotatable trust keys; trusted clock and actor/role/account verification;
provider validation and current baseline; replay storage and recovery policy;
network boundary, budget watchdog, readback and independent QA. All real
provider reads, validation transports and writes remain disabled. No change to
STOP_ALL_READS.flag. No Ads approval is applied to Data Manager or Gemini.
