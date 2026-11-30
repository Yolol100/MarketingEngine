"""Bounded release-candidate routes. Never send customer data or mutate accounts."""
import hashlib
import re
from urllib.parse import urlencode, urlsplit
from collections import Counter
from .core import Blocked, RequestPlan, valid_field, SLUG, load_config, stop_requested, audit, sha, bounded_json_loads
from .export_check import _read_bound
from . import transport

ROUTES={
    'ads.editor_aea':'review-editor-archive / prepare-native-handoff / review-native-handoff',
    'ads.ad_preview':'review-final-evidence / prepare-native-handoff / review-native-handoff',
    'ads.transparency':'review-final-evidence / prepare-native-handoff / review-native-handoff',
    'ads.mutation_paused':'prepare-paused-campaign / validate-provider-request / prepare-provider-intent',
    'research.gemini_grounding':'review-final-evidence / prepare-gemini-request / review-gemini-usage',
    'datamanager.conversions':'review-final-evidence / read-datamanager-status / prepare-provider-validation / validate-provider-request / prepare-provider-intent',
    'datamanager.audiences':'review-final-evidence / read-datamanager-status / prepare-provider-validation / validate-provider-request / prepare-provider-intent',
    'reporting.looker':'looker-link',
    'ops.google_cloud_access':'cloud-access-plan / read-cloud-access',
}
EVIDENCE=frozenset(('ads.ad_preview','ads.transparency','research.gemini_grounding','datamanager.conversions','datamanager.audiences'))
PARTIAL=frozenset(ROUTES)-{'reporting.looker','ops.google_cloud_access'}
CLOUD_PERMISSIONS=('resourcemanager.projects.get','serviceusage.services.get','serviceusage.services.list')
CLOUD_HOST='cloudresourcemanager.googleapis.com'

def obj(v):
    if not isinstance(v,dict) or 'error' in v: raise Blocked('FINAL_INVALID_OBJECT')
    return v

def exact(v,keys):
    if set(obj(v))!=set(keys): raise Blocked('FINAL_INVALID_SCHEMA')
    return v

def arr(v,maxsize=1000):
    if not isinstance(v,list) or len(v)>maxsize: raise Blocked('FINAL_INVALID_LIST')
    return v

def token(v,pattern=r'[A-Za-z0-9_-]{1,128}'):
    if not isinstance(v,str) or not re.fullmatch(pattern,v): raise Blocked('FINAL_INVALID_IDENTIFIER')
    return v

def text(v,limit=500):
    if not isinstance(v,str) or not v.strip() or len(v)>limit or any(ord(c)<32 or 127<=ord(c)<=159 for c in v):
        raise Blocked('FINAL_INVALID_TEXT')
    return v

def integer(v,limit=10**9):
    if type(v) is not int or not 0<=v<=limit: raise Blocked('FINAL_INVALID_COUNT')
    return v

def mapping(cfg,client):
    if not isinstance(client,str) or not SLUG.fullmatch(client) or client not in cfg['clients']: raise Blocked('UNKNOWN_CLIENT')
    return cfg['clients'][client]

def target(cfg,client,field):
    value=mapping(cfg,client).get(field); valid_field(field,value); return value

def base(op):
    return {'operation':op,'provider_status':'NOT_RUN','live_read_allowed':False,'live_write_allowed':False,'independent_qa':'NOT_RUN'}

def load_json(path):
    suffix,raw=_read_bound(path)
    if suffix!='.json': raise Blocked('FINAL_JSON_REQUIRED')
    try: return bounded_json_loads(raw),hashlib.sha256(raw).hexdigest()
    except (ValueError,UnicodeError,RecursionError): raise Blocked('FINAL_INVALID_JSON') from None

