"""Offline contract and transport test of actual MarketingEngine REST plans.
FauxRPC responses are explicit synthetic fixtures, not semantic Google reports.
The independent public Discovery contracts validate request fields and paths.
"""
import json,re,pathlib,subprocess,tempfile,socket,time,http.client
from urllib.parse import urlsplit,parse_qs
from jsonschema import Draft7Validator
from fixtures import all_plans

ROOT=pathlib.Path(__file__).resolve().parent
C=json.loads((ROOT/"contracts.json").read_text())
ALL=C["methods"]
DEFS=C["schemas"]
def validate(schema,value):
    Draft7Validator({**schema,"definitions":DEFS}).validate(value)
def match(req):
    u=urlsplit(req["url"])
    assert u.scheme=="https" and not u.username and not u.password and not u.port and not u.fragment
    candidates=[]
    for m in ALL:
        if m["method"]!=req["method"] or u.hostname not in m["hosts"]:continue
        regex=re.sub(r"\\\{[^}]+\\\}",r"[^/]+",re.escape(m["path"]))
        if re.fullmatch(regex,u.path):candidates.append(m)
    assert len(candidates)==1, "unmatched/ambiguous documented method: "+u.path
    m=candidates[0]
    query=parse_qs(u.query,keep_blank_values=True,strict_parsing=True)
    for k,values in query.items():
        assert k in m["query"],"undocumented query field "+k
        s=m["query"][k]["schema"]
        def cast(v,sc):
            if sc.get("type")=="integer":return int(v)
            if sc.get("type")=="number":return float(v)
            if sc.get("type")=="boolean":
                assert v in ("true","false")
                return v=="true"
            return v
        if s.get("type")=="array":value=[cast(v,s["items"]) for v in values]
        else:
            assert len(values)==1,"duplicate non-array parameter "+k
            value=cast(values[0],s)
        validate(s,value)
    for k,v in m["query"].items():
        if v["required"]:assert k in query,"missing required query "+k
    if m["request"] is not None:
        assert req["body"] is not None
        validate(m["request"],req["body"])
    else:assert req["body"] is None
    return m,u
