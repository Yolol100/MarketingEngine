import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import io
from marketing_engine.seo_evidence import review_lighthouse
from marketing_engine.core import Blocked, bounded_json_loads
def review(raw,url,device):
    return review_lighthouse(bounded_json_loads(raw),url,device)

URL = 'https://example.com/'

def fixture():
    return {'gatherMode':'navigation','lighthouseVersion':'13.0.0','fetchTime':'2024-10-01T00:00:00Z',
            'requestedUrl':URL,'finalDisplayedUrl':URL,'mainDocumentUrl':URL,
            'configSettings':{'formFactor':'mobile','throttlingMethod':'simulate'},
            'runWarnings':['PRIVATE_WARNING'],
            'categories':{'performance':{'id':'performance','score':0.8,'auditRefs':[{'id':'largest-contentful-paint'}]},
                          'seo':{'id':'seo','score':0.9,'auditRefs':[{'id':'canonical'}]}},
            'audits':{'largest-contentful-paint':{'id':'largest-contentful-paint','numericValue':2100,'numericUnit':'millisecond','scoreDisplayMode':'numeric'},
                      'canonical':{'id':'canonical','score':0,'scoreDisplayMode':'binary','details':{'url':'PRIVATE_URL'}},
                      'robots-txt':{'id':'robots-txt','score':None,'scoreDisplayMode':'error'}}}

def check(data):
    return review(json.dumps(data).encode(),URL,'mobile')

class LighthouseTests(unittest.TestCase):
    def test_valid_report_and_redaction(self):
        r=check(fixture())
        self.assertEqual(r['category_scores_0_to_1']['performance'],0.8)
        self.assertEqual(r['lab_metrics']['largest-contentful-paint']['value'],2100)
        self.assertEqual(r['seo_audit_results']['canonical'],'REVIEW_REQUIRED')
        self.assertEqual(r['seo_audit_results']['robots-txt'],'ERROR')
        self.assertIsNone(r['lab_metrics']['cumulative-layout-shift'])
        self.assertEqual(r['ai_visibility'],'NOT_MEASURED')
        self.assertEqual(r['field_core_web_vitals'],'NOT_MEASURED')
        self.assertNotIn('PRIVATE_',json.dumps(r))
        self.assertNotIn(URL,json.dumps(r))
    def test_origin_target_and_device(self):
        for key,value in [('requestedUrl','https://example.com/other'),('finalDisplayedUrl','https://other.example.com/'),('mainDocumentUrl','https://other.example.com/'),('requestedUrl','https://user:pass@example.com/'),('requestedUrl','https://example.com/?secret=1')]:
            data=fixture();data[key]=value
            with self.subTest(key=key,value=value),self.assertRaises(Blocked):check(data)
        data=fixture();data['configSettings']['formFactor']='desktop'
        with self.assertRaisesRegex(Blocked,'DEVICE_MISMATCH'):check(data)
    def test_same_origin_path_change_reported(self):
        data=fixture();data['finalDisplayedUrl']=URL+'new'
        self.assertTrue(check(data)['same_origin_path_changed'])
    def test_runtime_error_and_mode(self):
        for data in ({**fixture(),'runtimeError':{'code':'ERROR','message':'PRIVATE'}}, {**fixture(),'gatherMode':'snapshot'}, {**fixture(),'fetchTime':'2099-01-01T00:00:00Z'}):
            with self.assertRaises(Blocked):check(data)
    def test_invalid_numbers(self):
        for val in (-1, True, '0.9', 1.1, float('nan')):
            data=fixture();data['categories']['performance']['score']=val
            with self.subTest(val=val),self.assertRaises(Blocked):check(data)
    def test_unit_and_audit_binding(self):
        data=fixture();data['audits']['largest-contentful-paint']['numericUnit']='second'
        with self.assertRaisesRegex(Blocked,'METRIC_UNIT_MISMATCH'):check(data)
        data=fixture();data['audits']['canonical']['id']='other'
        with self.assertRaisesRegex(Blocked,'AUDIT_ID_MISMATCH'):check(data)
        data=fixture();data['categories']['seo']['auditRefs'].append({'id':'missing'})
        with self.assertRaisesRegex(Blocked,'INVALID_AUDIT_REFERENCES'):check(data)
    def test_missing_and_not_applicable_not_pass(self):
        data=fixture();data['audits']['canonical']['scoreDisplayMode']='notApplicable'
        r=check(data)
        self.assertEqual(r['seo_audit_results']['canonical'],'NOT_APPLICABLE')
        self.assertEqual(r['seo_audit_results']['document-title'],'NOT_REPORTED')
        self.assertIsNone(r['category_scores_0_to_1']['accessibility'])
    def test_duplicate_and_depth(self):
        with self.assertRaisesRegex(Blocked,'DUPLICATE_JSON_KEY'):review(b'{"x":1,"x":2}',URL,'mobile')
        with self.assertRaises(ValueError):review(b'['*150+b'0'+b']'*150,URL,'mobile')

    def test_nonfinite_json_values_rejected(self):
        for raw in (b'{"x":NaN}',b'{"x":Infinity}',b'{"x":1e999}'):
            with self.subTest(raw=raw),self.assertRaisesRegex(Blocked,"INVALID_JSON_CONSTANT"):
                bounded_json_loads(raw)
