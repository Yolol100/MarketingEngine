import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs
from marketing_engine import final_routes as f,transport
from marketing_engine.core import Blocked,CANCEL
from marketing_engine.export_coverage import google_checklist
from marketing_engine.preflight import auth_plan

CFG={'schema_version':1,'live_reads_enabled':True,'clients':{'example':{'ads_customer_id':'1234567890','ga4_property_id':'123','google_cloud_project_id':'synthetic-project'}}}
CUSTOMER='1234567890'

def dm(op='datamanager.conversions',status='SUCCESS'):
    row={'destination':{'operatingAccount':{'accountType':'GOOGLE_ADS','accountId':CUSTOMER},'productDestinationId':'12'},'requestStatus':status}
    if status!='PROCESSING':
        if op.endswith('conversions'): row['eventsIngestionStatus']={'recordCount':'3'}
        else: row['audienceMembersIngestionStatus']={'userDataIngestionStatus':{'recordCount':'3'}}
    return {'expected_destination_id':'12','expected_record_count':3,'response':{'requestStatusPerDestination':[row]}}

class FinalRoutesTests(unittest.TestCase):
    def test_archive_integrity_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'archive.aea'; r=Path(tmp)/'receipt.json';a.write_bytes(b'synthetic opaque archive')
            rec={'customer_id':CUSTOMER,'archive_sha256':hashlib.sha256(a.read_bytes()).hexdigest(),'scope':'FULL_ACCOUNT','native_import_status':'NOT_RUN'}
            r.write_text(json.dumps(rec)); o=f.review_archive(CFG,'example',a,r)
            self.assertEqual(o['archive_format'],'UNVERIFIED'); self.assertEqual(o['native_import'],'NOT_RUN')
            a.write_bytes(b'changed')
            with self.assertRaisesRegex(Blocked,'HASH_MISMATCH'): f.review_archive(CFG,'example',a,r)
    def test_ad_preview_privacy_and_duplicates(self):
        x={'query':'PRIVATE_QUERY','location':'NL','language':'nl','device':'MOBILE','result':'NOT_SHOWING','diagnostic':'PRIVATE_REASON'}
        r=f.review_ui('ads.ad_preview',{'observations':[x]})
        self.assertEqual(r['result_counts'],{'NOT_SHOWING':1});self.assertNotIn('PRIVATE',json.dumps(r))
        with self.assertRaises(Blocked):f.review_ui('ads.ad_preview',{'observations':[x,x]})
    def test_transparency_scope(self):
        x={'advertiser_id':'AR123','creative_id':'CR456','format':'VIDEO','region':'NL'}
        r=f.review_ui('ads.transparency',{'observations':[x]});self.assertEqual(r['format_counts'],{'VIDEO':1});self.assertEqual(r['performance'],'NOT_MEASURED')
        with self.assertRaises(Blocked):f.review_ui('ads.transparency',{'observations':[x,x]})
    def test_grounding_generate_content(self):
        g={'candidates':[{'groundingMetadata':{'webSearchQueries':['private term'],'groundingChunks':[{'web':{'uri':'https://example.com/'}}],'groundingSupports':[{'groundingChunkIndices':[0]}]}}],'usageMetadata':{'totalTokenCount':12}}
        o=f.review_grounding(g);self.assertEqual(o['web_chunks'],1);self.assertNotIn('private term',json.dumps(o));self.assertEqual(o['cost'],'UNVERIFIED')
        g['candidates'][0]['groundingMetadata']['groundingSupports'][0]['groundingChunkIndices']=[1]
        with self.assertRaises(Blocked): f.review_grounding(g)
    def test_grounding_interactions(self):
        a={'type':'url_citation','url':'https://example.com','start_index':0,'end_index':3}
        data={'steps':[{'type':'google_search_call','arguments':{'queries':['test']}},{'type':'google_search_result','result':[{'search_suggestions':'<script>private</script>'}]},{'type':'model_output','content':[{'type':'text','text':'abc','annotations':[a]}]}]}
        o=f.review_grounding(data);self.assertEqual(o['url_citations'],1); self.assertNotIn('script',json.dumps(o))
        a['end_index']=4
        with self.assertRaises(Blocked):f.review_grounding(data)
    def test_dm_status_distinguishes_processing(self):
        for op in ('datamanager.conversions','datamanager.audiences'):
            self.assertTrue(f.review_dm(dm(op),CUSTOMER,op)['record_count_matches'])
            self.assertIsNone(f.review_dm(dm(op,'PROCESSING'),CUSTOMER,op)['record_count_matches'])
        r=dm();r['expected_record_count']=4;self.assertFalse(f.review_dm(r,CUSTOMER,'datamanager.conversions')['record_count_matches'])
    def test_dm_rejects_cross_account_kind_and_access_path(self):
        for patcher in (lambda x:x['destination']['operatingAccount'].update(accountId='9999999999'),lambda x:x.update(audienceMembersIngestionStatus={}),lambda x:x['destination'].update(loginAccount={'accountType':'GOOGLE_ADS','accountId':'9999999999'}),lambda x:x['destination'].update(linkedAccount={})):
            r=dm();patcher(r['response']['requestStatusPerDestination'][0])
            with self.assertRaises(Blocked):f.review_dm(r,CUSTOMER,'datamanager.conversions')
    def test_dm_plan_binds_scope(self):
        p,d=f.dm_status_plan(CFG,'example','datamanager.conversions','abc-123','12',3)
        self.assertEqual(p.method,'GET');self.assertEqual(parse_qs(urlsplit(p.url).query),{'requestId':['abc-123']})
        self.assertNotEqual(d,f.dm_status_plan(CFG,'example','datamanager.conversions','abc-123','13',3)[1])
        with self.assertRaises(Blocked):f.dm_status_plan(CFG,'example','datamanager.conversions','x&other=1','12',3)
    def test_looker_link_no_ua_or_sharing(self):
        r=f.looker_link(CFG,'example','2','template-abc','ds0'); q=parse_qs(urlsplit(r['url']).query)
        self.assertEqual(q['ds.ds0.propertyId'],['123']);self.assertNotIn('ds.ds0.viewId',q);self.assertFalse(r['report_created'])
        with self.assertRaises(Blocked):f.looker_link(CFG,'example','2','template&bad=x','ds0')
    def test_paused_validate_only_and_declaration(self):
        with self.assertRaises(Blocked):f.paused_plan(CFG,'example','5','Fixture')
        r=f.paused_plan(CFG,'example','5','Fixture',True);b=r['request_body'];self.assertTrue(b['validateOnly']);self.assertFalse(b['partialFailure']);self.assertEqual(b['operations'][0]['create']['status'],'PAUSED');self.assertFalse(r['live_write_allowed']);self.assertEqual(r['provider_validation'],'NOT_RUN')
    def test_cloud_permissions_and_no_unexpected_grants(self):
        p=f.cloud_plan(CFG,'example');self.assertEqual(p.body['permissions'],list(f.CLOUD_PERMISSIONS));self.assertEqual(len(f.cloud_summary({})['not_returned']),3)
        with self.assertRaises(Blocked):f.cloud_summary({'permissions':['resourcemanager.projects.delete']})
        self.assertFalse(auth_plan(CFG,'example','datamanager')['scope_is_readonly'])
        self.assertTrue(auth_plan(CFG,'example','cloud')['scope_is_readonly'])
    def test_runtime_gates_before_creds(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'config.json';p.write_text(json.dumps(CFG))
            _,d=f.dm_status_plan(CFG,'example','datamanager.conversions','abc','12',3)
            with patch.object(transport,'get_credential') as cred,patch.object(transport,'_send_verified') as send:
                with self.assertRaisesRegex(Blocked,'LIVE_RUNTIME_NOT_RELEASED'):f.cloud_execute(p,'example',f.cloud_plan(CFG,'example').digest)
                with self.assertRaisesRegex(Blocked,'LIVE_RUNTIME_NOT_RELEASED'):f.dm_status_execute(p,'example','datamanager.conversions','abc','12',3,d)
                (p.parent/CANCEL).touch()
                with self.assertRaisesRegex(Blocked,'READS_STOPPED'):f.cloud_execute(p,'example','bad')
                cred.assert_not_called();send.assert_not_called()
    def test_mocked_execution_and_readback(self):
        # Only a patched test process lifts the flag; the real network function is replaced.
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'config.json';p.write_text(json.dumps(CFG))
            plan=f.cloud_plan(CFG,'example')
            with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'get_credential',return_value='synthetic'),patch.object(transport,'_send_verified',return_value={'permissions':[f.CLOUD_PERMISSIONS[0]]}) as send:
                with self.assertRaisesRegex(Blocked,'PLAN_MISMATCH'):f.cloud_execute(p,'example','wrong')
                send.assert_not_called()
                result=f.cloud_execute(p,'example',plan.digest)
                self.assertEqual(result['granted'],[f.CLOUD_PERMISSIONS[0]])
                self.assertEqual(result['provider_status'],'RESPONSE_RETURNED_NOT_INDEPENDENT_QA')
                send.assert_called_once_with(plan,f.CLOUD_HOST,'synthetic')
            plan,d=f.dm_status_plan(CFG,'example','datamanager.conversions','abc','12',3)
            with patch.object(transport,'REAL_TRANSPORT_RELEASED',True),patch.object(transport,'get_credential',return_value='synthetic'),patch.object(transport,'_send_verified',return_value=dm()['response']) as send:
                r=f.dm_status_execute(p,'example','datamanager.conversions','abc','12',3,d)
                self.assertTrue(r['record_count_matches']);send.assert_called_once_with(plan,'datamanager.googleapis.com','synthetic')
            self.assertFalse(transport.REAL_TRANSPORT_RELEASED)
    def test_missing_terminal_count(self):
        data=dm();data['response']['requestStatusPerDestination'][0].pop('eventsIngestionStatus')
        with self.assertRaisesRegex(Blocked,'TERMINAL_COUNT_MISSING'): f.review_dm(data,CUSTOMER,'datamanager.conversions')
    def test_registry_truthfulness(self):
        s=google_checklist(True)['summary'];self.assertEqual(s['additional_partial_requirements'],7);self.assertEqual(s['additional_route_requirements'],2);self.assertEqual(s['verified_exports'],0)
