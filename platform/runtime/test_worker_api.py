import unittest
from worker_api import EXPECTED, CLIENT, LIVE_STATUS, snapshot


class WorkerApiContract(unittest.TestCase):
    def test_fixed_request_scope(self):
        self.assertEqual(EXPECTED, {"mode":"OFFLINE_ONLY","client":"qa_tenant"})
        self.assertEqual(CLIENT, "qa_tenant")

    def test_provider_states_are_not_live_pass(self):
        self.assertEqual(LIVE_STATUS["ads"], "BLOCKED_AUTH")
        self.assertEqual(LIVE_STATUS["ga4"], "EMPTY_UNCONFIRMED")
        self.assertEqual(LIVE_STATUS["gtm"], "BLOCKED_PERMISSION")
        self.assertEqual(LIVE_STATUS["gsc"], "NOT_RUN")

    def test_report_snapshot_is_offline_and_complete(self):
        metrics, proof = snapshot()
        self.assertEqual(metrics, {
            "offline_pass_plans":73,"ads_report_plans":35,"ga4_report_plans":22,
            "gsc_report_plans":14,"gtm_report_plans":2
        })
        self.assertEqual(len(proof),64)


class DatabaseTargetContract(unittest.TestCase):
    def test_target_accepts_only_expected_database_version_and_role(self):
        from unittest.mock import Mock
        from worker_api import assert_target
        db = Mock()
        db.execute.return_value.fetchone.return_value = (
            "marketingengine_staging", "16.16", "me_tenant_qa_tenant"
        )
        self.assertEqual(assert_target(db), "16.16")
        for row in (
            ("atomic_ci", "16.16", "me_tenant_qa_tenant"),
            ("marketingengine_staging", "17.12", "me_tenant_qa_tenant"),
            ("marketingengine_staging", "16.16", "me_owner"),
        ):
            db.execute.return_value.fetchone.return_value = row
            with self.assertRaisesRegex(RuntimeError, "DATABASE_TARGET_MISMATCH"):
                assert_target(db)


class HTTPAuthorizationContract(unittest.TestCase):
    def test_missing_duplicate_wrong_and_valid_credentials(self):
        from email.message import Message
        from worker_api import authorized
        token = b"a" * 64
        headers = Message()
        self.assertFalse(authorized(headers, token))
        headers["Authorization"] = "Bearer " + "b" * 64
        self.assertFalse(authorized(headers, token))
        del headers["Authorization"]
        headers["Authorization"] = "Bearer " + token.decode()
        self.assertTrue(authorized(headers, token))
        headers["Authorization"] = "Bearer " + token.decode()
        self.assertFalse(authorized(headers, token))

    def test_secret_is_required_and_private(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from worker_api import load_http_token
        with TemporaryDirectory() as folder:
            path = Path(folder) / "token"
            with self.assertRaises(FileNotFoundError):
                load_http_token(path)
            path.write_bytes(b"a" * 64)
            path.chmod(0o644)
            with self.assertRaisesRegex(RuntimeError, "HTTP_SECRET_PERMISSIONS_INVALID"):
                load_http_token(path)
            path.chmod(0o400)
            self.assertEqual(load_http_token(path), b"a" * 64)
            path.chmod(0o600)
            for invalid in (b"too-short", b"a" * 64 + b"\n\n" + b"junk"):
                path.write_bytes(invalid)
                with self.assertRaisesRegex(RuntimeError, "HTTP_SECRET_INVALID"):
                    load_http_token(path)

    def test_non_loopback_requires_tls_pair(self):
        from worker_api import validate_http_binding
        validate_http_binding("127.0.0.1", None, None)
        validate_http_binding("10.0.0.4", "cert", "key")
        for bind, cert, key in (("0.0.0.0", None, None),
                                ("10.0.0.4", "cert", None),
                                ("127.0.0.1", None, "key")):
            with self.assertRaisesRegex(RuntimeError, "TLS_REQUIRED_FOR_NON_LOOPBACK"):
                validate_http_binding(bind, cert, key)

    def test_http_rejects_unauthorized_before_tick(self):
        from http.server import ThreadingHTTPServer
        from threading import Thread
        from urllib.request import Request, urlopen
        from urllib.error import HTTPError
        from unittest.mock import patch
        from worker_api import Handler
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.auth_token = b"a" * 64
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = "http://127.0.0.1:" + str(server.server_port)
                with patch("worker_api.tick", return_value={"status":"ok"}) as tick:
                    body = b'{"mode":"OFFLINE_ONLY","client":"qa_tenant"}'
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(Request(base+"/tick",data=body),timeout=3)
                    self.assertEqual(denied.exception.code,401)
                    denied.exception.close()
                    tick.assert_not_called()
                    req = Request(base+"/tick",data=body,headers={"Authorization":"Bearer "+"a"*64})
                    with urlopen(req,timeout=3) as accepted:
                        self.assertEqual(accepted.status,200)
                    tick.assert_called_once()
            finally:
                server.shutdown()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
