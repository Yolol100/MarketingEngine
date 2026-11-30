# RC8: offline durable replay reservation (NO-GO for production)

The internal `marketing_engine.replay_guard` component is intentionally not
connected to a CLI, provider transport or approval issuer. It provides a
SQLite reservation primitive for synthetic testing of future executor behavior.
It does not validate an Ed25519 signature, account, actor, expiry, payload or
budget. The existing external approval contract remains authoritative.

- `initialize(path, identity)` explicitly creates a new database; it never
  overwrites an existing database. Use a private directory outside any Git
  checkout and a separately pinned 32-character lowercase hex ledger identity.
- `reserve(path, identity, approval_id, nonce, payload_sha256)` atomically
  consumes the approval ID and nonce in a single transaction. Both keys are
  globally unique, including across potential issuers. IDs are hashed and no
  raw identifiers or payload are returned. A duplicate blocks even when the
  payload matches; no automatic retry or release is possible.
- `inspect(...)` checks the exact binding. A reservation only requires
  reconciliation; it does not establish provider execution. No reservation
  is not authorization. Different payload or key binding blocks.
- Missing/changed/corrupt/locked databases, unexpected schema and identity
  fail closed. A commit error or uncertain readback requires reconciliation,
  never a new approval or recreated database as a retry workaround.

SQLite uses an immediate transaction, full synchronous rollback-journal mode
and explicit existing-file open. Private-path checks and POSIX permissions
are defense in depth, not an OS-level sandbox. Windows effective ACLs, durable
storage guarantees, disk-full/power-loss behavior, cross-process concurrency
on the dedicated identity and backup/restore protection still require actual
runtime validation. A restored old database with the same identity cannot be
detected reliably by this component alone. External monotonic state and a
reviewed recovery policy are mandatory before release. No new signing key,
real approval, scheduler or transport release is introduced.

Run only synthetic tests from a reviewed checkout:

    python -m unittest discover -s tests -p test_replay_guard.py -v

The tests use temporary databases, including concurrent callers and a separate
process. Do not run the primitive against an operational approval or database.
The existing STOP_ALL_READS.flag and both transport-release flags are unchanged.
