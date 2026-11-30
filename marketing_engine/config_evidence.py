"""Normalized owner-recorded Google configuration and BigQuery export review.

No Google authentication, provisioning, native import, or billing action.
"""
from collections import Counter
from datetime import date, timedelta
import re
from .core import Blocked, valid_field

ROUTES={
    'ga4.filters': ('ga4_property_id','GA4_ADMIN_FILTERS'),
    'ga4.gsc_links': ('ga4_property_id','GA4_ADMIN_GSC_LINK'),
    'gsc.bulk_export': ('gsc_property','GSC_BIGQUERY_SITE_AGGREGATES'),
    'gsc.insights': ('gsc_property','GSC_PERIOD_OBSERVATIONS'),
    'gtm.server_side': ('gtm_container_path','GTM_SERVER_PREVIEW'),
    'ga4.debugview': ('ga4_property_id','GA4_DEBUGVIEW_MANUAL'),
}

def require(condition,code):
    if not condition: raise Blocked(code)

def obj(value,keys):
    require(isinstance(value,dict) and set(value)==set(keys),'CONFIG_EVIDENCE_SCHEMA')
    return value

def integer(value,max_value=2**63-1):
    require(type(value) is int and 0<=value<=max_value,'CONFIG_EVIDENCE_INTEGER')
    return value

def label(value):
    require(isinstance(value,str) and 1<=len(value)<=100 and value.strip()==value and not any(ord(x)<32 or ord(x)==127 for x in value),'CONFIG_EVIDENCE_LABEL')
    return value

def boolean(value):
    require(type(value) is bool,'CONFIG_EVIDENCE_BOOLEAN')
    return value

def filters(data):
    obj(data,('filters',)); rows=data['filters']; require(isinstance(rows,list) and len(rows)<=10,'GA4_FILTER_LIMIT')
    names=set(); states=Counter(); types=Counter(); active=0
    for row in rows:
        obj(row,('name','type','state','action'))
        name=label(row['name']); require(len(name)<=40 and name not in names,'GA4_FILTER_NAME'); names.add(name)
        require(row['type'] in ('DEVELOPER','INTERNAL','WEB_HOSTNAME','CUSTOM_CONDITION'),'GA4_FILTER_TYPE')
        require(row['state'] in ('TESTING','ACTIVE','INACTIVE'),'GA4_FILTER_STATE')
        require(row['action'] in ('EXCLUDE','INCLUDE_ONLY'),'GA4_FILTER_ACTION')
        if row['type'] in ('DEVELOPER','INTERNAL','CUSTOM_CONDITION'):
            require(row['action']=='EXCLUDE','GA4_FILTER_ACTION')
        types[row['type']]+=1; states[row['state']]+=1; active+=int(row['state']=='ACTIVE')
    return {'filter_count':len(rows),'state_counts':dict(states),'type_counts':dict(types),
            'permanent_collection_change_risk':bool(active),'filter_conditions_validated':False,'activation':'NOT_RUN'}

def links(data,mapping):
    obj(data,('links',)); rows=data['links']; require(isinstance(rows,list) and len(rows)<=1,'GA4_GSC_LINK_LIMIT')
    expected=mapping.get('gsc_property'); valid_field('gsc_property',expected)
    for row in rows:
        obj(row,('gsc_property','stream_resource','stream_type'))
        require(row['gsc_property']==expected,'GA4_GSC_PROPERTY_MISMATCH')
        stream=row['stream_resource']; prefix=f"properties/{mapping['ga4_property_id']}/dataStreams/"
        require(isinstance(stream,str) and re.fullmatch(re.escape(prefix)+r'[0-9]{1,20}',stream) is not None,'GA4_GSC_STREAM_MISMATCH')
        require(row['stream_type']=='WEB_DATA_STREAM','GA4_GSC_WEB_STREAM_REQUIRED')
    return {'declared_link_count':len(rows),'declared_expected_property_linked':bool(rows),
            'stream_site_alignment':'UNVERIFIED','live_link_status':'NOT_RUN'}

def day(value):
    try:
        parsed=date.fromisoformat(value)
        require(parsed.isoformat()==value,'GSC_EXPORT_DATE')
        return parsed
    except (TypeError,ValueError): raise Blocked('GSC_EXPORT_DATE') from None

