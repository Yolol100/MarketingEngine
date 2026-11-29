"""Bounded local SEO evidence projections; no provider calls."""
from datetime import datetime, timezone
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import urljoin
import math
import re
from .core import Blocked, valid_http_url, bounded_json_loads

CATEGORIES = ('performance', 'accessibility', 'best-practices', 'seo')
METRICS = {'first-contentful-paint': 'millisecond', 'largest-contentful-paint': 'millisecond',
           'speed-index': 'millisecond', 'total-blocking-time': 'millisecond',
           'cumulative-layout-shift': 'unitless'}
SEO_CHECKS = ('is-crawlable', 'http-status-code', 'canonical', 'robots-txt',
              'document-title', 'meta-description', 'crawlable-anchors', 'image-alt', 'hreflang')

def require(condition, code):
    if not condition:
        raise Blocked(code)

def mapping(value):
    require(isinstance(value, dict), 'INVALID_OBJECT')
    return value

def number(value, low=0, high=1e12):
    require(type(value) in (int, float) and low <= value <= high, 'INVALID_NUMBER')
    require(math.isfinite(value), 'INVALID_NUMBER')
    return value

def safe_url(value):
    require(isinstance(value,str) and len(value)<=2048,'INVALID_URL')
    p=valid_http_url(value)
    require(not p.fragment and not p.query and '?' not in value and '#' not in value
            and p.port in (None,80 if p.scheme=='http' else 443),'INVALID_URL')
    return p.scheme,p.hostname,p.path or '/'

def review_lighthouse(data, expected_url, expected_device):
    expected = safe_url(expected_url)
    require(expected_device in ('mobile', 'desktop'), 'INVALID_DEVICE')
    data = mapping(data)
    require(data.get('gatherMode') == 'navigation', 'NAVIGATION_REPORT_REQUIRED')
    require('runtimeError' not in data or data['runtimeError'] is None, 'LIGHTHOUSE_RUNTIME_ERROR')
    version = data.get('lighthouseVersion')
    require(isinstance(version, str) and re.fullmatch(r'[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(?:-[A-Za-z0-9.-]{1,32})?', version), 'INVALID_LIGHTHOUSE_VERSION')
    stamp = data.get('fetchTime')
    try:
        require(isinstance(stamp, str) and len(stamp) <= 40 and 'T' in stamp, 'INVALID_FETCH_TIME')
        dt = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        require(dt.tzinfo is not None and dt <= datetime.now(timezone.utc), 'INVALID_FETCH_TIME')
    except (TypeError, ValueError, OverflowError):
        raise Blocked('INVALID_FETCH_TIME') from None
    require(safe_url(data.get('requestedUrl')) == expected, 'REQUEST_TARGET_MISMATCH')
    final = safe_url(data.get('finalDisplayedUrl'))
    require(final[:2] == expected[:2], 'REDIRECT_ORIGIN_MISMATCH')
    document = safe_url(data.get('mainDocumentUrl'))
    require(document[:2] == expected[:2], 'DOCUMENT_ORIGIN_MISMATCH')
    config = mapping(data.get('configSettings'))
    require(config.get('formFactor') == expected_device, 'DEVICE_MISMATCH')
    throttling = config.get('throttlingMethod')
    require(throttling in ('simulate', 'devtools', 'provided'), 'INVALID_THROTTLING_METHOD')
    warnings = data.get('runWarnings')
    require(isinstance(warnings, list) and len(warnings) <= 1000 and all(isinstance(x, str) for x in warnings), 'INVALID_WARNINGS')
    audits = mapping(data.get('audits'))
    categories = mapping(data.get('categories'))
    require(len(audits) <= 1000 and len(categories) <= 100, 'REPORT_LIMIT')
    category_scores = {}
    for name in CATEGORIES:
        if name not in categories:
            category_scores[name] = None
            continue
        cat = mapping(categories[name])
        require(cat.get('id') == name, 'CATEGORY_ID_MISMATCH')
        score = cat.get('score')
        category_scores[name] = None if score is None else number(score, 0, 1)
        refs = cat.get('auditRefs')
        require(isinstance(refs, list) and len(refs) <= 1000, 'INVALID_AUDIT_REFERENCES')
        seen = set()
        for entry in refs:
            ref = mapping(entry).get('id')
            require(isinstance(ref, str) and ref in audits and ref not in seen, 'INVALID_AUDIT_REFERENCES')
            seen.add(ref)
    def audit(name):
        if name not in audits:
            return None
        a = mapping(audits[name])
        require(a.get('id') == name, 'AUDIT_ID_MISMATCH')
        return a
    metrics = {}
    for name, unit in METRICS.items():
        a = audit(name)
        if a is None or a.get('scoreDisplayMode') in ('error', 'notApplicable', 'manual'):
            metrics[name] = None
        else:
            require(a.get('numericUnit') == unit, 'METRIC_UNIT_MISMATCH')
            metrics[name] = {'value': number(a.get('numericValue')), 'unit': unit}
    checks = {}
    for name in SEO_CHECKS:
        a = audit(name)
        if a is None:
            checks[name] = 'NOT_REPORTED'
        elif a.get('scoreDisplayMode') in ('error', 'notApplicable', 'manual', 'informative'):
            checks[name] = {'error':'ERROR', 'notApplicable':'NOT_APPLICABLE', 'manual':'MANUAL', 'informative':'INFORMATIVE'}[a['scoreDisplayMode']]
        else:
            score = a.get('score')
            checks[name] = 'UNREPORTED_SCORE' if score is None else 'PASS_RECORDED' if number(score, 0, 1) == 1 else 'REVIEW_REQUIRED'
    return {'status':'LOCAL_LIGHTHOUSE_REVIEWED',
            'lighthouse_version':version, 'observed_at':dt.isoformat(), 'device':expected_device,
            'throttling_method':throttling, 'category_scores_0_to_1':category_scores,
            'lab_metrics':metrics, 'seo_audit_results':checks, 'warning_count':len(warnings),
            'same_origin_path_changed':final != expected, 'main_document_path_changed':document != expected,
            'url_binding':'OWNER_DECLARED_AND_URL_CHECKED', 'provider_identity':'UNVERIFIED',
            'field_core_web_vitals':'NOT_MEASURED', 'ai_visibility':'NOT_MEASURED',
            'independent_qa':'NOT_RUN', 'live_read_allowed':False, 'live_write_allowed':False}


