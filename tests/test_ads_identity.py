import copy
import unittest

from marketing_engine.ads_identity import IdentityPlan, QUERY, prepare, validate_response
from marketing_engine.core import Blocked


class AdsIdentityTest(unittest.TestCase):
    def setUp(self):
        self.customer = "1234567890"  # synthetic only
        self.args = dict(expected_test_account=False, access_role="READ_ONLY",
                         project_access="EXPLORER", direct_access=True)
        self.plan = prepare(self.customer, **self.args)
        self.response = {"results": [{"customer": {
            "id": self.customer, "resourceName": "customers/" + self.customer,
            "manager": False, "testAccount": False, "status": "ENABLED",
        }}]}

    def blocked(self, code, func, *args, **kwargs):
        with self.assertRaisesRegex(Blocked, "^" + code + "$"):
            func(*args, **kwargs)

    def test_fixed_request(self):
        self.assertEqual(self.plan.request(), {
            "method": "POST",
            "url": "https://googleads.googleapis.com/v26/customers/1234567890/googleAds:search",
            "body": {"query": QUERY},
        })
        self.assertNotIn("metrics.", QUERY)
        self.assertNotIn(self.customer, repr(self.plan))

    def test_preview_not_authorization(self):
        p = self.plan.preview()
        for key in ("role_verified", "scope_is_readonly", "target_verified",
                    "live_read_released", "live_write_allowed"):
            self.assertIs(p[key], False)
        self.assertEqual(p["provider_access"], "NOT_RUN")

    def test_privileged_roles_block(self):
        for role in ("ADMIN", "STANDARD", "UNKNOWN", None):
            self.blocked("ADS_READ_ONLY_ROLE_REQUIRED", prepare, self.customer,
                         **dict(self.args, access_role=role))

    def test_production_requires_explorer(self):
        self.blocked("ADS_EXPLORER_ACCESS_REQUIRED", prepare, self.customer,
                     **dict(self.args, project_access="TEST"))
        for tier in ("EXPLORER", "BASIC", "STANDARD"):
            self.assertEqual(prepare(self.customer,
                                    **dict(self.args, project_access=tier)).project_access, tier)

    def test_test_account_with_test_access(self):
        p = prepare(self.customer, **dict(self.args, expected_test_account=True,
                                         project_access="TEST"))
        r = copy.deepcopy(self.response)
        r["results"][0]["customer"]["testAccount"] = True
        self.assertEqual(validate_response(p, r)["status"], "ADS_IDENTITY_RESPONSE_MATCH")

    def test_unknown_project_access(self):
        for level in ("UNKNOWN", "", None, [], True):
            self.blocked("ADS_PROJECT_ACCESS_UNVERIFIED", prepare, self.customer,
                         **dict(self.args, project_access=level))

    def test_direct_access_required(self):
        for direct in (False, None, "true", 1):
            self.blocked("ADS_DIRECT_ACCESS_REQUIRED", prepare, self.customer,
                         **dict(self.args, direct_access=direct))

    def test_bad_customer_id(self):
        for value in ("123", "123-456-7890", "1234567890/../mutate",
                      "0000000000", 1234567890, None):
            self.blocked("INVALID_ADS_CUSTOMER_ID", prepare, value, **self.args)

    def test_unknown_account_type(self):
        for value in (None, "false", 0, 1):
            self.blocked("ADS_ACCOUNT_TYPE_UNVERIFIED", prepare, self.customer,
                         **dict(self.args, expected_test_account=value))

    def test_constructor_not_bypass(self):
        p = IdentityPlan(self.customer, False, "ADMIN", "EXPLORER", True)
        self.blocked("ADS_READ_ONLY_ROLE_REQUIRED", p.request)
        self.blocked("ADS_READ_ONLY_ROLE_REQUIRED", p.preview)
        self.blocked("ADS_READ_ONLY_ROLE_REQUIRED", validate_response, p, self.response)

    def test_response_not_live_evidence(self):
        r = validate_response(self.plan, self.response)
        self.assertTrue(r["response_target_match"])
        for key in ("effective_role_verified", "live_read_released", "live_write_allowed"):
            self.assertIs(r[key], False)
        self.assertEqual(r["provider_access"], "NOT_RUN")
        self.assertEqual(r["evidence"], "RESPONSE_VALIDATION_ONLY")
        self.assertNotIn(self.customer, repr(r))

    def test_wrong_target(self):
        for key, value in (("id", "9876543210"), ("id", 1234567890),
                           ("resourceName", "customers/9876543210")):
            r = copy.deepcopy(self.response)
            r["results"][0]["customer"][key] = value
            self.blocked("ADS_IDENTITY_TARGET_MISMATCH", validate_response, self.plan, r)

    def test_manager_or_unknown(self):
        for value in (True, None, 0, "false"):
            r = copy.deepcopy(self.response)
            r["results"][0]["customer"]["manager"] = value
            self.blocked("ADS_ADVERTISER_ACCOUNT_REQUIRED", validate_response, self.plan, r)

    def test_account_type_missing_or_wrong(self):
        for value in (True, None, 0, "false"):
            r = copy.deepcopy(self.response)
            r["results"][0]["customer"]["testAccount"] = value
            self.blocked("ADS_ACCOUNT_TYPE_UNVERIFIED", validate_response, self.plan, r)
        r = copy.deepcopy(self.response)
        del r["results"][0]["customer"]["testAccount"]
        self.blocked("ADS_ACCOUNT_TYPE_UNVERIFIED", validate_response, self.plan, r)

    def test_disabled_account(self):
        for value in ("CLOSED", "SUSPENDED", "CANCELED", "UNKNOWN", None):
            r = copy.deepcopy(self.response)
            r["results"][0]["customer"]["status"] = value
            self.blocked("ADS_ACCOUNT_NOT_ENABLED", validate_response, self.plan, r)

    def test_pagination(self):
        self.blocked("INCOMPLETE_ADS_IDENTITY_RESPONSE", validate_response, self.plan,
                     dict(self.response, nextPageToken="opaque"))

    def test_bad_rows(self):
        for value in (None, {}, {"error": {}}, {"results": []},
                      {"results": [self.response["results"][0]] * 2},
                      {"results": [{"customer": None}]}, {"results": "bad"}):
            self.blocked("UNEXPECTED_ADS_IDENTITY_RESPONSE", validate_response, self.plan, value)


if __name__ == "__main__":
    unittest.main()
