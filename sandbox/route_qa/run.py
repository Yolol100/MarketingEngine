"""Actual MCP routing and original handler tests with synthetic client adapters.
This launcher is never installed in the production gateway.
"""
import json,os,pathlib,select,subprocess,tempfile,time,urllib.request
from jsonschema import Draft202012Validator
ROOT=pathlib.Path("/routeqa")
def main():
    gateway=pathlib.Path("/opt/marketing/gateway.py").read_text()
    replacements={
        '["/opt/agent/packages/mcp/dist/cli.js", "serve"]':'["/routeqa/agent.mjs"]',
        '["-B", "/opt/marketing/ads_entry.py"], "/opt/ads:/opt/ads-deps"':'["-B", "/routeqa/ads.py"], "/routeqa:/opt/ads:/opt/ads-deps"',
        '["-B", "-m", "google_ecommerce_mcp"], "/opt/ecommerce-deps"':'["-B", "/routeqa/shop.py"], "/routeqa:/opt/ecommerce-deps"',
    }
    for old,new in replacements.items():
        assert gateway.count(old)==1
        gateway=gateway.replace(old,new)
    pathlib.Path("/tmp/qa_gateway.py").write_text(gateway)
    journal=pathlib.Path("/tmp/route-broker.jsonl")
    with tempfile.TemporaryFile() as blog,tempfile.TemporaryFile() as glog:
        broker=subprocess.Popen(["python","-B","/routeqa/broker.py"],stdout=blog,stderr=blog,env={"HOME":"/tmp","PATH":"/usr/local/bin:/usr/bin:/bin","PYTHONPATH":"/routeqa:/sandbox:/opt/ads-deps:/opt/marketing"})
        p=None
        try:
            for _ in range(100):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:18291/health",timeout=1) as r:
                        assert json.load(r)["status"]=="ready"
                    break
                except OSError:
                    if broker.poll() is not None:
                        blog.seek(0);raise RuntimeError(blog.read().decode()[-2000:])
                    time.sleep(.1)
            else:raise TimeoutError("fixture broker")
            p=subprocess.Popen(["python","-B","/tmp/qa_gateway.py"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=glog,bufsize=0,env={"HOME":"/tmp","PATH":"/usr/local/bin:/usr/bin:/bin","PYTHONPATH":"/opt/ecommerce-deps:/opt/marketing"})
            i=0
            def call(method,args,notification=False):
                nonlocal i
                q={"jsonrpc":"2.0","method":method,"params":args}
                if not notification:i+=1;q["id"]=i
                p.stdin.write((json.dumps(q)+"\n").encode())
                if notification:return
                deadline=time.monotonic()+60
                while time.monotonic()<deadline:
                    if not select.select([p.stdout],[],[],max(0,deadline-time.monotonic()))[0]:break
                    line=p.stdout.readline()
                    if not line:raise RuntimeError("MCP exited")
                    o=json.loads(line)
                    if o.get("id")==i:return o
                raise TimeoutError(method)
            call("initialize",{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"route-fixture-qa","version":"1"}})
            call("notifications/initialized",{},True)
            tools=call("tools/list",{})["result"]["tools"]
            assert len(tools)==99 and len({t["name"] for t in tools})==99
            def logs():
                return [json.loads(x) for x in journal.read_text().splitlines()] if journal.exists() else []
            cases={"use_account":{"alias":"qa"},"run_gaql_query":{"query":"SELECT campaign.id, metrics.clicks FROM campaign LIMIT 1"},
                   "ga4_custom_report":{"dimensions":["date"],"metrics":["sessions"]},
                   "ga4_custom_dimensions":{"action":"list"},"gtm_builtin_variables":{"action":"list"},
                   "gtm_list":{"entity":"tags"},"gtm_get":{"entity":"tags","id":"1"},
                   "gtm_live_check":{"expect":["G-QAFIXTURE"]},"gsc_index_status":{"url":"https://example.com/"},
                   "shop_gsc_inspect_url":{"url":"https://example.com/"},"shop_indexing_status":{"url":"https://example.com/job"},
                   "shop_pagespeed":{"url":"https://example.com/"},"google_request_plan":{"operation":"catalog"}}
            synthetic={"customer_id":"1234567890","campaign_id":"123","ad_group_id":"123","adgroup_id":"123","shared_set_id":"123","property_id":"123456789",
                        "page_url":"https://example.com/qa","site_url":"https://example.com/","account_id":"123","container_id":"456","workspace_id":"1",
                        "client_id":"qa"}
            local={"guide","use_account","account_profile","changes_list","google_request_plan"}
            results=[]
            # use_account first; then each exposed route once, with fixture data.
            for tool in sorted(tools,key=lambda t:(t["name"]!="use_account",t["name"])):
                n=tool["name"];schema=tool["inputSchema"];props=schema.get("properties",{})
                args=dict(cases.get(n,{}))
                for key in schema.get("required",[]):
                    if key not in args and key in synthetic:args[key]=synthetic[key]
                for key in ("customer_id","property_id","site_url","page_url","client_id"):
                    if key in props and key not in args:args[key]=synthetic[key]
                if n.startswith("ads_gtm_"):args.update(account_id="123",container_id="456",workspace_id="1")
                if n.startswith("shop_") and "account_id" in props:args["account_id"]="123456789"
                if "format" in props:args["format"]="json"
                before=len(logs())
                try:
                    Draft202012Validator(schema).validate(args)
                    r=call("tools/call",{"name":n,"arguments":args})
                    payload=r.get("result",{})
                    text="\n".join(x.get("text","") for x in payload.get("content",[]) if x.get("type")=="text")
                    try:v=json.loads(text)
                    except ValueError:v=text
                    recs=logs()[before:]
                    assert not r.get("error") and not payload.get("isError"),text[:450] or str(r.get("error"))
                    assert not text.startswith("ERROR:"),text[:450]
                    assert not isinstance(v,dict) or not (v.get("error") or v.get("partial")),text[:450]
                    assert text.strip() and text not in ("[]","{}","No data found."),"empty response"
                    assert all(x["status"]==200 for x in recs),"fixture rejected: "+str([x for x in recs if x["status"]!=200])[:450]
                    if n not in local:
                        assert recs,"no synthetic provider request observed"
                        assert not (isinstance(v,list) and not v),"empty list"
                    # Strong, specific numeric and diagnostic assertions for critical routes.
                    if n=="ads_google_ads_video_performance":assert v["video_campaigns"][0]["video_views"]==25 and v["video_campaigns"][0]["avg_cpv"]==.5,v
                    if n=="ads_google_ads_experiments":assert v["experiments"][0]["traffic_split_pct"]==60 and len(v["experiments"][0]["arms"])==2,v
                    if n=="ads_google_ads_change_history":assert len(v["changes"])==1 and v["changes"][0]["operation"],v
                    if n=="ads_google_ads_budget_pacing":assert v["campaigns"][0]["daily_budget"]==10 and v["campaigns"][0]["spent_today"]==5 and v["campaigns"][0]["pacing_pct"]=="50.0%",v
                    if n=="shop_merchant_products":assert v["products"][0]["offer_id"]=="qa-sku" and v["products"][0]["price"]["amount"]=="20" and v["products"][0]["issues"]==1,v
                    if n=="shop_ga4_compare":assert v["totals"]["sessions"]["current"]==100 and v["totals"]["sessions"]["previous"]==50 and v["totals"]["sessions"]["change_pct"]==100,v
                    if n=="shop_ga4_key_event_audit":assert any(x["event_name"]=="page_view" and "engagement_event_marked_key" in x["flags"] for x in v["key_events"]),v
                    if n=="gsc_top_queries":assert v[0]["query"]=="qa taxi" and v[0]["ctr"]==5,v
                    if n=="get_account_summary":assert v[0]["metrics"]["cost"]==5 and int(v[0]["metrics"]["clicks"])==10
                    if n=="shop_pagespeed":assert v.get("performance")==92 and v.get("seo")==99,v
                    if n=="gtm_live_check":assert v["missing"]==[] and "G-QAFIXTURE" in v["found"],v
                    if n=="account_profile":assert v["alias"]=="qa" and v["writes"] is False,v
                    if n=="setup_doctor":assert "not readable" not in text.lower() and "failed" not in text.lower(),text[:400]
                    results.append({"name":n,"status":"PASS_LOCAL" if n in local else "PASS_FIXTURE","requests":len(recs)})
                    print("PASS",n,len(recs),flush=True)
                except Exception as e:
                    recs=logs()[before:]
                    results.append({"name":n,"status":"FAIL","requests":len(recs),"reason":str(e)[:600],"fixture_errors":[x for x in recs if x["status"]!=200]})
                    print("FAIL",n,str(e)[:420],flush=True)
            # Check forbidden actions with the fixture transport present, plus wrong client/account.
            negatives=[]
            for n,args in [("gtm_publish",{}),("ga4_set_key_event",{}),("ads_google_ads_create_campaign",{}),
                           ("get_account_summary",{"account":"not-qa"}),("shop_merchant_products",{"client_id":"not-qa"}),("ads_google_ads_daily_trend",{"customer_id":"9999999999"})]:
                before=len(logs());r=call("tools/call",{"name":n,"arguments":args})
                ok=bool(r.get("error") or r.get("result",{}).get("isError")) and len(logs())==before
                negatives.append({"name":n,"passed":ok})
            for n,args in [("ga4_custom_dimensions",{"action":"create","parameterName":"qa_new","displayName":"QA New","confirm":True}),("gtm_builtin_variables",{"action":"enable","types":["clickUrl"],"confirm":True})]:
                before=len(logs());r=call("tools/call",{"name":n,"arguments":args})
                text=json.dumps(r.get("result",{}))
                ok="REFUSED:" in text and "read-only" in text and all(x["method"]=="GET" for x in logs()[before:])
                negatives.append({"name":n+":mixed_read_write_refusal","passed":ok})
            summary={"results":results,"negative":negatives,"catalog":99,"pass":sum(x["status"]!="FAIL" for x in results),"fixture_pass":sum(x["status"]=="PASS_FIXTURE" for x in results),"local_pass":sum(x["status"]=="PASS_LOCAL" for x in results),"fail":sum(x["status"]=="FAIL" for x in results),"provider_calls":0,"fixture_requests":len(logs())}
            print("ROUTE_QA_SUMMARY",json.dumps(summary),flush=True)
            if summary["fail"] or not all(x["passed"] for x in negatives):raise SystemExit(1)
        finally:
            if p:
                p.stdin.close()
                try:p.wait(timeout=10)
                except subprocess.TimeoutExpired:pass
                if p.poll() not in (0,None):
                    glog.seek(0);print("GATEWAY_LOG",glog.read().decode(errors="replace")[-1500:])
            try:broker.terminate();broker.wait(timeout=3)
            except (PermissionError,subprocess.TimeoutExpired):pass
if __name__=="__main__":main()
