"""Fetch public API definitions only; never account data. Build-time command."""
import concurrent.futures, hashlib, json, pathlib, urllib.request
APIS={
"gsc":"https://www.googleapis.com/discovery/v1/apis/searchconsole/v1/rest",
"ga4admin":"https://analyticsadmin.googleapis.com/$discovery/rest?version=v1beta",
"ga4admin_alpha":"https://analyticsadmin.googleapis.com/$discovery/rest?version=v1alpha",
"pagespeed":"https://www.googleapis.com/discovery/v1/apis/pagespeedonline/v5/rest",
"crux":"https://chromeuxreport.googleapis.com/$discovery/rest?version=v1",
"youtube":"https://www.googleapis.com/discovery/v1/apis/youtube/v3/rest",
"youtubeanalytics":"https://youtubeanalytics.googleapis.com/$discovery/rest?version=v2",
"gbp":"https://mybusinessbusinessinformation.googleapis.com/$discovery/rest?version=v1",
"gbp_performance":"https://businessprofileperformance.googleapis.com/$discovery/rest?version=v1",
"gbp_actions":"https://mybusinessplaceactions.googleapis.com/$discovery/rest?version=v1",
"merchant_products":"https://merchantapi.googleapis.com/$discovery/rest?version=products_v1",
"merchant_reports":"https://merchantapi.googleapis.com/$discovery/rest?version=reports_v1",
"merchant_accounts":"https://merchantapi.googleapis.com/$discovery/rest?version=accounts_v1",
"merchant_datasources":"https://merchantapi.googleapis.com/$discovery/rest?version=datasources_v1",
"gtm":"https://www.googleapis.com/discovery/v1/apis/tagmanager/v2/rest",
}
def get(item):
    key,url=item
    with urllib.request.urlopen(url,timeout=20) as response:
        raw=response.read(8*1024*1024)
    obj=json.loads(raw)
    assert isinstance(obj.get("schemas"),dict) and obj.get("resources")
    return key,obj,{"source":url,"sha256":hashlib.sha256(raw).hexdigest(),"revision":obj["revision"]}
def main():
    target=pathlib.Path(__file__).resolve().parent/"discovery"
    target.mkdir(exist_ok=False)
    manifest={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for key,obj,meta in pool.map(get,APIS.items()):
            (target/(key+".json")).write_text(json.dumps(obj,separators=(",",":")))
            manifest[key]=meta
            print("DISCOVERY",key,meta["revision"])
    (target/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
if __name__=="__main__":main()
