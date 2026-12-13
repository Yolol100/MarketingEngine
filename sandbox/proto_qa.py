"""Run real Google SDK serializers and gRPC calls against a local FauxRPC server.
Service descriptors are derived from installed official request/response types,
with service names/methods from the official generated transports.
No provider credentials or network access are used.
"""
import contextlib, json, pathlib, re, socket, subprocess, tempfile, time
import grpc
from google.protobuf import descriptor_pb2, json_format
from google.protobuf.descriptor import FieldDescriptor
from google.ads.googleads.v26.services.types import google_ads_service as ads, keyword_plan_idea_service as kw
from google.ads.googleads.v26.services.services.google_ads_service.transports.grpc import GoogleAdsServiceGrpcTransport
from google.ads.googleads.v26.services.services.keyword_plan_idea_service.transports.grpc import KeywordPlanIdeaServiceGrpcTransport
from google.analytics.data_v1beta import types as beta
from google.analytics.data_v1alpha import types as alpha
from google.analytics.data_v1beta.services.beta_analytics_data.transports.grpc import BetaAnalyticsDataGrpcTransport
from google.analytics.data_v1alpha.services.alpha_analytics_data.transports.grpc import AlphaAnalyticsDataGrpcTransport
from fixtures import all_plans, TARGETS

METHODS = {
    "search": ("google.ads.googleads.v26.services.GoogleAdsService","Search",ads.SearchGoogleAdsRequest,ads.SearchGoogleAdsResponse,GoogleAdsServiceGrpcTransport),
    "ideas": ("google.ads.googleads.v26.services.KeywordPlanIdeaService","GenerateKeywordIdeas",kw.GenerateKeywordIdeasRequest,kw.GenerateKeywordIdeaResponse,KeywordPlanIdeaServiceGrpcTransport),
    "history": ("google.ads.googleads.v26.services.KeywordPlanIdeaService","GenerateKeywordHistoricalMetrics",kw.GenerateKeywordHistoricalMetricsRequest,kw.GenerateKeywordHistoricalMetricsResponse,KeywordPlanIdeaServiceGrpcTransport),
    "forecast": ("google.ads.googleads.v26.services.KeywordPlanIdeaService","GenerateKeywordForecastMetrics",kw.GenerateKeywordForecastMetricsRequest,kw.GenerateKeywordForecastMetricsResponse,KeywordPlanIdeaServiceGrpcTransport),
    "report": ("google.analytics.data.v1beta.BetaAnalyticsData","RunReport",beta.RunReportRequest,beta.RunReportResponse,BetaAnalyticsDataGrpcTransport),
    "realtime": ("google.analytics.data.v1beta.BetaAnalyticsData","RunRealtimeReport",beta.RunRealtimeReportRequest,beta.RunRealtimeReportResponse,BetaAnalyticsDataGrpcTransport),
    "funnel": ("google.analytics.data.v1alpha.AlphaAnalyticsData","RunFunnelReport",alpha.RunFunnelReportRequest,alpha.RunFunnelReportResponse,AlphaAnalyticsDataGrpcTransport),
}

def field_value(f):
    if f.type==FieldDescriptor.TYPE_ENUM:
        e=f.enum_type.values_by_name
        for name in ("ENABLED","SEARCH","EXACT","APPROVED","REVIEWED","DESKTOP","DAILY","PURCHASE"):
            if name in e:return name
        return next((x.name for x in e.values() if x.number>1),next(iter(e)))
    if f.type==FieldDescriptor.TYPE_BOOL:return True
    if f.type==FieldDescriptor.TYPE_STRING:
        return "customers/1234567890/campaigns/123" if f.name=="resource_name" else ("2026-11-15" if "date" in f.name else "fixture")
    if f.type in (FieldDescriptor.TYPE_DOUBLE,FieldDescriptor.TYPE_FLOAT):
        return 2.0 if "share" not in f.name else 0.5
    if f.type in (FieldDescriptor.TYPE_INT64,FieldDescriptor.TYPE_UINT64,FieldDescriptor.TYPE_SINT64,FieldDescriptor.TYPE_FIXED64,FieldDescriptor.TYPE_SFIXED64):
        return "1000000" if "micros" in f.name else "123"
    if f.type==FieldDescriptor.TYPE_MESSAGE:raise ValueError("unhandled message field "+f.full_name)
    return 123

