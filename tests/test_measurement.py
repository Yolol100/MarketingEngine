import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from marketing_engine.core import Blocked, build_plan, private_path
from marketing_engine.transport import fetch, execute
from marketing_engine.measurement import review, load_trace, SIGNALS, CASES
from marketing_engine.readiness import doctor

START, END = "2026-01-01", "2026-01-31"
CONFIG = {"schema_version":1,"live_reads_enabled":True,"clients":{"example":{
    "ads_customer_id":"0000000000","public_origin":"https://example.com"}}}

def fixture(mode="basic"):
    rows={case:{"pii_detected":False} for case in CASES}
    for case in ("initial","reject","revoke"):
        rows[case].update(consent=dict.fromkeys(SIGNALS,"denied"),tag_requests=0,storage_writes=0)
    rows["initial"]["consent_before_tags"]=True
    rows["accept"]["consent"]=dict.fromkeys(SIGNALS,"granted")
    for case,n in (("lead_error",0),("lead_success",1),("lead_retry",0),("phone_click",0),("whatsapp_click",0)):
        rows[case]["primary_leads"]=n
    rows["phone_click"]["phone_clicks"]=1
    rows["whatsapp_click"]["whatsapp_clicks"]=1
    rows["purchase"]["purchases"]=1
    rows["purchase_retry"]["purchases"]=0
    return {"schema_version":1,"mode":mode,"cases":rows}

class MeasurementTests(unittest.TestCase):
    def test_complete_synthetic_review(self):
        r=review(fixture())
        self.assertEqual(r["counts"],{"MATCH":31,"MISMATCH":0,"NOT_RUN":0})
        self.assertFalse(r["source_verified"])
        self.assertEqual(r["independent_qa"],"NOT_RUN")
    def test_missing_is_not_run(self):
        x=fixture(); del x["cases"]["lead_success"]
        self.assertEqual(review(x)["counts"]["NOT_RUN"],2)
    def test_duplicate_lead(self):
        x=fixture(); x["cases"]["lead_retry"]["primary_leads"]=1
        self.assertEqual(review(x)["counts"]["MISMATCH"],1)
    def test_failed_form_not_lead(self):
        x=fixture(); x["cases"]["lead_error"]["primary_leads"]=1
        self.assertEqual(review(x)["counts"]["MISMATCH"],1)
    def test_basic_preconsent_request(self):
        x=fixture(); x["cases"]["initial"]["tag_requests"]=1
        self.assertEqual(review(x)["counts"]["MISMATCH"],1)
    def test_advanced_cookieless_pings_not_false_failure(self):
        x=fixture("advanced"); x["cases"]["reject"]["tag_requests"]=2
        self.assertEqual(review(x)["counts"]["MISMATCH"],0)
    def test_advanced_storage_still_checked(self):
        x=fixture("advanced"); x["cases"]["reject"]["storage_writes"]=1
        self.assertEqual(review(x)["counts"]["MISMATCH"],1)
    def test_wrong_consent_update(self):
        x=fixture(); x["cases"]["revoke"]["consent"]["ad_user_data"]="granted"
        self.assertEqual(review(x)["counts"]["MISMATCH"],1)
    def test_contact_click_not_primary(self):
        x=fixture(); x["cases"]["phone_click"]["primary_leads"]=1
        self.assertEqual(review(x)["counts"]["MISMATCH"],1)
    def test_purchase_dedupe(self):
        x=fixture(); x["cases"]["purchase_retry"]["purchases"]=1
        self.assertEqual(review(x)["counts"]["MISMATCH"],1)
    def test_pii_flag(self):
        x=fixture(); x["cases"]["purchase"]["pii_detected"]=True
        self.assertEqual(review(x)["counts"]["MISMATCH"],1)
    def test_raw_payload_rejected(self):
        x=fixture(); x["cases"]["purchase"]["raw_payload"]="not-allowed"
        with self.assertRaisesRegex(Blocked,"INVALID_MEASUREMENT_TRACE"): review(x)
    def test_bool_is_not_count(self):
        x=fixture(); x["cases"]["purchase"]["purchases"]=True
        with self.assertRaisesRegex(Blocked,"INVALID_MEASUREMENT_COUNT"): review(x)
    def test_missing_consent_signal(self):
        x=fixture(); del x["cases"]["accept"]["consent"]["ad_user_data"]
        with self.assertRaisesRegex(Blocked,"INVALID_CONSENT_SIGNALS"): review(x)
    def test_duplicate_trace_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"trace.json"
            f.write_text('{"schema_version":1,"schema_version":1}',encoding="utf8")
            with self.assertRaisesRegex(Blocked,"DUPLICATE_JSON_KEY"): load_trace(f)

class SecurityTests(unittest.TestCase):
    def plan(self):
        return build_plan(CONFIG,"example","ads.summary",START,END)
    def test_same_host_wrong_endpoint(self):
        p=replace(self.plan(), url="https://googleads.googleapis.com/v26/customers/0000000000/campaigns:mutate")
        with self.assertRaisesRegex(Blocked,"ENDPOINT_BLOCKED"): fetch(p,"synthetic")
    def test_altered_post_body(self):
        p=replace(self.plan(),body={"operations":[]})
        with self.assertRaisesRegex(Blocked,"ENDPOINT_BLOCKED"): fetch(p,"synthetic")
    def test_altered_method(self):
        p=replace(self.plan(),method="DELETE")
        with self.assertRaisesRegex(Blocked,"ENDPOINT_BLOCKED"): fetch(p,"synthetic")
    def test_real_transport_blocked(self):
        with self.assertRaisesRegex(Blocked,"LIVE_RUNTIME_NOT_RELEASED"): fetch(self.plan(),"synthetic")
    def test_cli_live_gate_before_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"clients.json"; p.write_text(json.dumps(CONFIG),encoding="utf8")
            with self.assertRaisesRegex(Blocked,"LIVE_RUNTIME_NOT_RELEASED"):
                execute(p,"example","ads.summary",START,END,self.plan().digest)
            self.assertFalse((Path(tmp)/"audit.sqlite3").exists())
    def test_doctor_does_not_claim_access(self):
        d=doctor()
        self.assertEqual(d["provider_access"],"NOT_RUN")
        self.assertEqual(d["os_isolation"],"NOT_RUN")
        self.assertFalse(d["real_transport_released"])
        self.assertFalse(d["live_write_allowed"])

if __name__ == "__main__":
    unittest.main()
