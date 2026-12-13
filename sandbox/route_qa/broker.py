"""Test-only synthetic provider. No proxying, OAuth or real account data."""
import json, re, pathlib, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote, parse_qs
from google.protobuf import json_format
from google.protobuf.descriptor import FieldDescriptor as F
from google.ads.googleads.v26.services.types.google_ads_service import GoogleAdsRow
from google.analytics.data_v1beta.types import RunReportRequest, RunReportResponse, RunRealtimeReportRequest, RunRealtimeReportResponse
from proto_qa import field_value

PORT=18291
CID="1234567890"; PID="123456789"; SITE="https://example.com/"
ACCOUNT="accounts/123"; CONT=ACCOUNT+"/containers/456"; WS=CONT+"/workspaces/1"
TAG={"name":"QA conversion tag","tagId":"1","type":"googtag","path":WS+"/tags/1","firingTriggerId":["1"],"parameter":[{"key":"tagId","value":"G-QAFIXTURE","type":"template"}]}
TRIGGER={"name":"QA Page view","triggerId":"1","type":"pageview","path":WS+"/triggers/1"}
VAR={"name":"QA variable","variableId":"1","type":"c","path":WS+"/variables/1"}
PRODUCT={"name":"accounts/123456789/products/en~NL~qa-sku","offerId":"qa-sku","contentLanguage":"en","feedLabel":"NL","dataSource":"accounts/123456789/dataSources/1","productAttributes":{"title":"QA Product","link":SITE+"product","availability":"IN_STOCK","price":{"amountMicros":"20000000","currencyCode":"EUR"}},"productStatus":{"itemLevelIssues":[{"code":"missing_gtin","severity":"DEMOTED","description":"QA missing GTIN"}],"destinationStatuses":[{"reportingContext":"SHOPPING_ADS","approvedCountries":["NL"]}]}}
def scalar(f, path):
    n=f.name
    if f.type==F.TYPE_MESSAGE:
        if f.message_type.full_name=="google.protobuf.FieldMask":return "amountMicros"
        if f.message_type.full_name=="google.protobuf.Timestamp":return "2026-11-15T12:00:00Z"
        if f.message_type.full_name.endswith("TagSnippet"):return {"eventSnippet":"<!-- synthetic -->","globalSiteTag":"<!-- synthetic -->"}
        if f.message_type.full_name.endswith("AdTextAsset"):return {"text":"QA headline"}
        return {}
    if f.type==F.TYPE_ENUM:
        for x in ("ENABLED","OPEN","SEARCH","EXACT","RESPONSIVE_SEARCH_AD","MOBILE","MONDAY","PURCHASE","STANDARD","DAILY","LOCATION","PLACEMENT","RUNNING","TARGET_CPA","APPROVED"):
            if x in f.enum_type.values_by_name:return x
    if f.type==F.TYPE_STRING:
        if n in ("final_urls","url","unexpanded_final_url","expanded_final_url","website_url"):return SITE
        if n=="geo_target_constant":return "geoTargetConstants/2528"
        if n=="currency_code" or n=="default_currency_code":return "EUR"
        if n=="time_zone":return "Europe/Amsterdam"
        if n=="user_email":return "qa@example.invalid"
        if n in ("resource_name","campaign","shared_set","asset","ad_group","conversion_action","change_resource_name"):
            return "customers/"+CID+"/"+("campaignBudgets" if "budget" in path else "campaigns")+"/123"
        if "date_time" in n:return "2026-11-15 12:00:00"
        if "date" in n:return "2026-11-15"
        return "QA fixture"
    if n in ("id","customer_id") and ("customer_client." in path or "customer." in path):return CID
    if n=="manager":return False
    if n=="dismissed":return False
    if n in ("hour","start_hour"):return 9
    if n=="end_hour":return 17
    if n=="quality_score":return 7
    if n=="impressions":return "100"
    if n=="clicks":return "10"
    if n=="cost_micros":return "5000000"
    if n in ("amount_micros","total_amount_micros"):return "10000000"
    if n=="conversions":return 2.0
    if n=="conversions_value":return 40.0
    if n in ("ctr","search_impression_share","search_budget_lost_impression_share","search_rank_lost_impression_share"):return .1
    if n=="bid_modifier":return 1.2
    if n in ("average_cpc","trueview_average_cpv"):return 500000.0
    if n=="video_trueview_views":return "25"
    if n=="video_trueview_view_rate":return .25
    return field_value(f)
