import assert from "node:assert/strict";
import {createServer} from "@crvouga/mockingbird-service-google-ads/server";
import {DEFAULT_CUSTOMER,DEFAULT_PROPERTY,DEFAULT_TOKEN,DEFAULT_MEASUREMENT,DEFAULT_API_SECRET,DEFAULT_ADMIN_KEY,DEFAULT_BUDGETS,DEFAULT_CAMPAIGNS,DEFAULT_ACTIONS} from "@crvouga/mockingbird-service-google-ads";

const server=await createServer({host:"127.0.0.1",port:0,settings:{reportingLagMs:0}});
const url=new URL(server.url);
assert.equal(url.hostname,"127.0.0.1");
const results=[];
const ads="/v25/customers/"+DEFAULT_CUSTOMER;
const ga="/v1beta/properties/"+DEFAULT_PROPERTY;
async function req(path,body,expected=200,token=DEFAULT_TOKEN){
 assert(path.startsWith("/")&&!path.startsWith("//"));
 const resp=await fetch(url.origin+path,{method:body===undefined?"GET":"POST",headers:{"content-type":"application/json","authorization":"Bearer "+token,"x-mockingbird-admin-key":DEFAULT_ADMIN_KEY},body:body===undefined?undefined:JSON.stringify(body),redirect:"error",signal:AbortSignal.timeout(5000)});
 const text=await resp.text();
 assert.equal(resp.status,expected,path+" "+text.slice(0,700));
 return text?JSON.parse(text):null;
}
const record=n=>{results.push(n);console.log("MOCKINGBIRD_PASS",n)};
try {
 const query="SELECT campaign.id, campaign.name, metrics.clicks FROM campaign";
 const report=await req(ads+"/googleAds:search",{query});
 assert(report.results.length>0); record("ads_v25_search");
 const stream=await req(ads+"/googleAds:searchStream",{query});
 assert(Array.isArray(stream)&&stream.some(x=>x.results?.length>0));record("ads_v25_search_stream");
 const budget=DEFAULT_BUDGETS.find(x=>x.customerId===DEFAULT_CUSTOMER&&x.amountMicros&&x.status!=="REMOVED");
 assert(budget);
 const resourceName="customers/"+DEFAULT_CUSTOMER+"/campaignBudgets/"+budget.id;
 const budgetQuery="SELECT campaign_budget.resource_name, campaign_budget.amount_micros FROM campaign_budget";
 async function readBudget(){const a=await req(ads+"/googleAds:search",{query:budgetQuery});return a.results.find(x=>x.campaignBudget?.resourceName===resourceName)?.campaignBudget?.amountMicros}
 const before=await readBudget();assert(before);
 const next=String(BigInt(before)+1000000n);
 const operation=amount=>({update:{resourceName,amountMicros:amount},updateMask:"amountMicros"});
 await req(ads+"/campaignBudgets:mutate",{operations:[operation(next)],validateOnly:true});
 assert.equal(await readBudget(),before);record("budget_validate_only_no_write");
 await req(ads+"/campaignBudgets:mutate",{operations:[operation(next)]});
 assert.equal(await readBudget(),next);record("budget_write_readback");
 await req(ads+"/campaignBudgets:mutate",{operations:[operation(before)]});
 assert.equal(await readBudget(),before);record("budget_restore_readback");
 const action=DEFAULT_ACTIONS.find(x=>x.customerId===DEFAULT_CUSTOMER&&x.status==="ENABLED"&&x.type==="UPLOAD_CLICKS") || DEFAULT_ACTIONS.find(x=>x.customerId===DEFAULT_CUSTOMER&&x.status==="ENABLED");
 assert(action);
 const conv={gclid:"fixture-gclid-qa-001",conversionAction:"customers/"+DEFAULT_CUSTOMER+"/conversionActions/"+action.id,conversionDateTime:"2026-01-02 12:00:00+00:00",conversionValue:20,currencyCode:"EUR",orderId:"qa-order-001"};
 // Set a deterministic emulator clock so conversion dates are not wall-clock dependent.
 await req("/__admin/clock",{set:"2026-01-02T13:00:00Z"});
 const uploaded=await req(ads+":uploadClickConversions",{conversions:[conv],partialFailure:true});
 assert(!uploaded.partialFailureError&&uploaded.results?.length===1,JSON.stringify(uploaded));
 record("conversion_upload");
 const duplicate=await req(ads+":uploadClickConversions",{conversions:[conv],partialFailure:true});
 assert(duplicate.partialFailureError,JSON.stringify(duplicate));record("duplicate_conversion_rejected");
 const mp="?measurement_id="+encodeURIComponent(DEFAULT_MEASUREMENT)+"&api_secret="+encodeURIComponent(DEFAULT_API_SECRET);
 const event={client_id:"qa-client.1",events:[{name:"qa_purchase",params:{value:20,currency:"EUR",engagement_time_msec:100}}]};
 const validate=await req("/debug/mp/collect"+mp,event);
 assert.equal(validate.validationMessages?.length??0,0);record("ga4_validation");
 await req("/mp/collect"+mp,event,204);record("ga4_collect");
 const body={dateRanges:[{startDate:"2026-01-02",endDate:"2026-01-02"}],dimensions:[{name:"eventName"}],metrics:[{name:"eventCount"}]};
 const data=await req(ga+":runReport",body);
 assert(data.rows?.some(r=>r.dimensionValues[0].value==="qa_purchase"&&Number(r.metricValues[0].value)>=1),JSON.stringify(data));
 record("ga4_event_report");
 const batch=await req(ga+":batchRunReports",{requests:[body,body]});
 assert.equal(batch.reports.length,2);record("ga4_batch_report");
 const denied=await req(ads+"/googleAds:search",{query},401,"invalid-qa-token");
 assert(denied.error);record("invalid_auth_rejected");
 const bad=await req(ads+"/googleAds:search",{query:"SELECT not_a_real_field FROM campaign"},400);
 assert(bad.error);record("invalid_gaql_rejected");
 console.log("MOCKINGBIRD_STATEFUL_SUMMARY",JSON.stringify({passed:results.length,tests:results,provider_calls:0}));
} finally {await server.close();}
