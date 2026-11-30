"""Offline handoffs only. No credentials, browser control, HTTP or write executor."""
from datetime import date, datetime, timezone
import hashlib
from .core import Blocked, sha
from .export_check import _read_bound
from . import final_routes as f, provider_validation as v

NATIVE = ('ads.editor_aea', 'ads.ad_preview', 'ads.transparency')
MODEL = 'gemini-3.6-flash'
GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/interactions'
PRICING_URL = 'https://ai.google.dev/gemini-api/docs/pricing'


def digest(value):
    return f.token(value, r'[a-f0-9]{64}')


def positive(value, maximum):
    if f.integer(value, maximum) == 0:
        raise Blocked('HANDOFF_POSITIVE_REQUIRED')
    return value


def envelope(cfg, client, op, target, body):
    return sha({'schema_version': 1, 'config_sha256': sha(cfg), 'client': client,
                'operation': op, 'target': target, 'body': body})


def native_plan(cfg, client, op, params, archive=None):
    if op not in NATIVE:
        raise Blocked('NATIVE_HANDOFF_UNSUPPORTED')
    customer = f.target(cfg, client, 'ads_customer_id')
    if op == 'ads.editor_aea':
        f.exact(params, ('archive_sha256', 'scope', 'isolated_test_editor', 'no_post'))
        if params['scope'] not in ('FULL_ACCOUNT', 'SELECTED_SCOPE') or params['isolated_test_editor'] is not True or params['no_post'] is not True:
            raise Blocked('NATIVE_EDITOR_REHEARSAL_ONLY')
        if archive is None:
            raise Blocked('NATIVE_ARCHIVE_REQUIRED')
        _, raw = _read_bound(archive, allowed_suffixes=('.aea',))
        if not raw or hashlib.sha256(raw).hexdigest() != digest(params['archive_sha256']):
            raise Blocked('NATIVE_ARCHIVE_HASH_MISMATCH')
        instructions = 'https://support.google.com/google-ads/editor/answer/38658'
        count = 1
    else:
        if archive is not None:
            raise Blocked('NATIVE_UNEXPECTED_ARCHIVE')
        if op == 'ads.ad_preview':
            f.exact(params, ('requests',))
            rows = f.arr(params['requests'], 200)
            if not rows:
                raise Blocked('NATIVE_EMPTY_PREVIEW_PLAN')
            for row in rows:
                f.exact(row, ('query', 'location', 'language', 'device'))
            f.review_ui(op, {'observations': [dict(r, result='UNKNOWN', diagnostic=None) for r in rows]})
            count = len(rows)
            instructions = 'https://support.google.com/google-ads/answer/148778'
        else:
            f.exact(params, ('advertiser_id', 'region', 'maximum_observations'))
            f.token(params['advertiser_id'], r'AR[0-9]{1,40}')
            f.token(params['region'], r'[A-Z]{2}')
            count = positive(params['maximum_observations'], 1000)
            instructions = 'https://adstransparency.google.com/'
    return {**f.base(op), 'status': 'NATIVE_OWNER_HANDOFF_PREPARED',
            'plan_sha256': envelope(cfg, client, op, customer, params), 'planned_count_or_limit': count,
            'instructions_url': instructions, 'native_execution': 'NOT_RUN',
            'owner_scope_only': True, 'browser_opened': False, 'account_changed': False}


def receipt_scope(capture, client, target, plan, source):
    f.exact(capture, ('schema_version', 'client', 'target', 'plan_sha256', 'source', 'data'))
    if (type(capture['schema_version']) is not int or capture['schema_version'] != 1
            or capture['client'] != client or capture['target'] != target
            or digest(capture['plan_sha256']) != plan or capture['source'] != source):
        raise Blocked('HANDOFF_RECEIPT_SCOPE_MISMATCH')
    return f.obj(capture['data'])