def review_archive(cfg,client,archive,receipt):
    customer=target(cfg,client,'ads_customer_id')
    m,h=load_json(receipt); exact(m,('customer_id','archive_sha256','scope','native_import_status'))
    if m['customer_id']!=customer or m['native_import_status']!='NOT_RUN': raise Blocked('FINAL_ARCHIVE_SCOPE_MISMATCH')
    if m['scope'] not in ('FULL_ACCOUNT','SELECTED_SCOPE'): raise Blocked('FINAL_ARCHIVE_SCOPE_MISMATCH')
    suffix,raw=_read_bound(archive,allowed_suffixes=('.aea',))
    digest=hashlib.sha256(raw).hexdigest()
    if not raw or digest!=m['archive_sha256']: raise Blocked('FINAL_ARCHIVE_HASH_MISMATCH')
    return {**base('ads.editor_aea'),'status':'ARCHIVE_BYTES_MATCH','archive_sha256':digest,'receipt_sha256':h,
            'bytes':len(raw),'scope':m['scope'],'archive_format':'UNVERIFIED','native_import':'NOT_RUN'}

def review_ui(op,data):
    if op=='ads.ad_preview':
        exact(data,('observations',)); rows=arr(data['observations'],200); counts=Counter(); seen=set()
        for r in rows:
            exact(r,('query','location','language','device','result','diagnostic'))
            key=(text(r['query']),text(r['location']),token(r['language'],r'[a-z]{2,3}(?:-[A-Z]{2})?'),r['device'])
            if r['device'] not in ('MOBILE','DESKTOP','TABLET') or r['result'] not in ('SHOWING','NOT_SHOWING','UNKNOWN'): raise Blocked('FINAL_INVALID_PREVIEW')
            if key in seen: raise Blocked('FINAL_DUPLICATE_PREVIEW')
            seen.add(key)
            if r['diagnostic'] is not None: text(r['diagnostic'],2000)
            counts[r['result']]+=1
        return {'observations':len(rows),'result_counts':dict(counts),'diagnostics_exported':False,'native_preview':'NOT_RUN'}
    exact(data,('observations',)); rows=arr(data['observations'],1000); seen=set(); counts=Counter()
    for r in rows:
        exact(r,('advertiser_id','creative_id','format','region'))
        ident=(token(r['advertiser_id'],r'AR[0-9]{1,40}'),token(r['creative_id'],r'CR[0-9]{1,40}'),token(r['region'],r'[A-Z]{2}'))
        if ident in seen: raise Blocked('FINAL_DUPLICATE_CREATIVE')
        seen.add(ident)
        if r['format'] not in ('TEXT','IMAGE','VIDEO','OTHER','UNKNOWN'): raise Blocked('FINAL_INVALID_CREATIVE')
        counts[r['format']]+=1
    return {'observations':len(rows),'format_counts':dict(counts),'advertisers':len({x[0] for x in seen}),
            'spend':'NOT_MEASURED','performance':'NOT_MEASURED','native_search':'NOT_RUN'}

