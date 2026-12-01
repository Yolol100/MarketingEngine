"""Offline CREATE_PAUSED approval bridge, not a signer or live executor.

The Google Ads operator's external approval contract v1.0 is authoritative.
This narrow adapter reconstructs an exact signed payload from the existing
planner and separately supplied synthetic baseline/trust context. Nothing in
this module authenticates that context, contacts Google or releases transport.
"""
import base64
import binascii
from datetime import datetime, timezone
import hashlib
import json
import re

from .core import Blocked, sha
from . import final_routes as f, provider_validation as v, replay_guard

FIELDS = ('ads_customer_id', 'action_type', 'target_resource_id', 'amount_micros',
          'max_daily_budget_micros', 'max_monthly_budget_micros', 'currency',
          'operation_environment')
ENVELOPE = (*FIELDS, 'schema_version', 'approval_id', 'actor_id', 'payload_sha256',
            'issued_at', 'expires_at', 'issuer_key_id', 'approver_role', 'nonce',
            'signature_b64')


def _canonical(value):
    # The external contract uses UTF-8, not the engine's ASCII-escaped JSON.
    def check(x):
        if x is None or type(x) in (str, int, bool):
            return
        if type(x) is list:
            for item in x:
                check(item)
        elif type(x) is dict and all(type(k) is str for k in x):
            for item in x.values():
                check(item)
        else:
            raise Blocked('APPROVAL_NONCANONICAL_JSON')
    try:
        check(value)
        return json.dumps(value, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise Blocked('APPROVAL_NONCANONICAL_JSON') from None


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def payload(cfg, client, params, baseline):
    """Internal signed payload candidate; never export a live request."""
    f.exact(baseline, ('ads_customer_id', 'target_resource_id', 'amount_micros',
                       'max_daily_budget_micros', 'max_monthly_budget_micros',
                       'currency', 'operation_environment'))
    if baseline['operation_environment'] != 'TEST':
        raise Blocked('APPROVAL_TEST_ONLY')
    plan, count = v.build(cfg, client, 'ads.mutation_paused', params)
    resource = plan.body['operations'][0]['create']['campaignBudget']
    if count != 1 or baseline['ads_customer_id'] != plan.target or baseline['target_resource_id'] != resource:
        raise Blocked('APPROVAL_BASELINE_SCOPE_MISMATCH')
    f.token(baseline['currency'], r'[A-Z]{3}')
    amount = f.integer(baseline['amount_micros'], 10**14)
    daily = f.integer(baseline['max_daily_budget_micros'], 10**15)
    monthly = f.integer(baseline['max_monthly_budget_micros'], 10**15)
    if not 0 < amount <= daily or daily * 304 > monthly * 10:
        raise Blocked('APPROVAL_BUDGET_MISMATCH')
    return {**baseline, 'action_type': 'CREATE_PAUSED', 'client': client,
            'config_sha256': sha(cfg), 'validate_only_plan_sha256': plan.digest,
            'request': {'method': plan.method, 'url': plan.url,
                        'login_customer_id': plan.login_customer_id,
                        'body': dict(plan.body, validateOnly=False)}}


def _utc(value):
    f.token(value, r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})')
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.utcoffset() is None:
            raise ValueError()
        return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise Blocked('APPROVAL_INVALID_TIME') from None


def _verify(cfg, client, params, baseline, approval, *, trusted_public_keys,
            authenticated_actor_id, expected_approver_role, now):
    """Trust inputs must originate outside the envelope; no identity proof here."""
    f.exact(approval, ENVELOPE)
    if approval['schema_version'] != '1.0':
        raise Blocked('APPROVAL_UNSUPPORTED_SCHEMA')
    p = payload(cfg, client, params, baseline)
    return _verify_bound_payload(p, approval, trusted_public_keys=trusted_public_keys,
                                 authenticated_actor_id=authenticated_actor_id,
                                 expected_approver_role=expected_approver_role, now=now)