def review_native(cfg, client, op, params, capture, archive=None, before_backup=None):
    if before_backup is not None and op != 'ads.editor_aea':
        raise Blocked('NATIVE_UNEXPECTED_BACKUP')
    p = native_plan(cfg, client, op, params, archive)
    customer = f.target(cfg, client, 'ads_customer_id')
    data = receipt_scope(capture, client, customer, p['plan_sha256'], 'GOOGLE_UI_MANUAL')
    if op == 'ads.editor_aea':
        f.exact(data, ('archive_sha256', 'import_result', 'posted', 'isolated_test_editor', 'before_backup_sha256'))
        digest(data['before_backup_sha256'])
        if (data['archive_sha256'] != params['archive_sha256'] or data['posted'] is not False
                or data['isolated_test_editor'] is not True or data['import_result'] not in ('IMPORTED', 'FAILED', 'NOT_RUN')):
            raise Blocked('NATIVE_EDITOR_RECEIPT_MISMATCH')
        backup_verified = False
        if before_backup is not None:
            _, raw = _read_bound(before_backup, allowed_suffixes=('.aea',))
            if not raw or hashlib.sha256(raw).hexdigest() != data['before_backup_sha256']:
                raise Blocked('NATIVE_BACKUP_HASH_MISMATCH')
            backup_verified = True
        review = {'owner_reported_import': data['import_result'], 'native_import': 'NOT_RUN',
                  'before_backup_bytes_verified': backup_verified,
                  'before_backup_origin_verified': False, 'posting_verified': False}
    elif op == 'ads.ad_preview':
        review = f.review_ui(op, data)
        keys = ('query', 'location', 'language', 'device')
        expected = {tuple(r[k] for k in keys) for r in params['requests']}
        observed = {tuple(r[k] for k in keys) for r in data['observations']}
        if observed != expected:
            raise Blocked('NATIVE_PREVIEW_COVERAGE_MISMATCH')
        review['planned_observations_matched'] = len(expected)
    else:
        f.exact(data, ('search_completed', 'observations'))
        if data['search_completed'] is not True:
            raise Blocked('NATIVE_TRANSPARENCY_SEARCH_NOT_DECLARED')
        review = f.review_ui(op, {'observations': data['observations']})
        if len(data['observations']) > params['maximum_observations'] or any(
                r['advertiser_id'] != params['advertiser_id'] or r['region'] != params['region'] for r in data['observations']):
            raise Blocked('NATIVE_TRANSPARENCY_SCOPE_MISMATCH')
        review['full_history_verified'] = False
    return {**p, **review, 'status': 'OWNER_DECLARED_CAPTURE_REVIEWED',
            'receipt_sha256': sha(capture), 'provider_receipt_authenticated': False}


def cost_micros(prices, inputs, outputs, searches):
    # Round each estimated component up, ignore free allowances/discounts.
    return ((inputs * prices['input_per_million_micros'] + 999999) // 1000000
            + (outputs * prices['output_per_million_micros'] + 999999) // 1000000
            + searches * prices['search_per_query_micros'])