def ads_row(query):
    assert isinstance(query,str) and len(query)<25000
    q=" ".join(query.split())
    m=re.match(r"SELECT (.*?) FROM ([a-z_]+)(?: |$)",q,re.I)
    if not m:raise ValueError("unsupported GAQL")
    if ";" in q:raise ValueError("multiple statements refused")
    d=GoogleAdsRow.pb().DESCRIPTOR
    out={}
    for name in re.split(r"\s*,\s*",m[1]):
        p=name.split("."); desc=d; target=out
        skip=False
        for part in p[:-1]:
            f=desc.fields_by_name.get(part) or desc.fields_by_name.get(part+"_")
            if f is None or f.message_type is None or f.is_repeated:raise ValueError("unknown GAQL field "+name)
            if f.containing_oneof and any(other.json_name in target for other in f.containing_oneof.fields if other!=f):
                skip=True;break
            target=target.setdefault(f.json_name,{})
            desc=f.message_type
        if skip:continue
        f=desc.fields_by_name.get(p[-1]) or desc.fields_by_name.get(p[-1]+"_")
        if f is None:raise ValueError("unknown GAQL field "+name)
        if f.containing_oneof and any(other.json_name in target for other in f.containing_oneof.fields if other!=f):continue
        v=scalar(f,name)
        target[f.json_name]=[v] if f.is_repeated else v
    pb=json_format.ParseDict(out,GoogleAdsRow.pb()(),ignore_unknown_fields=False)
    return json_format.MessageToDict(pb),json_format.MessageToDict(pb,preserving_proto_field_name=True,use_integers_for_enums=True)
def ga4_report(body,realtime=False):
    body=dict(body)
    body["property"]="properties/"+PID
    cls=RunRealtimeReportRequest if realtime else RunReportRequest
    rescls=RunRealtimeReportResponse if realtime else RunReportResponse
    json_format.ParseDict(body,cls.pb()(),ignore_unknown_fields=False)
    dims=[x["name"] for x in body.get("dimensions",[])]
    metrics=[x["name"] for x in body.get("metrics",[])]
    if "dateRange" not in dims and len(body.get("dateRanges",[]))>1:dims+=["dateRange"]
    def dv(n,i):
        if n=="dateRange":return "date_range_"+str(i)
        if n=="eventName":return "page_view" if i==0 else "purchase"
        if n=="date":return "20261115"
        if n in ("itemId","itemName"):return "qa-sku" if n=="itemId" else "QA Product"
        if "page" in n.lower():return "/qa"
        if "channel" in n.lower():return "Organic Search"
        if n=="country":return "Netherlands"
        return "QA fixture"
    def mv(n,i):
        if n=="keyEvents" or n=="conversions":return "20" if i==0 else "2"
        if "rate" in n.lower():return "0.2"
        if n=="purchaseRevenue":return "40"
        return "100" if i==0 else "50"
    count=2 if "dateRange" in dims or "eventName" in dims else 1
    result={"dimensionHeaders":[{"name":n} for n in dims],"metricHeaders":[{"name":n,"type":"TYPE_FLOAT" if "rate" in n.lower() else "TYPE_INTEGER"} for n in metrics],
            "rows":[{"dimensionValues":[{"value":dv(n,i)} for n in dims],"metricValues":[{"value":mv(n,i)} for n in metrics]} for i in range(count)],"rowCount":count}
    if not realtime:
        result["metadata"]={"currencyCode":"EUR","timeZone":"Europe/Amsterdam"}
        if "TOTAL" in body.get("metricAggregations",[]) and "dateRange" in dims:
            result["totals"]=[{"dimensionValues":[{"value":dv(n,i) if n=="dateRange" else "RESERVED_TOTAL"} for n in dims],
                               "metricValues":[{"value":mv(n,i)} for n in metrics]} for i in range(2)]
    json_format.ParseDict(result,rescls.pb()(),ignore_unknown_fields=False)
    return result
