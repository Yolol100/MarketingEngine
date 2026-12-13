-- Run as the owner in a disposable PostgreSQL database only. No persistent roles.
BEGIN;
CREATE ROLE me_tenant_qa_tenant NOLOGIN NOSUPERUSER NOBYPASSRLS;
CREATE ROLE me_tenant_other_fixture NOLOGIN NOSUPERUSER NOBYPASSRLS;
INSERT INTO me.clients(slug,display_name,goal) VALUES ('other_fixture','Other synthetic fixture','QA');
INSERT INTO me.campaigns VALUES ('qa_tenant','111',100),('other_fixture','222',100);
GRANT USAGE ON SCHEMA me TO me_tenant_qa_tenant,me_tenant_other_fixture;
GRANT SELECT ON me.clients,me.campaigns,me.conversions,me.snapshots TO me_tenant_qa_tenant,me_tenant_other_fixture;
GRANT INSERT ON me.conversions TO me_tenant_qa_tenant,me_tenant_other_fixture;
GRANT EXECUTE ON FUNCTION me.record_event(text,text,text,text,timestamptz,bigint) TO me_tenant_qa_tenant,me_tenant_other_fixture;
SET LOCAL ROLE me_tenant_qa_tenant;
DO $$ BEGIN
 IF (SELECT count(*) FROM me.clients)<>1 OR (SELECT count(*) FROM me.campaigns)<>1 OR EXISTS(SELECT FROM me.campaigns WHERE client='other_fixture') THEN RAISE EXCEPTION 'RLS_READ_LEAK'; END IF;
 IF NOT me.record_event('qa_tenant',repeat('a',64),'booking','111','2026-01-01T00:00:00Z',NULL) THEN RAISE EXCEPTION 'OWN_WRITE_FAILED'; END IF;
 BEGIN
  PERFORM me.record_event('other_fixture',repeat('b',64),'booking','222','2026-01-01T00:00:00Z',NULL);
  RAISE EXCEPTION 'RLS_WRITE_LEAK';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
SET LOCAL ROLE me_tenant_other_fixture;
DO $$ BEGIN
 IF (SELECT count(*) FROM me.clients)<>1 OR (SELECT count(*) FROM me.campaigns)<>1 OR EXISTS(SELECT FROM me.conversions) THEN RAISE EXCEPTION 'RLS_CROSS_TENANT'; END IF;
END $$;
RESET ROLE;
ROLLBACK;
SELECT 'RLS_QA_OK' AS result;
