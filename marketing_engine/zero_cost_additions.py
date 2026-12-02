"""Offline-only candidate additions; no provider transport or permission grants."""
import argparse
import hashlib
import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / 'contracts' / 'zero-cost-additions.v1.json'
BASE_BLOB = '4220df9aaa6e47fb1435c33d029771771901ab73'
LOCAL_ACTIONS = frozenset({'local.utm.build', 'local.maps.search_url', 'local.maps.directions_url'})
UTM_KEYS = ('utm_source', 'utm_medium', 'utm_campaign', 'utm_id', 'utm_source_platform', 'utm_content', 'utm_term')


def load_registry():
    data = json.loads(REGISTRY.read_text(encoding='utf-8'))
    if (data.get('schema_version') != 1 or data.get('candidate_only') is not True
            or data.get('live_read_allowed') is not False or data.get('live_write_allowed') is not False
            or data.get('provider_access') != 'NOT_RUN'):
        raise ValueError('Unsafe registry metadata')
    policy = data['policy']
    for key, value in {'billing': 'DO_NOT_ENABLE', 'unknown_cost': 'BLOCK',
                       'scaled_tier': 'BLOCK', 'ads_spend': 'BLOCK',
                       'quota_exhausted': 'STOP_ROUTE_NO_PAID_FALLBACK'}.items():
        if policy.get(key) != value:
            raise ValueError('Unsafe registry policy')
    ids = set()
    for record in data['actions']:
        ident = record['id']
        if not isinstance(ident, str) or not ident or ident in ids:
            raise ValueError('Invalid or duplicate action ID')
        ids.add(ident)
        local = ident in LOCAL_ACTIONS
        if (record.get('authorization') != 'NO_PROVIDER_GRANT'
                or record.get('provider_acceptance') != 'NOT_RUN'
                or record.get('release_state') != ('LOCAL_ONLY' if local else 'BLOCKED')
                or (local and (record.get('action_class') != 'local'
                               or record.get('cost_class') != 'ZERO_LOCAL'
                               or record.get('implementation') != 'OFFLINE_IMPLEMENTED'
                               or record.get('cost_actual') != 'ZERO_LOCAL_COMPUTATION'))):
            raise ValueError('Unsafe action metadata')
    if not LOCAL_ACTIONS.issubset(ids):
        raise ValueError('Local actions missing')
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
    if p.scheme != 'https' or p.username is not None or p.password is not None or not host or p.port not in (None, 443):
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
    return {'action_id': action_id, 'status': 'LOCAL_ONLY' if record and action_id in LOCAL_ACTIONS else 'BLOCKED',
            'provider_access': 'NOT_RUN', 'live_read_allowed': False, 'live_write_allowed': False,
            'api_requests': 0, 'extra_cost_eur': 0}


def audit_matrix(path):
    with Path(path).open('rb') as source:
        raw = source.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError('Matrix exceeds size limit')
    def git_blob(value):
        return hashlib.sha1(f'blob {len(value)}\0'.encode('ascii') + value).hexdigest()
    blob = git_blob(raw)
    # A Windows checkout may contain CRLF. Only accept normalization if the
    # resulting bytes match the original reviewed Git blob exactly.
    if blob != BASE_BLOB and b'\r\n' in raw:
        normalized = raw.replace(b'\r\n', b'\n')
        if git_blob(normalized) == BASE_BLOB:
            raw, blob = normalized, BASE_BLOB
    if blob != BASE_BLOB:
        raise ValueError('Matrix differs from reviewed Git blob; do not apply automatically')
    matrix = json.loads(raw)
    counts, ids = {}, set()
    for route_id, route in sorted(matrix['routes'].items()):
        for idx, label in enumerate(route['method_or_ui'], 1):
            match = re.fullmatch(r'([A-Za-z0-9_.]+\.)([a-z_]+(?:/[a-z_]+)+)', label)
            methods = [match[1] + verb for verb in match[2].split('/')] if match else [label]
            for subidx, _ in enumerate(methods, 1):
                ident = f'{route_id}:{idx}:{subidx}'
                if ident in ids:
                    raise ValueError('Duplicate candidate')
                ids.add(ident)
                cost = route['cost_class']
                counts[cost] = counts.get(cost, 0) + 1
    return {'matrix_blob': blob, 'requirements': len(matrix['requirements']), 'routes': len(matrix['routes']),
            'method_candidates': len(ids), 'cost_labels_not_grants': counts,
            'provider_access': 'NOT_RUN', 'live_read_allowed': False, 'live_write_allowed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('registry')
    status = sub.add_parser('classify'); status.add_argument('action_id')
    audit = sub.add_parser('audit'); audit.add_argument('matrix')
    utm = sub.add_parser('utm'); utm.add_argument('url'); utm.add_argument('--source', required=True); utm.add_argument('--medium', required=True); utm.add_argument('--campaign', required=True)
    maps = sub.add_parser('maps-search'); maps.add_argument('query')
    directions = sub.add_parser('maps-directions'); directions.add_argument('destination'); directions.add_argument('--origin'); directions.add_argument('--travelmode')
    args = parser.parse_args()
    if args.action == 'registry': result = load_registry()
    elif args.action == 'classify': result = classify(args.action_id)
    elif args.action == 'audit': result = audit_matrix(args.matrix)
    elif args.action == 'utm': result = {'url': utm_url(args.url, utm_source=args.source, utm_medium=args.medium, utm_campaign=args.campaign), **classify('local.utm.build')}
    elif args.action == 'maps-search': result = {'url': maps_url('search', query=args.query), **classify('local.maps.search_url')}
    else: result = {'url': maps_url('directions', **{k: getattr(args, k) for k in ('destination', 'origin', 'travelmode') if getattr(args, k) is not None}), **classify('local.maps.directions_url')}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
