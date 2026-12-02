"""Shared offline JSON pins and method-family expansion.

No provider transport, credentials or authorization. Keep source bytes bounded
and only normalize CRLF when the reviewed Git identity still matches.
"""
import hashlib
import re
from pathlib import Path

from .core import Blocked, bounded_json_loads, unique_pairs

MAX_JSON_BYTES = 2_000_000


def git_blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()


def unique_object(pairs):
    """Compatibility helper for the historical matrix diagnostics."""
    try:
        return unique_pairs(pairs)
    except Blocked as exc:
        raise ValueError(str(exc)) from None


def load_json(path, *, expected_blob=None):
    with Path(path).open("rb") as source:
        raw = source.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("Matrix or registry exceeds size limit")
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
