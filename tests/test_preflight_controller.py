import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from marketing_engine import __version__
from marketing_engine.core import Blocked, sha, OPERATIONS, ROOT
from marketing_engine.preflight import AUTH, auth_plan, inspect_desktop_client, loopback
from marketing_engine.controller import controller_plan, fingerprint, from_files

CFG = {"schema_version": 1, "live_reads_enabled": False, "clients": {"example": {
    "ads_customer_id": "0000000000", "ga4_property_id": "0",
    "gtm_container_path": "accounts/0/containers/0", "gsc_property": "sc-domain:example.com",
    "public_origin": "https://example.com", "gbp_location_id":"123",
    "merchant_account_id":"456","google_cloud_project_id":"synthetic-project","youtube_channel_id":"UCabcdefghijklmnopqrstuv"}}}
MANIFEST = b'{"synthetic":true}'
DIGEST = hashlib.sha256(MANIFEST).hexdigest()


def desktop():
    return {"installed": {"project_id": "synthetic-project",
        "client_id": "1234-synthetic.apps.googleusercontent.com",
        "client_secret": "synthetic-not-a-secret", "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost"]}}


def request(**changes):
    return {"schema_version": 1, "workflow_id": "workflow-example", "request_id": "request-example",
            "engine_version": __version__, "client": "example", "operation": "audit",
            "config_sha256": sha(CFG), "source_manifest_sha256": DIGEST,
            "start": "2026-01-01", "end": "2026-01-31", **changes}


