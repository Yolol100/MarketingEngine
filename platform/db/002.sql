-- Candidate only. Apply in an isolated database before any tenant provisioning.
BEGIN;
SELECT pg_advisory_xact_lock(178801,1);
ALTER TABLE me.clients ENABLE ROW LEVEL SECURITY;
ALTER TABLE me.campaigns ENABLE ROW LEVEL SECURITY;
ALTER TABLE me.conversions ENABLE ROW LEVEL SECURITY;
ALTER TABLE me.snapshots ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_scope ON me.clients;
CREATE POLICY tenant_scope ON me.clients USING (current_user::text = 'me_tenant_' || slug) WITH CHECK (current_user::text = 'me_tenant_' || slug);
DO $$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['campaigns','conversions','snapshots'] LOOP
  EXECUTE format('DROP POLICY IF EXISTS tenant_scope ON me.%I',t);
  EXECUTE format('CREATE POLICY tenant_scope ON me.%I USING (current_user::text = ''me_tenant_'' || client) WITH CHECK (current_user::text = ''me_tenant_'' || client)',t);
 END LOOP;
END $$;
COMMIT;
