import copy
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
from marketing_engine import candidate_handoff as h, provider_validation as v, transport
from marketing_engine.cli import main
from marketing_engine.core import Blocked, sha, CANCEL, RequestPlan
from marketing_engine.export_coverage import google_checklist
from test_provider_validation import params as write_params

CFG = {'schema_version': 1, 'live_reads_enabled': False, 'clients': {'example': {
    'ads_customer_id': '1234567890', 'google_cloud_project_id': 'synthetic-project'}}}
PREVIEW = {'query': 'fixture query', 'location': 'NL', 'language': 'nl', 'device': 'DESKTOP'}
TRANS = {'advertiser_id': 'AR123', 'region': 'NL', 'maximum_observations': 2}


def gemini_params():
    return {'prompt': 'synthetic public research question', 'public_data_only': True,
            'max_output_tokens': 512, 'assumed_input_tokens': 200, 'assumed_search_queries': 3,
            'budget_micros': 100000, 'pricing': {'as_of': datetime.now(timezone.utc).date().isoformat(),
            'input_per_million_micros': 750000, 'output_per_million_micros': 3750000,
            'search_per_query_micros': 14000}}


def receipt(target, plan, source, data):
    return {'schema_version': 1, 'client': 'example', 'target': target,
            'plan_sha256': plan, 'source': source, 'data': data}


