"""Compile selected public Google Discovery contracts into compact, offline test schemas.
Source revisions and original document hashes are retained in contracts.json.
No OAuth, live accounts, or API calls.
"""
import json,re
from pathlib import Path

SELECTION={
"gsc":["webmasters.searchanalytics.query","webmasters.sitemaps.list","searchconsole.urlInspection.index.inspect"],
"ga4admin":["analyticsadmin.properties."+x for x in ("getDataRetentionSettings","customMetrics.list","googleAdsLinks.list","keyEvents.list","dataStreams.list","customDimensions.list")],
"ga4admin_alpha":["analyticsadmin.properties."+x for x in ("getAttributionSettings","bigQueryLinks.list","dataStreams.getEnhancedMeasurementSettings","dataStreams.eventCreateRules.list","dataStreams.eventEditRules.list")],
"pagespeed":["pagespeedonline.pagespeedapi.runpagespeed"],
"crux":["chromeuxreport.records.queryRecord","chromeuxreport.records.queryHistoryRecord"],
"youtube":["youtube.channels.list"],
"youtubeanalytics":["youtubeAnalytics.reports.query"],
"gbp":["mybusinessbusinessinformation.locations.get"],
"gbp_performance":["businessprofileperformance.locations.fetchMultiDailyMetricsTimeSeries","businessprofileperformance.locations.searchkeywords.impressions.monthly.list"],
"gbp_actions":["mybusinessplaceactions.locations.placeActionLinks.list"],
"merchant_products":["merchantapi.accounts.products.list"],
"merchant_reports":["merchantapi.accounts.reports.search"],
"merchant_accounts":["merchantapi.accounts.shippingSettings.getShippingSettings","merchantapi.accounts.onlineReturnPolicies.list"],
"merchant_datasources":["merchantapi.accounts.dataSources.list"],
"gtm":["tagmanager.accounts.list","tagmanager.accounts.containers.list","tagmanager.accounts.containers.workspaces.list",
"tagmanager.accounts.containers.workspaces.tags.list","tagmanager.accounts.containers.workspaces.triggers.list","tagmanager.accounts.containers.workspaces.variables.list"],
}
ALIASES={"gsc":["www.googleapis.com"],"pagespeed":["www.googleapis.com"],"youtube":["www.googleapis.com"]}
# Google explicitly documents these snake-case nested query examples:
# https://developers.google.com/my-business/reference/performance/rest/v1/locations/fetchMultiDailyMetricsTimeSeries
# https://developers.google.com/my-business/reference/performance/rest/v1/locations.searchkeywords.impressions.monthly/list
QUERY_ALIASES={k.replace("startDate","start_date").replace("endDate","end_date").replace("startMonth","start_month").replace("endMonth","end_month"):k
               for k in ["dailyRange."+edge+"."+p for edge in ("startDate","endDate") for p in ("year","month","day")]+["monthlyRange."+edge+"."+p for edge in ("startMonth","endMonth") for p in ("year","month")]}
def methods(resources):
    for r in resources.values():
        yield from r.get("methods",{}).values()
        yield from methods(r.get("resources",{}))