class AuthorizationTests(unittest.TestCase):
    def test_all_provider_preflights(self):
        for provider in AUTH:
            out = auth_plan(CFG, "example", provider)
            self.assertFalse(out["credentials_issued"])
            self.assertFalse(out["live_write_allowed"])
            self.assertEqual(out["provider_access"], "NOT_RUN")
    def test_ads_not_read_scope(self):
        self.assertFalse(auth_plan(CFG, "example", "ads")["scope_is_readonly"])
    def test_readonly_analytics(self):
        self.assertTrue(auth_plan(CFG, "example", "ga4")["scope_is_readonly"])
    def test_desktop_format(self):
        self.assertEqual(inspect_desktop_client(desktop(), "synthetic-project"), "LOCAL_FORMAT_MATCH")
    def test_wrong_project(self):
        with self.assertRaisesRegex(Blocked, "GOOGLE_PROJECT_MISMATCH"):
            inspect_desktop_client(desktop(), "different-project")
    def test_web_client_rejected(self):
        with self.assertRaisesRegex(Blocked, "DESKTOP_OAUTH_CLIENT_REQUIRED"):
            inspect_desktop_client({"web": desktop()["installed"]}, "synthetic-project")
    def test_alternate_endpoint_rejected(self):
        data=desktop(); data["installed"]["token_uri"]="https://example.com/token"
        with self.assertRaisesRegex(Blocked, "OAUTH_ENDPOINT_BLOCKED"):
            inspect_desktop_client(data, "synthetic-project")
    def test_redirects(self):
        for u in ("https://example.com", "http://localhost.evil.example", "http://evil@localhost", "http://127.0.0.1:99999", "http://localhost/?code=x"):
            self.assertFalse(loopback(u))
        self.assertTrue(loopback("http://127.0.0.1:32100/"))
    def test_no_secret_output(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"oauth.json"; p.write_text(json.dumps(desktop()), encoding="utf8")
            out=auth_plan(CFG,"example","ga4",p,"synthetic-project")
            self.assertEqual(out["desktop_client_check"],"LOCAL_FORMAT_MATCH")
            encoded=json.dumps(out)
            for secret in ("synthetic-not-a-secret","synthetic-project","1234-synthetic"):
                self.assertNotIn(secret,encoded)
    def test_key_provider_rejects_oauth_input(self):
        with self.assertRaisesRegex(Blocked,"OAUTH_INPUT_MISMATCH"):
            auth_plan(CFG,"example","crux","irrelevant","synthetic-project")
    def test_missing_mapping(self):
        with self.assertRaisesRegex(Blocked,"TARGET_NOT_CONFIGURED"):
            auth_plan({"clients":{"example":{"public_origin":"https://example.com"}}},"example","ads")


class ControllerTests(unittest.TestCase):
    def test_full_plan(self):
        out=controller_plan(CFG,request(),DIGEST)
        self.assertEqual(out["plan"]["configured"],12)
        self.assertEqual(out["source_authority"],"NOT_RUN")
        self.assertEqual(out["return_to"],"webactueel-workflow")
        self.assertFalse(out["live_write_allowed"])
        self.assertNotIn("example.com",json.dumps(out))
    def test_version_drift(self):
        with self.assertRaisesRegex(Blocked,"ENGINE_VERSION_MISMATCH"):
            controller_plan(CFG,request(engine_version="0.0.0"),DIGEST)
    def test_config_drift(self):
        altered=json.loads(json.dumps(CFG)); altered["clients"]["example"]["ga4_property_id"]="1"
        with self.assertRaisesRegex(Blocked,"CONFIG_FINGERPRINT_MISMATCH"):
            controller_plan(altered,request(),DIGEST)
    def test_manifest_drift(self):
        with self.assertRaisesRegex(Blocked,"SOURCE_MANIFEST_FINGERPRINT_MISMATCH"):
            controller_plan(CFG,request(),"f"*64)
    def test_unknown_fields(self):
        with self.assertRaisesRegex(Blocked,"CONTROLLER_REQUEST_INVALID"):
            controller_plan(CFG,request(allow_write=True),DIGEST)
    def test_invalid_digest(self):
        with self.assertRaisesRegex(Blocked,"CONTROLLER_DIGEST_INVALID"):
            controller_plan(CFG,request(config_sha256="no"),DIGEST)
    def test_bool_version(self):
        with self.assertRaisesRegex(Blocked,"CONTROLLER_REQUEST_INVALID"):
            controller_plan(CFG,request(schema_version=True),DIGEST)
    def test_no_mutation(self):
        with self.assertRaisesRegex(Blocked,"UNSUPPORTED_OPERATION"):
            controller_plan(CFG,request(operation="ads.mutate"),DIGEST)
    def test_undated_fields_rejected(self):
        with self.assertRaisesRegex(Blocked,"UNEXPECTED_DATE_RANGE"):
            controller_plan(CFG,request(operation="ga4.streams"),DIGEST)
    def test_individual_read_plan(self):
        req=request(operation="ga4.streams"); del req["start"]; del req["end"]
        out=controller_plan(CFG,req,DIGEST)
        self.assertEqual(out["plan"]["operation"],"ga4.streams")
        self.assertFalse(out["live_read_released"])
    def test_private_files(self):
        with tempfile.TemporaryDirectory() as t:
            mf=Path(t)/"manifest.json"; mf.write_bytes(MANIFEST)
            rq=Path(t)/"request.json"; rq.write_text(json.dumps(request()),encoding="utf8")
            self.assertEqual(fingerprint(CFG,mf)["source_manifest_sha256"],DIGEST)
            self.assertEqual(from_files(CFG,rq,mf)["request_sha256"],sha(request()))
            mf.write_bytes(MANIFEST+b"\n")
            with self.assertRaisesRegex(Blocked,"SOURCE_MANIFEST_FINGERPRINT_MISMATCH"):
                from_files(CFG,rq,mf)
    def test_schema_matches_operations(self):
        schema=json.loads((ROOT/"contracts"/"controller-request.schema.json").read_text())
        self.assertEqual(set(schema["properties"]["operation"]["enum"]),set(OPERATIONS)|{"audit"})
        self.assertEqual(schema["properties"]["engine_version"]["const"],__version__)

if __name__ == "__main__":
    unittest.main()
