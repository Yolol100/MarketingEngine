"""Offline-only candidate additions; no provider transport or permission grants."""
import ipaddress
import re
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from .core import Blocked
from .matrix_support import expand_candidate, load_json

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / 'contracts' / 'zero-cost-additions.v1.json'
MATRIX = ROOT / 'contracts' / 'marketing-method-matrix.v1.json'
BASE_BLOB = '4220df9aaa6e47fb1435c33d029771771901ab73'
REGISTRY_BLOB = '7a971a66ea6268b7a3477727ec43a0f1c381f4f9'
LOCAL_ACTIONS = frozenset({'local.utm.build', 'local.maps.search_url', 'local.maps.directions_url'})
UTM_KEYS = ('utm_source', 'utm_medium', 'utm_campaign', 'utm_id', 'utm_source_platform', 'utm_content', 'utm_term')


def load_registry():
    data, blob = load_json(REGISTRY)
    if (type(data.get('schema_version')) is not int or data['schema_version'] != 1
            or data.get('candidate_only') is not True
            or data.get('base_matrix_git_blob') != BASE_BLOB
            or data.get('live_read_allowed') is not False
            or data.get('live_write_allowed') is not False
            or data.get('provider_access') != 'NOT_RUN'):
        raise ValueError('Unsafe registry metadata')
    policy, actions = data.get('policy'), data.get('actions')
    if type(policy) is not dict or type(actions) is not list or len(actions) != 40:
        raise ValueError('Incomplete or invalid v1 registry')
    expected_policy = {
        'billing': 'DO_NOT_ENABLE', 'unknown_cost': 'BLOCK', 'scaled_tier': 'BLOCK',
        'ads_spend': 'BLOCK', 'quota_exhausted': 'STOP_ROUTE_NO_PAID_FALLBACK',
        'bigquery': 'EXCLUDED_EXISTING_POLICY', 'kms_hsm': 'EXCLUDED_EXISTING_POLICY',
        'maps_paid_api': 'EXCLUDED_EXISTING_POLICY', 'gemini_paid_or_unknown': 'BLOCK',
        'workspace_mcp_standard_max_requests_per_project_product_day': 5000,
        'workspace_mcp_quota_is_ceiling_not_actual_project_quota': True,
        'workspace_mcp_standard_product_scope': [
            'gmail', 'drive', 'docs', 'sheets', 'slides', 'calendar', 'chat', 'tasks'],
    }
    if any(type(policy.get(k)) is not type(v) or policy[k] != v
           for k, v in expected_policy.items()):
        raise ValueError('Unsafe registry policy')
    ids = set()
    for record in actions:
        if type(record) is not dict:
            raise ValueError('Invalid action record')
        ident = record.get('id')
        if (not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', ident)
                or ident in ids):
            raise ValueError('Invalid or duplicate action ID')
        ids.add(ident)
        local = ident in LOCAL_ACTIONS
        expected = {
            'authorization': 'NO_PROVIDER_GRANT', 'provider_acceptance': 'NOT_RUN',
            'release_state': 'LOCAL_ONLY' if local else 'BLOCKED',
            'implementation': 'OFFLINE_IMPLEMENTED' if local else 'CANDIDATE_ONLY',
            'cost_actual': 'ZERO_LOCAL_COMPUTATION' if local else 'NOT_VERIFIED_FOR_PROJECT',
            'quota_actual': 'NOT_APPLICABLE' if local else 'NOT_VERIFIED',
            'exact_scope': 'NOT_APPLICABLE' if local else 'VERIFY_PER_ACTION',
        }
        if (record.get('action_class') not in ('draft', 'read', 'write', 'discovery',
                                               'publish', 'delete', 'manual', 'local')
                or record.get('cost_class') not in ('STANDARD_TIER_CONDITIONAL', 'UNKNOWN_BLOCK',
                                                  'FREE_API_CONDITIONAL', 'FREE_UI_CONDITIONAL', 'ZERO_LOCAL')
                or any(record.get(k) != v for k, v in expected.items())
                or (local != (record.get('action_class') == 'local'))
                or (local != (record.get('cost_class') == 'ZERO_LOCAL'))):
            raise ValueError('Unsafe action metadata')
    if not LOCAL_ACTIONS.issubset(ids):
        raise ValueError('Local actions missing')
    if blob != REGISTRY_BLOB:
        raise ValueError('Registry differs from reviewed Git blob')
    return data


