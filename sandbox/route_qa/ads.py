"""Synthetic SDK adapter for the original MCP Ads server, not production."""
import asyncio,json,sys
import httplib2
from googleapiclient.discovery import build
from google.protobuf import json_format
from google.ads.googleads.v26.services.types.google_ads_service import GoogleAdsRow
from tools import google_ads,google_ads_advanced,google_ads_conversions,google_ads_management,google_ads_negatives,ga4,gsc,gtm
from mcp_instance import mcp
from client import data,request

CID="1234567890"
class Service:
    def search(self,*,customer_id,query):
        if customer_id!=CID:raise ValueError("QA_ACCOUNT_REFUSED")
        out=data("POST","https://googleads.googleapis.com/qa/search",{"customer_id":CID,"query":query})
        return [GoogleAdsRow(json_format.ParseDict(row,GoogleAdsRow.pb()(),ignore_unknown_fields=False)) for row in out["results"]]
class Client:
    def get_service(self,name):
        if name!="GoogleAdsService":raise ValueError("QA_SERVICE_REFUSED")
        return Service()
def get_client(customer_id="",login_customer_id=""):
    if str(customer_id)!=CID:raise ValueError("QA_ACCOUNT_REFUSED")
    return Client(),CID
google_ads._get_client=get_client
# These modules import helper references; all actual report handlers are unchanged.
for module in (google_ads_advanced,google_ads_conversions,google_ads_management,google_ads_negatives):module._get_client=get_client
class FixtureHttp:
    def request(self,uri,method="GET",body=None,headers=None,**kwargs):
        if isinstance(body,bytes):body=body.decode()
        status,raw=request(method,uri,json.loads(body) if body else None)
        return httplib2.Response({"status":str(status),"content-type":"application/json"}),raw
def svc(name,version):
    return build(name,version,http=FixtureHttp(),cache_discovery=False,static_discovery=True)
ga4._data_svc=lambda:svc("analyticsdata","v1beta")
ga4._admin_svc=lambda:svc("analyticsadmin","v1beta")
ga4._admin_alpha_svc=lambda:svc("analyticsadmin","v1alpha")
gsc._svc=lambda:svc("searchconsole","v1")
gtm._svc=lambda:svc("tagmanager","v2")
asyncio.run(mcp.run_stdio_async())