def compile_contracts(root):
    manifest=json.loads((root/"manifest.json").read_text())
    out={"sources":manifest,"methods":[],"schemas":{}}
    for key,ids in SELECTION.items():
        d=json.loads((root/(key+".json")).read_text())
        table={x["id"]:x for x in methods(d["resources"])}
        def clean(s):
            if "$ref" in s:
                name=key+"_"+s["$ref"]
                if name not in out["schemas"]:
                    out["schemas"][name]={}
                    out["schemas"][name]=clean(d["schemas"][s["$ref"]])
                return {"$ref":"#/definitions/"+name}
            result={k:v for k,v in s.items() if k in ("type","enum","minimum","maximum","pattern","minItems","maxItems","minLength","maxLength")}
            if result.get("type")=="any":result.pop("type")
            for bound in ("minimum","maximum"):
                if bound in result and isinstance(result[bound],str):
                    result[bound]=float(result[bound])
            if "properties" in s:
                result["type"]="object"
                result["properties"]={k:clean(v) for k,v in s["properties"].items()}
                # The official schemas are open-ended in maps, otherwise reject unknown fields.
                result["additionalProperties"]=False
            if "items" in s:result["items"]=clean(s["items"])
            if "additionalProperties" in s:
                a=s["additionalProperties"]
                result["additionalProperties"]=clean(a) if isinstance(a,dict) else bool(a)
            if isinstance(s.get("required"),list):result["required"]=s["required"]
            if key=="pagespeed" and "enum" in result:
                result["enum"]=sorted(set(result["enum"])|{x.lower() for x in result["enum"]})
            if key=="gsc" and "enum" in result:
                # Discovery enum spelling is protobuf upper-case. REST docs also give
                # lower-case names and webMultimodal/generativeAi (documented 2026-12-09).
                normalized={re.sub("_([a-z])",lambda m:m[1].upper(),x.lower()) for x in result["enum"]}
                result["enum"]=sorted(set(result["enum"])|normalized)
                if "GOOGLE_NEWS" in s["enum"]:result["enum"]+=["googleNews"]
                if "WEB" in s["enum"]:result["enum"]+=["webMultimodal"]
                if "GENRATIVE_AI" in s["enum"] or "GENERATIVE_AI" in s["enum"]:result["enum"]+=["generativeAi"]
            return result
        for ident in ids:
            m=table[ident]
            params={}
            for name,p in m.get("parameters",{}).items():
                if p.get("location")!="query":continue
                schema=clean(p)
                if p.get("repeated"):schema={"type":"array","items":schema}
                params[name]={"schema":schema,"required":bool(p.get("required"))}
            if key=="gbp_performance":
                for alias,name in QUERY_ALIASES.items():
                    if name in params:params[alias]={**params[name],"required":False}
                    if name in params:params[name]["required"]=False
            out["methods"].append({"id":ident,"service":key,"hosts":[d["rootUrl"].split("/")[2],*ALIASES.get(key,[])],
                "method":m["httpMethod"],"path":"/"+m["flatPath"].lstrip("/"),"query":params,
                "request":clean(m["request"]) if "request" in m else None,
                "response":clean(m["response"]) if "response" in m else {"type":"object"}})
    # v4 Reviews public REST contract is not in the Discovery catalogue; this small
    # independent hand-authored schema is based on the official method docs.
    out["sources"]["gbp_reviews"]={"source":"https://developers.google.com/my-business/reference/rest/v4/accounts.locations.reviews/list","type":"documented_subset"}
    out["methods"].append({"id":"mybusiness.accounts.locations.reviews.list","service":"gbp_reviews","hosts":["mybusiness.googleapis.com"],
        "method":"GET","path":"/v4/accounts/{accountId}/locations/{locationId}/reviews",
        "query":{"pageSize":{"schema":{"type":"integer","minimum":1,"maximum":50},"required":False},
                 "pageToken":{"schema":{"type":"string"},"required":False},"orderBy":{"schema":{"type":"string"},"required":False}},
        "request":None,"response":{"type":"object","additionalProperties":False,"properties":{
          "reviews":{"type":"array","items":{"type":"object","properties":{"reviewId":{"type":"string"},"starRating":{"type":"string"},"comment":{"type":"string"}},"additionalProperties":False}},
          "averageRating":{"type":"number"},"totalReviewCount":{"type":"integer"},"nextPageToken":{"type":"string"}}}})
    return out
if __name__=="__main__":
    base=Path(__file__).resolve().parent
    out=compile_contracts(base/"discovery")
    (base/"contracts.json").write_text(json.dumps(out,sort_keys=True,indent=2)+"\n")
    print("CONTRACTS_COMPILED",len(out["methods"]),len(out["schemas"]))