def review_grounding(data):
    data=obj(data)
    if 'steps' in data:
        if 'candidates' in data: raise Blocked('FINAL_AMBIGUOUS_GEMINI_RESPONSE')
        queries=results=annotations=0
        for step in arr(data['steps'],1000):
            step=obj(step); kind=step.get('type')
            if kind=='google_search_call':
                for q in arr(obj(step.get('arguments')).get('queries'),200): text(q,2000); queries+=1
            elif kind=='google_search_result':
                arr(step.get('result'),200); results+=1
            elif kind=='model_output':
                for block in arr(step.get('content'),200):
                    block=obj(block)
                    if block.get('type')!='text': continue
                    value=block.get('text')
                    if not isinstance(value,str) or len(value)>100000: raise Blocked('FINAL_INVALID_TEXT')
                    for a in arr(block.get('annotations',[]),2000):
                        a=obj(a)
                        if a.get('type')!='url_citation': continue
                        u=urlsplit(text(a.get('url'),4096)); start=integer(a.get('start_index'),len(value)); end=integer(a.get('end_index'),len(value))
                        if u.scheme!='https' or not u.hostname or u.username or u.password or start>=end: raise Blocked('FINAL_INVALID_GROUNDING_REFERENCE')
                        annotations+=1
        return {'response_format':'INTERACTIONS','recorded_search_queries':queries,'search_result_steps':results,
                'url_citations':annotations,'cost':'UNVERIFIED','ranking':'NOT_MEASURED','request_execution':'NOT_RUN'}
    candidates=arr(data.get('candidates'),8); queries=chunks=supports=linked=0
    for candidate in candidates:
        c=obj(candidate); g=obj(c.get('groundingMetadata',{}))
        q=arr(g.get('webSearchQueries',[]),200); a=arr(g.get('groundingChunks',[]),2000); s=arr(g.get('groundingSupports',[]),2000)
        for x in q: text(x,2000)
        for x in a:
            x=obj(x)
            if 'web' in x:
                uri=text(obj(x['web']).get('uri'),4096); u=urlsplit(uri)
                if u.scheme!='https' or not u.hostname or u.username or u.password: raise Blocked('FINAL_INVALID_GROUNDING_URL')
                linked+=1
        for x in s:
            inds=arr(obj(x).get('groundingChunkIndices'),2000)
            if not inds or any(type(i) is not int or not 0<=i<len(a) for i in inds) or len(set(inds))!=len(inds): raise Blocked('FINAL_INVALID_GROUNDING_REFERENCE')
        queries+=len(q);chunks+=len(a);supports+=len(s)
    usage=obj(data.get('usageMetadata',{})); counts={k:integer(usage[k]) for k in ('promptTokenCount','candidatesTokenCount','totalTokenCount','thoughtsTokenCount') if k in usage}
    return {'response_format':'GENERATE_CONTENT','candidates':len(candidates),'recorded_search_queries':queries,'grounding_chunks':chunks,'web_chunks':linked,
            'grounding_supports':supports,'usage_counts':counts,'cost':'UNVERIFIED','ranking':'NOT_MEASURED','request_execution':'NOT_RUN'}

def review_dm(data,customer,op,login=None):
    exact(data,('expected_destination_id','expected_record_count','response'))
    dest=token(data['expected_destination_id'],r'[1-9][0-9]{0,19}'); count=integer(data['expected_record_count'],10000)
    if count==0: raise Blocked('FINAL_INVALID_COUNT')
    response=exact(data['response'],('requestStatusPerDestination',)); statuses=arr(response['requestStatusPerDestination'],1)
    if len(statuses)!=1: raise Blocked('FINAL_DESTINATION_MISMATCH')
    s=obj(statuses[0]); d=obj(s.get('destination')); account=obj(d.get('operatingAccount'))
    if account.get('accountType')!='GOOGLE_ADS' or account.get('accountId')!=customer or d.get('productDestinationId')!=dest:
        raise Blocked('FINAL_DESTINATION_MISMATCH')
    if 'linkedAccount' in d: raise Blocked('FINAL_DESTINATION_ACCESS_PATH_MISMATCH')
    if 'loginAccount' in d:
        a=obj(d['loginAccount'])
        if a.get('accountType')!='GOOGLE_ADS' or a.get('accountId')!=(login or customer): raise Blocked('FINAL_DESTINATION_ACCESS_PATH_MISMATCH')
    elif login and login!=customer: raise Blocked('FINAL_DESTINATION_ACCESS_PATH_MISMATCH')
    status=s.get('requestStatus')
    if status not in ('PROCESSING','SUCCESS','FAILED','PARTIAL_SUCCESS','REQUEST_STATUS_UNKNOWN'): raise Blocked('FINAL_INVALID_STATUS')
    expected='eventsIngestionStatus' if op.endswith('conversions') else 'audienceMembersIngestionStatus'
    fields={'eventsIngestionStatus','audienceMembersIngestionStatus','audienceMembersRemovalStatus','removeAllAudienceMembersStatus'}
    if (fields-{expected}) & set(s): raise Blocked('FINAL_INGESTION_KIND_MISMATCH')
    got=None
    if expected in s:
        st=obj(s[expected])
        if expected=='audienceMembersIngestionStatus':
            entries=[x for k,x in st.items() if k in ('userDataIngestionStatus','pairDataIngestionStatus','compositeDataIngestionStatus','mobileDataIngestionStatus','ppidDataIngestionStatus') and isinstance(x,dict) and 'recordCount' in x]
            if len(entries)!=1: raise Blocked('FINAL_INVALID_AUDIENCE_COUNT')
            st=entries[0]
        got=integer(st.get('recordCount'),10000) if type(st.get('recordCount')) is int else int(token(st.get('recordCount'),r'0|[1-9][0-9]{0,4}'))
        if got>10000: raise Blocked('FINAL_INVALID_COUNT')
    if status in ('SUCCESS','PARTIAL_SUCCESS','FAILED') and got is None:
        raise Blocked('FINAL_TERMINAL_COUNT_MISSING')
    if status=='SUCCESS' and 'errorInfo' in s: raise Blocked('FINAL_INVALID_STATUS')
    if status=='PROCESSING' and ('errorInfo' in s or 'warningInfo' in s): raise Blocked('FINAL_INVALID_STATUS')
    return {'recorded_destination_status':status,'expected_records':count,'reported_records':got,
            'record_count_matches':got==count if got is not None else None,'warning_present':'warningInfo' in s,
            'error_present':'errorInfo' in s,'ingestion_execution':'NOT_RUN','provider_receipt_authenticated':False}

