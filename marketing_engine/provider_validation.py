"""Fixed provider validateOnly requests. No ingestion, campaign creation or billing release."""
from datetime import datetime, timezone, timedelta
import re
from .core import Blocked, RequestPlan, stop_requested, canonical, load_config, audit, valid_field
from .final_routes import exact, arr, token, text, mapping, target, load_json, paused_plan, base
from . import transport

OPERATIONS=frozenset(('ads.mutation_paused','datamanager.conversions','datamanager.audiences'))
VALIDATION_TRANSPORT_RELEASED=False


def _consent(value, audience):
    exact(value,('adUserData','adPersonalization'))
    if value['adUserData']!='CONSENT_GRANTED' or value['adPersonalization'] not in ('CONSENT_GRANTED','CONSENT_DENIED') or (audience and value['adPersonalization']!='CONSENT_GRANTED'):
        raise Blocked('EXPLICIT_CONSENT_REQUIRED')
    return dict(value)


def _time(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z',value):
        raise Blocked('INVALID_EVENT_TIMESTAMP')
    try: stamp=datetime.fromisoformat(value[:-1]+'+00:00')
    except ValueError: raise Blocked('INVALID_EVENT_TIMESTAMP') from None
    now=datetime.now(timezone.utc)
    if not now-timedelta(days=90)<=stamp<=now: raise Blocked('EVENT_OUTSIDE_LOCAL_WINDOW')
    return value


def build(cfg,client,operation,params):
    if operation not in OPERATIONS: raise Blocked('VALIDATION_UNSUPPORTED')
    customer=target(cfg,client,'ads_customer_id'); login=mapping(cfg,client).get('ads_login_customer_id')
    if login is not None: valid_field('ads_login_customer_id',login)
    if operation=='ads.mutation_paused':
        exact(params,('budget_id','name','nonpolitical'))
        p=paused_plan(cfg,client,params['budget_id'],params['name'],params['nonpolitical'])
        return RequestPlan(operation,'ads',client,customer,'POST',f'https://googleads.googleapis.com/v26/customers/{customer}/campaigns:mutate',p['request_body'],login_customer_id=login),1
    audience=operation=='datamanager.audiences'
    keys=('destination_id','records','customer_match_terms_accepted') if audience else ('destination_id','records')
    exact(params,keys)
    dest=token(params['destination_id'],r'[1-9][0-9]{0,19}')
    items=arr(params['records'],10000 if audience else 2000)
    if not items: raise Blocked('EMPTY_VALIDATION_BATCH')
    destination={'operatingAccount':{'accountType':'GOOGLE_ADS','accountId':customer},'loginAccount':{'accountType':'GOOGLE_ADS','accountId':login or customer},'productDestinationId':dest}
    records=[]; seen=set()
    for row in items:
        if audience:
            exact(row,('email_sha256','consent'))
            ident=token(row['email_sha256'],r'[0-9a-fA-F]{64}').lower()
            record={'userData':{'userIdentifiers':[{'emailAddress':ident}]},'consent':_consent(row['consent'],True)}
        else:
            exact(row,('transaction_id','gclid','timestamp','currency','value_micros','event_source','consent'))
            ident=token(row['transaction_id'],r'[A-Za-z0-9_-]{1,128}')
            click=token(row['gclid'],r'[A-Za-z0-9_-]{1,512}')
            currency=token(row['currency'],r'[A-Z]{3}')
            micros=row['value_micros']
            if type(micros) is not int or not 0<=micros<=10**12: raise Blocked('INVALID_CONVERSION_VALUE')
            if row['event_source'] not in ('WEB','APP','IN_STORE','PHONE','MESSAGE','OTHER'): raise Blocked('INVALID_EVENT_SOURCE')
            record={'transactionId':ident,'adIdentifiers':{'gclid':click},'eventTimestamp':_time(row['timestamp']),
                'currency':currency,'conversionValue':micros/1000000,'eventSource':row['event_source'],'consent':_consent(row['consent'],False)}
        if ident in seen: raise Blocked('DUPLICATE_VALIDATION_RECORD')
        seen.add(ident);records.append(record)
    kind='audienceMembers' if audience else 'events'
    body={'destinations':[destination],kind:records,'validateOnly':True}
    if audience:
        if params['customer_match_terms_accepted'] is not True: raise Blocked('CUSTOMER_MATCH_TERMS_REQUIRED')
        body.update(encoding='HEX',termsOfService={'customerMatchTermsOfServiceStatus':'ACCEPTED'})
    if len(canonical(body))>4*1024*1024: raise Blocked('VALIDATION_BODY_TOO_LARGE')
    return RequestPlan(operation,'datamanager',client,customer,'POST',f'https://datamanager.googleapis.com/v1/{kind}:ingest',body),len(records)


def prepare(cfg,client,operation,params_path):
    params,_=load_json(params_path);plan,count=build(cfg,client,operation,params)
    return {**base(operation),'status':'VALIDATE_ONLY_REQUEST_PREPARED','plan_sha256':plan.digest,'record_count':count,
            'provider_validation':'NOT_RUN','runtime':'BLOCKED_PENDING_INDEPENDENT_VALIDATION_RELEASE','payload_exported':False}


def validate_response(operation,response):
    # Ads and Data Manager have different response contracts. Validation-only
    # responses never establish native execution or async ingestion success.
    if operation not in OPERATIONS or not isinstance(response,dict):
        raise Blocked('UNEXPECTED_VALIDATION_RESPONSE')
    if operation=='ads.mutation_paused':
        if set(response)-{'results'} or response.get('results',[])!=[]:
            raise Blocked('UNEXPECTED_MUTATION_RESULT')
        warnings=[]
    else:
        # A nonempty ingestion request ID is not accepted as validate-only
        # evidence without a verified provider contract for that response.
        if set(response)-{'fieldWarnings','requestId'} or response.get('requestId','')!='':
            raise Blocked('UNEXPECTED_VALIDATION_RESPONSE')
        warnings=arr(response.get('fieldWarnings',[]),10000)
        for item in warnings:
            if not isinstance(item,dict) or not item or set(item)-{'reason','field','description'}:
                raise Blocked('UNEXPECTED_VALIDATION_RESPONSE')
            if any(not isinstance(value,str) or len(value)>8192 for value in item.values()):
                raise Blocked('UNEXPECTED_VALIDATION_RESPONSE')
    return {'provider_validation':'WARNINGS_RETURNED' if warnings else 'VALIDATION_RESPONSE_RETURNED','warning_count':len(warnings),
            'mutation_execution':'NOT_RUN','provider_acceptance':'UNVERIFIED'}


def execute(config,client,operation,params_path,confirm):
    path,cfg=load_config(config);params,_=load_json(params_path);plan,count=build(cfg,client,operation,params)
    def gate():
        if cfg['live_reads_enabled'] is not True: raise Blocked('LIVE_READS_DISABLED')
        if stop_requested(path): raise Blocked('READS_STOPPED')
        if confirm!=plan.digest: raise Blocked('PLAN_MISMATCH')
        if not VALIDATION_TRANSPORT_RELEASED or not transport.REAL_TRANSPORT_RELEASED: raise Blocked('VALIDATION_RUNTIME_NOT_RELEASED')
    gate();audit(path,plan,'VALIDATION_STARTED')
    try:
        credential=transport.get_validation_credential(plan);gate()
        result=validate_response(operation,transport._send_validate_only(plan,credential));gate()
    except Blocked:
        audit(path,plan,'VALIDATION_BLOCKED');raise
    except Exception:
        audit(path,plan,'VALIDATION_FAILED');raise Blocked('VALIDATION_FAILED') from None
    audit(path,plan,'VALIDATION_RETURNED')
    return {**base(operation),**result,'status':'PROVIDER_VALIDATION_RETURNED','plan_sha256':plan.digest,'record_count':count}