def fixture(op,req,m):
    b=req["body"] or {}
    if op.startswith("gsc."):
        if op=="gsc.sitemaps":return {"sitemap":[{"path":"https://example.com/sitemap.xml","isPending":False,"warnings":"0","errors":"0"}]}
        if op=="gsc.url_inspection":return {"inspectionResult":{"inspectionResultLink":"https://example.com/inspection","indexStatusResult":{"verdict":"PASS","coverageState":"Submitted and indexed","googleCanonical":"https://example.com/"}}}
        values={"query":"fixture taxi","page":"https://example.com/","country":"nld","device":"MOBILE","date":"2026-11-15","searchAppearance":"RICH_RESULT"}
        row={"keys":[values[x] for x in b["dimensions"]],"clicks":10.0,"impressions":100.0,"ctr":0.1}
        if b.get("scope")!="generativeAi" and b["type"] not in ("discover","googleNews"):row["position"]=4.5
        return {"rows":[row],"responseAggregationType":"BY_PAGE"}
    if op.startswith("ga4."):
        prop="properties/123456789"
        if op=="ga4.retention":return {"name":prop+"/dataRetentionSettings","eventDataRetention":"FOURTEEN_MONTHS"}
        if op=="ga4.attribution":return {"name":prop+"/attributionSettings","reportingAttributionModel":"PAID_AND_ORGANIC_CHANNELS_DATA_DRIVEN"}
        if op=="ga4.enhanced_measurement":return {"name":prop+"/dataStreams/123/enhancedMeasurementSettings","streamEnabled":True,"scrollsEnabled":True}
        names={"ga4.stream_inventory":"dataStreams","ga4.key_event_inventory":"keyEvents","ga4.ads_link_inventory":"googleAdsLinks","ga4.bigquery_export":"bigqueryLinks","ga4.custom_dimensions":"customDimensions","ga4.custom_metrics":"customMetrics","ga4.event_create_rules":"eventCreateRules","ga4.event_edit_rules":"eventEditRules"}
        key=names[op]
        prefix=prop+("/dataStreams/123" if key.startswith("event") else "")
        return {key:[{"name":prefix+"/"+key+"/1"}]}
    if op=="gbp.profile":return {"name":"locations/123456789","title":"Synthetic Taxi","websiteUri":"https://example.com/"}
    if op=="gbp.performance":return {"multiDailyMetricTimeSeries":[{"dailyMetricTimeSeries":[{"dailyMetric":"WEBSITE_CLICKS","timeSeries":{"datedValues":[{"date":{"year":2026,"month":11,"day":15},"value":"12"}]}}]}]}
    if op=="gbp.search_keywords":return {"searchKeywordsCounts":[{"searchKeyword":"fixture taxi","insightsValue":{"value":"100"}},{"searchKeyword":"fixture low volume","insightsValue":{"threshold":"15"}}]}
    if op=="gbp.place_actions":return {"placeActionLinks":[{"name":"locations/123456789/placeActionLinks/1","uri":"https://example.com/book"}]}
    if op=="gbp.reviews":return {"reviews":[{"reviewId":"fixture-review","starRating":"FIVE","comment":"Synthetic review"}],"averageRating":5,"totalReviewCount":1}
    if op=="merchant.products":return {"products":[{"name":"accounts/123456789/products/en~NL~fixture","offerId":"fixture","contentLanguage":"en","feedLabel":"NL"}]}
    if op=="merchant.data_sources":return {"dataSources":[{"name":"accounts/123456789/dataSources/1","displayName":"Synthetic feed"}]}
    if op=="merchant.issues":return {"results":[{"productView":{"id":"en~NL~fixture","offerId":"fixture","aggregatedReportingContextStatus":"NOT_ELIGIBLE_OR_DISAPPROVED"}}]}
    if op=="merchant.performance":return {"results":[{"productPerformanceView":{"marketingMethod":"ORGANIC","clicks":"10","impressions":"100"}},{"productPerformanceView":{"marketingMethod":"ADS","clicks":"20","impressions":"200"}}]}
    if op=="merchant.shipping_settings":return {"name":"accounts/123456789/shippingSettings","services":[]}
    if op=="merchant.return_policies":return {"onlineReturnPolicies":[{"name":"accounts/123456789/onlineReturnPolicies/1"}]}
    if op.startswith("crux."):
        key={"origin":b["origin"],"formFactor":b["formFactor"]}
        if op.startswith("crux.history_"):
            return {"record":{"key":key,"metrics":{"largest_contentful_paint":{"percentilesTimeseries":{"p75s":[1800,1900]}}}}}
        return {"record":{"key":key,"metrics":{"largest_contentful_paint":{"percentiles":{"p75":1800}},"interaction_to_next_paint":{"percentiles":{"p75":120}},"cumulative_layout_shift":{"percentiles":{"p75":"0.05"}}}}}
    if op.startswith("pagespeed."):return {"id":"https://example.com/","lighthouseResult":{"requestedUrl":"https://example.com/","finalUrl":"https://example.com/","categories":{"performance":{"score":0.92}}}}
    if op=="youtube.channel_metadata":return {"items":[{"id":"UC"+"a"*22,"snippet":{"title":"Synthetic channel"},"statistics":{"viewCount":"100","subscriberCount":"10"}}]}
    if op=="youtube.performance":return {"columnHeaders":[{"name":"day","columnType":"DIMENSION","dataType":"STRING"},{"name":"views","columnType":"METRIC","dataType":"INTEGER"},{"name":"estimatedMinutesWatched","columnType":"METRIC","dataType":"INTEGER"}],"rows":[["2026-11-15",10,20]]}
    if op.startswith("gtm."):
        key=op.split(".")[1]
        values={"account":{"accountId":"123","name":"Synthetic account"},
                "container":{"accountId":"123","containerId":"456","name":"Synthetic site"},
                "workspace":{"accountId":"123","containerId":"456","workspaceId":"1","name":"QA"},
                "tag":{"tagId":"1","name":"GA4 QA","type":"googtag"},
                "trigger":{"triggerId":"1","name":"Page view","type":"pageview"},
                "variable":{"variableId":"1","name":"Synthetic value","type":"c"}}
        return {key:[values[key]]}
    raise ValueError("fixture missing: "+op)
def gtm_plans():
    host="https://tagmanager.googleapis.com/tagmanager/v2"
    parent="/accounts/123/containers/456/workspaces/1"
    return {"gtm."+key:{"method":"GET","url":host+path,"body":None}
        for key,path in {"account":"/accounts","container":"/accounts/123/containers","workspace":"/accounts/123/containers/456/workspaces","tag":parent+"/tags","trigger":parent+"/triggers","variable":parent+"/variables"}.items()}
def oas_schema(s):
    if isinstance(s,dict):
        return {k:(v.replace("#/definitions/","#/components/schemas/") if k=="$ref" else oas_schema(v)) for k,v in s.items()}
    if isinstance(s,list):return [oas_schema(x) for x in s]
    return s
