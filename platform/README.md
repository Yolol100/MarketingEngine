# Marketing platform staging candidate

Imported and anonymized offline QA fixtures. No customer names, credentials, account IDs, live writes, scheduling service or public endpoints. Existing provider release locks remain unchanged.

Run python -B -m unittest discover -s tests -p test_marketing_platform_qa.py -v from the checkout. Run python -B -m scripts.marketing_platform_qa for the fixed-plan census (not live collection). In an isolated PostgreSQL 16 database apply db/001.sql, db/002.sql, repeat both, then run db/verify.sql and db/verify_rls.sql as its owner. Test roles are transaction-local. Tenant accounts must not own tables, be superusers or have BYPASSRLS. Provision tenant logins and grants separately after review. The SQLite queue remains a single-host fixture, not a deployed PostgreSQL/n8n worker.

External release prerequisites: approved Ads client/MCC grant, independently verified GA4 event reception, and a separately authorized GTM test container. Keep secrets and actual runtime configuration in the existing private backend, never Git. A missing or empty response is not zero.
