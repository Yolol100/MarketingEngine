import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import io
from marketing_engine.core import Blocked
from marketing_engine.evidence_review import review
from marketing_engine.cli import main
from marketing_engine.config_evidence import ROUTES
from test_lighthouse_review import fixture

CFG={'schema_version':1,'live_reads_enabled':True,'clients':{'example':{'public_origin':'https://example.com','ga4_property_id':'123','gsc_property':'sc-domain:example.com','gtm_container_path':'accounts/1/containers/2'}}}
TARGET='sc-domain:example.com'
DATA={
'ga4.filters':{'filters':[{'name':'PrivateFilter','type':'INTERNAL','state':'ACTIVE','action':'EXCLUDE'}]},
'ga4.gsc_links':{'links':[{'gsc_property':TARGET,'stream_resource':'properties/123/dataStreams/456','stream_type':'WEB_DATA_STREAM'}]},
'gsc.bulk_export':{'start':'2026-10-01','end':'2026-10-03','rows':[
 {'data_date':'2026-10-01','site_url':TARGET,'search_type':'web','impressions':100,'clicks':10,'sum_top_position':200},
 {'data_date':'2026-10-02','site_url':TARGET,'search_type':'web','impressions':10,'clicks':1,'sum_top_position':0}],
 'export_log':[{'data_date':'2026-10-01','namespace':'searchdata_site_impression','epoch_version':1}]},
'gtm.server_side':{'container_type':'SERVER','tagging_health_http':200,'preview_health_http':None,'preview_request_seen':True,'client_claimed':True,'outgoing_ga4_seen':False,'same_origin_or_subdomain':True},
'ga4.debugview':{'stream_resource':'properties/123/dataStreams/456','expected_events':['private_lead','purchase'],'observed_events':['private_lead','private_lead','other']},
'gsc.lighthouse':{'url':'https://example.com/','device':'mobile','report':fixture()},
'gsc.rich_results':{'schema_version':1,'url':'https://example.com/page','observed_at':'2026-01-01T00:00:00Z','html':'<script type="application/ld+json">{"@type":"Product"}</script>','http_status':200,'x_robots_tag':[]},
}
DATA['gsc.ai_readiness']=copy.deepcopy(DATA['gsc.rich_results'])

def envelope(op,data):
    if op in ROUTES: field,source=ROUTES[op]
    else: field,source='public_origin','LIGHTHOUSE_NAVIGATION' if op=='gsc.lighthouse' else 'HTML_SOURCE'
    return {'schema_version':1,'operation':op,'client':'example','target':CFG['clients']['example'][field],'source':source,'observed_at':'2026-01-01T00:00:00Z','data':data}

