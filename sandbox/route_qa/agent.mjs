import {createRequire} from "node:module";
import {AccountStore} from "/opt/agent/packages/mcp/dist/core/context.js";
import {registerAll} from "/opt/agent/packages/mcp/dist/server.js";
const require=createRequire("/opt/agent/packages/mcp/package.json");
const {McpServer}=require("@modelcontextprotocol/sdk/server/mcp.js");
const {StdioServerTransport}=require("@modelcontextprotocol/sdk/server/stdio.js");
const {GoogleAdsApi}=require("google-ads-api");
const {google}=require("googleapis");
const CID="1234567890", PID="123456789", SITE="https://example.com/";
const realFetch=globalThis.fetch;
async function send(method,url,body,params){
 const u=new URL(url);
 if(u.protocol!=="https:"||u.username||u.password||u.port||!(u.hostname.endsWith(".googleapis.com")||u.hostname==="www.googletagmanager.com"))throw Error("QA_HOST_REFUSED");
 if(params)for(const [k,v] of Object.entries(params)){if(v!==undefined&&v!==null)for(const item of Array.isArray(v)?v:[v])u.searchParams.append(k,String(item));}
 const r=await realFetch("http://127.0.0.1:18291/fixture/"+u.hostname+u.pathname+u.search,{method,headers:{"content-type":"application/json"},body:body===undefined||body===null?undefined:JSON.stringify(body),redirect:"error",signal:AbortSignal.timeout(5000)});
 const data=await r.json();if(!r.ok)throw Object.assign(new Error(data.error?.message||"QA HTTP failure"),{code:r.status});return data;
}
const ads={
 query:async query=>(await send("POST","https://googleads.googleapis.com/qa/search",{customer_id:CID,query})).snake_rows,
 keywordPlanIdeas:{generateKeywordIdeas:async body=>send("POST","https://googleads.googleapis.com/qa/keywordIdeas",body)}
};
GoogleAdsApi.prototype.Customer=function(p){if(p.customer_id!==CID)throw Error("QA_ACCOUNT_REFUSED");return ads};
GoogleAdsApi.prototype.listAccessibleCustomers=async()=>({resource_names:["customers/"+CID]});
const auth=new google.auth.OAuth2("fixture-id","fixture-secret");
auth.request=async opts=>({data:await send(opts.method||"GET",String(opts.url),opts.data,opts.params),status:200,statusText:"OK",headers:new Headers(),config:opts});
const store=new AccountStore({config:{default:"qa",accounts:{qa:{customerId:CID,currency:"EUR",timezone:"Europe/Amsterdam",writes:false,ga4PropertyId:PID,gscSiteUrl:SITE,gtmContainerId:"GTM-QAFIXTURE"}}},credentials:{clientId:"fixture-id",clientSecret:"fixture-secret",refreshToken:"fixture-no-real-token"},makeCustomer:()=>ads});
store.oauth=()=>auth;store.trackingAuth=()=>auth;
store.ga4Data=()=>({
 runReport:async b=>[await send("POST","https://analyticsdata.googleapis.com/v1beta/properties/"+PID+":runReport",b)],
 runRealtimeReport:async b=>[await send("POST","https://analyticsdata.googleapis.com/v1beta/properties/"+PID+":runRealtimeReport",b)],
 getMetadata:async b=>[await send("GET","https://analyticsdata.googleapis.com/v1beta/"+b.name)]
});
globalThis.fetch=async (url,opts)=>{if(new URL(url).hostname!=="www.googletagmanager.com")throw Error("QA_FETCH_REFUSED");const d=await send("GET",String(url));return new Response(d.script,{status:200})};
const server=new McpServer({name:"synthetic-primary",version:"0.1.0"});
registerAll(server,store,{writes:false});
await server.connect(new StdioServerTransport());