def review_evidence(cfg,client,op,path):
    if op not in EVIDENCE: raise Blocked('FINAL_UNSUPPORTED_ROUTE')
    v,h=load_json(path); exact(v,('schema_version','operation','client','target','source','data'))
    if type(v['schema_version']) is not int or v['schema_version']!=1 or v['operation']!=op or v['client']!=client: raise Blocked('FINAL_SCOPE_MISMATCH')
    m=mapping(cfg,client); customer=None
    if op.startswith(('ads.','datamanager.')): customer=target(cfg,client,'ads_customer_id')
    source='GEMINI_RESPONSE' if op.startswith('research.') else 'DATA_MANAGER_STATUS' if op.startswith('datamanager.') else 'GOOGLE_UI_MANUAL'
    if v['target']!=customer or v['source']!=source: raise Blocked('FINAL_SCOPE_MISMATCH')
    result=review_grounding(v['data']) if source=='GEMINI_RESPONSE' else review_dm(v['data'],customer,op,m.get('ads_login_customer_id')) if source=='DATA_MANAGER_STATUS' else review_ui(op,v['data'])
    return {**base(op),**result,'status':'OWNER_SUPPLIED_EVIDENCE_REVIEWED','capture_sha256':h,'source_binding':'OWNER_DECLARED_ONLY'}

def looker_link(cfg,client,account,template,alias):
    prop=target(cfg,client,'ga4_property_id'); token(account,r'[1-9][0-9]{0,19}'); token(template); token(alias,r'[A-Za-z][A-Za-z0-9_]{0,31}')
    p='ds.'+alias+'.'; params={'c.reportId':template,p+'connector':'googleAnalytics',p+'accountId':account,p+'propertyId':prop}
    return {**base('reporting.looker'),'status':'OWNER_OPENABLE_LINK','url':'https://datastudio.google.com/reporting/create?'+urlencode(params),
            'template_permissions':'UNVERIFIED','report_created':False,'sharing_changed':False}

def paused_plan(cfg,client,budget,name,nonpolitical=False):
    if nonpolitical is not True: raise Blocked("FINAL_POLITICAL_DECLARATION_REQUIRED")
    customer=target(cfg,client,'ads_customer_id'); token(budget,r'[1-9][0-9]{0,19}'); text(name,128)
    body={'validateOnly':True,'partialFailure':False,'operations':[{'create':{'name':name,'status':'PAUSED',
        'advertisingChannelType':'SEARCH','campaignBudget':f'customers/{customer}/campaignBudgets/{budget}',
        'manualCpc':{},'networkSettings':{'targetGoogleSearch':True,'targetSearchNetwork':False,'targetContentNetwork':False,'targetPartnerSearchNetwork':False},'containsEuPoliticalAdvertising':'DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING'}}]}
    plan=RequestPlan('ads.mutation_paused','ads',client,customer,'POST',f'https://googleads.googleapis.com/v26/customers/{customer}/campaigns:mutate',body,login_customer_id=mapping(cfg,client).get('ads_login_customer_id'))
    return {**base(plan.operation),'status':'LOCAL_VALIDATE_ONLY_CANDIDATE','plan_sha256':plan.digest,'payload_sha256':sha(body),
            'provider_validation':'NOT_RUN','execution':'BLOCKED_APPROVAL_AND_RUNTIME','request_body':body}

