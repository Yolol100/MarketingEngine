"""Isolated local synthetic browser check; never navigates to a website."""
from .core import Blocked
from .measurement import CASES, review

# The controlled page deliberately simulates a dataLayer-like event queue.
# No Google tag, production CMP, real form, CRM, cookie or network endpoint.
HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; connect-src 'none'; form-action 'none'; base-uri 'none'">
<title>Marketing measurement synthetic fixture</title></head><body>
<button id="reject">Reject</button><button id="accept">Accept</button>
<button id="revoke">Revoke</button><button id="lead-error">Error</button>
<button id="lead-success">Success</button><button id="lead-retry">Retry</button>
<button id="phone-click">Phone</button><button id="whatsapp-click">WhatsApp</button>
<button id="purchase">Purchase</button><button id="purchase-retry">Purchase retry</button>
<script>
const signals=['ad_storage','analytics_storage','ad_user_data','ad_personalization'];
const rows={}; let consent=Object.fromEntries(signals.map(s=>[s,'denied']));
const seen=new Set(); const queue=[];
window.dataLayer=queue;
function snapshot(name, fields={}) {
  rows[name]={consent:{...consent}, tag_requests:0, storage_writes:0,
    primary_leads:0, phone_clicks:0, whatsapp_clicks:0, purchases:0,
    pii_detected:false, ...fields};
}
function choice(value){consent=Object.fromEntries(signals.map(s=>[s,value]));
  queue.push(['consent','update',{...consent}]);}
function eventOnce(key,event){
  if(seen.has(key)||consent.analytics_storage!=='granted')return 0;
  seen.add(key);queue.push({event});return 1;
}
queue.push(['consent','default',{...consent}]);
snapshot('initial',{consent_before_tags:queue[0][1]==='default'});
const bind=(id,fn)=>document.getElementById(id).addEventListener('click',fn);
bind('reject',()=>{choice('denied');snapshot('reject');});
bind('accept',()=>{choice('granted');snapshot('accept');});
bind('revoke',()=>{choice('denied');snapshot('revoke');});
bind('lead-error',()=>snapshot('lead_error'));
bind('lead-success',()=>snapshot('lead_success',{primary_leads:eventOnce('fixture-lead','generate_lead')}));
bind('lead-retry',()=>snapshot('lead_retry',{primary_leads:eventOnce('fixture-lead','generate_lead')}));
bind('phone-click',()=>{queue.push({event:'phone_click'});snapshot('phone_click',{phone_clicks:1});});
bind('whatsapp-click',()=>{queue.push({event:'whatsapp_click'});snapshot('whatsapp_click',{whatsapp_clicks:1});});
bind('purchase',()=>snapshot('purchase',{purchases:eventOnce('fixture-order','purchase')}));
bind('purchase-retry',()=>snapshot('purchase_retry',{purchases:eventOnce('fixture-order','purchase')}));
window.fixtureTrace=()=>({schema_version:1,mode:'basic',cases:rows});
</script></body></html>"""


def run_fixture():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise Blocked("PLAYWRIGHT_NOT_INSTALLED") from None
    blocked_requests = []
    page_requests = []
    try:
        with sync_playwright() as pw:
            # Fresh ephemeral context, never attach to an existing user session.
            # Installed Chrome only; no browser download or profile access here.
            browser = pw.chromium.launch(channel="chrome", headless=True,
                                         chromium_sandbox=True,
                                         args=["--disable-background-networking",
                                               "--host-resolver-rules=MAP * ~NOTFOUND"])
            try:
                context = browser.new_context(offline=True, service_workers="block")
                try:
                    def deny(route):
                        blocked_requests.append(True)
                        route.abort()
                    context.on("request", lambda request: page_requests.append(True))
                    context.route("**/*", deny)
                    page = context.new_page()
                    page.set_default_timeout(5000)
                    page.set_content(HTML, wait_until="load", timeout=5000)
                    for button in ("reject", "accept", "lead-error", "lead-success", "lead-retry",
                                   "phone-click", "whatsapp-click", "purchase", "purchase-retry", "revoke"):
                        page.locator("#" + button).click()
                    trace = page.evaluate("window.fixtureTrace()")
                finally:
                    context.close()
            finally:
                browser.close()
    except Exception:
        raise Blocked("ISOLATED_BROWSER_FIXTURE_FAILED") from None
    if (blocked_requests or page_requests or not isinstance(trace, dict)
            or trace.get("mode") != "basic" or not isinstance(trace.get("cases"), dict)
            or set(trace["cases"]) != set(CASES)):
        raise Blocked("BROWSER_FIXTURE_BOUNDARY_FAILED")
    result = review(trace)
    result["status"] = "SYNTHETIC_BROWSER_ONLY"
    result["source_verified"] = True  # local controlled fixture, not real website provenance
    result["fixture_pass"] = not (result["counts"]["MISMATCH"] or result["counts"]["NOT_RUN"])
    # Playwright observes context/page requests, not all browser-process egress.
    result["page_requests_observed"] = len(page_requests)
    result["routed_requests_observed"] = len(blocked_requests)
    result["browser_process_egress_verified"] = False
    return result
