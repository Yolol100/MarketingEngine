import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from marketing_engine.core import Blocked
from marketing_engine.evidence_review import OPERATIONS, review
from marketing_engine.export_coverage import google_checklist
from marketing_engine.cli import main

CFG={"schema_version":1,"live_reads_enabled":True,"clients":{"example":{
    "public_origin":"https://example.com","ga4_property_id":"123",
    "gtm_container_path":"accounts/1/containers/2"}}}
TRACE={"schema_version":1,"mode":"basic","cases":{"initial":{"tag_requests":1,"storage_writes":0,"pii_detected":False},
       "lead_success":{"primary_leads":1,"pii_detected":False}}}
OBS={"query":"=private query","language":"nl-NL","country":"NL","device":"mobile",
     "results":["Example question"," example  QUESTION ","=private observation"]}
MP={"validationMessages":[{"fieldPath":"PRIVATE_PATH","description":"PRIVATE_DESCRIPTION","validationCode":"NAME_INVALID"}]}

def capture(op,data,target,source):
    return {"schema_version":1,"operation":op,"client":"example","target":target,
            "source":source,"observed_at":"2026-10-01T12:00:00Z","data":data}

class EvidenceTests(unittest.TestCase):
    def test_observation_deduplication_and_private_output(self):
        for op in ("research.autocomplete","research.people_also_ask","research.related_searches"):
            with self.subTest(op=op),tempfile.TemporaryDirectory() as temp:
                f=Path(temp)/"observation.json"; o=Path(temp)/"review.csv"
                f.write_text(json.dumps(capture(op,OBS,None,"GOOGLE_SEARCH_MANUAL")))
                r=review(CFG,"example",op,f,o)
                self.assertEqual(r["unique_observation_count"],2)
                self.assertEqual(r["duplicates_removed"],1)
                self.assertEqual(r["ranking"],"NOT_MEASURED")
                self.assertEqual(r["search_volume"],"NOT_MEASURED")
                self.assertNotIn("private query",json.dumps(r))
                self.assertNotIn("private observation",json.dumps(r))
                rows=list(csv.reader(io.StringIO(o.read_text())))
                self.assertEqual(rows[2][-1],"'=private observation")
                self.assertEqual(rows[1][5],"'=private query")
                with self.assertRaisesRegex(Blocked,"REPORT_OUTPUT_EXISTS"):
                    review(CFG,"example",op,f,o)
    def test_observation_rejects_bad_schema_and_scope(self):
        op="research.autocomplete"
        v=capture(op,OBS,None,"GOOGLE_SEARCH_MANUAL")
        with tempfile.TemporaryDirectory() as temp:
            f=Path(temp)/"observation.json"
            for bad in ({**v,"client":"other"},{**v,"target":"unexpected"},
                        {**v,"source":"PROVIDER"},{**v,"observed_at":"2099-01-01T00:00:00Z"},
                        {**v,"data":{**OBS,"results":["=x","'=x"]}},
                        {**v,"data":{**OBS,"results":["unsafe\ntext"]}},
                        {**v,"data":{**OBS,"device":"unknown"}}):
                f.write_text(json.dumps(bad))
                with self.assertRaises(Blocked):
                    review(CFG,"example",op,f)
    def test_mp_issues_redacted_and_no_delivery_claim(self):
        op="ga4.measurement_protocol_validation"
        with tempfile.TemporaryDirectory() as temp:
            f=Path(temp)/"debug-response.json"
            for data,count in ((MP,1),({"validationMessages":[]},0)):
                f.write_text(json.dumps(capture(op,data,"123","MP_DEBUG_RESPONSE")))
                r=review(CFG,"example",op,f)
                self.assertEqual(r["validation_message_count"],count)
                self.assertEqual(r["event_delivery"],"NOT_RUN")
                self.assertEqual(r["credential_validation"],"NOT_RUN")
                self.assertNotIn("PRIVATE_",json.dumps(r))
            f.write_text(json.dumps(capture(op,{},"123","MP_DEBUG_RESPONSE")))
            with self.assertRaises(Blocked): review(CFG,"example",op,f)
    def test_measurement_bound_review_missing_cases(self):
        for op,target,source in (("website.consent","https://example.com","BROWSER_TRACE"),
             ("website.conversion_qa","https://example.com","BROWSER_TRACE"),
             ("gtm.tag_assistant_test","accounts/1/containers/2","TAG_ASSISTANT"),
             ("gtm.consent_test","accounts/1/containers/2","TAG_ASSISTANT")):
            with self.subTest(op=op),tempfile.TemporaryDirectory() as temp:
                f=Path(temp)/"trace.json"
                f.write_text(json.dumps(capture(op,TRACE,target,source)))
                r=review(CFG,"example",op,f)
                self.assertGreater(r["counts"]["NOT_RUN"],0)
                self.assertEqual(r["independent_qa"],"NOT_RUN")
                self.assertEqual(r["source_binding"],"OWNER_DECLARED_ONLY")
                if op.endswith("consent") or op.endswith("consent_test"):
                    self.assertGreater(r["counts"]["MISMATCH"],0)
                f.write_text(json.dumps(capture(op,TRACE,"wrong",source)))
                with self.assertRaises(Blocked):review(CFG,"example",op,f)
    def test_cli_registry_no_network(self):
        op="ga4.measurement_protocol_validation"
        self.assertEqual(len(OPERATIONS),18)
        self.assertIn("commerce.product_contribution",OPERATIONS)
        # The extra owner-supplied commerce route is not a Google checklist requirement.
        self.assertEqual(google_checklist(True)["summary"]["offline_evidence_review_requirements"],17)
        with tempfile.TemporaryDirectory() as temp:
            f=Path(temp)/"debug-response.json"
            f.write_text(json.dumps(capture(op,MP,"123","MP_DEBUG_RESPONSE")))
            with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),patch("marketing_engine.transport._send_verified") as send:
                out=io.StringIO()
                with redirect_stdout(out):
                    rc=main(["review-local-evidence","--config","unused","--client","example","--operation",op,"--capture",str(f)])
                self.assertEqual(rc,0)
                self.assertEqual(json.loads(out.getvalue())["provider_status"],"NOT_RUN")
                send.assert_not_called()