class IntegratedEvidenceTests(unittest.TestCase):
    def run_review(self,op,data=None):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'record.json';p.write_text(json.dumps(envelope(op,DATA[op] if data is None else data)))
            return review(CFG,'example',op,p)
    def test_routes_are_registered_and_privacy(self):
        for op in DATA:
            with self.subTest(op=op):
                r=self.run_review(op)
                self.assertEqual(r['provider_status'],'NOT_RUN')
                self.assertEqual(r['status'],'LOCAL_EVIDENCE_REVIEWED')
                self.assertFalse(r['live_write_allowed'])
                self.assertNotIn('PrivateFilter',json.dumps(r))
                self.assertNotIn('private_lead',json.dumps(r))
                self.assertNotIn(TARGET,json.dumps(r))
    def test_filters(self):
        r=self.run_review('ga4.filters'); self.assertTrue(r['permanent_collection_change_risk']); self.assertEqual(r['state_counts'],{'ACTIVE':1})
        d=copy.deepcopy(DATA['ga4.filters']);d['filters']*=2
        with self.assertRaises(Blocked):self.run_review('ga4.filters',d)
    def test_links_bound_to_both_properties(self):
        for k,v in [('gsc_property','sc-domain:other.com'),('stream_resource','properties/999/dataStreams/456'),('stream_type','IOS_APP_DATA_STREAM')]:
            d=copy.deepcopy(DATA['ga4.gsc_links']);d['links'][0][k]=v
            with self.subTest(k=k),self.assertRaises(Blocked):self.run_review('ga4.gsc_links',d)
    def test_bulk_weighted_metrics_and_missing_days(self):
        r=self.run_review('gsc.bulk_export');self.assertEqual(r['impressions'],110);self.assertEqual(r['clicks'],11);self.assertAlmostEqual(r['ctr'],0.1);self.assertAlmostEqual(r['average_position'],1+200/110);self.assertEqual(r['missing_row_dates'],['2026-10-03']);self.assertEqual(r['rows_without_export_log'],1)
        for key,v in [('site_url','sc-domain:other.com'),('data_date','2026-09-30'),('impressions',True),('search_type','image'),('sum_top_position',-1)]:
            d=copy.deepcopy(DATA['gsc.bulk_export']);d['rows'][0][key]=v
            with self.subTest(key=key),self.assertRaises(Blocked):self.run_review('gsc.bulk_export',d)
        d=copy.deepcopy(DATA['gsc.bulk_export']);d['rows'].append(d['rows'][0]);
        with self.assertRaises(Blocked):self.run_review('gsc.bulk_export',d)
    def test_server_and_debugview(self):
        r=self.run_review('gtm.server_side');self.assertEqual(r['checks']['preview_health_http'],'NOT_RUN');self.assertEqual(r['checks']['outgoing_ga4_seen'],'REVIEW_REQUIRED')
        d={**DATA['gtm.server_side'],'preview_request_seen':False}
        with self.assertRaises(Blocked):self.run_review('gtm.server_side',d)
        r=self.run_review('ga4.debugview');self.assertEqual(r['expected_types_missing'],1);self.assertEqual(r['repeated_expected_event_types'],1)
    def test_seo_origin_and_cli(self):
        d=copy.deepcopy(DATA['gsc.lighthouse']);d['url']='https://other.com/'
        with self.assertRaises(Blocked):self.run_review('gsc.lighthouse',d)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'record.json';p.write_text(json.dumps(envelope('gsc.lighthouse',DATA['gsc.lighthouse'])))
            with patch('marketing_engine.cli.load_config',return_value=(None,CFG)),patch('marketing_engine.transport._send_verified') as send:
                out=io.StringIO()
                with redirect_stdout(out):rc=main(['review-local-evidence','--config','unused','--client','example','--operation','gsc.lighthouse','--capture',str(p)])
                self.assertEqual(rc,0);self.assertEqual(json.loads(out.getvalue())['lab_metrics']['largest-contentful-paint']['value'],2100);send.assert_not_called()

    def test_insights_coverage_and_private_csv(self):
        def period(a,b,rows):
            return {'start':a,'end':b,'site_url':TARGET,'search_type':'web','rows':rows}
        data={'dimension':'query','previous':period('2026-10-01','2026-10-07',[{'key':'private','clicks':4,'impressions':30},{'key':'only old','clicks':2,'impressions':5}]),
              'current':period('2026-10-08','2026-10-14',[{'key':'private','clicks':7,'impressions':30},{'key':'only new','clicks':3,'impressions':10}])}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'capture.json';out=Path(d)/'review.csv';p.write_text(json.dumps(envelope('gsc.insights',data)))
            r=review(CFG,'example','gsc.insights',p,out)
            self.assertEqual(r['common_key_click_delta'],3);self.assertEqual(r['current_only'],1);self.assertEqual(r['previous_only'],1)
            self.assertNotIn('private',json.dumps(r).replace('PRIVATE',''));self.assertIn('only old,PREVIOUS_ONLY,2,,,5,',out.read_text())
            data['current']['end']='2026-10-15';p.write_text(json.dumps(envelope('gsc.insights',data)))
            with self.assertRaises(Blocked):review(CFG,'example','gsc.insights',p)
