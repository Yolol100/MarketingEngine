import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from urllib.parse import quote
from unittest.mock import MagicMock, Mock, patch

from marketing_engine.core import Blocked, load_config, build_plan, valid_field
from marketing_engine.measurement import load_trace
from marketing_engine.transport import summarize, verify_fixed_plan, fetch
from marketing_engine.owner_connection_test import request_json

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "fixture.json"
        self.cfg = {"schema_version":1,"live_reads_enabled":False,"clients":{"example":{"public_origin":"https://example.com","gsc_property":"sc-domain:example.com"}}}
        self.psi = build_plan(self.cfg, "example", "pagespeed.mobile")

    def test_deep_config_cli_sanitized(self):
        for payload in ("["*2000+"0"+"]"*2000, '{"x":'*2000+"0"+"}"*2000):
            with self.subTest(payload=payload[:1]):
                self.path.write_text(payload)
                r = subprocess.run([sys.executable,"-m","marketing_engine","plan","--config",str(self.path),"--client","example","--operation","pagespeed.mobile"],capture_output=True,text=True)
                self.assertEqual(r.returncode,2)
                self.assertEqual(json.loads(r.stdout),{"status":"BLOCKED","code":"INVALID_CONFIG_JSON","live_write_allowed":False})
                self.assertEqual(r.stderr,"")

    def test_config_valid_corrupt_and_duplicate(self):
        for payload,code in [("{","INVALID_CONFIG_JSON"),('{"x":1,"x":2}',"DUPLICATE_JSON_KEY")]:
            self.path.write_text(payload)
            with self.assertRaisesRegex(Blocked,code):
                load_config(self.path)
        self.path.write_text(json.dumps(self.cfg))
        self.assertEqual(load_config(self.path)[1],self.cfg)

    def test_deep_trace(self):
        self.path.write_text("["*2000+"0"+"]"*2000)
        with self.assertRaisesRegex(Blocked,"INVALID_MEASUREMENT_TRACE"):
            load_trace(self.path)

    def test_deep_owner_response(self):
        opener=MagicMock()
        response=opener.open.return_value.__enter__.return_value
        response.status=200
        response.read.return_value=b"["*2000+b"0"+b"]"*2000
        with self.assertRaisesRegex(Blocked,"INVALID_JSON_RESPONSE"):
            request_json(opener,Mock())

    def test_provider_parser_fail_closed(self):
        opener=MagicMock()
        response=opener.open.return_value.__enter__.return_value
        for payload, code in [(b"["*2000+b"0"+b"]"*2000,"INVALID_PROVIDER_JSON"),(b'{"a":1,"a":2}',"DUPLICATE_JSON_KEY"),(b"{","INVALID_PROVIDER_JSON")]:
            response.read.return_value=payload
            with patch("marketing_engine.transport.REAL_TRANSPORT_RELEASED",True), patch("marketing_engine.transport.build_opener",return_value=opener):
                with self.assertRaisesRegex(Blocked,code):
                    fetch(self.psi,"synthetic-test-key")

    def test_argument_errors_json_only(self):
        for args in ([], ["invalid-private-argument"], ["plan"], ["auth-preflight", "--config", "example.json", "--client", "example", "--provider", "invalid-private-argument"]):
            result=subprocess.run([sys.executable,"-m","marketing_engine",*args],capture_output=True,text=True)
            self.assertEqual(result.returncode,2)
            self.assertEqual(json.loads(result.stdout),{"status":"BLOCKED","code":"INVALID_ARGUMENTS","live_write_allowed":False})
            self.assertEqual(result.stderr,"")

    def test_elevated_owner_blocked_before_profile_access(self):
        from marketing_engine import owner_connection_test as owner
        with patch.object(sys,"platform","win32"), patch.object(sys,"argv",["owner","--project","example-project"]), patch.object(sys.stdin,"isatty",return_value=True), patch.object(sys.stdout,"isatty",return_value=True), patch.object(owner,"non_elevated_windows",return_value=False,create=True), patch.object(owner,"private_path",side_effect=AssertionError("profile touched")), patch.object(owner,"execute",side_effect=AssertionError("network touched")):
            self.assertEqual(owner.main(),2)

    def test_stable_json_depth_limit(self):
        from marketing_engine.core import bounded_json_loads
        self.assertEqual(bounded_json_loads(b'{"text":"[{}]"}'),{"text":"[{}]"})
        self.assertIsInstance(bounded_json_loads("["*128+"0"+"]"*128),list)
        with self.assertRaises(ValueError):
            bounded_json_loads("["*129+"0"+"]"*129)

    def psi_data(self, requested="https://example.com/", final="https://example.com/"):
        return {"lighthouseResult":{"requestedUrl":requested,"finalUrl":final,"categories":{"performance":{"score":0.9}}}}

    def test_psi_exact_and_redirect(self):
        out=summarize(self.psi,self.psi_data())
        self.assertEqual(out["measurement"],"LAB_ONLY")
        self.assertFalse(out["target_redirected"])
        out=summarize(self.psi,self.psi_data(final="https://www.example.com/"))
        self.assertTrue(out["target_redirected"])
        self.assertTrue(out["target_redirect_not_independently_verified"])
        self.assertNotIn("example.com",json.dumps(out))

    def test_psi_wrong_and_missing_identity(self):
        for url in (None,"https://other.example.com/","https://example.com","http://example.com/","https://example.com/other",17):
            with self.subTest(url=url),self.assertRaises(Blocked):
                summarize(self.psi,self.psi_data(requested=url))
        for field in ("requestedUrl","finalUrl"):
            data=self.psi_data()
            del data["lighthouseResult"][field]
            with self.assertRaises(Blocked):
                summarize(self.psi,data)

    def test_psi_invalid_final(self):
        for url in ("javascript:alert(1)","https://user@example.com/","https://example.com/\n","https:///missing","https://example.com:bad/"):
            with self.subTest(url=url),self.assertRaises(Blocked):
                summarize(self.psi,self.psi_data(final=url))

    def test_psi_runtime_error(self):
        data=self.psi_data()
        data["lighthouseResult"]["runtimeError"]={"code":"ERRORED"}
        with self.assertRaisesRegex(Blocked,"LIGHTHOUSE_RUNTIME_ERROR"):
            summarize(self.psi,data)

    def test_gsc_exact_prefixes(self):
        for target in ("sc-domain:example.com","https://example.com/","http://example.com/","https://example.com/shop/","http://www.example.com/shop","https://example.com/a%20b/"):
            with self.subTest(target=target):
                self.cfg["clients"]["example"]["gsc_property"]=target
                self.path.write_text(json.dumps(self.cfg))
                cfg=load_config(self.path)[1]
                p=build_plan(cfg,"example","gsc.summary","2026-01-01","2026-01-31")
                self.assertEqual(p.target,target)
                self.assertIn("/sites/"+quote(target,safe="")+"/searchAnalytics/query",p.url)
                verify_fixed_plan(p)
                with self.assertRaises(Blocked):
                    verify_fixed_plan(replace(p,target="sc-domain:other.example.com"))

    def test_gsc_reject_unsafe_and_origin_unchanged(self):
        for target in ("https://user@example.com/","https://example.com@other.example.com/","ftp://example.com/","https://127.0.0.1/","https://foo.internal/","https://example.com/a?x=1","https://example.com/a#b","https://example.com/a\\b","https://example.com/a\nb","https://example.com/%zz","https://example.com/%0a","https://example.com:bad/"):
            with self.subTest(target=target),self.assertRaises(Blocked):
                valid_field("gsc_property",target)
        for target in ("http://example.com","https://example.com/shop/","https://example.com/"):
            with self.assertRaises(Blocked):
                valid_field("public_origin",target)

if __name__=="__main__":
    unittest.main()
