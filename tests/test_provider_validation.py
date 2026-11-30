import copy
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from marketing_engine import transport, provider_validation as v
from marketing_engine.core import Blocked,CANCEL,RequestPlan
from marketing_engine.local_validation import runtime_health

CFG={'schema_version':1,'live_reads_enabled':True,'clients':{'example':{'ads_customer_id':'1234567890','ads_login_customer_id':'9876543210'}}}
CONSENT={'adUserData':'CONSENT_GRANTED','adPersonalization':'CONSENT_GRANTED'}
ADS={'budget_id':'123','name':'Synthetic campaign','nonpolitical':True}
def event():
    return {'transaction_id':'fixture-event','gclid':'synthetic-click','timestamp':(datetime.now(timezone.utc)-timedelta(days=1)).strftime('%Y-%m-%dT%H:%M:%SZ'),'currency':'EUR','value_micros':1250000,'event_source':'WEB','consent':dict(CONSENT)}
def params(op):
    if op=='ads.mutation_paused':return copy.deepcopy(ADS)
    if op=='datamanager.conversions':return {'destination_id':'12','records':[event()]}
    return {'destination_id':'12','customer_match_terms_accepted':True,'records':[{'email_sha256':'a'*64,'consent':dict(CONSENT)}]}

class ProviderValidationTests(unittest.TestCase):
    def test_exact_requests_and_account_binding(self):
        for op in v.OPERATIONS:
            p,n=v.build(CFG,'example',op,params(op));self.assertEqual(n,1);self.assertIs(p.body['validateOnly'],True);self.assertEqual(p.target,'1234567890')
            if op=='ads.mutation_paused':self.assertEqual(p.body['operations'][0]['create']['status'],'PAUSED');self.assertEqual(p.login_customer_id,'9876543210')
            else:self.assertEqual(p.body['destinations'][0]['loginAccount']['accountId'],'9876543210')
        p,_=v.build(CFG,'example','datamanager.conversions',params('datamanager.conversions')); self.assertEqual(p.body['events'][0]['conversionValue'],1.25)
        p,_=v.build(CFG,'example','datamanager.audiences',params('datamanager.audiences'));self.assertEqual(p.body['encoding'],'HEX');self.assertEqual(p.body['termsOfService']['customerMatchTermsOfServiceStatus'],'ACCEPTED')
    def test_conversion_invalid_records(self):
        op='datamanager.conversions'
        for field,value in [('gclid','bad&key=secret'),('transaction_id',''),('timestamp','2020-01-01T00:00:00Z'),('timestamp','2099-01-01T00:00:00Z'),('value_micros',True),('value_micros',-1),('currency','eur'),('event_source','UNSPECIFIED'),('consent',{'adUserData':'CONSENT_DENIED','adPersonalization':'CONSENT_GRANTED'})]:
            p=params(op);p['records'][0][field]=value
            with self.subTest(field=field),self.assertRaises(Blocked):v.build(CFG,'example',op,p)
        p=params(op);p['records']*=2
        with self.assertRaisesRegex(Blocked,'DUPLICATE_VALIDATION_RECORD'):v.build(CFG,'example',op,p)
        p=params(op);p['records']*=2001
        with self.assertRaises(Blocked):v.build(CFG,'example',op,p)
    def test_audience_consent_terms_and_hash(self):
        op='datamanager.audiences'
        for key,value in [('email_sha256','someone@example.com'),('consent',{'adUserData':'CONSENT_GRANTED','adPersonalization':'CONSENT_DENIED'})]:
            p=params(op);p['records'][0][key]=value
            with self.assertRaises(Blocked):v.build(CFG,'example',op,p)
        p=params(op);p['customer_match_terms_accepted']=False
        with self.assertRaisesRegex(Blocked,'TERMS_REQUIRED'):v.build(CFG,'example',op,p)
        p=params(op);p['records'].append({'email_sha256':'A'*64,'consent':dict(CONSENT)})
        with self.assertRaisesRegex(Blocked,'DUPLICATE_VALIDATION_RECORD'):v.build(CFG,'example',op,p)
    def test_reject_unknown_keys_and_other_client(self):
        for op in v.OPERATIONS:
            p=params(op);p['validateOnly']=False
            with self.assertRaises(Blocked):v.build(CFG,'example',op,p)
            with self.assertRaises(Blocked):v.build(CFG,'other',op,params(op))
    def test_preview_redacts_and_digest_binds(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'params.json'; op='datamanager.conversions'; p=params(op);f.write_text(json.dumps(p));r=v.prepare(CFG,'example',op,f)
            self.assertNotIn('synthetic-click',json.dumps(r));self.assertNotIn('1234567890',json.dumps(r));self.assertFalse(r['live_write_allowed'])
            p['destination_id']='13';f.write_text(json.dumps(p));self.assertNotEqual(r['plan_sha256'],v.prepare(CFG,'example',op,f)['plan_sha256'])
    def test_all_validation_gates_and_mocked_success(self):
        for op in v.OPERATIONS:
            with self.subTest(op=op),tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/'config.json';f=Path(tmp)/'params.json';p.write_text(json.dumps(CFG));f.write_text(json.dumps(params(op)));d=v.prepare(CFG,'example',op,f)['plan_sha256']
                with patch.object(transport,'get_validation_credential',return_value='synthetic') as cred,patch.object(transport,'_send_validate_only',return_value={}) as send:
                    with self.assertRaisesRegex(Blocked,'VALIDATION_RUNTIME_NOT_RELEASED'):v.execute(p,'example',op,f,d)
                    cred.assert_not_called();send.assert_not_called()
                    with patch.object(v,'VALIDATION_TRANSPORT_RELEASED',True),patch.object(transport,'REAL_TRANSPORT_RELEASED',True):
                        with self.assertRaisesRegex(Blocked,'PLAN_MISMATCH'):v.execute(p,'example',op,f,'wrong')
                        (p.parent/CANCEL).touch()
                        with self.assertRaisesRegex(Blocked,'READS_STOPPED'):v.execute(p,'example',op,f,d)
                        (p.parent/CANCEL).unlink();r=v.execute(p,'example',op,f,d)
                        self.assertEqual(r['mutation_execution'],'NOT_RUN');self.assertFalse(r['live_write_allowed']);send.assert_called_once()
                self.assertFalse(v.VALIDATION_TRANSPORT_RELEASED)
                self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
                r=runtime_health(p);self.assertEqual(r['counts'],{'STARTED':1,'RETURNED':1})
    def test_read_transport_cannot_send_mutation(self):
        with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'_http_json') as send:
            for op in v.OPERATIONS:
                p,_=v.build(CFG,'example',op,params(op));host=p.url.split('/')[2]
                with self.assertRaisesRegex(Blocked,'READ_METHOD_BLOCKED'):transport._send_verified(p,host,'synthetic')
                with patch.object(v,'VALIDATION_TRANSPORT_RELEASED',True):
                    with self.assertRaisesRegex(Blocked,'VALIDATE_ONLY_REQUIRED'):transport._send_validate_only(replace(p,body={**p.body,'validateOnly':False}),'synthetic')
                    with self.assertRaisesRegex(Blocked,'VALIDATE_ONLY_REQUIRED'):transport._send_validate_only(replace(p,url='https://example.com/'),'synthetic')
                send.assert_not_called()
    def test_response_no_false_success(self):
        for response in ({'requestId':'x'},{'results':[{'resourceName':'customers/1/campaigns/2'}]},{'error':{}},{'fieldWarnings':[None]}):
            for op in v.OPERATIONS:
                with self.subTest(op=op),self.assertRaises(Blocked):v.validate_response(op,response)
        warning={'fieldWarnings':[{'field':'private','reason':'WARNING_REASON_GENERIC'}]}
        self.assertEqual(v.validate_response('datamanager.conversions',warning)['warning_count'],1)
        self.assertNotIn('private',json.dumps(v.validate_response('datamanager.conversions',warning)))
        with self.assertRaises(Blocked):v.validate_response('ads.mutation_paused',warning)
        with self.assertRaises(Blocked):v.validate_response('datamanager.audiences',{'results':[]})
        self.assertEqual(v.validate_response('datamanager.audiences',{'requestId':''})['warning_count'],0)

    def test_stop_presence_is_fail_closed(self):
        from marketing_engine.core import stop_requested
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'config.json'; self.assertFalse(stop_requested(p))
            (p.parent/CANCEL).mkdir();self.assertTrue(stop_requested(p));(p.parent/CANCEL).rmdir()
            with patch.object(Path,'lstat',side_effect=PermissionError): self.assertTrue(stop_requested(p))
            with patch.object(Path,'lstat',return_value=None): self.assertTrue(stop_requested(p))

    def test_stop_after_response(self):
        from marketing_engine.core import build_plan
        # Fixed historical date: this test exercises the stop gate, not the clock.
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'config.json';p.write_text(json.dumps(CFG));day='2025-01-01';plan=build_plan(CFG,'example','ads.summary',day,day)
            def response(plan,credential):
                (p.parent/CANCEL).touch(); return {'results':[]}
            with self.assertRaisesRegex(Blocked,'READS_STOPPED'):
                transport.execute(p,'example','ads.summary',day,day,plan.digest,credentials=lambda p:'synthetic',transport=response)

    def test_date_range_uses_utc_boundary(self):
        from marketing_engine import core
        # UTC is still Nov 29 while UTC+07:00 has already reached Nov 30.
        instant=datetime(2026,11,29,23,30,tzinfo=timezone.utc)
        local_day=instant.astimezone(timezone(timedelta(hours=7))).date().isoformat()
        utc_day=instant.date().isoformat()
        self.assertNotEqual(local_day,utc_day)
        with patch.object(core,'datetime') as clock:
            clock.now.return_value=instant
            core.validate_dates(utc_day,utc_day,True)
            clock.now.assert_called_once_with(timezone.utc)
            with self.assertRaisesRegex(Blocked,'INVALID_DATE_RANGE'):
                core.validate_dates(local_day,local_day,True)

    def test_all_fixed_report_post_paths_still_permitted(self):
        from test_report_collect import CFG as REPORT_CFG,A,B
        from marketing_engine.report_plans import REPORTS, report_plan, GA4, GSC, EXTRA_DATED
        from marketing_engine.ads_report_plans import ADS_REPORTS
        from urllib.parse import urlsplit
        with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'_http_json',return_value={}) as send:
            for op in REPORTS:
                dated=op in GA4 or op in GSC or op in EXTRA_DATED or (op in ADS_REPORTS and ADS_REPORTS[op][3])
                p=report_plan(REPORT_CFG,'example',op,A if dated else None,B if dated else None)
                with self.subTest(op=op): transport._send_verified(p,urlsplit(p.url).netloc,'synthetic')
            self.assertEqual(send.call_count,len(REPORTS))
