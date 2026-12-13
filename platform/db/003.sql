-- Staging candidate. No grants, provider calls or external writes.
BEGIN;
SELECT pg_advisory_xact_lock(178801,1);
CREATE TABLE IF NOT EXISTS me.domains (
 client text NOT NULL REFERENCES me.clients(slug),
 domain text NOT NULL CHECK(length(domain) BETWEEN 3 AND 253 AND domain ~ '^[a-z0-9.-]+$'),
 PRIMARY KEY(client,domain)
);
CREATE TABLE IF NOT EXISTS me.google_profiles (
 client text NOT NULL REFERENCES me.clients(slug),
 provider text NOT NULL CHECK(provider IN ('ads','ga4','gsc','gtm')),
 profile_key text NOT NULL CHECK(length(profile_key) BETWEEN 1 AND 120),
 resource_ref text NOT NULL CHECK(length(resource_ref) BETWEEN 1 AND 512),
 state text NOT NULL DEFAULT 'NOT_RUN' CHECK(state IN ('NOT_RUN','BLOCKED_AUTH','BLOCKED_PERMISSION','LIVE_PASS','EMPTY_UNCONFIRMED','FAILED')),
 writes_enabled boolean NOT NULL DEFAULT false CHECK(NOT writes_enabled),
 PRIMARY KEY(client,provider,profile_key)
);
CREATE TABLE IF NOT EXISTS me.goals (
 client text NOT NULL REFERENCES me.clients(slug),
 goal_key text NOT NULL CHECK(length(goal_key) BETWEEN 1 AND 80),
 event_kind text NOT NULL CHECK(event_kind IN ('lead','form','call','whatsapp','order','booking')),
 PRIMARY KEY(client,goal_key)
);
CREATE TABLE IF NOT EXISTS me.budget_periods (
 client text NOT NULL REFERENCES me.clients(slug),
 period_start date NOT NULL CHECK(isfinite(period_start)),
 period_end date NOT NULL CHECK(isfinite(period_end) AND period_end>period_start),
 limit_cents bigint CHECK(limit_cents>=0),
 currency text NOT NULL DEFAULT 'EUR' CHECK(currency='EUR'),
 PRIMARY KEY(client,period_start,period_end)
);
CREATE TABLE IF NOT EXISTS me.keyword_daily (
 client text NOT NULL,
 campaign_id text NOT NULL,
 keyword_id text NOT NULL CHECK(length(keyword_id) BETWEEN 1 AND 80),
 day date NOT NULL CHECK(isfinite(day)),
 state text NOT NULL CHECK(state IN ('DATA','EMPTY_UNCONFIRMED','BLOCKED_AUTH','BLOCKED_PERMISSION','FAILED','NOT_RUN')),
 impressions bigint CHECK(impressions>=0),
 clicks bigint CHECK(clicks>=0),
 cost_micros bigint CHECK(cost_micros>=0),
 conversions numeric(24,6) CHECK(conversions>=0 AND conversions<>'NaN'::numeric),
 PRIMARY KEY(client,campaign_id,keyword_id,day),
 FOREIGN KEY(client,campaign_id) REFERENCES me.campaigns(client,campaign_id),
 CHECK(CASE WHEN state='DATA' THEN impressions IS NOT NULL AND clicks IS NOT NULL
 AND cost_micros IS NOT NULL AND conversions IS NOT NULL
 ELSE impressions IS NULL AND clicks IS NULL AND cost_micros IS NULL AND conversions IS NULL END)
);
CREATE TABLE IF NOT EXISTS me.lead_states (
 client text NOT NULL,
 event_key text NOT NULL,
 state text NOT NULL CHECK(state IN ('NEW','QUALIFIED','CONFIRMED','CANCELLED','REJECTED')),
 updated_at timestamptz NOT NULL CHECK(isfinite(updated_at)),
 PRIMARY KEY(client,event_key),
 FOREIGN KEY(client,event_key) REFERENCES me.conversions(client,event_key)
);
CREATE TABLE IF NOT EXISTS me.tasks (
 client text NOT NULL REFERENCES me.clients(slug),
 task_kind text NOT NULL CHECK(task_kind IN ('15m','daily','weekly','monthly','post-change')),
 slot text NOT NULL CHECK(slot ~ '^[a-zA-Z0-9_:+.-]{1,80}$'),
 state text NOT NULL DEFAULT 'QUEUED' CHECK(state IN ('QUEUED','RUNNING','DONE','BLOCKED','RECONCILE_REQUIRED')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp() CHECK(isfinite(created_at)),
 claim_id uuid,
 claimed_at timestamptz CHECK(isfinite(claimed_at) AND claimed_at>=created_at),
 finished_at timestamptz CHECK(isfinite(finished_at) AND finished_at>=claimed_at),
 result_status text CHECK(result_status IN ('OFFLINE_PASS','SIMULATED_PASS','EMPTY_UNCONFIRMED','BLOCKED_AUTH','BLOCKED_PERMISSION','FAILED','NOT_RUN','NOT_APPLICABLE')),
 PRIMARY KEY(client,task_kind,slot),
 CHECK((state='QUEUED' AND claim_id IS NULL AND claimed_at IS NULL AND finished_at IS NULL AND result_status IS NULL)
 OR (state='RUNNING' AND claim_id IS NOT NULL AND claimed_at IS NOT NULL AND finished_at IS NULL AND result_status IS NULL)
 OR (state='DONE' AND claim_id IS NOT NULL AND claimed_at IS NOT NULL AND finished_at IS NOT NULL AND result_status IS NOT NULL AND result_status IN ('OFFLINE_PASS','SIMULATED_PASS'))
 OR (state='BLOCKED' AND claim_id IS NOT NULL AND claimed_at IS NOT NULL AND finished_at IS NOT NULL AND result_status IS NOT NULL AND result_status IN ('EMPTY_UNCONFIRMED','BLOCKED_AUTH','BLOCKED_PERMISSION','NOT_RUN','NOT_APPLICABLE'))
 OR (state='RECONCILE_REQUIRED' AND claim_id IS NOT NULL AND claimed_at IS NOT NULL AND finished_at IS NOT NULL AND result_status IS NOT NULL AND result_status='FAILED'))
);
CREATE INDEX IF NOT EXISTS tasks_claim_idx ON me.tasks(client,state,created_at);
CREATE TABLE IF NOT EXISTS me.reports (
 client text NOT NULL REFERENCES me.clients(slug),
 report_key text NOT NULL CHECK(report_key ~ '^[a-zA-Z0-9_:.+-]{1,120}$'),
 source_provider text NOT NULL CHECK(source_provider IN ('ads','ga4','gsc','gtm','crm','seo','local')),
 period_start date, period_end date,
 observed_at timestamptz NOT NULL CHECK(isfinite(observed_at)),
 state text NOT NULL CHECK(state IN ('DATA','EMPTY_UNCONFIRMED','BLOCKED_AUTH','BLOCKED_PERMISSION','FAILED','NOT_RUN')),
 metrics jsonb, proof_sha256 text CHECK(proof_sha256 ~ '^[0-9a-f]{64}$'),
 PRIMARY KEY(client,report_key),
 CHECK((period_start IS NULL AND period_end IS NULL) OR
       (period_start IS NOT NULL AND period_end IS NOT NULL AND isfinite(period_start) AND isfinite(period_end) AND period_end>=period_start)),
 CHECK(CASE WHEN state='DATA' THEN proof_sha256 IS NOT NULL AND metrics IS NOT NULL
  AND jsonb_typeof(metrics)='object' AND metrics<>'{}'::jsonb
  AND NOT jsonb_path_exists(metrics,'$.* ? (@.type() != "number")')
  ELSE metrics IS NULL END)
);
CREATE TABLE IF NOT EXISTS me.change_plans (
 client text NOT NULL,
 plan_id uuid NOT NULL,
 campaign_id text NOT NULL,
 before_sha256 text NOT NULL CHECK(before_sha256 ~ '^[0-9a-f]{64}$'),
 proposed_sha256 text NOT NULL CHECK(proposed_sha256 ~ '^[0-9a-f]{64}$'),
 proposed_budget_cents bigint CHECK(proposed_budget_cents>=0),
 state text NOT NULL CHECK(state IN ('PROPOSED','BLOCKED','SIMULATED','RECONCILE_REQUIRED')),
 PRIMARY KEY(client,plan_id),
 FOREIGN KEY(client,campaign_id) REFERENCES me.campaigns(client,campaign_id)
);
CREATE TABLE IF NOT EXISTS me.recovery_points (
 client text NOT NULL,
 plan_id uuid NOT NULL,
 before_state_sha256 text NOT NULL CHECK(before_state_sha256 ~ '^[0-9a-f]{64}$'),
 restored_state_sha256 text CHECK(restored_state_sha256 ~ '^[0-9a-f]{64}$'),
 state text NOT NULL CHECK(state IN ('PREPARED','SIMULATED_RESTORED','RECONCILE_REQUIRED')),
 PRIMARY KEY(client,plan_id),
 FOREIGN KEY(client,plan_id) REFERENCES me.change_plans(client,plan_id),
 CHECK(state<>'SIMULATED_RESTORED' OR (restored_state_sha256 IS NOT NULL AND restored_state_sha256=before_state_sha256))
);
CREATE TABLE IF NOT EXISTS me.audit_log (
 client text NOT NULL REFERENCES me.clients(slug),
 event_id uuid NOT NULL,
 observed_at timestamptz NOT NULL CHECK(isfinite(observed_at)),
 code text NOT NULL CHECK(code ~ '^[A-Z][A-Z0-9_]{1,79}$'),
 proof_sha256 text CHECK(proof_sha256 ~ '^[0-9a-f]{64}$'),
 PRIMARY KEY(client,event_id)
);
DO $$
DECLARE tbl text;
BEGIN
 FOREACH tbl IN ARRAY ARRAY['domains','google_profiles','goals','budget_periods','keyword_daily','lead_states','tasks','reports','change_plans','recovery_points','audit_log'] LOOP
  EXECUTE format('ALTER TABLE me.%I ENABLE ROW LEVEL SECURITY',tbl);
  EXECUTE format('DROP POLICY IF EXISTS tenant_scope ON me.%I',tbl);
  EXECUTE format('CREATE POLICY tenant_scope ON me.%I USING (current_user::text = ''me_tenant_'' || client) WITH CHECK (current_user::text = ''me_tenant_'' || client)',tbl);
 END LOOP;
END $$;
CREATE OR REPLACE FUNCTION me.enqueue_task(p_client text,p_kind text,p_slot text)
RETURNS boolean LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $$
 WITH inserted AS (
  INSERT INTO me.tasks(client,task_kind,slot) VALUES(p_client,p_kind,p_slot)
  ON CONFLICT(client,task_kind,slot) DO NOTHING RETURNING 1
 ) SELECT EXISTS(SELECT FROM inserted);
$$;
CREATE OR REPLACE FUNCTION me.claim_task(p_client text)
RETURNS TABLE(task_kind text,slot text,claim_id uuid)
LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $$
 WITH pick AS (
  SELECT t.client,t.task_kind,t.slot FROM me.tasks t
  WHERE t.client=p_client AND t.state='QUEUED'
  ORDER BY (t.task_kind='post-change') DESC,t.created_at,t.task_kind,t.slot
  LIMIT 1 FOR UPDATE SKIP LOCKED
 )
 UPDATE me.tasks t SET state='RUNNING',claim_id=gen_random_uuid(),claimed_at=clock_timestamp()
 FROM pick p WHERE (t.client,t.task_kind,t.slot)=(p.client,p.task_kind,p.slot)
 RETURNING t.task_kind,t.slot,t.claim_id;
$$;
CREATE OR REPLACE FUNCTION me.finish_task(p_client text,p_kind text,p_slot text,p_claim uuid,p_result text)
RETURNS boolean LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $$
 WITH changed AS (
  UPDATE me.tasks t SET state=CASE WHEN p_result IN ('OFFLINE_PASS','SIMULATED_PASS') THEN 'DONE'
   WHEN p_result='FAILED' THEN 'RECONCILE_REQUIRED' ELSE 'BLOCKED' END,
   result_status=p_result,finished_at=clock_timestamp()
  WHERE t.client=p_client AND t.task_kind=p_kind AND t.slot=p_slot AND t.claim_id=p_claim
   AND t.state='RUNNING' AND p_result IN ('OFFLINE_PASS','SIMULATED_PASS','EMPTY_UNCONFIRMED','BLOCKED_AUTH','BLOCKED_PERMISSION','FAILED','NOT_RUN','NOT_APPLICABLE')
  RETURNING 1
 ) SELECT EXISTS(SELECT FROM changed);
$$;
REVOKE ALL ON FUNCTION me.enqueue_task(text,text,text),me.claim_task(text),me.finish_task(text,text,text,uuid,text) FROM PUBLIC;
COMMIT;
