import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from marketing_engine.core import Blocked, build_plan, load_config, OPERATIONS
from marketing_engine.inventory import audit_plan
from marketing_engine.transport import summarize, fetch

CFG = {"schema_version":1,"live_reads_enabled":False,"clients":{"example":{
    "ads_customer_id":"0000000000","ga4_property_id":"0",
    "gtm_container_path":"accounts/0/containers/0","gsc_property":"sc-domain:example.com",
    "public_origin":"https://example.com"}}}

def plan(op):
    return build_plan(CFG,"example",op)

class InventoryTests(unittest.TestCase):
    def test_batch_all(self):
        result=audit_plan(CFG,"example","2026-01-01","2026-01-31")
        self.assertEqual(result["total"],12)
        self.assertEqual(result["configured"],12)
        self.assertFalse(result["live_write_allowed"])
        self.assertEqual(result["provider_access"],"NOT_RUN")
        self.assertNotIn("example.com",json.dumps(result))
    def test_batch_missing(self):
        cfg={"clients":{"example":{"ga4_property_id":"0"}}}
        out=audit_plan(cfg,"example","2026-01-01","2026-01-31")
        self.assertEqual(out["configured"],4)
    def test_batch_invalid_dates(self):
        with self.assertRaises(Blocked): audit_plan(CFG,"example","2026-01-31","2026-01-01")
    def test_batch_unknown(self):
        with self.assertRaisesRegex(Blocked,"UNKNOWN_CLIENT"): audit_plan(CFG,"other","2026-01-01","2026-01-31")
    def test_cross_client_reuse(self):
        cfg=json.loads(json.dumps(CFG)); cfg["clients"]["other"]={"ads_customer_id":"0000000000"}
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"clients.json"; p.write_text(json.dumps(cfg))
            with self.assertRaisesRegex(Blocked,"CROSS_CLIENT_TARGET_REUSE"): load_config(p)
    def test_shared_manager_allowed(self):
        cfg=json.loads(json.dumps(CFG)); cfg["clients"]["example"]["ads_login_customer_id"]="1111111111"
        cfg["clients"]["other"]={"ads_customer_id":"2222222222","ads_login_customer_id":"1111111111"}
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"clients.json"; p.write_text(json.dumps(cfg)); load_config(p)
    def test_campaign_summary(self):
        data={"results":[{"campaign":{"resourceName":"customers/0000000000/campaigns/1","status":"ENABLED","name":"private"}}]}
        out=summarize(plan("ads.campaigns"),data)
        self.assertEqual(out["status_counts"],{"ENABLED":1})
        self.assertNotIn("private",json.dumps(out))
    def test_campaign_unknown(self):
        data={"results":[{"campaign":{"resourceName":"customers/0000000000/campaigns/1","status":"malicious text"}}]}
        self.assertEqual(summarize(plan("ads.campaigns"),data)["status_counts"],{"UNKNOWN":1})
    def test_campaign_partial(self):
        self.assertEqual(summarize(plan("ads.campaigns"),{"nextPageToken":"private"})["data_status"],"PARTIAL_PAGE")
    def test_campaign_duplicate(self):
        item={"campaign":{"resourceName":"customers/0000000000/campaigns/1"}}
        with self.assertRaisesRegex(Blocked,"DUPLICATE_RESOURCE"): summarize(plan("ads.campaigns"),{"results":[item,item]})
    def test_cross_account_conversion(self):
        data={"results":[{"conversionAction":{"resourceName":"customers/1111111111/conversionActions/1"}}]}
        with self.assertRaisesRegex(Blocked,"CROSS_ACCOUNT_REVIEW_REQUIRED"): summarize(plan("ads.conversion_actions"),data)
    def test_conversion_roles_not_bidding(self):
        data={"results":[{"conversionAction":{"resourceName":f"customers/0000000000/conversionActions/{i}",**v}}
                         for i,v in enumerate([{"primaryForGoal":True},{"primaryForGoal":False},{}],1)]}
        out=summarize(plan("ads.conversion_actions"),data)
        self.assertEqual(out["primary_for_goal_counts"],{"primary":1,"secondary":1,"unknown":1})
        self.assertEqual(out["campaign_goal_binding"],"NOT_RUN")
    def test_ga4_key_events(self):
        data={"keyEvents":[{"name":"properties/0/keyEvents/1","eventName":"private"}],"nextPageToken":"private"}
        self.assertEqual(summarize(plan("ga4.key_events"),data)["data_status"],"PARTIAL_PAGE")
    def test_ga4_links_wrong_property(self):
        with self.assertRaisesRegex(Blocked,"TARGET_MISMATCH"):
            summarize(plan("ga4.ads_links"),{"googleAdsLinks":[{"name":"properties/1/googleAdsLinks/1"}]})
    def test_gtm_version(self):
        data={"accountId":"0","containerId":"0","containerVersionId":"1","path":"accounts/0/containers/0/versions/1","tag":[{"parameter":[{"value":"private"}]}],"trigger":[{}]}
        out=summarize(plan("gtm.live_version"),data)
        self.assertEqual(out["tags"],1); self.assertEqual(out["runtime_tag_execution"],"NOT_RUN")
        self.assertNotIn("private",json.dumps(out))
    def test_gtm_wrong_container(self):
        with self.assertRaisesRegex(Blocked,"TARGET_MISMATCH"):
            summarize(plan("gtm.live_version"),{"accountId":"0","containerId":"1"})
    def test_gtm_deleted(self):
        data={"accountId":"0","containerId":"0","containerVersionId":"1","path":"accounts/0/containers/0/versions/1","deleted":True}
        with self.assertRaises(Blocked): summarize(plan("gtm.live_version"),data)
    def test_every_new_transport_locked(self):
        for op in ("ads.campaigns","ads.conversion_actions","ga4.key_events","ga4.ads_links","gtm.live_version"):
            with self.assertRaisesRegex(Blocked,"LIVE_RUNTIME_NOT_RELEASED"): fetch(plan(op),"synthetic")
    def test_same_host_mutation_blocked(self):
        p=replace(plan("gtm.live_version"),url="https://tagmanager.googleapis.com/tagmanager/v2/accounts/0/containers/0/versions/1:publish",method="POST")
        with self.assertRaisesRegex(Blocked,"ENDPOINT_BLOCKED"): fetch(p,"synthetic")
    def test_invalid_row_shape(self):
        with self.assertRaises(Blocked): summarize(plan("ads.campaigns"),{"results":[{"campaign":None}]})
    def test_schema_matches_registry(self):
        from marketing_engine.core import ROOT
        schema=json.loads((ROOT/"contracts"/"request.schema.json").read_text())
        self.assertEqual(set(schema["properties"]["operation"]["enum"]),set(OPERATIONS))

if __name__ == "__main__": unittest.main()