def text_value(value, limit=300):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Invalid text value')
    return value.strip()


def public_https_url(url):
    text_value(url, 1800)
    if (not url.isascii() or url != url.strip() or any(c.isspace() for c in url)
            or '\\' in url or re.search(r'%(?![0-9a-fA-F]{2})', url)
            or any(ord(c) < 32 or ord(c) == 127 or c == '\\' for c in unquote(url))):
        raise ValueError('Invalid URL')
    p = urlsplit(url)
    host = p.hostname or ''
    if p.scheme != 'https' or p.username is not None or p.password is not None or not host or p.netloc.endswith(':') or p.port not in (None, 443):
        raise ValueError('Require HTTPS public destination without credentials')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError('Literal IP addresses are not allowed')
    labels = host.lower().split('.')
    # Reject ambiguous IPv4 spellings and malformed labels without resolving DNS.
    if (len(host) > 253 or len(labels) < 2
            or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels)
            or not re.fullmatch(r'(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})', labels[-1])
            or labels[-1] in {'local', 'localhost', 'internal', 'lan', 'home', 'invalid', 'test', 'example', 'onion', 'arpa'}):
        raise ValueError('Require public domain syntax')
    return p


def utm_url(url, **tags):
    p = public_https_url(url)
    if not {'utm_source', 'utm_medium', 'utm_campaign'}.issubset(tags) or set(tags) - set(UTM_KEYS):
        raise ValueError('Use required UTM parameters and only supported fields')
    values = {k: text_value(v) for k, v in tags.items()}
    old = parse_qsl(p.query, keep_blank_values=True, max_num_fields=100)
    # Do not silently replace an existing campaign or carry obvious credential parameters.
    sensitive = {'token', 'access_token', 'refresh_token', 'api_key', 'apikey', 'password', 'secret', 'authorization', 'code', 'signature', 'sig'}
    fragment_fields = parse_qsl(p.fragment, keep_blank_values=True, max_num_fields=100)
    if any(k.lower() in sensitive or k.lower().startswith('utm_') for k, _ in old + fragment_fields):
        raise ValueError('Existing UTM or possible credential parameter: review original URL')
    suffix = urlencode([(k, values[k]) for k in UTM_KEYS if k in values])
    query = (p.query + '&' if p.query else '') + suffix
    result = urlunsplit((p.scheme, p.netloc, p.path, query, p.fragment))
    if len(result) > 2048:
        raise ValueError('URL too long')
    return result


def maps_url(action, **kwargs):
    if action == 'search':
        if set(kwargs) != {'query'}:
            raise ValueError('Search requires query')
        path, params = 'search', {'query': text_value(kwargs['query'])}
    elif action == 'directions':
        if set(kwargs) - {'origin', 'destination', 'travelmode'} or 'destination' not in kwargs:
            raise ValueError('Directions requires destination; optional origin/travelmode')
        path = 'dir'
        params = {k: text_value(kwargs[k]) for k in ('origin', 'destination', 'travelmode') if k in kwargs}
        if 'travelmode' in params and params['travelmode'] not in {'driving', 'walking', 'bicycling', 'transit', 'two-wheeler'}:
            raise ValueError('Unsupported travel mode')
    else:
        raise ValueError('Unsupported Maps action')
    result = 'https://www.google.com/maps/' + path + '/?' + urlencode({'api': '1', **params})
    if len(result) > 2048:
        raise ValueError('URL too long')
    return result


