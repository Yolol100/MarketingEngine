import json
import unittest
from marketing_engine.seo_evidence import review_html
from marketing_engine.core import Blocked, bounded_json_loads
def review(raw,url):
    return review_html(bounded_json_loads(raw),url)
URL='https://example.com/page'
def run(html='',**kwargs):
    d={'schema_version':1,'url':URL,'observed_at':'2026-01-01T00:00:00Z','html':html,'http_status':200,'x_robots_tag':[],**kwargs}
    return review(json.dumps(d).encode(),URL)
class Tests(unittest.TestCase):
    def test_structured(self):
        r=run('<head><script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Product","name":"PRIVATE"},{"@type":["Offer","CustomPrivate"]}]}</script></head>')
        self.assertEqual(r['structured_data']['known_type_labels'],{'Product':1,'Offer':1})
        self.assertNotIn('PRIVATE',json.dumps(r)); self.assertNotIn('CustomPrivate',json.dumps(r))
        self.assertEqual(r['structured_data']['rich_results_test'],'NOT_RUN')
    def test_invalid(self):
        for v in ('{"x":1,"x":2}','{"x":NaN}','[1]','oops','{},"extra":1'):
            self.assertEqual(run(f'<script type="application/ld+json">{v}</script>')['structured_data']['invalid_blocks'],1)
    def test_unclosed(self):
        self.assertTrue(run('<script type="application/ld+json">{}')['structured_data']['unclosed_jsonld_script'])
    def test_meta(self):
        r=run('<head><title>Title</title><meta name="description" content="desc"><meta name="robots" content="max-snippet:20"></head><meta name="googlebot" content="noindex, max-snippet:0"><div data-nosnippet>Private</div>')
        self.assertTrue(r['meta_noindex_present']); self.assertTrue(r['meta_nosnippet_present']);self.assertEqual(r['meta_max_snippet_finite_min'],0);self.assertTrue(r['title_present']);self.assertEqual(r['data_nosnippet_count'],1)
        self.assertEqual(r['ai_eligibility'],'UNVERIFIED')
    def test_news_excluded(self):
        self.assertFalse(run('<meta name="googlebot-news" content="noindex">')['meta_noindex_present'])
    def test_canonical(self):
        for html,state in [('<head><link rel="canonical" href="/page"></head>','SELF'),('<head><link rel="canonical" href="https://other.com/"></head>','OTHER_ORIGIN'),('<link rel="canonical" href="/page">','OUTSIDE_HEAD'),('<head><base href="/foo/"><link rel="canonical" href="page"></head>','BASE_URL_REVIEW_REQUIRED'),('<head><link rel="canonical" href="/a"><link rel="canonical" href="/b"></head>','MULTIPLE')]:
            self.assertEqual(run(html)['canonical_observation'],state)
    def test_header_unknown(self):
        self.assertEqual(run(x_robots_tag=None)['x_robots_tag_review'],'NOT_CAPTURED')
        self.assertEqual(run(x_robots_tag=['googlebot: noindex'])['x_robots_tag_review'],'PRESENT_REVIEW_REQUIRED')
    def test_target_scope(self):
        for kwargs in ({'url':'https://other.com/'},{'http_status':True},{'schema_version':True},{'observed_at':'2099-01-01T00:00:00Z'},{'x_robots_tag':'noindex'}):
            with self.assertRaises(Blocked): run(**kwargs)
    def test_no_fake_eligibility(self):
        r=run('<head><title>Example</title></head>')
        self.assertEqual(r['google_index_status'],'NOT_VERIFIED');self.assertEqual(r['ai_visibility'],'NOT_MEASURED')
    def test_http_and_duplicate_attrs(self):
        r=run('<meta name="robots" name="description" content="x">',http_status=404)
        self.assertIn('DECLARED_HTTP_NOT_200',r['flags']);self.assertIn('DUPLICATE_HTML_ATTRIBUTES',r['flags'])
if __name__=='__main__': unittest.main()