def selected_row(query):
    match=re.fullmatch(r"SELECT (.+?) FROM ([a-z_]+)(?: WHERE .+)?(?: ORDER BY .+)?(?: LIMIT \d+)?",query,re.S)
    if not match:raise ValueError("unsupported fixed GAQL query shape")
    row={}
    descriptor=ads.GoogleAdsRow.pb().DESCRIPTOR
    for name in match[1].split(", "):
        parts=name.split(".")
        d=descriptor
        target=row
        for segment in parts[:-1]:
            f=d.fields_by_name.get(segment)
            if f is None or f.message_type is None or f.is_repeated:raise ValueError("unavailable GAQL field "+name)
            target=target.setdefault(f.json_name,{})
            d=f.message_type
        f=d.fields_by_name.get(parts[-1])
        if f is None and parts[-1]=="type":f=d.fields_by_name.get("type_")
        if f is None or f.is_repeated:raise ValueError("unavailable GAQL field "+name)
        target[f.json_name]=field_value(f)
    return row

def proto(cls, body):
    return json_format.ParseDict(body,cls.pb()(),ignore_unknown_fields=False)

def descriptor_set():
    files={}
    def add(d):
        if d.name in files:return
        for dep in d.dependencies:add(dep)
        f=descriptor_pb2.FileDescriptorProto()
        d.CopyToProto(f);files[d.name]=f
    for _,_,r,s,_ in METHODS.values():
        add(r.pb().DESCRIPTOR.file);add(s.pb().DESCRIPTOR.file)
    for service in sorted({x[0] for x in METHODS.values()}):
        package,name=service.rsplit(".",1)
        f=descriptor_pb2.FileDescriptorProto(name="sandbox/"+service+".proto",package=package,syntax="proto3")
        srv=f.service.add(name=name)
        deps=set()
        for svc,method,r,s,_ in METHODS.values():
            if svc!=service:continue
            dr,ds=r.pb().DESCRIPTOR,s.pb().DESCRIPTOR
            deps.update([dr.file.name,ds.file.name])
            srv.method.add(name=method,input_type="."+dr.full_name,output_type="."+ds.full_name)
        f.dependency.extend(sorted(deps));files[f.name]=f
    out=descriptor_pb2.FileDescriptorSet();out.file.extend(files.values())
    return out.SerializeToString()

def select_case(op, req):
    body=req["body"]
    url=req["url"]
    if op.startswith("ads."):
        if "googleAds:search" in url:
            row=selected_row(body["query"])
            return "search",{"customerId":TARGETS["ads"],**body},{"results":[row]},"req.query == "+json.dumps(body["query"])
        kind={"ads.keyword_ideas":"ideas","ads.keyword_history":"history","ads.keyword_forecast":"forecast"}.get(op)
        if kind:
            # Response structures are checked using the actual installed Google SDK.
            fixture={"ideas":{"results":[{"text":"fixture taxi airport","keywordIdeaMetrics":{"avgMonthlySearches":"100"}}]},
                "history":{"results":[{"text":"fixture taxi airport","keywordMetrics":{"avgMonthlySearches":"100"}}]},
                "forecast":{"campaignForecastMetrics":{"clicks":12.0,"costMicros":"5000000"}}}[kind]
            return kind,{"customerId":TARGETS["ads"],**body},fixture,None
    if op.startswith("ga4.") and "analyticsdata.googleapis.com" in url:
        if url.endswith(":runReport"):
            dimensions=[x["name"] for x in body["dimensions"]]
            metrics=[x["name"] for x in body["metrics"]]
            fixture={"dimensionHeaders":[{"name":x} for x in dimensions],
                "metricHeaders":[{"name":x,"type":"TYPE_INTEGER"} for x in metrics],
                "rows":[{"dimensionValues":[{"value":"fixture"} for _ in dimensions],
                         "metricValues":[{"value":"10"} for _ in metrics]}],"rowCount":1}
            # Match the full ordered dimension and metric lists.
            predicate="req.dimensions.map(d,d.name) == "+json.dumps(dimensions)+" && req.metrics.map(m,m.name) == "+json.dumps(metrics)
            return "report",{"property":"properties/"+TARGETS["ga4"],**body},fixture,predicate
        if url.endswith(":runRealtimeReport"):
            return "realtime",{"property":"properties/"+TARGETS["ga4"],**body},{"metricHeaders":[{"name":"activeUsers","type":"TYPE_INTEGER"},{"name":"eventCount","type":"TYPE_INTEGER"}],"rows":[{"metricValues":[{"value":"3"},{"value":"10"}]}],"rowCount":1},None
        if url.endswith(":runFunnelReport"):
            return "funnel",{"property":"properties/"+TARGETS["ga4"],**body},{"funnelTable":{"dimensionHeaders":[{"name":"funnelStepName"}],"metricHeaders":[{"name":"activeUsers","type":"TYPE_INTEGER"}],"rows":[{"dimensionValues":[{"value":"1. view_item"}],"metricValues":[{"value":"10"}]},{"dimensionValues":[{"value":"2. purchase"}],"metricValues":[{"value":"2"}]}]}},None
    return None

