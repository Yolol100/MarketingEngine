-- Apply after migrations in marketingengine_staging as the database owner.
-- The worker password is read from a Podman secret mount; it is never committed.
BEGIN;
DO $$
DECLARE pw text;
BEGIN
 IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname='me_tenant_qa_tenant') THEN
  CREATE ROLE me_tenant_qa_tenant NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
 END IF;
 IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname='me_worker') THEN
  pw := rtrim(pg_catalog.pg_read_file('/run/secrets/me-pg-worker-password'), E'\n');
  IF length(pw)<32 THEN RAISE EXCEPTION 'WORKER_SECRET_INVALID'; END IF;
  EXECUTE format('CREATE ROLE me_worker LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5 PASSWORD %L',pw);
 END IF;
END $$;
REVOKE ALL ON DATABASE marketingengine_staging FROM PUBLIC;
GRANT CONNECT ON DATABASE marketingengine_staging TO me_worker;
GRANT me_tenant_qa_tenant TO me_worker;
GRANT USAGE ON SCHEMA me TO me_tenant_qa_tenant;
GRANT SELECT ON me.clients,me.tasks,me.reports,me.audit_log TO me_tenant_qa_tenant;
GRANT INSERT,UPDATE ON me.tasks TO me_tenant_qa_tenant;
GRANT INSERT ON me.reports,me.audit_log TO me_tenant_qa_tenant;
GRANT EXECUTE ON FUNCTION me.enqueue_task(text,text,text),
 me.claim_task(text),me.finish_task(text,text,text,uuid,text) TO me_tenant_qa_tenant;
ALTER ROLE me_worker SET statement_timeout='5s';
ALTER ROLE me_worker SET lock_timeout='2s';
ALTER ROLE me_worker SET idle_in_transaction_session_timeout='10s';
ALTER ROLE me_worker SET search_path='pg_catalog';
ALTER ROLE me_tenant_qa_tenant SET search_path='pg_catalog';
COMMIT;
