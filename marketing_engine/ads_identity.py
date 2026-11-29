"""Offline-only fixed Ads identity request and response validation.

The caller's role, project access and target must be verified independently.
This module cannot acquire credentials, access the network or release transport.
"""
from dataclasses import dataclass, field
import re

from .core import Blocked

QUERY = (
    "SELECT customer.id, customer.resource_name, customer.test_account, "
    "customer.manager, customer.status FROM customer LIMIT 1"
)
PROJECT_ACCESS = frozenset({"TEST", "EXPLORER", "BASIC", "STANDARD"})


@dataclass(frozen=True)
class IdentityPlan:
    customer_id: str = field(repr=False)
    expected_test_account: bool
    access_role: str
    project_access: str
    direct_access: bool

    def request(self):
        """Private offline specification, not execution permission."""
        _check(self)
        return {
            "method": "POST",
            "url": ("https://googleads.googleapis.com/v26/customers/"
                    + self.customer_id + "/googleAds:search"),
            "body": {"query": QUERY},
        }

    def preview(self):
        _check(self)
        return {
            "status": "ADS_IDENTITY_PLAN_ONLY",
            "provider_access": "NOT_RUN",
            "role_verified": False,
            "target_verified": False,
            "scope_is_readonly": False,
            "live_read_released": False,
            "live_write_allowed": False,
        }


def _check(plan):
    if not isinstance(plan, IdentityPlan):
        raise Blocked("INVALID_IDENTITY_PLAN")
    if (not isinstance(plan.customer_id, str)
            or not re.fullmatch(r"[0-9]{10}", plan.customer_id)
            or plan.customer_id == "0000000000"):
        raise Blocked("INVALID_ADS_CUSTOMER_ID")
    if type(plan.expected_test_account) is not bool:
        raise Blocked("ADS_ACCOUNT_TYPE_UNVERIFIED")
    if plan.access_role != "READ_ONLY":
        raise Blocked("ADS_READ_ONLY_ROLE_REQUIRED")
    if plan.direct_access is not True:
        raise Blocked("ADS_DIRECT_ACCESS_REQUIRED")
    if not isinstance(plan.project_access, str) or plan.project_access not in PROJECT_ACCESS:
        raise Blocked("ADS_PROJECT_ACCESS_UNVERIFIED")
    if not plan.expected_test_account and plan.project_access == "TEST":
        raise Blocked("ADS_EXPLORER_ACCESS_REQUIRED")


def prepare(customer_id, *, expected_test_account, access_role,
            project_access, direct_access):
    """Validate declarations, not their authenticity or authorization."""
    plan = IdentityPlan(customer_id, expected_test_account, access_role,
                        project_access, direct_access)
    _check(plan)
    return plan


def validate_response(plan, data):
    """Payload validation only; never return IDs or claim live evidence."""
    _check(plan)
    if not isinstance(data, dict) or "error" in data:
        raise Blocked("UNEXPECTED_ADS_IDENTITY_RESPONSE")
    if data.get("nextPageToken") not in (None, ""):
        raise Blocked("INCOMPLETE_ADS_IDENTITY_RESPONSE")
    rows = data.get("results")
    if (not isinstance(rows, list) or len(rows) != 1
            or not isinstance(rows[0], dict)
            or not isinstance(rows[0].get("customer"), dict)):
        raise Blocked("UNEXPECTED_ADS_IDENTITY_RESPONSE")
    customer = rows[0]["customer"]
    if (customer.get("id") != plan.customer_id
            or customer.get("resourceName") != "customers/" + plan.customer_id):
        raise Blocked("ADS_IDENTITY_TARGET_MISMATCH")
    if customer.get("manager") is not False:
        raise Blocked("ADS_ADVERTISER_ACCOUNT_REQUIRED")
    if customer.get("testAccount") is not plan.expected_test_account:
        raise Blocked("ADS_ACCOUNT_TYPE_UNVERIFIED")
    if customer.get("status") != "ENABLED":
        raise Blocked("ADS_ACCOUNT_NOT_ENABLED")
    return {
        "status": "ADS_IDENTITY_RESPONSE_MATCH",
        "evidence": "RESPONSE_VALIDATION_ONLY",
        "response_target_match": True,
        "provider_access": "NOT_RUN",
        "effective_role_verified": False,
        "independent_qa": "NOT_RUN",
        "live_read_released": False,
        "live_write_allowed": False,
    }