def main():
    cases=[];findings=[];stubs=[]
    for op,request in all_plans().items():
        if not op.startswith(("ads.","ga4.")):continue
        try:
            c=select_case(op,request)
            if c is None:continue
            kind,body,fixture,predicate=c
            svc,method,r,s,t=METHODS[kind]
            parsed=proto(r,body)
            expected=proto(s,fixture)
            stub={"id":op,"target":svc+"/"+method,"content":fixture,"priority":50}
            if predicate:stub["active_if"]=predicate
            stubs.append(stub)
            cases.append((op,kind,parsed,expected))
        except Exception as e:
            findings.append({"operation":op,"reason":str(e)[:320]})
    # Negative case uses a different test customer and explicit gRPC permission error.
    stubs.append({"id":"denied","target":METHODS["search"][0]+"/Search","active_if":'req.customer_id == "0000000000"',"priority":100,"error_code":7,"error_message":"synthetic access denied"})
    with tempfile.TemporaryDirectory(prefix="fauxrpc-") as td:
        p=pathlib.Path(td)
        (p/"schema.binpb").write_bytes(descriptor_set())
        (p/"stubs.json").write_text(json.dumps({"stubs":stubs}))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        with (p/"server.log").open("w+") as log:
            proc=subprocess.Popen(["/sandbox/fauxrpc","run","--schema="+str(p/"schema.binpb"),"--stubs="+str(p/"stubs.json"),"--only-stubs","--no-http-log","--no-cors","--no-doc-page","--addr=127.0.0.1:"+str(port)],stdout=log,stderr=log)
            try:
                with grpc.insecure_channel("127.0.0.1:"+str(port)) as channel:
                    try:grpc.channel_ready_future(channel).result(timeout=20)
                    except grpc.FutureTimeoutError:
                        log.seek(0);raise RuntimeError("FauxRPC startup: "+log.read()[-2400:])
                    passed=[];transport_errors=[]
                    for op,kind,request,expected in cases:
                        svc,method,r,s,t=METHODS[kind]
                        method_name=re.sub(r"(?<!^)(?=[A-Z])","_",method).lower()
                        try:
                            transport=t(channel=channel)
                            response=getattr(transport,method_name)(r(request),timeout=5)
                            assert s.pb(response)==expected, "response differs from deterministic stub"
                            passed.append(op)
                        except Exception as e:transport_errors.append({"operation":op,"reason":str(e)[:320]})
                    try:
                        GoogleAdsServiceGrpcTransport(channel=channel).search(ads.SearchGoogleAdsRequest(customer_id="0000000000",query="SELECT campaign.id FROM campaign"),timeout=5)
                        raise AssertionError("denied request succeeded")
                    except grpc.RpcError as e:
                        assert e.code()==grpc.StatusCode.PERMISSION_DENIED,e
                    print("FAUXRPC_GRPC_SUMMARY",json.dumps({"passed":len(passed),"operations":passed,"schema_findings":findings,"transport_errors":transport_errors,"negative_pass":1,"provider_calls":0}),flush=True)
                    assert not transport_errors and not findings
                    assert len(passed)==47
            finally:
                try:
                    proc.terminate()
                    try:proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                except PermissionError:
                    # Container PID 1 exit removes the isolated server; do not relax sandbox controls.
                    print("FAUXRPC_CLEANUP_BY_CONTAINER_EXIT",flush=True)
                if proc.returncode not in (-15,0,None):
                    log.seek(0);print("FAUXRPC_LOG",log.read()[-2000:])

if __name__=="__main__":main()