def classify(action_id):
    """Classification only. Never issue a provider permission or execute a network call."""
    record = next((x for x in load_registry()['actions'] if x['id'] == action_id), None)
    return {'action_id': record['id'] if record else None, 'status': 'LOCAL_ONLY' if record and action_id in LOCAL_ACTIONS else 'BLOCKED',
            'provider_access': 'NOT_RUN', 'live_read_allowed': False, 'live_write_allowed': False,
            'api_requests': 0, 'extra_cost_eur': 0}


def audit_matrix(path):
    matrix, blob = load_json(path, expected_blob=BASE_BLOB)
    counts = {}
    for route in matrix['routes'].values():
        cost = route['cost_class']
        count = sum(len(expand_candidate(label)) for label in route['method_or_ui'])
        counts[cost] = counts.get(cost, 0) + count
    return {'matrix_blob': blob, 'requirements': len(matrix['requirements']),
            'routes': len(matrix['routes']), 'method_candidates': sum(counts.values()),
            'cost_labels_not_grants': counts, 'provider_access': 'NOT_RUN',
            'live_read_allowed': False, 'live_write_allowed': False}


def summary():
    registry = load_registry()
    audit = audit_matrix(MATRIX)
    local = sum(row['release_state'] == 'LOCAL_ONLY' for row in registry['actions'])
    return {**audit, 'status': 'OFFLINE_ZERO_COST_OVERVIEW',
            'supplement_actions': len(registry['actions']), 'local_actions': local,
            'blocked_external_actions': len(registry['actions']) - local,
            'production': 'BLOCKED', 'billing': registry['policy']['billing'],
            'api_requests': 0, 'extra_cost_eur': 0}


def add_arguments(parser):
    """One argument definition shared by the CLI and legacy module entry."""
    sub = parser.add_subparsers(dest='action')
    sub.add_parser('summary')
    sub.add_parser('registry')
    sub.add_parser('classify').add_argument('action_id')
    sub.add_parser('audit').add_argument('matrix', nargs='?', default=MATRIX)
    utm = sub.add_parser('utm')
    utm.add_argument('url')
    for key in UTM_KEYS:
        utm.add_argument('--' + key.removeprefix('utm_').replace('_', '-'),
                         dest=key, required=key in UTM_KEYS[:3])
    sub.add_parser('maps-search').add_argument('query')
    directions = sub.add_parser('maps-directions')
    directions.add_argument('destination')
    directions.add_argument('--origin')
    directions.add_argument('--travelmode')


def run_action(args):
    try:
        if args.action in (None, 'summary'):
            return summary()
        if args.action == 'registry':
            return load_registry()
        if args.action == 'classify':
            return classify(args.action_id)
        if args.action == 'audit':
            return audit_matrix(args.matrix)
        if args.action == 'utm':
            tags = {k: getattr(args, k) for k in UTM_KEYS if getattr(args, k) is not None}
            return {'url': utm_url(args.url, **tags), **classify('local.utm.build')}
        if args.action == 'maps-search':
            return {'url': maps_url('search', query=args.query), **classify('local.maps.search_url')}
        if args.action == 'maps-directions':
            params = {k: getattr(args, k) for k in ('destination', 'origin', 'travelmode')
                      if getattr(args, k) is not None}
            return {'url': maps_url('directions', **params), **classify('local.maps.directions_url')}
        raise ValueError('Unknown action')
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise Blocked('ZERO_COST_INVALID_OR_UNAVAILABLE') from None


def main(argv=None):
    """Keep the old entry point; delegate parsing and redacted errors to me-cli."""
    import sys
    from .cli import main as cli_main
    return cli_main(['zero-cost', *(sys.argv[1:] if argv is None else argv)])


if __name__ == '__main__':
    raise SystemExit(main())