MAX_HTML=2*1024*1024
SCHEMA_TYPES=frozenset(('Article','NewsArticle','BlogPosting','Product','Offer','Organization','LocalBusiness','BreadcrumbList','Recipe','Event','VideoObject','JobPosting','FAQPage','QAPage','WebSite','WebPage','Person','Review','AggregateRating','Service'))

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.head=False; self.scripts=[]; self.script=None; self.title=False
        self.title_text=False; self.descriptions=0; self.robots=[]; self.canonicals=[]
        self.base=False; self.microdata=0; self.rdfa=0; self.nosnippet=0; self.h1=0
        self.ambiguous=0
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if len(a)!=len(attrs): self.ambiguous+=1
        if tag=='head': self.head=True
        if tag=='title' and self.head: self.title=True
        if tag=='base' and 'href' in a: self.base=True
        if tag=='h1': self.h1+=1
        if 'itemscope' in a: self.microdata+=1
        if 'typeof' in a or 'vocab' in a: self.rdfa+=1
        if tag in ('span','div','section') and 'data-nosnippet' in a: self.nosnippet+=1
        if tag=='meta':
            name=(a.get('name') or '').strip().lower()
            if name in ('robots','googlebot'): self.robots.append(a.get('content') or '')
            if name=='description' and self.head and (a.get('content') or '').strip(): self.descriptions+=1
        if tag=='link' and 'canonical' in (a.get('rel') or '').lower().split():
            self.canonicals.append((self.head,a.get('href') or ''))
        if tag=='script' and (a.get('type') or '').strip().lower()=='application/ld+json':
            self.script=[]
    def handle_data(self,data):
        if self.script is not None: self.script.append(data)
        if self.title and data.strip(): self.title_text=True
    def handle_endtag(self,tag):
        if tag=='head': self.head=False
        if tag=='title': self.title=False
        if tag=='script' and self.script is not None:
            self.scripts.append(''.join(self.script)); self.script=None


def jsonld(page):
    invalid=0; typed=Counter(); unknown=0; valid=0
    require(len(page.scripts)<=100, 'JSONLD_BLOCK_LIMIT')
    for script in page.scripts:
        # The existing strict parser expects an object; wrap a JSON-LD root array.
        try:
            wrapped=bounded_json_loads(('{"root":'+script+'}').encode('utf-8'))
            require(set(wrapped)=={"root"}, "INVALID_JSONLD_ROOT")
            root=wrapped["root"]
            require(isinstance(root,(dict,list)), 'INVALID_JSONLD_ROOT')
            if isinstance(root,list): require(all(isinstance(x,dict) for x in root),'INVALID_JSONLD_ROOT')
        except (Blocked,UnicodeError,ValueError,RecursionError):
            invalid+=1; continue
        valid+=1
        stack=[root]; nodes=0
        while stack:
            item=stack.pop(); nodes+=1
            require(nodes<=20000,'JSONLD_NODE_LIMIT')
            if isinstance(item,list): stack.extend(item)
            elif isinstance(item,dict):
                if '@type' in item:
                    v=item['@type']; types=v if isinstance(v,list) else [v]
                    for name in types:
                        if not isinstance(name,str): unknown+=1; continue
                        short=re.sub(r'^https?://schema\.org/','',name)
                        if short in SCHEMA_TYPES: typed[short]+=1
                        else: unknown+=1
                stack.extend(v for k,v in item.items() if k not in ('@context','@type'))
    return {'jsonld_blocks':len(page.scripts),'syntactically_valid_blocks':valid,'invalid_blocks':invalid,
            'unclosed_jsonld_script':page.script is not None,'known_type_labels':dict(sorted(typed.items())),
            'other_type_label_count':unknown,'microdata_scope_count':page.microdata,'rdfa_marker_count':page.rdfa,
            'schema_semantics':'NOT_VALIDATED','rich_results_test':'NOT_RUN','eligibility':'UNVERIFIED'}


