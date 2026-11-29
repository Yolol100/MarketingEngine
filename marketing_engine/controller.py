"""Local, offline controller-to-engine request binding; never a second controller."""
import hashlib
import re
from . import __version__
from .core import Blocked, OPERATIONS, build_plan, sha, SLUG
from .inventory import audit_plan
from .preflight import read_private_bytes, read_private_json

HEX = re.compile(r"[a-f0-9]{64}")
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{7,95}")
BASE = {"schema_version", "workflow_id", "request_id", "engine_version", "client",
        "operation", "config_sha256", "source_manifest_sha256"}
MAX_MANIFEST = 1024 * 1024


def manifest_fingerprint(path):
    return hashlib.sha256(read_private_bytes(path, MAX_MANIFEST)).hexdigest()


def fingerprint(cfg, manifest_path):
    # These are private correlation values, not independent authorization.
    return {"status": "LOCAL_FINGERPRINT_ONLY", "config_sha256": sha(cfg),
            "source_manifest_sha256": manifest_fingerprint(manifest_path),
            "engine_version": __version__, "source_authority": "NOT_RUN", "live_write_allowed": False}


def controller_plan(cfg, request, manifest_sha):
    if (not isinstance(request, dict) or not BASE <= set(request)
            or set(request) - BASE - {"start", "end"}
            or type(request["schema_version"]) is not int or request["schema_version"] != 1):
        raise Blocked("CONTROLLER_REQUEST_INVALID")
    for key in ("workflow_id", "request_id"):
        if not isinstance(request[key], str) or not ID.fullmatch(request[key]):
            raise Blocked("CONTROLLER_ID_INVALID")
    for key in ("config_sha256", "source_manifest_sha256"):
        if not isinstance(request[key], str) or not HEX.fullmatch(request[key]):
            raise Blocked("CONTROLLER_DIGEST_INVALID")
    if request["engine_version"] != __version__:
        raise Blocked("ENGINE_VERSION_MISMATCH")
    if request["config_sha256"] != sha(cfg):
        raise Blocked("CONFIG_FINGERPRINT_MISMATCH")
    if request["source_manifest_sha256"] != manifest_sha:
        raise Blocked("SOURCE_MANIFEST_FINGERPRINT_MISMATCH")
    client, op = request["client"], request["operation"]
    if not isinstance(client, str) or not SLUG.fullmatch(client):
        raise Blocked("CONTROLLER_CLIENT_INVALID")
    if not isinstance(op, str) or (op != "audit" and op not in OPERATIONS):
        raise Blocked("UNSUPPORTED_OPERATION")
    dated = op == "audit" or OPERATIONS[op][2]
    if dated:
        if not {"start", "end"} <= set(request):
            raise Blocked("DATE_RANGE_REQUIRED")
    elif {"start", "end"} & set(request):
        raise Blocked("UNEXPECTED_DATE_RANGE")
    start, end = request.get("start"), request.get("end")
    if op == "audit":
        result = audit_plan(cfg, client, start, end)
    else:
        result = build_plan(cfg, client, op, start, end).preview()
    return {
        "status": "CONTROLLER_PLAN_ONLY", "engine_version": __version__,
        "request_sha256": sha(request), "config_binding": "MATCH",
        "source_manifest_binding": "MATCH", "source_authority": "NOT_RUN",
        "return_to": "webactueel-workflow", "independent_qa": "NOT_RUN",
        "provider_access": "NOT_RUN", "production": "BLOCKED",
        "live_read_released": False, "live_write_allowed": False, "plan": result,
    }


def from_files(cfg, request_path, manifest_path):
    return controller_plan(cfg, read_private_json(request_path), manifest_fingerprint(manifest_path))
