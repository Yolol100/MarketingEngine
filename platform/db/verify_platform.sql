-- Disposable owner-run QA. Transaction rolls back all fixture rows and roles.
BEGIN;
CREATE ROLE me_tenant_qa_tenant NOLOGIN NOSUPERUSER NOBYPASSRLS;
CREATE ROLE me_tenant_platform_other NOLOGIN NOSUPERUSER NOBYPASSRLS;
INSERT INTO me.clients(slug,display_name,goal) VALUES ('platform_other','Other fixture','QA');
INSERT INTO me.domains VALUES ('qa_tenant','example.com'),('platform_other','example.org');
INSERT INTO me.campaigns VALUES ('qa_tenant','111',100),('platform_other','222',100);
INSERT INTO me.google_profiles(client,provider,profile_key,resource_ref) VALUES ('qa_tenant','ads','example','fixture-only');
INSERT INTO me.goals VALUES ('qa_tenant','book','booking');
INSERT INTO me.budget_periods VALUES ('qa_tenant','2026-01-01','2026-02-01',NULL,'EUR');
INSERT INTO me.keyword_daily(client,campaign_id,keyword_id,day,state) VALUES ('qa_tenant','111','333','2026-01-01','EMPTY_UNCONFIRMED');
SELECT me.record_event('qa_tenant',repeat('a',64),'booking','111','2026-01-01T00:00:00Z',NULL);
INSERT INTO me.lead_states VALUES ('qa_tenant',repeat('a',64),'CONFIRMED','2026-01-01T00:00:00Z');
INSERT INTO me.reports(client,report_key,source_provider,observed_at,state) VALUES ('qa_tenant','fixture.ga4','ga4','2026-01-01T00:00:00Z','EMPTY_UNCONFIRMED');
INSERT INTO me.change_plans VALUES ('qa_tenant','00000000-0000-4000-8000-000000000001','111',repeat('a',64),repeat('b',64),100,'SIMULATED');
INSERT INTO me.recovery_points VALUES ('qa_tenant','00000000-0000-4000-8000-000000000001',repeat('a',64),repeat('a',64),'SIMULATED_RESTORED');
INSERT INTO me.audit_log VALUES ('qa_tenant','00000000-0000-4000-8000-000000000002','2026-01-01T00:00:00Z','FIXTURE_QA',NULL);
DO $$ BEGIN
 BEGIN
  INSERT INTO me.reports(client,report_key,source_provider,observed_at,state,metrics) VALUES
   ('qa_tenant','fixture.falsezero','ga4','2026-01-01T00:00:00Z','EMPTY_UNCONFIRMED','{"sessions":0}');
  RAISE EXCEPTION 'FALSE_ZERO_NOT_BLOCKED';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  INSERT INTO me.tasks(client,task_kind,slot,state,claim_id,claimed_at,finished_at)
   VALUES ('qa_tenant','daily','invalid-null-result','DONE','00000000-0000-4000-8000-000000000003',clock_timestamp(),clock_timestamp());
  RAISE EXCEPTION 'NULL_TERMINAL_RESULT';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  INSERT INTO me.keyword_daily(client,campaign_id,keyword_id,day,state,impressions,clicks,cost_micros,conversions)
   VALUES ('qa_tenant','111','invalid-nan','2026-01-01','DATA',1,1,1,'NaN');
  RAISE EXCEPTION 'NAN_METRIC';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  INSERT INTO me.keyword_daily(client,campaign_id,keyword_id,day,state) VALUES ('platform_other','111','333','2026-01-01','EMPTY_UNCONFIRMED');
  RAISE EXCEPTION 'CROSS_TENANT_CAMPAIGN';
 EXCEPTION WHEN foreign_key_violation THEN NULL; END;
END $$;
GRANT USAGE ON SCHEMA me TO me_tenant_qa_tenant,me_tenant_platform_other;
GRANT SELECT ON ALL TABLES IN SCHEMA me TO me_tenant_qa_tenant,me_tenant_platform_other;
GRANT INSERT,UPDATE ON me.tasks TO me_tenant_qa_tenant,me_tenant_platform_other;
GRANT EXECUTE ON FUNCTION me.enqueue_task(text,text,text),me.claim_task(text),me.finish_task(text,text,text,uuid,text) TO me_tenant_qa_tenant,me_tenant_platform_other;
SET LOCAL ROLE me_tenant_qa_tenant;
DO $$
DECLARE job record; n integer;
BEGIN
 IF (SELECT count(*) FROM me.domains)<>1 OR EXISTS(SELECT FROM me.domains WHERE client='platform_other') THEN RAISE EXCEPTION 'RLS_DOMAIN_LEAK'; END IF;
 IF NOT me.enqueue_task('qa_tenant','15m','fixture-slot') OR me.enqueue_task('qa_tenant','15m','fixture-slot') THEN RAISE EXCEPTION 'TASK_DEDUPE_FAILED'; END IF;
 IF NOT me.enqueue_task('qa_tenant','post-change','fixture-change') THEN RAISE EXCEPTION 'POST_CHANGE_MISSING'; END IF;
 SELECT * INTO job FROM me.claim_task('qa_tenant');
 IF job.task_kind IS DISTINCT FROM 'post-change' THEN RAISE EXCEPTION 'PRIORITY_FAILED'; END IF;
 IF me.finish_task('qa_tenant',job.task_kind,job.slot,'00000000-0000-4000-8000-000000000000','OFFLINE_PASS') THEN RAISE EXCEPTION 'WRONG_CLAIM_ACCEPTED'; END IF;
 IF me.finish_task('qa_tenant',job.task_kind,job.slot,job.claim_id,'LIVE_PASS') THEN RAISE EXCEPTION 'LIVE_CLAIM_ACCEPTED'; END IF;
 IF NOT me.finish_task('qa_tenant',job.task_kind,job.slot,job.claim_id,'OFFLINE_PASS') THEN RAISE EXCEPTION 'COMPLETE_FAILED'; END IF;
 IF me.finish_task('qa_tenant',job.task_kind,job.slot,job.claim_id,'OFFLINE_PASS') THEN RAISE EXCEPTION 'DUPLICATE_COMPLETE'; END IF;
 SELECT * INTO job FROM me.claim_task('qa_tenant');
 IF job.task_kind IS DISTINCT FROM '15m' OR NOT me.finish_task('qa_tenant',job.task_kind,job.slot,job.claim_id,'FAILED') THEN RAISE EXCEPTION 'UNKNOWN_OUTCOME_FAILED'; END IF;
 SELECT count(*) INTO n FROM me.claim_task('qa_tenant');
 IF n<>0 OR (SELECT count(*) FROM me.tasks WHERE state='RECONCILE_REQUIRED')<>1 THEN RAISE EXCEPTION 'BLIND_REPLAY'; END IF;
 BEGIN
  PERFORM me.enqueue_task('platform_other','daily','forbidden');
  RAISE EXCEPTION 'CROSS_TENANT_QUEUE';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
SET LOCAL ROLE me_tenant_platform_other;
DO $$ BEGIN
 IF (SELECT count(*) FROM me.domains)<>1 OR EXISTS(SELECT FROM me.tasks) OR EXISTS(SELECT FROM me.reports) OR EXISTS(SELECT FROM me.change_plans) OR EXISTS(SELECT FROM me.audit_log) THEN RAISE EXCEPTION 'RLS_PLATFORM_LEAK'; END IF;
END $$;
RESET ROLE;
ROLLBACK;
SELECT 'PLATFORM_QA_OK' AS result;