def build():
    # FauxRPC v0.30 peeks only the first 64 KiB when classifying an OpenAPI file.
    # Keep full official body/response schema validation in validate(); the HTTP
    # routing contract needs only the documented paths, query and object body.
    plans=all_plans()
    rest={n:p for n,p in plans.items() if not n.startswith("ads.") and not (n.startswith("ga4.") and "analyticsdata.googleapis.com" in p["url"])}
    assert len(rest)==48
    cases=[];findings=[];paths={};stubs=[]
    for op,req in {**rest,**gtm_plans()}.items():
        try:
            m,u=match(req)
            data=fixture(op,req,m)
            validate(m["response"],data)
            local="/"+m["service"]+m["path"]
            operation_id=m["id"].replace(".","_")
            params=[{"name":x,"in":"path","required":True,"schema":{"type":"string"}} for x in re.findall(r"\{([^}]+)\}",m["path"])]
            for k,v in m["query"].items():
                params.append({"name":k,"in":"query","required":v["required"],"schema":oas_schema(v["schema"])})
            entry={"operationId":operation_id,"parameters":params,"responses":{"200":{"description":"Synthetic response","content":{"application/json":{"schema":{"type":"object"}}}}}}
            if m["request"] is not None:entry["requestBody"]={"required":True,"content":{"application/json":{"schema":{"type":"object"}}}}
            paths.setdefault(local,{})[m["method"].lower()]=entry
            stubs.append({"name":op,"target":{"operationId":operation_id},"match":{"headers":{"X-Sandbox-Case":op}},"response":{"status":200,"headers":{"Content-Type":"application/json"},"body":data}})
            target="/"+m["service"]+u.path+("?" + u.query if u.query else "")
            cases.append((op,req,target,data,m["response"]))
        except Exception as e:
            findings.append({"operation":op,"reason":str(e).split("\n")[0][:350]})
    spec={"openapi":"3.0.3","info":{"title":"Webactueel Google QA (synthetic only)","version":"0.1.0"},"paths":paths}
    assert len(json.dumps(spec).encode())<64000
    return cases,findings,spec,stubs

def main():
    cases,findings,spec,stubs=build()
    with tempfile.TemporaryDirectory(prefix="fauxrest-") as td:
        p=pathlib.Path(td)
        (p/"openapi.json").write_text(json.dumps(spec))
        (p/"stubs.json").write_text(json.dumps({"stubs":stubs}))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        with (p/"server.log").open("w+") as log:
            proc=subprocess.Popen(["/sandbox/fauxrpc","run","--schema="+str(p/"openapi.json"),"--stubs="+str(p/"stubs.json"),"--only-stubs","--no-http-log","--no-cors","--no-doc-page","--addr=127.0.0.1:"+str(port)],stdout=log,stderr=log)
            try:
                deadline=time.monotonic()+15
                while time.monotonic()<deadline:
                    try:
                        with socket.create_connection(("127.0.0.1",port),timeout=0.5):break
                    except OSError:
                        if proc.poll() is not None:break
                        time.sleep(.1)
                else:raise TimeoutError("FauxRPC REST startup")
                if proc.poll() is not None:
                    log.seek(0);raise RuntimeError(log.read()[-3000:])
                passed=[];errors=[]
                for op,req,target,data,schema in cases:
                    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
                    try:
                        conn.request(req["method"],target,body=json.dumps(req["body"]) if req["body"] is not None else None,headers={"Content-Type":"application/json","X-Sandbox-Case":op})
                        r=conn.getresponse()
                        raw=r.read(1_000_000)
                        assert r.status==200,"HTTP "+str(r.status)+" "+raw[:500].decode(errors="replace")
                        got=json.loads(raw)
                        validate(schema,got)
                        assert got==data,"unexpected response fixture"
                        passed.append(op)
                    except Exception as e:errors.append({"operation":op,"reason":str(e)[:400]})
                    finally:conn.close()
                # The server must not accept a write route not in the contract.
                conn=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
                try:
                    conn.request("DELETE","/merchant_products/products/v1/accounts/123456789/products/fixture")
                    r=conn.getresponse();r.read()
                    assert r.status>=400
                finally:conn.close()
                print("FAUXRPC_REST_SUMMARY",json.dumps({"plans_passed":sum(not x.startswith("gtm.") for x in passed),"gtm_passed":sum(x.startswith("gtm.") for x in passed),"operations":passed,"schema_findings":findings,"transport_errors":errors,"negative_pass":1,"provider_calls":0}),flush=True)
                assert not errors and not findings
                assert len(passed)==54
            finally:
                try:
                    proc.terminate()
                    try:proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                except PermissionError:print("FAUXRPC_CLEANUP_BY_CONTAINER_EXIT",flush=True)
                if proc.returncode not in (-15,0,None):
                    log.seek(0);print("FAUXRPC_LOG",log.read()[-2000:])
if __name__=="__main__":main()
