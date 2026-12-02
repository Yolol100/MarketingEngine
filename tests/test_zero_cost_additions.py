import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from marketing_engine import zero_cost_additions as z
from marketing_engine import cli
from marketing_engine.core import ROOT
from scripts import marketing_master_status as status


class ZeroCostAdditionsTests(unittest.TestCase):
    def test_registry_and_no_release(self):
        r = z.load_registry()
        self.assertEqual(len(r['actions']), 40)
        self.assertEqual(len({a['id'] for a in r['actions']}), 40)
        self.assertFalse(r['live_read_allowed'])
        self.assertFalse(r['live_write_allowed'])
        self.assertEqual(r['policy']['billing'], 'DO_NOT_ENABLE')
        self.assertEqual(r['policy']['scaled_tier'], 'BLOCK')
        self.assertEqual(r['policy']['unknown_cost'], 'BLOCK')
        self.assertEqual(r['policy']['quota_exhausted'], 'STOP_ROUTE_NO_PAID_FALLBACK')
        self.assertEqual(r['policy']['workspace_mcp_standard_max_requests_per_project_product_day'], 5000)
        for a in r['actions']:
            with self.subTest(action=a['id']):
                for key in ('method_or_workflow', 'prerequisites', 'exact_scope', 'quota_actual', 'cost_actual', 'rollback', 'test_plan', 'official_references'):
                    self.assertTrue(a[key])
                self.assertEqual(a['authorization'], 'NO_PROVIDER_GRANT')
                self.assertEqual(a['provider_acceptance'], 'NOT_RUN')
                self.assertTrue(all(url.startswith('https://') for url in a['official_references']))
                self.assertEqual(a['release_state'], 'LOCAL_ONLY' if a['id'] in z.LOCAL_ACTIONS else 'BLOCKED')

    def test_every_action_fails_closed_for_providers(self):
        with patch('socket.socket.connect', side_effect=AssertionError('Network forbidden')), patch('socket.getaddrinfo', side_effect=AssertionError('DNS forbidden')):
            for a in z.load_registry()['actions']:
                with self.subTest(action=a['id']):
                    result = z.classify(a['id'])
                    self.assertFalse(result['live_read_allowed'])
                    self.assertFalse(result['live_write_allowed'])
                    self.assertEqual(result['api_requests'], 0)
                    self.assertEqual(result['extra_cost_eur'], 0)
                    self.assertEqual(result['status'], 'LOCAL_ONLY' if a['id'] in z.LOCAL_ACTIONS else 'BLOCKED')

    def test_unknown_action(self):
        self.assertEqual(z.classify('billing.enable')['status'], 'BLOCKED')
        self.assertEqual(z.classify('unknown')['status'], 'BLOCKED')

    def test_all_utm_fields(self):
        with patch('socket.socket.connect', side_effect=AssertionError('Network forbidden')), patch('socket.getaddrinfo', side_effect=AssertionError('DNS forbidden')):
            tags = dict(utm_source='newsletter', utm_medium='email', utm_campaign='winter 2026', utm_content='a+b', utm_id='25', utm_source_platform='manual', utm_term='a/b')
            result = z.utm_url('https://example.com/page?a=1&x=%2F#section', **tags)
        p = urlsplit(result)
        self.assertEqual(p.fragment, 'section')
        self.assertTrue(p.query.startswith('a=1&x=%2F&'))
        q = parse_qs(p.query)
        self.assertEqual({k: q[k][0] for k in tags}, tags)

    def test_utm_rejects_bad_destinations(self):
        args = dict(utm_source='test', utm_medium='email', utm_campaign='test')
        for url in ['http://example.com', 'javascript:alert(1)', 'https://user:pass@example.com/', 'https://127.0.0.1/', 'https://local.internal/', 'https://example.com:8443/', 'https://example.com/\r\n', 'https://example.com\\@attacker.example', 'https://example.com/?utm_source=existing', 'https://example.com/?%61ccess_token=secret']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                z.utm_url(url, **args)

    def test_utm_rejects_missing_or_extra_values(self):
        for tags in [dict(utm_source='x', utm_medium='y'), dict(utm_source='x', utm_medium='', utm_campaign='z'), dict(utm_source='x', utm_medium='y', utm_campaign='z', bad='q')]:
            with self.subTest(tags=tags), self.assertRaises(ValueError):
                z.utm_url('https://example.com/', **tags)

    def test_maps_search(self):
        with patch('socket.socket.connect', side_effect=AssertionError('Network forbidden')), patch('socket.getaddrinfo', side_effect=AssertionError('DNS forbidden')):
            p = urlsplit(z.maps_url('search', query='Museum & park'))
        self.assertEqual(p.netloc, 'www.google.com')
        self.assertEqual(p.path, '/maps/search/')
        self.assertEqual(parse_qs(p.query), {'api': ['1'], 'query': ['Museum & park']})

    def test_maps_directions(self):
        with patch('socket.socket.connect', side_effect=AssertionError('Network forbidden')), patch('socket.getaddrinfo', side_effect=AssertionError('DNS forbidden')):
            p = urlsplit(z.maps_url('directions', origin='Public station', destination='Public museum', travelmode='walking'))
        self.assertEqual(p.path, '/maps/dir/')
        self.assertEqual(parse_qs(p.query), {'api': ['1'], 'origin': ['Public station'], 'destination': ['Public museum'], 'travelmode': ['walking']})

    def test_maps_bad_inputs(self):
        for action, args in [('search', {'query': ''}), ('search', {'query': 'x', 'key': 'fake'}), ('directions', {'origin': 'x'}), ('directions', {'destination': 'x', 'travelmode': 'flight'}), ('unknown', {'query': 'x'})]:
            with self.subTest(action=action, args=args), self.assertRaises(ValueError):
                z.maps_url(action, **args)

    def test_pinned_audit_rejects_changed_input(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'matrix.json'
            p.write_text('{}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'differs'):
                z.audit_matrix(p)

    def test_audit_expansion_fixture(self):
        data = {'requirements': [1], 'routes': {'route.a': {'method_or_ui': ['foo.get/list', 'native UI'], 'cost_class': 'UNKNOWN'}}}
        raw = json.dumps(data).encode()
        fixture_blob = hashlib.sha1(f'blob {len(raw)}\0'.encode() + raw).hexdigest()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'matrix.json'; p.write_bytes(raw)
            with patch.object(z, 'BASE_BLOB', fixture_blob):
                out = z.audit_matrix(p)
        self.assertEqual(out['method_candidates'], 3)
        self.assertEqual(out['cost_labels_not_grants'], {'UNKNOWN':3})
        self.assertFalse(out['live_read_allowed'])

    def test_ambiguous_and_malformed_urls(self):
        tags = dict(utm_source='x', utm_medium='y', utm_campaign='z')
        for url in ('https://127.1/', 'https://0x7f.0.0.1/', 'https://0177.0.0.1/',
                    'https://a-.com/', 'https://a.test/', 'https://example.com/%0d%0a',
                    'https://example.com/%5c', 'https://example.com/%ZZ',
                    'https://example.com/#access_token=secret'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                z.utm_url(url, **tags)

    def test_registry_tampering_rejected(self):
        data = z.load_registry()
        data['policy']['billing'] = 'ENABLE'
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'registry.json'; p.write_text(json.dumps(data), encoding='utf-8')
            with patch.object(z, 'REGISTRY', p), self.assertRaises(ValueError):
                z.classify('local.utm.build')
            data['policy']['billing'] = 'DO_NOT_ENABLE'
            data['actions'].append(data['actions'][0])
            p.write_text(json.dumps(data), encoding='utf-8')
            with patch.object(z, 'REGISTRY', p), self.assertRaises(ValueError):
                z.classify('local.utm.build')

    def test_audit_crlf_exact_pin(self):
        raw = b'{\n"requirements": [], "routes": {}\n}\n'
        fixture_blob = hashlib.sha1(f'blob {len(raw)}\0'.encode() + raw).hexdigest()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'matrix.json'; p.write_bytes(raw.replace(b'\n', b'\r\n'))
            with patch.object(z, 'BASE_BLOB', fixture_blob):
                self.assertEqual(z.audit_matrix(p)['matrix_blob'], fixture_blob)
                p.write_bytes(p.read_bytes().replace(b'[]', b'[1]'))
                with self.assertRaises(ValueError):
                    z.audit_matrix(p)

    def test_maps_parameter_order(self):
        self.assertEqual(z.maps_url('directions', origin='A', destination='B'),
                         z.maps_url('directions', destination='B', origin='A'))

    def test_base_audit_counts(self):
        evidence = z.audit_matrix(z.MATRIX)
        master, matrix = status.load_validated()
        self.assertEqual(evidence['matrix_blob'], z.BASE_BLOB)
        self.assertEqual(evidence['method_candidates'], 324)
        self.assertEqual(evidence['method_candidates'], len(status.worklist(matrix)))
        self.assertEqual(evidence['requirements'], len(master['legacy_requirements']) + len(master['new_requirements']))
        self.assertEqual(sum(evidence['cost_labels_not_grants'].values()), 324)
        self.assertFalse(evidence['live_read_allowed'])

    def test_registry_duplicate_keys_and_external_promotion(self):
        raw = z.REGISTRY.read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'registry.json'
            with patch.object(z, 'REGISTRY', p):
                p.write_text(raw.replace('"schema_version": 1', '"schema_version": 1, "schema_version": 1', 1))
                with self.assertRaisesRegex(ValueError, 'DUPLICATE_JSON_KEY'):
                    z.load_registry()
                data = json.loads(raw)
                next(a for a in data['actions'] if a['release_state'] == 'BLOCKED')['implementation'] = 'OFFLINE_IMPLEMENTED'
                p.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    z.load_registry()

    def test_incomplete_registry_and_invalid_action_metadata(self):
        data = z.load_registry()
        edits = (
            lambda d: d['actions'].pop(0),
            lambda d: d.update(actions={}),
            lambda d: d.update(policy=[]),
            lambda d: d['actions'].__setitem__(0, None),
            lambda d: d['actions'][0].update(id='invalid id'),
            lambda d: d['actions'][0].update(cost_class='PAID'),
            lambda d: d['actions'][0].update(action_class='unknown'),
        )
        with tempfile.TemporaryDirectory() as d, patch.object(z, 'REGISTRY', Path(d)/'registry.json'):
            for edit in edits:
                changed = json.loads(json.dumps(data))
                edit(changed)
                z.REGISTRY.write_text(json.dumps(changed), encoding='utf-8')
                with self.subTest(edit=edits.index(edit)), self.assertRaises(ValueError):
                    z.load_registry()

    def test_registry_pin_rejects_valid_shape_substitution(self):
        data = z.load_registry()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"registry.json"
            original = z.REGISTRY.read_bytes()
            with patch.object(z, 'REGISTRY', p):
                p.write_bytes(original.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
                self.assertEqual(len(z.load_registry()["actions"]), 40)
                data["actions"][0]["id"] = "workspace.mcp.unknown.substitution"
                p.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Registry differs"):
                    z.load_registry()

    def test_matrix_read_rejects_unreviewed_checkout_paths_and_nonregular_inputs(self):
        with self.assertRaisesRegex(ValueError, "PRIVATE_PATH_IN_CHECKOUT"):
            status.load_json(ROOT / "README.md")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "matrix.json"
            source.write_bytes(b"{}")
            alias = root / "alias.json"
            try:
                os.link(source, alias)
            except OSError:
                self.skipTest("hardlink unavailable")
            with self.assertRaises(ValueError):
                status.load_json(alias)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO fixture")
    def test_matrix_fifo_rejected_before_open(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"matrix.json"
            os.mkfifo(p)
            with patch("marketing_engine.local_exports.os.open") as opened:
                with self.assertRaises(ValueError):
                    status.load_json(p)
                opened.assert_not_called()

    def test_zero_cost_capability_discovery(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["capabilities"]), 0)
        self.assertIn("zero-cost", json.loads(out.getvalue())["offline_tools"])
        with self.assertRaises(ValueError):
            z.utm_url("https://example.com:", utm_source="x", utm_medium="y", utm_campaign="z")

    def test_unknown_action_id_not_echoed(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['zero-cost', 'classify', 'PRIVATE_UNKNOWN_INPUT']), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertIsNone(result['action_id'])
        self.assertNotIn('PRIVATE_UNKNOWN_INPUT', out.getvalue())

    def test_register_links_match_existing_matrix(self):
        _, matrix = status.load_validated()
        registry = z.load_registry()
        self.assertLessEqual(set(registry['preserved_existing_routes']), set(matrix['routes']))
        for action in registry['actions']:
            route = action['related_existing_route']
            if route is not None:
                self.assertIn(route, matrix['routes'])

    def test_shared_json_size_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'large.json'
            p.write_bytes(b' ' * 2_000_001)
            with self.assertRaisesRegex(ValueError, 'size limit'):
                status.load_json(p)
            with self.assertRaisesRegex(ValueError, 'size limit'):
                z.audit_matrix(p)

    def test_cli_summary_and_legacy_alias(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['zero-cost']), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result['supplement_actions'], 40)
        self.assertEqual(result['local_actions'], 3)
        self.assertEqual(result['blocked_external_actions'], 37)
        self.assertEqual(result['production'], 'BLOCKED')
        self.assertEqual(result['api_requests'], 0)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(z.main(['maps-search', 'Public museum']), 0)
        self.assertEqual(json.loads(out.getvalue())['status'], 'LOCAL_ONLY')

    def test_cli_utm_options_and_redacted_errors(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(['zero-cost', 'utm', 'https://example.com/',
                                       '--source', 'x', '--medium', 'y', '--campaign', 'z',
                                       '--source-platform', 'manual', '--content', 'A']), 0)
        q = parse_qs(urlsplit(json.loads(out.getvalue())['url']).query)
        self.assertEqual(q['utm_source_platform'], ['manual'])
        self.assertEqual(q['utm_content'], ['A'])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(z.main(['utm', 'https://example.com/?token=PRIVATE',
                                    '--source', 'x', '--medium', 'y', '--campaign', 'z']), 2)
        result = json.loads(out.getvalue())
        self.assertEqual(result['code'], 'ZERO_COST_INVALID_OR_UNAVAILABLE')
        self.assertNotIn('PRIVATE', out.getvalue())

    def test_missing_registry_fails_closed_through_cli(self):
        with tempfile.TemporaryDirectory() as d, patch.object(z, 'REGISTRY', Path(d)/'missing.json'):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(['zero-cost', 'registry']), 2)
            self.assertEqual(json.loads(out.getvalue())['code'], 'ZERO_COST_INVALID_OR_UNAVAILABLE')


if __name__ == '__main__':
    unittest.main()
