"""Evaluate a bounded, normalized measurement trace.

This is an evidence helper for the existing QA owner, not a second QA scorer.
It accepts counts and consent states, never HTML, free text, IDs or raw payloads.
An input file is not proof of its origin; all reviews are explicitly unverified.
"""
from .core import Blocked, private_path, bounded_json_loads

SIGNALS = ("ad_storage", "analytics_storage", "ad_user_data", "ad_personalization")
CASES = ("initial", "reject", "accept", "revoke", "lead_error", "lead_success",
         "lead_retry", "phone_click", "whatsapp_click", "purchase", "purchase_retry")
COUNT_FIELDS = ("tag_requests", "storage_writes", "primary_leads", "phone_clicks",
                "whatsapp_clicks", "purchases")
BOOL_FIELDS = ("consent_before_tags", "pii_detected")
FIELDS = set(COUNT_FIELDS + BOOL_FIELDS + ("consent",))
MAX_TRACE_BYTES = 64 * 1024


def load_trace(path):
    path = private_path(path)
    if not path.is_file() or path.stat().st_size > MAX_TRACE_BYTES:
        raise Blocked("INVALID_MEASUREMENT_TRACE")
    with path.open("rb") as f:
        raw = f.read(MAX_TRACE_BYTES + 1)
    if len(raw) > MAX_TRACE_BYTES:
        raise Blocked("INVALID_MEASUREMENT_TRACE")
    try:
        return bounded_json_loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked("INVALID_MEASUREMENT_TRACE") from None


def validate_trace(trace):
    if (not isinstance(trace, dict) or set(trace) != {"schema_version", "mode", "cases"}
            or type(trace["schema_version"]) is not int or trace["schema_version"] != 1
            or trace["mode"] not in ("basic", "advanced")
            or not isinstance(trace["cases"], dict) or set(trace["cases"]) - set(CASES)):
        raise Blocked("INVALID_MEASUREMENT_TRACE")
    for row in trace["cases"].values():
        if not isinstance(row, dict) or set(row) - FIELDS:
            raise Blocked("INVALID_MEASUREMENT_TRACE")
        for field, value in row.items():
            if field in COUNT_FIELDS:
                if type(value) is not int or not 0 <= value <= 100000:
                    raise Blocked("INVALID_MEASUREMENT_COUNT")
            elif field in BOOL_FIELDS:
                if type(value) is not bool:
                    raise Blocked("INVALID_MEASUREMENT_BOOLEAN")
            elif (not isinstance(value, dict) or set(value) != set(SIGNALS)
                  or any(v not in ("granted", "denied") for v in value.values())):
                raise Blocked("INVALID_CONSENT_SIGNALS")
    return trace


def review(trace):
    validate_trace(trace)
    rows = trace["cases"]
    checks = []
    def check(case, field, expected):
        row = rows.get(case, {})
        state = "NOT_RUN" if field not in row else ("MATCH" if row[field] == expected else "MISMATCH")
        checks.append({"case": case, "field": field, "status": state})
    for case in ("initial", "reject", "revoke"):
        check(case, "consent", dict.fromkeys(SIGNALS, "denied"))
        # Advanced mode may use cookieless pings. Do not falsely require zero requests.
        if trace["mode"] == "basic":
            check(case, "tag_requests", 0)
        check(case, "storage_writes", 0)
    check("initial", "consent_before_tags", True)
    check("accept", "consent", dict.fromkeys(SIGNALS, "granted"))
    for case, expected in (("lead_error", 0), ("lead_success", 1), ("lead_retry", 0),
                           ("phone_click", 0), ("whatsapp_click", 0)):
        check(case, "primary_leads", expected)
    check("phone_click", "phone_clicks", 1)
    check("whatsapp_click", "whatsapp_clicks", 1)
    check("purchase", "purchases", 1)
    check("purchase_retry", "purchases", 0)
    for case in CASES:
        check(case, "pii_detected", False)
    counts = {status: sum(c["status"] == status for c in checks)
              for status in ("MATCH", "MISMATCH", "NOT_RUN")}
    return {"status": "EVIDENCE_REVIEW_ONLY", "mode": trace["mode"],
            "counts": counts, "checks": checks, "source_verified": False,
            "independent_qa": "NOT_RUN", "production": "BLOCKED", "live_write_allowed": False}
