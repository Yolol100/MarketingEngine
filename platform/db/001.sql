BEGIN;
SELECT pg_advisory_xact_lock(178801,1);
CREATE SCHEMA IF NOT EXISTS me;
REVOKE ALL ON SCHEMA me FROM PUBLIC;
CREATE TABLE IF NOT EXISTS me.clients (
 slug text PRIMARY KEY CHECK(slug ~ '^[a-z][a-z0-9_-]{0,39}$'),
 display_name text NOT NULL,
 zone text NOT NULL DEFAULT 'Europe/Amsterdam',
 daily_limit_cents bigint CHECK (daily_limit_cents >= 0),
 currency text NOT NULL DEFAULT 'EUR' CHECK(currency='EUR'),
 goal text NOT NULL CHECK (length(goal)>0),
 writes_enabled boolean NOT NULL DEFAULT false CHECK(NOT writes_enabled)
);
INSERT INTO me.clients(slug,display_name,goal) VALUES
 ('qa_tenant','Synthetic QA tenant','Bevestigde boekingen')
 ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS me.campaigns(
 client text REFERENCES me.clients(slug) NOT NULL,
 campaign_id text NOT NULL,
 budget_cents bigint NOT NULL CHECK (budget_cents >= 0),
 PRIMARY KEY(client,campaign_id)
);
CREATE TABLE IF NOT EXISTS me.conversions(
 client text NOT NULL REFERENCES me.clients(slug),
 event_key text NOT NULL CHECK(event_key ~ '^[0-9a-f]{64}$'),
 kind text NOT NULL CHECK(kind IN ('lead','form','call','whatsapp','order','booking')),
 campaign_id text,
 occurred_at timestamptz NOT NULL CHECK(isfinite(occurred_at)),
 value_cents bigint CHECK(value_cents>=0),
 PRIMARY KEY(client,event_key),
 FOREIGN KEY(client,campaign_id) REFERENCES me.campaigns(client,campaign_id)
);
CREATE INDEX IF NOT EXISTS conversions_by_date ON me.conversions(client,occurred_at);
CREATE TABLE IF NOT EXISTS me.snapshots(
 client text NOT NULL REFERENCES me.clients(slug),
 report text NOT NULL CHECK(report ~ '^(ads|ga4|gtm|gsc|crm)\.[a-z_]+$'),
 observed_at timestamptz NOT NULL CHECK(isfinite(observed_at)),
 state text NOT NULL CHECK(state IN ('DATA','EMPTY','BLOCKED','FAILED')),
 metrics jsonb,
 PRIMARY KEY(client,report,observed_at),
 CHECK(CASE WHEN state='DATA' THEN metrics IS NOT NULL AND jsonb_typeof(metrics)='object'
  AND metrics <> '{}'::jsonb AND NOT jsonb_path_exists(metrics,'$.* ? (@.type() != "number")')
  ELSE metrics IS NULL END)
);
CREATE OR REPLACE FUNCTION me.record_event(
 p_client text,p_key text,p_kind text,p_campaign text,p_time timestamptz,p_cents bigint
) RETURNS boolean LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO me.conversions(client,event_key,kind,campaign_id,occurred_at,value_cents)
 VALUES(p_client,p_key,p_kind,p_campaign,p_time,p_cents)
 ON CONFLICT (client,event_key) DO NOTHING;
 IF FOUND THEN RETURN true; END IF;
 IF NOT EXISTS (SELECT FROM me.conversions WHERE client=p_client AND event_key=p_key
  AND kind=p_kind AND campaign_id IS NOT DISTINCT FROM p_campaign AND occurred_at=p_time
  AND value_cents IS NOT DISTINCT FROM p_cents)
 THEN RAISE EXCEPTION 'EVENT_CONFLICT' USING ERRCODE='23505'; END IF;
 RETURN false;
END;
$$;
REVOKE ALL ON FUNCTION me.record_event(text,text,text,text,timestamptz,bigint) FROM PUBLIC;
COMMIT;
