import io
import json
import unittest
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError
from marketing_engine.core import Blocked
from marketing_engine.owner_connection_test import (
    AUTH_URL, TOKEN_URL, SCOPES, CHECKS, authorization_url, challenge,
    parse_callback, token_grant, probe, receipt, MAX_BODY,
)

class Response(io.BytesIO):
    status = 200

class FakeOpener:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        result = self.replies.pop(0)
        if isinstance(result, Exception):
            raise result
        return Response(result if isinstance(result, bytes) else json.dumps(result).encode())

def grant(scopes=SCOPES, **extra):
    return {"access_token": "fake-token-only-for-tests", "token_type": "Bearer",
            "scope": " ".join(scopes), **extra}

class OwnerDiagnosticTests(unittest.TestCase):
    def test_pkce_rfc_example(self):
        self.assertEqual(challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
                         "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")

    def test_scope_and_authorization_parameters(self):
        url = authorization_url({"client_id": "fake"}, "http://127.0.0.1:1234/", "test", "v"*64)
        p = urlsplit(url)
        self.assertTrue(url.startswith(AUTH_URL+"?"))
        q = parse_qs(p.query)
        self.assertEqual(set(q["scope"][0].split()), SCOPES)
        self.assertEqual(q["code_challenge_method"], ["S256"])
        self.assertEqual(q["access_type"], ["online"])
        self.assertEqual(q["state"], ["test"])
        self.assertNotIn("client_secret", q)
        self.assertNotIn("https://www.googleapis.com/auth/adwords", q["scope"][0])

    def test_callback_accept(self):
        self.assertEqual(parse_callback("/?state=correct&code=a%2Fb", "correct"), ("accepted", "a/b"))

    def test_callback_denial(self):
        self.assertEqual(parse_callback("/?error=access_denied&state=correct", "correct"), ("denied", None))

    def test_invalid_callback(self):
        for path in ("/?code=abc&state=bad", "/?state=correct&state=correct&code=abc",
                     "/?state=correct&code=", "/other?state=correct&code=abc",
                     "//remote/?state=correct&code=abc", "/?state=correct&code=abc%0A"):
            with self.subTest(path=path):
                self.assertIsNone(parse_callback(path, "correct"))

    def test_token_scope_guard(self):
        for obj in (grant({"https://www.googleapis.com/auth/adwords"}),
                    {"access_token":"fake-token"}, grant(token_type="Other"),
                    grant({"https://www.googleapis.com/auth/analytics.edit"})):
            with self.subTest(obj=obj):
                with self.assertRaises(Blocked):
                    token_grant(obj)

    def test_desktop_refresh_token_discarded(self):
        data = grant(refresh_token="synthetic-discarded-refresh", refresh_token_expires_in=3600)
        token, scopes = token_grant(data)
        self.assertEqual(token, "fake-token-only-for-tests")
        self.assertEqual(scopes, SCOPES)
        self.assertNotIn("refresh_token", data)
        self.assertNotIn("refresh_token_expires_in", data)
        fake = FakeOpener([grant(refresh_token="synthetic-discarded-refresh"), {}, {}, {}])
        result = probe(fake, {"client_id":"fake", "client_secret":"fake"}, "code", "v"*64, "http://127.0.0.1:1234/")
        self.assertEqual(result, {n:"HTTP_200" for n,_,_ in CHECKS})
        self.assertEqual(len(fake.requests), 4)
        self.assertNotIn("synthetic-discarded-refresh", repr([(r.data, r.headers) for r in fake.requests]))
        self.assertNotIn("synthetic-discarded-refresh", json.dumps(receipt(result, "THREE_HTTP_200")))
        with self.assertRaises(Blocked):
            token_grant(grant({"https://www.googleapis.com/auth/adwords"}, refresh_token="fake"))

    def test_full_probe_fixed_endpoints_and_redaction(self):
        fake = FakeOpener([grant(), {"account": [{"name":"private"}]}, {}, {"siteEntry": []}])
        r = probe(fake, {"client_id":"fake", "client_secret":"fake"}, "code", "v"*64, "http://127.0.0.1:1234/")
        self.assertEqual(r, {n:"HTTP_200" for n,_,_ in CHECKS})
        self.assertEqual(fake.requests[0].full_url, TOKEN_URL)
        self.assertEqual(fake.requests[0].get_method(), "POST")
        self.assertEqual([x.full_url for x in fake.requests[1:]], [url for _,_,url in CHECKS])
        self.assertTrue(all(x.get_method()=="GET" and x.data is None for x in fake.requests[1:]))
        self.assertNotIn("private", json.dumps(receipt(r, "THREE_HTTP_200")))
        self.assertNotIn("fake-token", json.dumps(receipt(r, "THREE_HTTP_200")))

    def test_partial_grant(self):
        name, scope, url = CHECKS[0]
        fake = FakeOpener([grant({scope}), {}])
        result = probe(fake, {"client_id":"fake", "client_secret":"fake"}, "code", "v"*64, "http://127.0.0.1:1234/")
        self.assertEqual(result[name], "HTTP_200")
        self.assertEqual(sum(v=="NOT_GRANTED" for v in result.values()), 2)
        self.assertEqual(len(fake.requests), 2)

    def test_scope_failure_never_calls_provider(self):
        fake = FakeOpener([grant({"https://www.googleapis.com/auth/adwords"})])
        with self.assertRaises(Blocked):
            probe(fake, {"client_id":"fake", "client_secret":"fake"}, "code", "v"*64, "http://127.0.0.1:1234/")
        self.assertEqual(len(fake.requests), 1)

    def test_http_failure_and_bounded_response(self):
        error = HTTPError("https://invalid", 403, "private error", {}, None)
        fake = FakeOpener([grant(), error, b"x"*(MAX_BODY+1), {}])
        try:
            r = probe(fake, {"client_id":"fake", "client_secret":"fake"}, "code", "v"*64, "http://127.0.0.1:1234/")
        finally:
            error.close()
        self.assertEqual(list(r.values()), ["HTTP_403", "RESPONSE_TOO_LARGE", "HTTP_200"])
        self.assertFalse(receipt(r, "PARTIAL_OR_BLOCKED")["live_read_released"])

    def test_gtm_only_restricts_scope_and_request(self):
        name, scope, url = CHECKS[1]
        auth = authorization_url({"client_id":"fake"}, "http://127.0.0.1:1234/", "s", "v"*64, {scope})
        params = parse_qs(urlsplit(auth).query)
        self.assertEqual(params["scope"], [scope])
        self.assertEqual(params["include_granted_scopes"], ["false"])
        fake = FakeOpener([grant({scope}), {}])
        self.assertEqual(probe(fake, {"client_id":"fake", "client_secret":"fake"}, "code", "v"*64,
                               "http://127.0.0.1:1234/", only=name), {name:"HTTP_200"})
        self.assertEqual(len(fake.requests), 2)
        self.assertEqual(fake.requests[1].full_url, url)
        broad = FakeOpener([grant()])
        with self.assertRaises(Blocked):
            probe(broad, {"client_id":"fake", "client_secret":"fake"}, "code", "v"*64,
                  "http://127.0.0.1:1234/", only=name)
        self.assertEqual(len(broad.requests), 1)

    def test_diagnostic_failure_classification_no_raw_messages(self):
        name, scope, url = CHECKS[1]
        for failure, expected in [(TimeoutError("private"), "REQUEST_TIMEOUT"),
                                  (b"not json", "INVALID_JSON_RESPONSE"),
                                  (Blocked("REDIRECT_BLOCKED"), "REDIRECT_BLOCKED")]:
            with self.subTest(expected=expected):
                fake = FakeOpener([grant({scope}), failure])
                result = probe(fake, {"client_id":"fake", "client_secret":"fake"}, "code", "v"*64,
                               "http://127.0.0.1:1234/", only=name)
                self.assertEqual(result, {name:expected})
                self.assertNotIn("private", json.dumps(result))
                self.assertEqual(len(fake.requests), 2)

    def test_analytics_data_common_metadata_only(self):
        from marketing_engine.owner_connection_test import selected_checks
        name, scope, url = selected_checks("analytics_data")[0]
        self.assertEqual(scope, CHECKS[0][1])
        self.assertEqual(urlsplit(url).path, "/v1beta/properties/0/metadata")
        for data, expected in [
            ({"name":"properties/0/metadata", "metrics":[{"apiName":"sessions"}],
              "dimensions":[{"apiName":"date"}]}, "HTTP_200"),
            ({"name":"properties/123/metadata","metrics":[],"dimensions":[]}, "UNEXPECTED_RESPONSE"),
            ({}, "UNEXPECTED_RESPONSE"),
        ]:
            fake = FakeOpener([grant({scope}), data])
            r = probe(fake, {"client_id":"fake","client_secret":"fake"}, "code", "v"*64,
                      "http://127.0.0.1:1234/", only=name)
            self.assertEqual(r, {name:expected})
            self.assertEqual(len(fake.requests), 2)
            self.assertEqual(fake.requests[1].full_url, url)
            self.assertEqual(fake.requests[1].get_method(), "GET")
            self.assertEqual(receipt(r, "SELECTED_HTTP_200")["analytics_data"], expected)
            self.assertFalse(receipt(r, "SELECTED_HTTP_200")["provider_customer_target_verified"])