def bulk(data,target):
    """Daily site-level WEB aggregates, not a union of site and URL tables."""
    obj(data,('start','end','rows','export_log'))
    a,b=day(data['start']),day(data['end']); require(a<=b and (b-a).days<=365,'GSC_EXPORT_WINDOW')
    require(isinstance(data['rows'],list) and len(data['rows'])<=366,'GSC_EXPORT_ROWS')
    require(isinstance(data['export_log'],list) and len(data['export_log'])<=366,'GSC_EXPORT_LOG')
    logs={}; seen=set(); counts=[0,0,0]
    for row in data['export_log']:
        obj(row,('data_date','namespace','epoch_version'))
        d=day(row['data_date']); require(a<=d<=b and d not in logs and row['namespace']=='searchdata_site_impression','GSC_EXPORT_LOG')
        logs[d]=integer(row['epoch_version'])
    for row in data['rows']:
        obj(row,('data_date','site_url','search_type','impressions','clicks','sum_top_position'))
        d=day(row['data_date']); require(a<=d<=b and d not in seen,'GSC_EXPORT_DUPLICATE_OR_WINDOW')
        require(row['site_url']==target and row['search_type']=='web','GSC_EXPORT_SCOPE_MISMATCH')
        seen.add(d)
        imp,click,pos=(integer(row[k]) for k in ('impressions','clicks','sum_top_position'))
        require(imp>0 or (click==0 and pos==0),'GSC_EXPORT_ZERO_IMPRESSIONS')
        for i,v in enumerate((imp,click,pos)): counts[i]+=v
    days={a+timedelta(days=i) for i in range((b-a).days+1)}
    imp,click,pos=counts
    return {'requested_days':len(days),'days_with_rows':len(seen),'days_with_declared_export_log':len(logs),
            'missing_row_dates':[x.isoformat() for x in sorted(days-seen)],
            'missing_export_log_dates':[x.isoformat() for x in sorted(days-set(logs))],
            'rows_without_export_log':len(seen-set(logs)),
            'impressions':imp,'clicks':click,'ctr':click/imp if imp else None,
            'average_position':pos/imp+1 if imp else None,'revised_export_days':sum(v>0 for v in logs.values()),
            'aggregation_scope':'DAILY_SITE_WEB_ONLY','timezone':'America/Los_Angeles',
            'completeness':'OWNER_DECLARED_UNVERIFIED','query_execution':'NOT_RUN'}

def server(data):
    obj(data,('container_type','tagging_health_http','preview_health_http','preview_request_seen','client_claimed','outgoing_ga4_seen','same_origin_or_subdomain'))
    require(data['container_type']=='SERVER','GTM_SERVER_TYPE')
    for k in ('tagging_health_http','preview_health_http'):
        require(data[k] is None or type(data[k]) is int and 100<=data[k]<=599,'GTM_SERVER_HEALTH')
    fields=('preview_request_seen','client_claimed','outgoing_ga4_seen','same_origin_or_subdomain')
    for k in fields:
        require(data[k] is None or type(data[k]) is bool,'GTM_SERVER_OBSERVATION')
    require(not (data['client_claimed'] is True and data['preview_request_seen'] is not True),'GTM_SERVER_INCONSISTENT')
    require(not (data['outgoing_ga4_seen'] is True and data['client_claimed'] is not True),'GTM_SERVER_INCONSISTENT')
    checks={k:'NOT_RUN' if data[k] is None else 'MATCH' if data[k]==(200 if k.endswith('_http') else True) else 'REVIEW_REQUIRED' for k in (*fields,'tagging_health_http','preview_health_http')}
    return {'checks':checks,'deployment':'NOT_RUN','billing':'NOT_VERIFIED','live_transport':'NOT_RUN'}

