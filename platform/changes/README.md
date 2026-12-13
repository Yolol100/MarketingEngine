# Campaign recovery test matrix

All fourteen cases are deterministic in-memory or local SQLite fixtures. No provider transport, credentials, customer account, production campaign or actual budget is touched. Each successful case is SIMULATED_PASS, not live recovery evidence.

1. Pre-commit timeout: no state change.
2. Unknown write acknowledgement: reconcile by readback, never replay.
3. Concurrent writes: exactly one claim succeeds.
4. Expired authorization: block before write.
5. Missing fingerprint: fail closed.
6. Duplicate run: idempotency key prevents replay.
7. Budget overrun: cap blocks.
8. Wrong customer/campaign: target binding blocks.
9. Database failure: no write.
10. Network break after commit: unknown outcome stays pending until readback.
11. Process restart: durable local ledger recovers pending state.
12. Emergency stop: blocks new writes but permits a verified safe restore.
13. Failed rollback: reconcile before a deliberate retry.
14. Restore readback mismatch: keep recovery pending until independent verification.

Run: python -B -m unittest discover -s platform/changes -v