class CandidateHandoffTests(unittest.TestCase):
    def test_editor_rehearsal_hash_and_no_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'fixture.aea'
            archive.write_bytes(b'opaque synthetic archive')
            p = {'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(), 'scope': 'FULL_ACCOUNT',
                 'isolated_test_editor': True, 'no_post': True}
            plan = h.native_plan(CFG, 'example', 'ads.editor_aea', p, archive)
            data = {'archive_sha256': p['archive_sha256'], 'import_result': 'IMPORTED', 'posted': False,
                    'isolated_test_editor': True, 'before_backup_sha256': 'a' * 64}
            r = receipt('1234567890', plan['plan_sha256'], 'GOOGLE_UI_MANUAL', data)
            result = h.review_native(CFG, 'example', 'ads.editor_aea', p, r, archive)
            self.assertEqual(result['owner_reported_import'], 'IMPORTED')
            self.assertEqual(result['native_import'], 'NOT_RUN')
            self.assertFalse(result['provider_receipt_authenticated'])
            data['posted'] = True
            with self.assertRaises(Blocked): h.review_native(CFG, 'example', 'ads.editor_aea', p, r, archive)
            p['no_post'] = False
            with self.assertRaises(Blocked): h.native_plan(CFG, 'example', 'ads.editor_aea', p, archive)
            p['no_post'] = True
            archive.write_bytes(b'changed')
            with self.assertRaisesRegex(Blocked, 'HASH_MISMATCH'): h.native_plan(CFG, 'example', 'ads.editor_aea', p, archive)

    def test_editor_backup_actual_bytes_and_origin_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); archive = root/'fixture.aea'; backup = root/'before.aea'
            archive.write_bytes(b'new synthetic archive'); backup.write_bytes(b'old synthetic archive')
            p = {'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(), 'scope': 'FULL_ACCOUNT',
                 'isolated_test_editor': True, 'no_post': True}
            plan = h.native_plan(CFG, 'example', 'ads.editor_aea', p, archive)
            data = {'archive_sha256': p['archive_sha256'], 'import_result': 'IMPORTED', 'posted': False,
                    'isolated_test_editor': True, 'before_backup_sha256': hashlib.sha256(backup.read_bytes()).hexdigest()}
            r = receipt('1234567890', plan['plan_sha256'], 'GOOGLE_UI_MANUAL', data)
            o = h.review_native(CFG, 'example', 'ads.editor_aea', p, r, archive, backup)
            self.assertTrue(o['before_backup_bytes_verified'])
            self.assertFalse(o['before_backup_origin_verified']); self.assertFalse(o['posting_verified'])
            self.assertFalse(h.review_native(CFG, 'example', 'ads.editor_aea', p, r, archive)['before_backup_bytes_verified'])
            backup.write_bytes(b'tampered')
            with self.assertRaisesRegex(Blocked, 'BACKUP_HASH_MISMATCH'):
                h.review_native(CFG, 'example', 'ads.editor_aea', p, r, archive, backup)
            backup.write_bytes(b'')
            data['before_backup_sha256'] = hashlib.sha256(b'').hexdigest()
            with self.assertRaisesRegex(Blocked, 'BACKUP_HASH_MISMATCH'):
                h.review_native(CFG, 'example', 'ads.editor_aea', p, r, archive, backup)
            with self.assertRaisesRegex(Blocked, 'UNEXPECTED_BACKUP'):
                h.review_native(CFG, 'example', 'ads.transparency', TRANS, {}, before_backup=backup)

    def test_preview_exact_coverage_and_redaction(self):
        p = {'requests': [dict(PREVIEW), dict(PREVIEW, device='MOBILE')]}
        plan = h.native_plan(CFG, 'example', 'ads.ad_preview', p)
        observations = [dict(row, result='SHOWING', diagnostic='fixture private diagnostic') for row in p['requests']]
        r = receipt('1234567890', plan['plan_sha256'], 'GOOGLE_UI_MANUAL', {'observations': observations})
        result = h.review_native(CFG, 'example', 'ads.ad_preview', p, r)
        self.assertEqual(result['planned_observations_matched'], 2)
        self.assertEqual(result['native_preview'], 'NOT_RUN')
        self.assertNotIn('fixture', json.dumps(result))
        observations.pop()
        with self.assertRaisesRegex(Blocked, 'COVERAGE_MISMATCH'): h.review_native(CFG, 'example', 'ads.ad_preview', p, r)
        observations.append(dict(PREVIEW, device='TABLET', result='UNKNOWN', diagnostic=None))
        with self.assertRaisesRegex(Blocked, 'COVERAGE_MISMATCH'): h.review_native(CFG, 'example', 'ads.ad_preview', p, r)

    def test_preview_invalid_and_duplicate_plan(self):
        for rows in ([], [PREVIEW, PREVIEW], [dict(PREVIEW, device='bad')], [dict(PREVIEW, result='SHOWING')]):
            with self.subTest(rows=rows), self.assertRaises(Blocked): h.native_plan(CFG, 'example', 'ads.ad_preview', {'requests': rows})

    def test_transparency_scope_limit_zero_results(self):
        p = dict(TRANS)
        plan = h.native_plan(CFG, 'example', 'ads.transparency', p)
        data = {'search_completed': True, 'observations': []}
        r = receipt('1234567890', plan['plan_sha256'], 'GOOGLE_UI_MANUAL', data)
        o = h.review_native(CFG, 'example', 'ads.transparency', p, r)
        self.assertEqual(o['observations'], 0)
        self.assertFalse(o['full_history_verified'])
        row = {'advertiser_id': 'AR123', 'region': 'NL', 'creative_id': 'CR1', 'format': 'TEXT'}
        data['observations'] = [row]
        self.assertEqual(h.review_native(CFG, 'example', 'ads.transparency', p, r)['observations'], 1)
        for rows in ([dict(row, region='US')], [dict(row, advertiser_id='AR999')], [dict(row, creative_id='CR'+str(i)) for i in range(3)]):
            data['observations'] = rows
            with self.assertRaisesRegex(Blocked, 'SCOPE_MISMATCH'): h.review_native(CFG, 'example', 'ads.transparency', p, r)
        data['search_completed'] = False
        with self.assertRaises(Blocked): h.review_native(CFG, 'example', 'ads.transparency', p, r)

    def test_receipt_bound_to_config_client_and_plan(self):
        p = dict(TRANS)
        plan = h.native_plan(CFG, 'example', 'ads.transparency', p)
        r = receipt('1234567890', plan['plan_sha256'], 'GOOGLE_UI_MANUAL', {'search_completed': True, 'observations': []})
        for k, value in [('target', '9999999999'), ('client', 'other'), ('plan_sha256', '0'*64), ('source', 'OTHER'), ('schema_version', True)]:
            with self.subTest(k=k), self.assertRaises(Blocked): h.review_native(CFG, 'example', 'ads.transparency', p, dict(r, **{k: value}))
        with self.assertRaises(Blocked): h.review_native(CFG, 'example', 'ads.transparency', dict(p, region='DE'), r)
        cfg = copy.deepcopy(CFG); cfg['live_reads_enabled'] = True
        with self.assertRaises(Blocked): h.review_native(cfg, 'example', 'ads.transparency', p, r)

    def test_gemini_request_and_cost(self):
        p = gemini_params(); body, o = h.gemini_plan(CFG, 'example', p)
        self.assertEqual(body['tools'], [{'type': 'google_search'}])
        self.assertEqual(body['generation_config']['max_output_tokens'], 512)
        self.assertFalse(body['store']); self.assertFalse(body['stream'])
        self.assertEqual(o['scenario_cost_micros'], 44070)
        self.assertEqual(o['request_body_sha256'], sha(body))
        self.assertFalse(o['hard_cost_limit']); self.assertFalse(o['payload_exported'])
        self.assertNotIn(p['prompt'], json.dumps(o))
        self.assertNotEqual(o['plan_sha256'], h.gemini_plan(CFG, 'example', dict(p, prompt='another public query'))[1]['plan_sha256'])

    def test_gemini_rejects_budget_schema_and_stale_rates(self):
        p = gemini_params()
        for k, val in [('public_data_only', False), ('max_output_tokens', True), ('max_output_tokens', 9000),
                       ('assumed_search_queries', 0), ('budget_micros', 1), ('prompt', ''), ('api_key', 'synthetic')]:
            with self.subTest(k=k), self.assertRaises(Blocked): h.gemini_plan(CFG, 'example', dict(p, **{k: val}))
        for delta in (-8, 1):
            q = copy.deepcopy(p); q['pricing']['as_of'] = (datetime.now(timezone.utc).date() + timedelta(days=delta)).isoformat()
            with self.assertRaisesRegex(Blocked, 'PRICING_STALE'): h.gemini_plan(CFG, 'example', q)
        q = copy.deepcopy(p); q['pricing']['search_per_query_micros'] = 0
        with self.assertRaises(Blocked): h.gemini_plan(CFG, 'example', q)

    def test_gemini_review_usage_and_cost_overrun(self):
        p = gemini_params(); _, plan = h.gemini_plan(CFG, 'example', p)
        data = {'model': h.MODEL, 'status': 'incomplete', 'steps': [
                {'type': 'google_search_call', 'arguments': {'queries': ['fixture public query']*8}}],
                'usage': {'total_input_tokens': 200, 'total_output_tokens': 300, 'total_thought_tokens': 300}}
        r = receipt('synthetic-project', plan['plan_sha256'], 'GEMINI_RESPONSE', data)
        o = h.review_gemini(CFG, 'example', p, r)
        self.assertFalse(o['recorded_scenario_within_budget']); self.assertFalse(o['recorded_output_within_limit'])
        self.assertFalse(o['billing_verified']); self.assertFalse(o['provider_receipt_authenticated'])
        self.assertEqual(o['recorded_output_and_thought_tokens'], 600)
        self.assertNotIn('fixture public query', json.dumps(o))
        data['usage'].pop('total_thought_tokens')
        with self.assertRaises(Blocked): h.review_gemini(CFG, 'example', p, r)
        data['model'] = 'other-model'
        with self.assertRaises(Blocked): h.review_gemini(CFG, 'example', p, r)

    def test_historical_gemini_review_preserves_plan_binding(self):
        p = gemini_params(); start = datetime.now(timezone.utc)
        _, plan = h.gemini_plan(CFG, 'example', p)
        data = {'model': h.MODEL, 'status': 'completed', 'steps': [],
                'usage': {'total_input_tokens': 200, 'total_output_tokens': 300, 'total_thought_tokens': 10}}
        r = receipt('synthetic-project', plan['plan_sha256'], 'GEMINI_RESPONSE', data)
        with patch.object(h, 'datetime') as clock:
            clock.now.return_value = start + timedelta(days=8)
            with self.assertRaisesRegex(Blocked, 'PRICING_STALE'):
                h.gemini_plan(CFG, 'example', p)
            o = h.review_gemini(CFG, 'example', p, r)
            self.assertEqual(o['plan_sha256'], plan['plan_sha256'])
            self.assertFalse(o['pricing_fresh_for_new_request'])
            self.assertFalse(o['billing_verified']); self.assertEqual(o['request_execution'], 'NOT_RUN')
            q = copy.deepcopy(p); q['pricing']['input_per_million_micros'] += 1
            with self.assertRaisesRegex(Blocked, 'SCOPE_MISMATCH'):
                h.review_gemini(CFG, 'example', q, r)
            clock.now.return_value = start - timedelta(days=1)
            with self.assertRaisesRegex(Blocked, 'PRICING_STALE'):
                h.review_gemini(CFG, 'example', p, r)

    def test_provider_intent_is_distinct_redacted_and_not_executable(self):
        for op in v.OPERATIONS:
            p = write_params(op); plan, n = v.build(CFG, 'example', op, p)
            r = h.provider_intent(CFG, 'example', op, p)
            self.assertEqual(r['payload_sha256'], sha(dict(plan.body, validateOnly=False)))
            self.assertNotEqual(r['payload_sha256'], sha(plan.body))
            self.assertEqual(r['validate_only_plan_sha256'], plan.digest)
            self.assertEqual(r['mutation_execution'], 'BLOCKED')
            self.assertEqual(r['signed_approval'], 'NOT_RUN')
            self.assertFalse(r['live_write_allowed']); self.assertFalse(r['payload_exported'])
            self.assertNotIn('1234567890', json.dumps(r)); self.assertNotIn('synthetic-click', json.dumps(r))
            self.assertEqual(n, r['record_count'])

    def test_gemini_not_added_to_transport_allowlist(self):
        body, _ = h.gemini_plan(CFG, 'example', gemini_params())
        plan = RequestPlan('research.gemini_grounding', 'gemini', 'example', 'synthetic-project',
                           'POST', h.GEMINI_URL, body)
        with patch.object(transport, 'REAL_TRANSPORT_RELEASED', True), patch.object(transport, 'build_opener') as opener:
            with self.assertRaises(Blocked): transport._http_json(plan, 'synthetic')
            opener.assert_not_called()

    def test_provider_intent_changes_when_account_or_payload_changes(self):
        p = write_params('ads.mutation_paused')
        r = h.provider_intent(CFG, 'example', 'ads.mutation_paused', p)
        q = h.provider_intent(CFG, 'example', 'ads.mutation_paused', dict(p, name='Another fixture'))
        self.assertNotEqual(r['payload_sha256'], q['payload_sha256'])
        self.assertNotEqual(r['intent_sha256'], q['intent_sha256'])
        cfg = copy.deepcopy(CFG); cfg['clients']['example']['ads_login_customer_id'] = '9876543210'
        q = h.provider_intent(cfg, 'example', 'ads.mutation_paused', p)
        self.assertEqual(r['payload_sha256'], q['payload_sha256'])
        self.assertNotEqual(r['intent_sha256'], q['intent_sha256'])
        self.assertNotEqual(r['validate_only_plan_sha256'], q['validate_only_plan_sha256'])

    def test_cli_offline_commands_never_call_transport_and_stop_remains(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); config = root/'config.json'; p = root/'params.json'; capture = root/'capture.json'
            config.write_text(json.dumps(CFG)); (root/CANCEL).touch()
            def call(cmd, extra):
                out = io.StringIO()
                with redirect_stdout(out):
                    code = main([cmd, '--config', str(config), '--client', 'example', '--parameters', str(p), *extra])
                self.assertEqual(code, 0, out.getvalue()); return json.loads(out.getvalue())
            with patch.object(transport, 'get_credential') as cred, patch.object(transport, 'get_validation_credential') as val, patch.object(transport, '_http_json') as http:
                p.write_text(json.dumps(gemini_params())); gemini = call('prepare-gemini-request', [])
                capture.write_text(json.dumps(receipt('synthetic-project', gemini['plan_sha256'], 'GEMINI_RESPONSE', {
                    'model': h.MODEL, 'status': 'completed', 'steps': [], 'usage': {
                    'total_input_tokens': 10, 'total_output_tokens': 5, 'total_thought_tokens': 0}})))
                call('review-gemini-usage', ['--capture', str(capture)])
                p.write_text(json.dumps(TRANS)); op = ['--operation', 'ads.transparency']
                plan = call('prepare-native-handoff', op)
                capture.write_text(json.dumps(receipt('1234567890', plan['plan_sha256'], 'GOOGLE_UI_MANUAL', {'search_completed': True, 'observations': []})))
                call('review-native-handoff', op+['--capture', str(capture)])
                archive = root/'fixture.aea'; backup = root/'before.aea'
                archive.write_bytes(b'new fixture'); backup.write_bytes(b'old fixture')
                parameters = {'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(), 'scope': 'FULL_ACCOUNT',
                              'isolated_test_editor': True, 'no_post': True}
                p.write_text(json.dumps(parameters)); op = ['--operation', 'ads.editor_aea', '--archive', str(archive)]
                plan = call('prepare-native-handoff', op)
                capture.write_text(json.dumps(receipt('1234567890', plan['plan_sha256'], 'GOOGLE_UI_MANUAL', {
                    'archive_sha256': parameters['archive_sha256'], 'import_result': 'IMPORTED', 'posted': False,
                    'isolated_test_editor': True, 'before_backup_sha256': hashlib.sha256(backup.read_bytes()).hexdigest()})))
                result = call('review-native-handoff', op+['--capture', str(capture), '--before-backup', str(backup)])
                self.assertTrue(result['before_backup_bytes_verified']); self.assertFalse(result['before_backup_origin_verified'])
                p.write_text(json.dumps(write_params('ads.mutation_paused'))); call('prepare-provider-intent', ['--operation', 'ads.mutation_paused'])
                cred.assert_not_called(); val.assert_not_called(); http.assert_not_called()
            self.assertTrue((root/CANCEL).exists())
            self.assertFalse(transport.REAL_TRANSPORT_RELEASED); self.assertFalse(v.VALIDATION_TRANSPORT_RELEASED)
            self.assertEqual(google_checklist(True)['summary']['additional_partial_requirements'], 7)
