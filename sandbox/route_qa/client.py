"""Test transport used only by sandbox route adapters."""
import json,urllib.request,urllib.error
from urllib.parse import urlsplit,urlencode
BASE="http://127.0.0.1:18291/fixture/"
def local_url(url,params=None):
    u=urlsplit(url)
    assert u.scheme=="https" and u.hostname and not u.username and not u.password and not u.port
    assert u.hostname.endswith(".googleapis.com") or u.hostname in ("www.googleapis.com","www.googletagmanager.com")
    q=u.query
    if params:
        x=urlencode(params,doseq=True);q=q+"&"+x if q else x
    return BASE+u.hostname+u.path+("?"+q if q else "")
def request(method,url,body=None,params=None):
    req=urllib.request.Request(local_url(url,params),data=json.dumps(body).encode() if body is not None else None,headers={"Content-Type":"application/json"},method=method)
    try:
        with urllib.request.urlopen(req,timeout=5) as r:return r.status,r.read()
    except urllib.error.HTTPError as e:return e.code,e.read()
def data(method,url,body=None,params=None):
    status,raw=request(method,url,body,params)
    obj=json.loads(raw)
    if status!=200:raise RuntimeError(obj["error"]["message"])
    return obj
