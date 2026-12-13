"""Use original ecommerce read policies and client bindings with synthetic tokens."""
import os,json,pathlib,requests
from client import local_url
root=pathlib.Path(os.environ["HOME"])
registry=root/"qa-clients.json"
registry.write_text(json.dumps({"version":1,"clients":{"qa":{"label":"QA fixture","sandbox":True,
  "accounts":{"ga4":{"property_id":"123456789"},"gsc":{"site_url":"https://example.com/"},
    "merchant":{"account_id":"123456789"},"gtm":{"account_id":"123","container_id":"456","public_id":"GTM-QAFIXTURE"}}}}}))
os.environ["GEM_CLIENTS_FILE"]=str(registry)
os.environ["GEM_STATE_DIR"]=str(root/"state")
os.environ["GEM_LANG"]="en"
from google_ecommerce_mcp import server,google_write
def headers(self):
    if getattr(self,"write",False):raise RuntimeError("QA_WRITE_TOKEN_REFUSED")
    return {"Authorization":"Bearer synthetic-qa-only","Content-Type":"application/json"}
server.ClientTokens.headers=headers
server.TokenProvider.headers=headers
google_write.GoogleTokens.headers=headers
orig=requests.sessions.Session.request
def send(self,method,url,**kwargs):
    # All existing read allow-list checks occur before this transport.
    kwargs["allow_redirects"]=False
    kwargs["timeout"]=5
    return orig(self,method,local_url(url),**kwargs)
requests.sessions.Session.request=send
server.mcp.run(transport="stdio")