def review_html(d,expected_url):
    expected=safe_url(expected_url); d=mapping(d)
    require(set(d)=={'schema_version','url','observed_at','html','http_status','x_robots_tag'},'CAPTURE_SCHEMA_MISMATCH')
    require(type(d['schema_version']) is int and d['schema_version']==1,'CAPTURE_VERSION')
    require(safe_url(d['url'])==expected,'TARGET_MISMATCH')
    t=d['observed_at']
    try:
        require(isinstance(t,str) and len(t)<=40 and 'T' in t,'INVALID_TIMESTAMP')
        dt=datetime.fromisoformat(t.replace('Z','+00:00'))
        require(dt.tzinfo is not None and dt<=datetime.now(timezone.utc),'INVALID_TIMESTAMP')
    except (ValueError,TypeError,OverflowError): raise Blocked('INVALID_TIMESTAMP') from None
    h=d['html']; require(isinstance(h,str) and len(h)<=MAX_HTML and '\x00' not in h,'INVALID_HTML')
    try: require(len(h.encode('utf-8'))<=MAX_HTML,'HTML_TOO_LARGE')
    except UnicodeError: raise Blocked('INVALID_HTML') from None
    status=d['http_status']; require(status is None or type(status) is int and 100<=status<=599,'INVALID_HTTP_STATUS')
    headers=d['x_robots_tag']; require(headers is None or isinstance(headers,list) and len(headers)<=50 and all(isinstance(x,str) and len(x)<=4096 for x in headers),'INVALID_ROBOTS_HEADERS')
    p=Page()
    try: p.feed(h); p.close()
    except (ValueError,AssertionError,RecursionError): raise Blocked('HTML_PARSE_ERROR') from None
    require(len(p.robots)<=100 and len(p.canonicals)<=100,'HTML_DIRECTIVE_LIMIT')
    noindex=False; nosnippet=False; limits=[]; unparsed=0
    for line in p.robots:
        for token in line.lower().split(','):
            token=token.strip()
            if token in ('noindex','none'): noindex=True
            if token=='nosnippet': nosnippet=True
            m=re.fullmatch(r'max-snippet\s*:\s*(-1|[0-9]{1,9})',token)
            if m: limits.append(int(m.group(1)))
            elif token and token not in ('noindex','none','nosnippet','index','follow','nofollow','all','noarchive','notranslate','noimageindex','indexifembedded'): unparsed+=1
    # Header UA grouping and date-valued rules are deliberately not inferred.
    header_state='NOT_CAPTURED' if headers is None else 'PRESENT_REVIEW_REQUIRED' if headers else 'NONE_DECLARED'
    canon='ABSENT'
    if p.canonicals:
        if len(p.canonicals)!=1: canon='MULTIPLE'
        elif not p.canonicals[0][0]: canon='OUTSIDE_HEAD'
        elif p.base: canon='BASE_URL_REVIEW_REQUIRED'
        else:
            try:
                href=p.canonicals[0][1]; require(bool(href.strip()),'EMPTY_CANONICAL')
                c=safe_url(urljoin(expected_url,href))
                canon='SELF' if c==expected else 'OTHER_SAME_ORIGIN' if c[:2]==expected[:2] else 'OTHER_ORIGIN'
            except (ValueError,Blocked): canon='INVALID_OR_UNSUPPORTED'
    flags=[]
    if noindex: flags.append('META_NOINDEX_PRESENT')
    if nosnippet or 0 in limits: flags.append('META_SNIPPET_DISABLED')
    if status is not None and status!=200: flags.append('DECLARED_HTTP_NOT_200')
    if canon not in ('SELF','ABSENT'): flags.append('CANONICAL_REVIEW_REQUIRED')
    if p.ambiguous: flags.append('DUPLICATE_HTML_ATTRIBUTES')
    return {'status':'OFFLINE_SEARCH_EVIDENCE_REVIEWED',
            'target_binding':'OWNER_DECLARED_ONLY','http_status_declared':status,'canonical_observation':canon,
            'title_present':p.title_text,'description_count':p.descriptions,'h1_count':p.h1,
            'meta_noindex_present':noindex,'meta_nosnippet_present':nosnippet or 0 in limits,
            'meta_max_snippet_finite_min':min((v for v in limits if v>=0),default=None),
            'unparsed_meta_directives':unparsed,'x_robots_tag_review':header_state,'data_nosnippet_count':p.nosnippet,
            'flags':flags,'structured_data':jsonld(p),'robots_txt':'NOT_CHECKED','google_index_status':'NOT_VERIFIED',
            'rendered_dom':'NOT_VERIFIED','ai_eligibility':'UNVERIFIED','ai_visibility':'NOT_MEASURED',
            'provider_status':'NOT_RUN','live_write_allowed':False}
