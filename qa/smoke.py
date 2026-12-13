"""Smoke-test the combined local image without credentials or provider network."""
import json
import select
import subprocess
import tempfile
import time
import uuid

def main():
    name = "me-ci-" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen([
            "podman", "run", "--rm", "-i", "--name", name, "--pull=never",
            "--network", "none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--user", "65532:65532",
            "--memory=1536m", "--cpus=2", "--pids-limit=256",
            "--tmpfs", "/tmp:rw,mode=1777,size=128m",
            "localhost/webactueel-marketing-combined:dev",
        ], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        def send(method, params=None, request_id=None):
            message = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                message["params"] = params
            if request_id is not None:
                message["id"] = request_id
            process.stdin.write((json.dumps(message) + "\n").encode())
            process.stdin.flush()
        def receive(request_id):
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if not select.select([process.stdout], [], [], max(0, deadline-time.monotonic()))[0]:
                    break
                line = process.stdout.readline()
                if not line:
                    raise RuntimeError("MCP process exited")
                response = json.loads(line)
                if response.get("id") == request_id:
                    return response
            raise TimeoutError("MCP request timeout")
        try:
            send("initialize", {"protocolVersion":"2025-06-18","capabilities":{},
                 "clientInfo":{"name":"offline-ci","version":"1"}}, 1)
            assert receive(1)["result"]["serverInfo"]["name"] == "webactueel-marketing-engine"
            send("notifications/initialized")
            send("tools/list", {}, 2)
            names = [t["name"] for t in receive(2)["result"]["tools"]]
            assert len(names) == len(set(names)) == 99, names
            assert {"guide", "ads_google_ads_geo_performance",
                    "shop_merchant_product_issues"} <= set(names)
            send("tools/call", {"name":"guide","arguments":{}}, 3)
            guide = receive(3)["result"]
            assert guide.get("content") and not guide.get("isError")
            send("tools/call", {"name":"ads_google_ads_create_campaign","arguments":{}}, 4)
            denied = receive(4)
            assert denied.get("error") or denied.get("result", {}).get("isError")
            for request_id, tool in enumerate(
                    ["ads_google_ads_geo_performance", "shop_merchant_product_issues"], 5):
                send("tools/call", {"name":tool,"arguments":{}}, request_id)
                failure = receive(request_id)
                assert failure.get("result", {}).get("isError") is True, failure
            send("tools/call", {"name":"google_request_plan","arguments":{"operation":"catalog"}}, 7)
            plan_catalog = receive(7)["result"]
            assert not plan_catalog.get("isError"), plan_catalog
            entries = json.loads(plan_catalog["content"][0]["text"])
            assert entries["status"] == "PLAN_ONLY" and entries["provider_access"] == "NOT_RUN"
            assert len(entries["operations"]) == 95
            send("tools/call", {"name":"google_request_plan","arguments":{"operation":"gsc.ai_search","target":"sc-domain:example.com","start":"2026-11-01","end":"2026-11-30"}}, 8)
            ai = json.loads(receive(8)["result"]["content"][0]["text"])
            assert ai["request_template"]["body"]["scope"] == "generativeAi"
            assert ai["live_read_allowed"] is False
            send("tools/call", {"name":"google_request_plan","arguments":{"operation":"gsc.ai_search","target":"sc-domain:example.com","start":"2026-11-01","end":"2026-11-30","parameters":{"dimensions":["query"]}}}, 9)
            assert receive(9)["result"]["isError"] is True
            for request_id, name in enumerate((
                    "ads_google_ads_audience_segments",
                    "ads_google_ads_bid_modifiers",
                    "ads_google_ads_performance_max_asset_groups",
                    "ads_google_ads_ad_schedule_report",
                    "ads_google_ads_experiments",
                    "ads_google_ads_smart_bidding_report",
                    "ads_google_ads_shopping_product_groups",
                    "ads_google_ads_dynamic_search_targets",
                    "ads_google_ads_brand_safety_exclusions",
                    ), 10):
                send("tools/call", {"name":name,"arguments":{"customer_id":"1234567890"}}, request_id)
                response = receive(request_id)["result"]
                assert response.get("isError") is True and "GOOGLE_ADS_AUTH_REQUIRED" in json.dumps(response["content"]), response
            print("GOOGLE_ADS_AUTH_ERRORS_PASS: 9/9 explicit expected errors")
            print("PLAN_ONLY_CATALOG_PASS: 95 operations; new AI scope; invalid query rejected")
            print("COMBINED_MCP_SMOKE_PASS: 99 tools; write and missing-credential calls blocked")
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                subprocess.run(["podman","rm","-f","-t","2",name],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                process.wait(timeout=10)
            log.seek(0)
            print(log.read()[-4000:].decode(errors="replace"))
            if subprocess.run(["podman","container","exists",name]).returncode == 0:
                subprocess.run(["podman","rm","-f",name],check=True)

if __name__ == "__main__":
    main()
