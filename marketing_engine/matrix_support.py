"""Shared offline JSON pins and method-family expansion.

No provider transport, credentials or authorization. Keep source bytes bounded
and only normalize CRLF when the reviewed Git identity still matches.
"""
import hashlib
import re
from .core import ROOT, Blocked, _local_path, private_path, bounded_json_loads, unique_pairs
from .local_exports import _read_snapshot

MAX_JSON_BYTES = 2_000_000
CONTRACTS = ROOT / "contracts"
_REVIEWED_PATHS = frozenset({
    CONTRACTS,
    CONTRACTS / "marketing-master-register.v1.json",
    CONTRACTS / "marketing-method-matrix.v1.json",
    CONTRACTS / "zero-cost-additions.v1.json",
})


def _contract_path(path):
    resolved = _local_path(path)
    # This narrow exception is only for the public checked-in contract sources.
    # All other inputs must pass the ordinary private-path boundary.
    return resolved if resolved in _REVIEWED_PATHS else private_path(resolved)


def git_blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()


def unique_object(pairs):
    """Compatibility helper for the historical matrix diagnostics."""
    try:
        return unique_pairs(pairs)
    except Blocked as exc:
        raise ValueError(str(exc)) from None


def load_json(path, *, expected_blob=None):
    try:
        resolved = _contract_path(path)
        raw = _read_snapshot(
            resolved, MAX_JSON_BYTES, resolver=_contract_path,
            unsafe_code="Matrix or registry exceeds size limit or is not a safe regular file",
            changed_code="Matrix or registry changed during read",
        )
    except Blocked as exc:
        raise ValueError(str(exc)) from None
    except OSError:
        raise ValueError("Matrix or registry unavailable") from None
    if expected_blob is None:
        raw = raw.replace(b"\r\n", b"\n")
    elif git_blob(raw) != expected_blob:
        normalized = raw.replace(b"\r\n", b"\n")
        if git_blob(normalized) != expected_blob:
            raise ValueError("Matrix differs from reviewed Git blob; do not apply automatically")
        raw = normalized
    try:
        data = bounded_json_loads(raw)
    except Blocked as exc:
        raise ValueError(str(exc)) from None
    except RecursionError:
        raise ValueError("JSON nesting limit") from None
    if type(data) is not dict:
        raise ValueError("Expected JSON object")
    return data, git_blob(raw)


def expand_candidate(label):
    """Expand only simple dotted method families, never arbitrary prose."""
    match = re.fullmatch(r"([A-Za-z0-9_.]+\.)([a-z_]+(?:/[a-z_]+)+)", label)
    return [match[1] + verb for verb in match[2].split("/")] if match else [label]
