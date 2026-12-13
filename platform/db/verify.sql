BEGIN;
DO $$
DECLARE
 k text:=repeat('a',64);
 t timestamptz:='2026-01-01T12:00:00Z';
 typ text;
BEGIN
 IF NOT EXISTS(SELECT FROM me.clients WHERE slug='qa_tenant' AND NOT writes_enabled AND daily_limit_cents IS NULL)
 THEN RAISE EXCEPTION 'UNSAFE_DEFAULT'; END IF;
 INSERT INTO me.clients(slug,display_name,goal) VALUES ('fixture','QA','QA');
 INSERT INTO me.campaigns VALUES ('qa_tenant','qa',100);
 FOREACH typ IN ARRAY ARRAY['lead','form','call','whatsapp','order','booking'] LOOP
  k:=lpad(length(typ)::text,2,'0')||md5(typ)||left(md5(typ),30);
  IF NOT me.record_event('qa_tenant',k,typ,'qa',t,NULL) THEN RAISE EXCEPTION 'FIRST_EVENT_LOST'; END IF;
  IF me.record_event('qa_tenant',k,typ,'qa',t,NULL) THEN RAISE EXCEPTION 'DUPLICATE'; END IF;
 END LOOP;
 BEGIN
  PERFORM me.record_event('qa_tenant',k,'booking','qa',t,10);
  RAISE EXCEPTION 'CONFLICT_NOT_BLOCKED';
 EXCEPTION WHEN unique_violation THEN IF SQLERRM <> 'EVENT_CONFLICT' THEN RAISE; END IF; END;
 BEGIN
  PERFORM me.record_event('fixture',k,'booking','qa',t,NULL);
  RAISE EXCEPTION 'TENANT_MISMATCH';
 EXCEPTION WHEN foreign_key_violation THEN NULL; END;
 PERFORM me.record_event('fixture',k,'booking',NULL,t,NULL);
 IF (SELECT count(*) FROM me.conversions WHERE client='qa_tenant')<>6 THEN RAISE EXCEPTION 'WRONG_COUNT'; END IF;
 INSERT INTO me.snapshots VALUES ('qa_tenant','gsc.summary',t,'DATA','{"clicks":0}'),
 ('qa_tenant','ga4.summary',t,'EMPTY',NULL);
 BEGIN
  INSERT INTO me.snapshots VALUES ('qa_tenant','ads.summary',t,'BLOCKED','{"cost":0}');
  RAISE EXCEPTION 'FALSE_ZERO';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  UPDATE me.clients SET writes_enabled=true WHERE slug='qa_tenant';
  RAISE EXCEPTION 'WRITES_ENABLED';
 EXCEPTION WHEN check_violation THEN NULL; END;
END;
$$;
ROLLBACK;
SELECT 'CRM_QA_OK' AS result;
