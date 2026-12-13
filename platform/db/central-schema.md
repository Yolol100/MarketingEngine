# Central platform schema candidate

Migration 003.sql extends the existing CRM tables with eleven tenant-scoped tables and an offline-only queue. Budget amounts can be unknown; empty provider results cannot contain synthetic zero metrics. Account identifiers are private references, not credentials. RLS applies to non-owner, non-BYPASSRLS tenant roles. Application grants and role provisioning require separate review; a superuser or table owner is not a tenant security boundary.

The queue has one key per tenant, task kind and slot. Claims use FOR UPDATE SKIP LOCKED and a unique claim ID. An unknown outcome stays RECONCILE_REQUIRED, never requeued automatically. The candidate accepts no LIVE_PASS task completion. SQL functions are invoker functions and grants must be limited to the dedicated worker; direct UPDATE privileges are not a complete state-machine authorization boundary. No PostgreSQL worker or n8n timer is activated by the migration.

Use bash platform/qa_pg.sh on a dedicated QA host with an existing local PostgreSQL 16 Alpine image. The script creates a disposable network-isolated, resource-limited, non-root container and restores a backup into a separate fixture database; no actual client data, ports or persistent database. Do not run against a production database. The existing SQLite worker remains an offline fixture, not a second deployed planner.