def response(host,method,path,body,query):
    if host=="googleads.googleapis.com" and method=="POST" and path=="/qa/search":
        assert body["customer_id"]==CID
        if re.search(r"FROM experiment_arm(?:\s|$)",body["query"],re.I):
            assert "experiment.experiment_id = 123" in body["query"]
            return {"results":[{"experimentArm":{"name":"QA control","control":True,"trafficSplit":"40"}},{"experimentArm":{"name":"QA treatment","control":False,"trafficSplit":"60"}}]}
        camel,snake=ads_row(body["query"])
        return {"results":[camel],"snake_rows":[snake]}
    if host=="googleads.googleapis.com" and method=="GET" and path=="/qa/customers":return {"resourceNames":["customers/"+CID]}
    if host=="googleads.googleapis.com" and method=="POST" and path=="/qa/keywordIdeas":return {"results":[{"text":"qa taxi"}]}
    if host=="analyticsdata.googleapis.com" and method=="POST" and path in ("/v1beta/properties/"+PID+":runReport","/v1beta/properties/"+PID+":runRealtimeReport"):
        return ga4_report(body,path.endswith("RealtimeReport"))
    if host=="analyticsdata.googleapis.com" and method=="GET" and path=="/v1beta/properties/"+PID+"/metadata":
        return {"dimensions":[{"apiName":"eventName","uiName":"Event name"}],"metrics":[{"apiName":"sessions","uiName":"Sessions"}]}
    if host=="analyticsadmin.googleapis.com" and method=="GET":
        if path=="/v1beta/accountSummaries":return {"accountSummaries":[{"account":"accounts/123","displayName":"QA Analytics","propertySummaries":[{"property":"properties/"+PID,"displayName":"QA Property","propertyType":"PROPERTY_TYPE_ORDINARY"}]}]}
        col=path.split("/")[-1]
        table={"keyEvents":[{"name":"properties/"+PID+"/keyEvents/1","eventName":"purchase","countingMethod":"ONCE_PER_EVENT"}],
               "googleAdsLinks":[{"name":"properties/"+PID+"/googleAdsLinks/1","customerId":CID}],
               "customDimensions":[{"name":"properties/"+PID+"/customDimensions/1","parameterName":"qa_type","displayName":"QA Type","scope":"EVENT"}],
               "customMetrics":[{"name":"properties/"+PID+"/customMetrics/1","parameterName":"qa_metric","displayName":"QA Metric","measurementUnit":"STANDARD"}],
               "audiences":[{"name":"properties/"+PID+"/audiences/1","displayName":"QA Audience","membershipDurationDays":30}]}
        if col in table and "/properties/"+PID+"/" in path:return {col:table[col]}
    if host in ("searchconsole.googleapis.com","www.googleapis.com"):
        if path=="/webmasters/v3/sites" and method=="GET":return {"siteEntry":[{"siteUrl":SITE,"permissionLevel":"siteOwner"}]}
        if path=="/webmasters/v3/sites/"+SITE and method=="GET":return {"siteUrl":SITE,"permissionLevel":"siteOwner"}
        if path=="/webmasters/v3/sites/"+SITE+"/sitemaps" and method=="GET":return {"sitemap":[{"path":SITE+"sitemap.xml","isPending":False,"warnings":"0","errors":"0"}]}
        if path=="/webmasters/v3/sites/"+SITE+"/searchAnalytics/query" and method=="POST":
            dims=body.get("dimensions",["query"])
            vals={"query":"qa taxi","page":SITE+"qa","country":"nld","device":"MOBILE","date":"2026-11-15","searchAppearance":"RICH_RESULT"}
            assert all(n in vals for n in dims)
            return {"rows":[{"keys":[vals[n] for n in dims],"clicks":10,"impressions":200,"ctr":.05,"position":8.0}]}
        if path=="/v1/urlInspection/index:inspect" and method=="POST":
            assert body["siteUrl"]==SITE and body["inspectionUrl"].startswith(SITE)
            return {"inspectionResult":{"indexStatusResult":{"verdict":"PASS","coverageState":"Submitted and indexed","googleCanonical":SITE}}}
    if host=="tagmanager.googleapis.com" and method=="GET":
        p=path.removeprefix("/tagmanager/v2/")
        if p=="accounts":return {"account":[{"accountId":"123","name":"QA account","path":ACCOUNT}]}
        if p==ACCOUNT+"/containers":return {"container":[{"accountId":"123","containerId":"456","name":"QA site","publicId":"GTM-QAFIXTURE","path":CONT}]}
        if p==CONT+"/workspaces":return {"workspace":[{"workspaceId":"1","name":"QA Workspace","path":WS}]}
        if p in (CONT+"/versions:live",CONT+"/versions/live",CONT+"/versions/1"):return {"containerVersionId":"1","name":"QA live version","tag":[TAG],"trigger":[TRIGGER],"variable":[VAR]}
        if p==CONT+"/version_headers":return {"containerVersionHeader":[{"containerVersionId":"1","name":"QA live version","numTags":"1","numTriggers":"1","numVariables":"1"}]}
        if p==WS+"/status":return {"workspaceChange":[{"changeStatus":"ADDED","tag":TAG}],"mergeConflict":[]}
        for k,v in (("tag",TAG),("trigger",TRIGGER),("variable",VAR)):
            if p==WS+"/"+k+"s":return {k:[v]}
            if p==WS+"/"+k+"s/1":return v
        if p==WS+"/built_in_variables":return {"builtInVariable":[{"name":"Page URL","type":"pageUrl"}]}
    if host=="www.googletagmanager.com" and method=="GET" and path=="/gtm.js":return {"script":"/* QA synthetic */ G-QAFIXTURE"}
    if host=="merchantapi.googleapis.com":
        if path=="/products/v1/accounts/123456789/products" and method=="GET":return {"products":[PRODUCT]}
        if path=="/datasources/v1/accounts/123456789/dataSources" and method=="GET":return {"dataSources":[{"name":"accounts/123456789/dataSources/1","displayName":"QA feed","dataSourceId":"1"}]}
        if path=="/accounts/v1/accounts/123456789/issues" and method=="GET":return {"accountIssues":[{"name":"qa-issue","title":"QA shipping issue","severity":"ERROR","detail":"Synthetic missing shipping setting"}]}
        if path=="/reports/v1/accounts/123456789/reports:search" and method=="POST":
            assert "product_view" in body["query"].lower() or "product_performance_view" in body["query"].lower()
            return {"results":[{"productView":{"id":"en~NL~qa-sku","offerId":"qa-sku","title":"QA Product","aggregatedReportingContextStatus":"NOT_ELIGIBLE_OR_DISAPPROVED"}}]}
    if host=="indexing.googleapis.com" and path=="/v3/urlNotifications/metadata" and method=="GET":
        return {"url":SITE+"job","latestUpdate":{"url":SITE+"job","type":"URL_UPDATED","notifyTime":"2026-11-15T12:00:00Z"}}
    if host=="pagespeedonline.googleapis.com" and path=="/pagespeedonline/v5/runPagespeed" and method=="GET":
        return {"id":SITE,"lighthouseResult":{"categories":{"performance":{"score":.92},"seo":{"score":.99}},"audits":{"largest-contentful-paint":{"displayValue":"1.8 s"},"cumulative-layout-shift":{"displayValue":"0.05"},"total-blocking-time":{"displayValue":"120 ms"}}}}
    raise ValueError("fixture endpoint not supported: "+method+" "+host+path)
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def serve(self):
        try:
            u=urlsplit(self.path)
            if u.path=="/health":data={"status":"ready"}
            else:
                parts=u.path.split("/",3)
                assert len(parts)==4 and parts[1]=="fixture"
                host=parts[2];path="/"+unquote(parts[3])
                length=int(self.headers.get("Content-Length","0"))
                assert 0<=length<=1000000
                body=json.loads(self.rfile.read(length)) if length else {}
                data=response(host,self.command,path,body,parse_qs(u.query))
            status=200
        except Exception as e:
            data={"error":{"message":str(e)[:350],"code":400,"status":"INVALID_ARGUMENT"}};status=400
        raw=json.dumps(data).encode()
        if self.path!="/health":
            with open("/tmp/route-broker.jsonl","a") as f:f.write(json.dumps({"method":self.command,"path":self.path[:500],"status":status,"error":data.get("error") if status!=200 else None})+"\n")
        self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
    do_GET=do_POST=do_PUT=do_PATCH=do_DELETE=serve
if __name__=="__main__":ThreadingHTTPServer(("127.0.0.1",PORT),Handler).serve_forever()