def _verify_bound_payload(p, approval, *, trusted_public_keys,
                          authenticated_actor_id, expected_approver_role, now):
    """Internal signature primitive; callers must reconstruct a validated payload.

    This is not a public approval or execution interface. No caller receives
    authority to send requests from a successful signature check.
    """
    f.exact(approval, ENVELOPE)
    if approval['schema_version'] != '1.0':
        raise Blocked('APPROVAL_UNSUPPORTED_SCHEMA')
    if p.get('operation_environment') != 'TEST' or p.get('action_type') not in (
            'CREATE_PAUSED', 'ACTIVATE', 'PAUSE'):
        raise Blocked('APPROVAL_TEST_ACTION_UNSUPPORTED')
    for key in FIELDS:
        if type(approval[key]) is not type(p[key]) or approval[key] != p[key]:
            raise Blocked('APPROVAL_CONTEXT_MISMATCH')
    digest = _digest(p)
    if f.token(approval['payload_sha256'], r'[a-f0-9]{64}') != digest:
        raise Blocked('APPROVAL_PAYLOAD_MISMATCH')
    f.token(approval['approval_id'], r'[A-Za-z0-9_-]{12,96}')
    f.token(approval['nonce'], r'[a-f0-9]{32,64}')
    actor = f.token(approval['actor_id'], r'[A-Za-z0-9_.-]{4,100}')
    role = f.text(approval['approver_role'], 90)
    if actor != authenticated_actor_id or len(role) < 4 or role != expected_approver_role:
        raise Blocked('APPROVAL_ACTOR_OR_ROLE_MISMATCH')
    issued, expires = _utc(approval['issued_at']), _utc(approval['expires_at'])
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise Blocked('APPROVAL_TRUSTED_TIME_REQUIRED')
    if not issued <= now < expires or not 0 < (expires - issued).total_seconds() <= 1800:
        raise Blocked('APPROVAL_EXPIRED_OR_INVALID_TTL')
    issuer = f.token(approval['issuer_key_id'], r'[A-Za-z0-9_-]{4,100}')
    key = trusted_public_keys.get(issuer) if type(trusted_public_keys) is dict else None
    if type(key) is not bytes or len(key) != 32:
        raise Blocked('APPROVAL_UNTRUSTED_ISSUER')
    signature = f.token(approval['signature_b64'], r'[A-Za-z0-9+/]{86}==')
    try:
        sig = base64.b64decode(signature, validate=True)
        if len(sig) != 64 or base64.b64encode(sig).decode('ascii') != signature:
            raise ValueError()
    except (ValueError, binascii.Error):
        raise Blocked('APPROVAL_INVALID_SIGNATURE') from None
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        raise Blocked('APPROVAL_CRYPTO_UNAVAILABLE') from None
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(sig, _canonical({
            k: value for k, value in approval.items() if k != 'signature_b64'}))
    except (InvalidSignature, ValueError, TypeError):
        raise Blocked('APPROVAL_INVALID_SIGNATURE') from None
    return digest


def review(cfg, client, params, baseline, approval, **trust):
    digest = _verify(cfg, client, params, baseline, approval, **trust)
    return {'status': 'SIGNED_INTENT_CHECK_ONLY', 'payload_sha256': digest,
            'signature_and_context_valid': True, 'external_identity_verified': False,
            'provider_validation_done': False, 'requires_durable_replay_check': True,
            'live_write_allowed': False, 'production': 'BLOCKED'}


def reserve_fixture(path, identity, cfg, client, params, baseline, approval, **trust):
    """Synthetic integration only: consumes a fixture reservation, never a live approval."""
    result = review(cfg, client, params, baseline, approval, **trust)
    replay_guard.reserve(path, identity, approval['approval_id'], approval['nonce'],
                         result['payload_sha256'])
    return {**result, 'status': 'OFFLINE_SIGNED_FIXTURE_RESERVED',
            'replay_reservation': 'OFFLINE_RECORDED', 'requires_durable_replay_check': True,
            'mutation_execution': 'NOT_RUN'}