def cloud_plan(cfg,client):
    project=target(cfg,client,'google_cloud_project_id')
    return RequestPlan('ops.google_cloud_access','cloud',client,project,'POST',f'https://{CLOUD_HOST}/v3/projects/{project}:testIamPermissions',{'permissions':list(CLOUD_PERMISSIONS)})

def cloud_summary(data):
    data=obj(data)
    if set(data)-{'permissions'}: raise Blocked('FINAL_INVALID_PERMISSION_RESPONSE')
    granted=arr(data.get('permissions',[]),len(CLOUD_PERMISSIONS))
    if any(not isinstance(x,str) or x not in CLOUD_PERMISSIONS for x in granted) or len(set(granted))!=len(granted): raise Blocked('FINAL_INVALID_PERMISSION_RESPONSE')
    return {'granted':sorted(granted),'not_returned':sorted(set(CLOUD_PERMISSIONS)-set(granted)),
            'api_enabled':'NOT_RUN','billing':'NOT_RUN','project_identity':'UNVERIFIED'}

def dm_status_plan(cfg,client,operation,request_id,destination_id,count):
    if operation not in ('datamanager.conversions','datamanager.audiences'): raise Blocked('FINAL_UNSUPPORTED_ROUTE')
    customer=target(cfg,client,'ads_customer_id')
    token(request_id,r'[A-Za-z0-9._~-]{1,256}'); token(destination_id,r'[1-9][0-9]{0,19}')
    if not integer(count,10000): raise Blocked('FINAL_INVALID_COUNT')
    # Bind review parameters separately, never transmit them in the GET.
    plan=RequestPlan(operation,'datamanager',client,customer,'GET','https://datamanager.googleapis.com/v1/requestStatus:retrieve?'+urlencode({'requestId':request_id}),None)
    return plan,sha({'request_plan':plan.digest,'destination_id':destination_id,'count':count})


def dm_status_execute(config,client,operation,request_id,destination_id,count,confirm):
    path,cfg=load_config(config); plan,digest=dm_status_plan(cfg,client,operation,request_id,destination_id,count)
    return _execute_read(path,cfg,plan,confirm,digest,'datamanager.googleapis.com',
        lambda response:review_dm({'expected_destination_id':destination_id,'expected_record_count':count,'response':response},plan.target,operation,mapping(cfg,client).get("ads_login_customer_id")))


def cloud_execute(config,client,confirm):
    path,cfg=load_config(config); plan=cloud_plan(cfg,client)
    return _execute_read(path,cfg,plan,confirm,plan.digest,CLOUD_HOST,cloud_summary)


def _execute_read(path,cfg,plan,confirm,digest,host,project):
    def gate():
        if cfg['live_reads_enabled'] is not True: raise Blocked('LIVE_READS_DISABLED')
        if stop_requested(path): raise Blocked('READS_STOPPED')
        if not transport.REAL_TRANSPORT_RELEASED: raise Blocked('LIVE_RUNTIME_NOT_RELEASED')
        if confirm!=digest: raise Blocked('PLAN_MISMATCH')
    gate(); audit(path,plan,'READ_STARTED')
    try:
        credential=transport.get_credential(plan); gate()
        result=project(transport._send_verified(plan,host,credential)); gate()
    except Blocked:
        audit(path,plan,'READ_BLOCKED'); raise
    except Exception:
        audit(path,plan,'READ_FAILED'); raise Blocked('READ_FAILED') from None
    audit(path,plan,'READ_RETURNED')
    return {**base(plan.operation),**result,'status':'READ_RETURNED','provider_status':'RESPONSE_RETURNED_NOT_INDEPENDENT_QA','plan_sha256':digest}
