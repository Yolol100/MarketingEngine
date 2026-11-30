"""Regression tests for the RC4 source audit. No network or actual credentials."""
import copy
from dataclasses import replace
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch
from marketing_engine import transport, provider_validation
from marketing_engine.core import Blocked, OPERATIONS, build_plan
from marketing_engine.report_plans import REPORTS, GA4, GSC, EXTRA_DATED, report_plan
from marketing_engine.ads_report_plans import ADS_REPORTS
from marketing_engine.report_collect import collect, derive_page
from marketing_engine.parameter_collect import build, page_plan
from marketing_engine.final_routes import cloud_plan, dm_status_plan
from test_report_collect import CFG as REPORT_CFG, A, B, FIXTURES
from test_parameter_collect import BASE, HISTORY, FORECAST, CHANGES
from test_provider_validation import params

CFG=copy.deepcopy(REPORT_CFG)
CFG['clients']['example'].update(gtm_container_path='accounts/1/containers/2',google_cloud_project_id='synthetic-project',ads_login_customer_id='9876543210')

class ReleaseBoundaryTests(unittest.TestCase):
    def test_every_current_read_route_matches_low_level_policy(self):
        plans=[]
        for op,(_,_,dated) in OPERATIONS.items():
            plans.append(build_plan(CFG,'example',op,A if dated else None,B if dated else None))
        for op in REPORTS:
            dated=op in GA4 or op in GSC or op in EXTRA_DATED or (op in ADS_REPORTS and ADS_REPORTS[op][3])
            plans.append(report_plan(CFG,'example',op,A if dated else None,B if dated else None))
        cases=[('ads.keyword_ideas',BASE,None,None),('ads.keyword_history',HISTORY,None,None),
               ('ads.keyword_forecast',FORECAST,None,None),('ads.change_history',CHANGES,None,None),
               ('ga4.enhanced_measurement',{'stream_id':'456'},None,None),('ga4.event_create_rules',{'stream_id':'456'},None,None),
               ('ga4.event_edit_rules',{'stream_id':'456'},None,None),('ga4.funnel',{'event_names':['begin','finish'],'is_open':False,'direct':[False],'within_seconds':[None]},A,B),
               ('gsc.url_inspection',{'inspection_url':'https://example.com/a'},None,None),('gbp.reviews',{'account_id':'123'},None,None)]
        for op,p,a,b in cases: plans.append(build(CFG,'example',op,p,a,b))
        plans.extend([cloud_plan(CFG,'example'),*(dm_status_plan(CFG,'example',op,'fixture','12',1)[0] for op in ('datamanager.conversions','datamanager.audiences'))])
        self.assertEqual(len(plans),106)
        with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'_http_json',return_value={}) as send:
            for plan in plans:
                with self.subTest(operation=plan.operation): transport._send_verified(plan,urlsplit(plan.url).netloc,'synthetic')
            self.assertEqual(send.call_count,len(plans))

    def test_pagination_remains_allowed(self):
        p=report_plan(CFG,'example','ga4.bigquery_export'); q=derive_page(p,'x&y')
        with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'_http_json',return_value={}) as send:
            transport._send_verified(q,urlsplit(q.url).netloc,'synthetic');send.assert_called_once()

    def test_arbitrary_get_cross_provider_and_unknown_paths_blocked(self):
        p=report_plan(CFG,'example','pagespeed.mobile_report')
        with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'build_opener') as opener:
            for q in (replace(p,url='https://example.com/'),replace(p,url='https://www.googleapis.com/drive/v3/files'),
                      replace(p,url=p.url+'&key=synthetic'),replace(p,url=p.url+'&%6bey=synthetic'),
                      replace(p,url=p.url+'&url=https%3A%2F%2Fexample.com%2F'),
                      replace(p,provider='youtube'),replace(p,target='https://other.example')):
                with self.subTest(url=q.url),self.assertRaises(Blocked):transport._http_json(q,'synthetic')
            opener.assert_not_called()

    def test_wrong_account_is_blocked_at_transport_boundary(self):
        p=report_plan(CFG,'example','ga4.stream_inventory')
        q=replace(p,url=p.url.replace('/123/','/999/'))
        with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'_http_json') as send:
            with self.assertRaisesRegex(Blocked,'TARGET_MISMATCH'):transport._send_verified(q,urlsplit(q.url).netloc,'synthetic')
            send.assert_not_called()

    def test_validation_does_not_use_read_credentials(self):
        p,_=provider_validation.build(CFG,'example','datamanager.conversions',params('datamanager.conversions'))
        with patch.object(transport,'_credential',return_value='synthetic') as credential:
            with self.assertRaises(Blocked):transport.get_validation_credential(p)
            credential.assert_not_called()
            with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(provider_validation,'VALIDATION_TRANSPORT_RELEASED',True):
                self.assertEqual(transport.get_validation_credential(p),'synthetic')
                credential.assert_called_once_with(p,'validate')

    def test_raw_http_cannot_dispatch_validation_in_read_mode(self):
        p,_=provider_validation.build(CFG,'example','ads.mutation_paused',params('ads.mutation_paused'))
        with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'build_opener') as opener:
            with self.assertRaises(Blocked):transport._http_json(p,'synthetic')
            with self.assertRaises(Blocked):transport._http_json(p,'synthetic',validation_only=True)
            with patch.object(provider_validation,'VALIDATION_TRANSPORT_RELEASED',True):
                body=copy.deepcopy(p.body);body['operations'][0]['create']['status']='ENABLED'
                with self.assertRaises(Blocked):transport._http_json(replace(p,body=body),'synthetic',validation_only=True)
            opener.assert_not_called()

    def test_data_manager_operating_account_rechecked(self):
        p,_=provider_validation.build(CFG,'example','datamanager.audiences',params('datamanager.audiences'))
        b=copy.deepcopy(p.body);b['destinations'][0]['operatingAccount']['accountId']='9999999999'
        with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(provider_validation,'VALIDATION_TRANSPORT_RELEASED',True),patch.object(transport,'build_opener') as opener:
            with self.assertRaisesRegex(Blocked,'VALIDATE_ONLY_REQUIRED'):transport._http_json(replace(p,body=b),'synthetic',validation_only=True)
            opener.assert_not_called()

    def test_official_bigquery_response_key_distinct_from_resource_path(self):
        p='ga4.bigquery_export';data=FIXTURES[p][2]
        csv,receipt=collect(CFG,'example',p,None,None,lambda p,c:data)
        self.assertEqual(receipt['rows'],1);self.assertIn(b'properties/123/bigQueryLinks/abc567',csv)
        with self.assertRaises(Blocked):collect(CFG,'example',p,None,None,lambda p,c:{'bigQueryLinks':data['bigqueryLinks']})
