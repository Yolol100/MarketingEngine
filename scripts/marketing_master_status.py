"""Read-only planning diagnostics for the marketing master and method matrix.

Repository-checkout tool, not a transport, approval verifier or release gate.
All scopes, method families and costs in the matrix are candidates until
individually verified; this module never executes a provider method.
"""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTER = ROOT / "contracts" / "marketing-master-register.v1.json"
MATRIX = ROOT / "contracts" / "marketing-method-matrix.v1.json"
MUTATIONS = {"write", "publish", "delete", "admin", "validate"}
OPERATIONS = MUTATIONS | {"read", "control", "draft", "manual", "optional"}
ROUTE_FIELDS = {
    "profile", "resource", "operation", "method_or_ui", "availability",
    "method_evidence", "official_reference", "checked_on", "api_version",
    "required_scopes", "scope_status", "account_role", "approval_class",
    "quota", "cost_class", "side_effects", "rollback", "positive_test",
    "negative_test", "implementation_plan", "provider_acceptance",
    "release_state", "notes",
}
REQUIREMENT_FIELDS = {
    "requirement_id", "route_ids", "resource_hint", "acceptance",
    "implementation_status", "method_level_complete", "provider_acceptance",
    "release_state",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def load_json(path):
    # Git's text checkout may use CRLF on Windows. Normalize only newlines.
    text = path.read_text(encoding="utf-8")
    data = text.encode("utf-8")
    git_blob = hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()
    return json.loads(text, object_pairs_hook=unique_object), git_blob


def validate(master, matrix, master_blob):
    require(master.get("schema_version") == matrix.get("schema_version") == 1, "SCHEMA_VERSION")
    require(matrix.get("master_register_blob") == master_blob, "MASTER_SOURCE_PIN")
    policy = matrix["policy"]
    require(policy.get("live_read_allowed") is False and
            policy.get("live_write_allowed") is False and
            policy.get("production_release") == "BLOCKED" and
            policy.get("unknown_or_paid_cost") == "BLOCK" and
            policy.get("method_level_complete") is False and
            policy.get("method_groups_not_full_api_inventory") is True, "RELEASE_DECLARATION_DRIFT")
    p = master["policy"]
    require(p.get("live_reads_allowed") is False and
            p.get("live_writes_allowed") is False and
            p.get("production_release") == "BLOCKED" and
            p.get("additional_recurring_cost_target_eur") == 0 and
            p.get("paid_unknown_cost_default") == "BLOCK", "MASTER_POLICY_DRIFT")
    originals = master["legacy_requirements"] + master["new_requirements"]
    ids = [row["id"] for row in originals]
    require(len(master["legacy_requirements"]) == 129 and
            len(master["new_requirements"]) == 140 and
            len(ids) == len(set(ids)) == 269, "MASTER_REQUIREMENT_SET")
    routes, profiles = matrix["routes"], matrix["profiles"]
    require(bool(routes) and bool(profiles), "MISSING_ROUTES_OR_PROFILES")
    seen = set()
    used = set()
    for row in matrix["requirements"]:
        require(set(row) == REQUIREMENT_FIELDS, "REQUIREMENT_FIELDS")
        ident = row["requirement_id"]
        require(ident not in seen and ident in ids, "UNEXPECTED_OR_DUPLICATE_REQUIREMENT")
        seen.add(ident)
        links = row["route_ids"]
        require(type(links) is list and bool(links) and
                len(links) == len(set(links)) and set(links) <= set(routes), "MISSING_OR_UNKNOWN_ROUTE")
        used.update(links)
        require(isinstance(row["acceptance"], str) and bool(row["acceptance"].strip()), "MISSING_ACCEPTANCE")
        require(row["provider_acceptance"] == "NOT_RUN" and
                row["release_state"] == "BLOCKED" and
                row["method_level_complete"] is False, "REQUIREMENT_PROMOTION")
    require(seen == set(ids), "UNMAPPED_REQUIREMENT")
    require(used == set(routes), "UNREFERENCED_ROUTE")
    for ident, route in routes.items():
        require(set(route) == ROUTE_FIELDS, "ROUTE_FIELDS")
        require(route["profile"] in profiles and route["operation"] in OPERATIONS, "UNKNOWN_ROUTE_PROFILE_OR_OPERATION")
        methods = route["method_or_ui"]
        require(type(methods) is list and bool(methods) and
                all(type(m) is str and m.strip() for m in methods) and
                len(methods) == len(set(methods)), "METHOD_CANDIDATES")
        for key in ("resource", "quota", "cost_class", "account_role",
                    "side_effects", "rollback", "positive_test", "negative_test",
                    "implementation_plan", "approval_class"):
            require(type(route[key]) is str and route[key].strip(), "MISSING_ROUTE_EVIDENCE_PLAN")
        require(route["provider_acceptance"] == "NOT_RUN" and
                route["release_state"] == "BLOCKED" and
                route["scope_status"] == "CANDIDATE_VERIFY_PER_METHOD", "ROUTE_PROMOTION")
        require(type(route["required_scopes"]) is list and
                all(type(scope) is str and scope.startswith("https://www.googleapis.com/auth/")
                    for scope in route["required_scopes"]), "SCOPE_CANDIDATES")
        if route["operation"] in MUTATIONS:
            require(route["approval_class"] == "EXACT_OWNER_AUTHORIZATION_SEPARATE_RELEASE",
                    "MUTATION_APPROVAL_CLASS")
        require(route["method_evidence"] in {"METHOD_LIST_OBSERVED", "CANDIDATE_CHECK_REQUIRED"},
                "METHOD_EVIDENCE_CLASS")
        if route["method_evidence"] == "METHOD_LIST_OBSERVED":
            require(bool(route["checked_on"]) and bool(route["official_reference"]), "METHOD_LIST_SOURCE")
    return True


def load_validated():
    master, blob = load_json(REGISTER)
    matrix, _ = load_json(MATRIX)
    validate(master, matrix, blob)
    return master, matrix


def expand_candidate(label):
    """Only expand simple dotted method families, not arbitrary prose or URLs."""
    match = re.fullmatch(r"([A-Za-z0-9_.]+\.)([a-z_]+(?:/[a-z_]+)+)", label)
    if match:
        return [match[1] + verb for verb in match[2].split("/")]
    return [label]


def candidate_risk(operation, label):
    """Conservative planning hint, not a runtime permission decision."""
    low = label.lower()
    tail = low.split(".")[-1]
    if operation == "delete" or re.search(r"\b(remove operation|trashed=true)\b", low):
        return "DESTRUCTIVE_REVIEW"
    if re.match(r"(delete|remove|archive|trash)", tail):
        return "DESTRUCTIVE_REVIEW"
    if operation == "publish" or "status enabled" in low or tail == "publish":
        return "PUBLICATION_REVIEW"
    if operation in MUTATIONS:
        return "EXACT_MUTATION_OR_VALIDATION_REVIEW"
    if operation in {"optional", "manual"}:
        return "ENTITLEMENT_OR_NATIVE_WORKFLOW_REVIEW"
    return "SCOPE_AND_METHOD_REVIEW"


def worklist(matrix):
    linked = {}
    for row in matrix["requirements"]:
        for ident in row["route_ids"]:
            linked.setdefault(ident, []).append(row["requirement_id"])
    tasks = []
    for ident, route in sorted(matrix["routes"].items()):
        for index, original in enumerate(route["method_or_ui"], 1):
            for subindex, method in enumerate(expand_candidate(original), 1):
                tasks.append({
                    "task_id": f"{ident}:{index}:{subindex}",
                    "route_id": ident,
                    "requirement_ids": sorted(linked[ident]),
                    "method_candidate": method,
                    "original_label": original,
                    "service": matrix["profiles"][route["profile"]]["service"],
                    "resource": route["resource"],
                    "group_operation": route["operation"],
                    "risk_review_hint": candidate_risk(route["operation"], method),
                    "api_version_candidate": route["api_version"],
                    "official_reference": route["official_reference"],
                    "group_source_observation": route["method_evidence"],
                    "group_source_checked_on": route["checked_on"],
                    "scope_candidates_not_grants": route["required_scopes"],
                    "role_candidate": route["account_role"],
                    "quota_review": route["quota"],
                    "cost_review": route["cost_class"],
                    "approval_class_candidate": route["approval_class"],
                    "side_effects": route["side_effects"],
                    "rollback_plan": route["rollback"],
                    "positive_test_plan": route["positive_test"],
                    "negative_test_plan": route["negative_test"],
                    "implementation_plan": route["implementation_plan"],
                    "exact_method_verified": False,
                    "exact_scope_verified": False,
                    "actual_access_verified": False,
                    "cost_verified": False,
                    "implementation_status": "NOT_ASSESSED",
                    "provider_acceptance": "NOT_RUN",
                    "release_state": "BLOCKED",
                })
    return tasks


def summary(master, matrix):
    # Existing code coverage is the source of truth for the legacy catalog.
    from marketing_engine.export_coverage import google_checklist
    legacy = google_checklist(summary_only=True)["summary"]
    tasks = worklist(matrix)
    return {
        "status": "OFFLINE_MATRIX_VALIDATED",
        "legacy_requirements": len(master["legacy_requirements"]),
        "new_requirements": len(master["new_requirements"]),
        "mapped_requirement_groups": len(matrix["requirements"]),
        "service_profiles": len(matrix["profiles"]),
        "route_groups": len(matrix["routes"]),
        "requirement_route_links": sum(len(row["route_ids"]) for row in matrix["requirements"]),
        "method_or_workflow_candidates": len(tasks),
        "method_group_source_observations": sum(
            route["method_evidence"] == "METHOD_LIST_OBSERVED" for route in matrix["routes"].values()),
        "candidate_risk_counts": dict(sorted(Counter(task["risk_review_hint"] for task in tasks).items())),
        "individually_verified_methods": 0,
        "new_implementations_verified": 0,
        "live_accepted_requirements": 0,
        "legacy_offline_coverage": legacy,
        "paid_unknown_cost": "BLOCK",
        "live_read_allowed": False,
        "live_write_allowed": False,
        "production_release": "BLOCKED",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--summary", action="store_true")
    options.add_argument("--requirement")
    options.add_argument("--worklist", action="store_true")
    args = parser.parse_args(argv)
    try:
        master, matrix = load_validated()
        if args.requirement:
            row = next((r for r in matrix["requirements"]
                        if r["requirement_id"] == args.requirement), None)
            require(row is not None, "UNKNOWN_REQUIREMENT")
            result = {
                "requirement": row,
                "routes": {key: matrix["routes"][key] for key in row["route_ids"]},
                "tasks": [t for t in worklist(matrix) if args.requirement in t["requirement_ids"]],
                "live_read_allowed": False,
                "live_write_allowed": False,
            }
        elif args.worklist:
            result = {
                "status": "OFFLINE_CANDIDATE_WORKLIST",
                "tasks": worklist(matrix),
                "live_read_allowed": False,
                "live_write_allowed": False,
            }
        else:
            result = summary(master, matrix)
        print(json.dumps(result, ensure_ascii=True, sort_keys=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # Do not print input content, paths or private runtime configuration.
        print(json.dumps({"status": "BLOCKED_INVALID_OR_UNAVAILABLE_MATRIX",
                          "error_type": type(exc).__name__,
                          "live_read_allowed": False, "live_write_allowed": False}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
