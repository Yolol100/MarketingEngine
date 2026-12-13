# PostgreSQL 16 en CRM-proef

Voer migraties en verificaties alleen uit in een lege, tijdelijke testdatabase. Het voorbeeldprofiel is synthetisch en geblokkeerd; budget onbekend. Herhaal 001.sql en 002.sql, voer verify.sql en verify_rls.sql uit. CRM_QA_OK bewijst de fixturefuncties; RLS_QA_OK bewijst de afzonderlijke testrollen. Gebruik nooit de database-eigenaarsrol als applicatierol. De HMAC-sleutel en verbinding blijven privé; sleutelrotatie vereist gecontroleerde migratie. De aanroeper van crm.ingest beheert transacties.