def _gemini_plan(cfg, client, params, *, historical_review=False):
    project = f.target(cfg, client, 'google_cloud_project_id')
    f.exact(params, ('prompt', 'public_data_only', 'max_output_tokens', 'assumed_input_tokens',
                     'assumed_search_queries', 'budget_micros', 'pricing'))
    if params['public_data_only'] is not True:
        raise Blocked('GEMINI_PUBLIC_DATA_ATTESTATION_REQUIRED')
    prompt = f.text(params['prompt'], 8000)
    limit = positive(params['max_output_tokens'], 8192)
    inputs = positive(params['assumed_input_tokens'], 1000000)
    searches = positive(params['assumed_search_queries'], 100)
    budget = positive(params['budget_micros'], 100000000)
    prices = f.exact(params['pricing'], ('as_of', 'input_per_million_micros', 'output_per_million_micros', 'search_per_query_micros'))
    try:
        stamp = date.fromisoformat(f.token(prices['as_of'], r'\d{4}-\d{2}-\d{2}'))
    except ValueError:
        raise Blocked('GEMINI_PRICING_DATE_INVALID') from None
    age_days = (datetime.now(timezone.utc).date() - stamp).days
    if age_days < 0 or (age_days > 7 and not historical_review):
        raise Blocked('GEMINI_PRICING_STALE')
    for k in ('input_per_million_micros', 'output_per_million_micros', 'search_per_query_micros'):
        positive(prices[k], 1000000000)
    estimate = cost_micros(prices, inputs, limit, searches)
    if estimate > budget:
        raise Blocked('GEMINI_SCENARIO_EXCEEDS_BUDGET')
    body = {'model': MODEL, 'input': prompt, 'tools': [{'type': 'google_search'}],
            'store': False, 'stream': False, 'generation_config': {'max_output_tokens': limit, 'thinking_level': 'low'}}
    plan = envelope(cfg, client, 'research.gemini_grounding', project,
                    {'method': 'POST', 'url': GEMINI_URL, 'body': body, 'parameters': params})
    return body, {**f.base('research.gemini_grounding'), 'status': 'GEMINI_OFFLINE_REQUEST_PLANNED',
                  'plan_sha256': plan, 'request_body_sha256': sha(body), 'model': MODEL,
                  'endpoint': GEMINI_URL, 'max_output_tokens': limit, 'planned_requests': 1,
                  'budget_micros': budget, 'scenario_cost_micros': estimate, 'currency': 'USD',
                  'pricing_source': PRICING_URL, 'pricing_authority': 'OWNER_DECLARED_ONLY',
                  'pricing_as_of': stamp.isoformat(), 'pricing_fresh_for_new_request': age_days <= 7,
                  'hard_cost_limit': False, 'request_execution': 'NOT_RUN', 'payload_exported': False}


def gemini_plan(cfg, client, params):
    return _gemini_plan(cfg, client, params)


def review_gemini(cfg, client, params, capture):
    # Reconstruct the original digest without treating historical tariffs as
    # current. A review never makes a new request or authorizes billing.
    _, p = _gemini_plan(cfg, client, params, historical_review=True)
    project = f.target(cfg, client, 'google_cloud_project_id')
    response = receipt_scope(capture, client, project, p['plan_sha256'], 'GEMINI_RESPONSE')
    if response.get('model') != MODEL or response.get('status') not in ('completed', 'incomplete') or 'steps' not in response:
        raise Blocked('GEMINI_RESPONSE_SCOPE_MISMATCH')
    evidence = f.review_grounding(response)
    usage = f.obj(response.get('usage'))
    inputs = f.integer(usage.get('total_input_tokens'), 100000000)
    outputs = f.integer(usage.get('total_output_tokens'), 100000000)
    thoughts = f.integer(usage.get('total_thought_tokens'), 100000000)
    estimate = cost_micros(params['pricing'], inputs, outputs + thoughts, evidence['recorded_search_queries'])
    return {**p, **evidence, 'status': 'GEMINI_OWNER_USAGE_REVIEWED', 'receipt_sha256': sha(capture),
            'recorded_input_tokens': inputs, 'recorded_output_and_thought_tokens': outputs + thoughts,
            'recorded_response_status': response['status'], 'recorded_cost_scenario_micros': estimate,
            'recorded_scenario_within_budget': estimate <= p['budget_micros'],
            'recorded_output_within_limit': outputs + thoughts <= p['max_output_tokens'],
            'provider_receipt_authenticated': False, 'billing_verified': False}


def provider_intent(cfg, client, op, params):
    plan, count = v.build(cfg, client, op, params)
    # This is a correlation fingerprint of an intended mutation, not a request
    # executor or signed approval. The only existing transport is validateOnly.
    body = dict(plan.body, validateOnly=False)
    intent = {'method': plan.method, 'url': plan.url, 'body': body,
              'login_customer_id': plan.login_customer_id}
    return {**f.base(op), 'status': 'OFFLINE_MUTATION_INTENT_FINGERPRINT_ONLY',
            'intent_sha256': envelope(cfg, client, op, plan.target, intent),
            'payload_sha256': sha(body), 'validate_only_plan_sha256': plan.digest,
            'record_count': count, 'payload_exported': False, 'provider_validation': 'NOT_RUN',
            'signed_approval': 'NOT_RUN', 'replay_reservation': 'NOT_RUN',
            'mutation_execution': 'BLOCKED', 'production': 'BLOCKED'}
