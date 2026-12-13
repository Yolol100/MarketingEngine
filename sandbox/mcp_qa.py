"""Prove the live development MCP emits exactly the plans exercised by both emulators."""
import json,os,select,subprocess,tempfile,time
from fixtures import all_arguments,all_plans
from pathlib import Path

def main():
    with tempfile.TemporaryFile() as log:
        p=subprocess.Popen(["python","-B","/opt/marketing/gateway.py"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,bufsize=0,
           env={"HOME":"/tmp","PATH":"/usr/local/bin:/usr/bin:/bin","PYTHONPATH":"/opt/ecommerce-deps","PYTHONDONTWRITEBYTECODE":"1"})
        request_id=0
        def call(method,args,notify=False):
            nonlocal request_id
            q={"jsonrpc":"2.0","method":method,"params":args}
            if not notify:
                request_id+=1;q["id"]=request_id
            p.stdin.write((json.dumps(q)+"\n").encode())
            if notify:return None
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                if not select.select([p.stdout],[],[],max(0,deadline-time.monotonic()))[0]:break
                line=p.stdout.readline()
                if not line:raise RuntimeError("MCP exited")
                r=json.loads(line)
                if r.get("id")==request_id:return r
            raise TimeoutError(method)
        try:
            init=call("initialize",{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"google-sandbox-qa","version":"0.1"}})
            assert init["result"]["serverInfo"]["name"]=="webactueel-marketing-engine"
            call("notifications/initialized",{},True)
            tools=call("tools/list",{})["result"]["tools"]
            names={x["name"] for x in tools}
            assert len(names)==len(tools)==99
            assert "google_request_plan" in names and "ads_google_ads_create_campaign" not in names
            expected=all_plans()
            for op,args in all_arguments().items():
                r=call("tools/call",{"name":"google_request_plan","arguments":args})["result"]
                assert not r.get("isError"),(op,r)
                payload=json.loads(r["content"][0]["text"])
                assert payload["request_template"]==expected[op],op
                assert payload["provider_access"]=="NOT_RUN"
                assert not payload["live_read_allowed"] and not payload["live_write_allowed"]
            # The simulator cannot be used to request arbitrary endpoints or write routes.
            for args in ({"operation":"ads.create_campaign","target":"1234567890"},{"operation":"gsc.ai_search","target":"sc-domain:example.com","start":"2026-11-01","end":"2026-11-30","parameters":{"dimensions":["query"]}}):
                r=call("tools/call",{"name":"google_request_plan","arguments":args})
                assert r.get("error") or r.get("result",{}).get("isError")
            print("MCP_PLAN_SUMMARY",json.dumps({"mcp_catalog":99,"exact_plan_matches":len(expected),"negative_pass":2,"provider_calls":0}),flush=True)
        finally:
            p.stdin.close()
            try:p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:p.terminate();p.wait(timeout=5)
                except (PermissionError,subprocess.TimeoutExpired):
                    print("MCP_CLEANUP_BY_CONTAINER_EXIT",flush=True)
            if p.poll() not in (0,None):log.seek(0);print(log.read()[-1600:].decode(errors="replace"))
if __name__=="__main__":main()