def debugview(data,mapping):
    obj(data,('stream_resource','expected_events','observed_events'))
    prefix=f"properties/{mapping['ga4_property_id']}/dataStreams/"
    require(isinstance(data['stream_resource'],str) and re.fullmatch(re.escape(prefix)+r'[0-9]{1,20}',data['stream_resource']) is not None,'DEBUGVIEW_STREAM_MISMATCH')
    expected,observed=data['expected_events'],data['observed_events']
    for seq in (expected,observed):
        require(isinstance(seq,list) and len(seq)<=1000 and all(isinstance(x,str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}',x) for x in seq),'DEBUGVIEW_EVENTS')
    require(bool(expected) and len(expected)==len(set(expected)),'DEBUGVIEW_EXPECTED_EVENTS')
    c=Counter(observed)
    return {'expected_event_types':len(expected),'observed_event_count':len(observed),
            'expected_types_seen':sum(x in c for x in expected),'expected_types_missing':sum(x not in c for x in expected),
            'unexpected_event_count':sum(v for k,v in c.items() if k not in expected),
            'repeated_expected_event_types':sum(c[x]>1 for x in expected),'event_names_exported':False,'live_event_delivery':'NOT_RUN'}

def review(operation,data,mapping,output=None):
    if operation=='gsc.insights': return insights(data,mapping['gsc_property'],output)
    if operation=='ga4.filters': return filters(data)
    if operation=='ga4.gsc_links': return links(data,mapping)
    if operation=='gsc.bulk_export': return bulk(data,mapping['gsc_property'])
    if operation=='gtm.server_side': return server(data)
    if operation=='ga4.debugview': return debugview(data,mapping)
    raise Blocked('CONFIG_EVIDENCE_ROUTE')


def insights(data,target,output=None):
    """Compare owner-recorded, equal-length WEB page or query aggregates.

    Unknown/omitted keys never become zero. Not the proprietary Insights UI.
    """
    from .core import valid_http_url
    from .report_pages import _safe_cell, _append_csv, _write_new_csv
    import csv,io,hashlib,unicodedata
    obj(data,('dimension','previous','current'))
    dim=data['dimension']; require(dim in ('page','query'),'GSC_INSIGHTS_DIMENSION')
    def scope(value):
        require(isinstance(value,str) and 1<=len(value)<=2048 and value.strip()==value
                and not any(unicodedata.category(c) in ('Cc','Cf','Cs') for c in value),'GSC_INSIGHTS_KEY')
        if dim=='page':
            p=valid_http_url(value)
            if target.startswith('sc-domain:'):
                host=target[10:]; require(p.hostname==host or p.hostname.endswith('.'+host),'GSC_INSIGHTS_SCOPE')
            else:
                q=valid_http_url(target)
                require((p.scheme,p.hostname,p.port)==(q.scheme,q.hostname,q.port) and (p.path==q.path or p.path.startswith(q.path.rstrip('/')+'/')),'GSC_INSIGHTS_SCOPE')
        return value
    def period(item):
        obj(item,('start','end','site_url','search_type','rows'))
        a,b=day(item['start']),day(item['end']);require(a<=b and (b-a).days<=365,'GSC_INSIGHTS_WINDOW')
        require(item['site_url']==target and item['search_type']=='web','GSC_INSIGHTS_SCOPE')
        rows=item['rows'];require(isinstance(rows,list) and len(rows)<=10000,'GSC_INSIGHTS_LIMIT')
        results={}
        for row in rows:
            obj(row,('key','clicks','impressions'));key=scope(row['key']);require(key not in results,'GSC_INSIGHTS_DUPLICATE')
            results[key]=(integer(row['clicks']),integer(row['impressions']))
            require(results[key][1]>0 or results[key][0]==0,'GSC_INSIGHTS_ZERO_IMPRESSIONS')
        return a,b,results
    pa,pb,prev=period(data['previous']);ca,cb,cur=period(data['current'])
    require(pb<ca and (pb-pa)==(cb-ca),'GSC_INSIGHTS_PERIOD_MISMATCH')
    common=prev.keys()&cur.keys(); keys=prev.keys()|cur.keys()
    delta=lambda k:cur[k][0]-prev[k][0]
    increases=sum(delta(k)>0 for k in common); decreases=sum(delta(k)<0 for k in common)
    result={'dimension':dim,'common_keys':len(common),'previous_only':len(prev.keys()-cur.keys()),'current_only':len(cur.keys()-prev.keys()),
            'increased_click_keys':increases,'decreased_click_keys':decreases,'unchanged_click_keys':len(common)-increases-decreases,
            'common_key_click_delta':sum(delta(k) for k in common),'source_row_totals_are_not_site_totals':True,
            'missing_keys_are_not_zero':True,'native_insights_ui':'NOT_RUN','query_grouping':'NOT_RUN','artifact_status':'SUMMARY_ONLY'}
    if output is not None:
        out=bytearray(); buf=io.StringIO(newline='');writer=csv.writer(buf,lineterminator='\r\n')
        _append_csv(out,buf,writer,('key','coverage','previous_clicks','current_clicks','click_delta','previous_impressions','current_impressions'))
        safe=set()
        for key in sorted(keys,key=lambda k:(0,-abs(delta(k)),k) if k in common else (1,0,k)):
            cell,_=_safe_cell(key);require(cell not in safe,'CSV_NEUTRALIZATION_COLLISION');safe.add(cell)
            old=prev.get(key);new=cur.get(key)
            _append_csv(out,buf,writer,(cell,'BOTH' if key in common else 'PREVIOUS_ONLY' if old else 'CURRENT_ONLY',old[0] if old else '',new[0] if new else '',delta(key) if key in common else '',old[1] if old else '',new[1] if new else ''))
        _write_new_csv(output,bytes(out));result.update(artifact_status='NEW_PRIVATE_REVIEW_CSV',review_csv_sha256=hashlib.sha256(out).hexdigest())
    return result
