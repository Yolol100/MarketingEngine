import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch
import io
from marketing_engine.core import Blocked, OPERATIONS
from marketing_engine.planning import plan, OPERATIONS as PLANNING
from marketing_engine.gtm_compare import compare
from marketing_engine.cli import main
from marketing_engine.transport import HOSTS, REAL_TRANSPORT_RELEASED

CFG={"clients":{"example":{"ads_customer_id":"1234567890","ads_login_customer_id":"9876543210"}}}
TARGET="accounts/1/containers/2"
BASE={"geo_ids":["2528"],"language_id":"1010","keywords":["fixture keyword"],"network":"GOOGLE_SEARCH"}

def export(tag_name="example",trigger=True):
    v={"accountId":"1","containerId":"2","containerVersionId":"0","path":TARGET+"/versions/0",
       "container":{"accountId":"1","containerId":"2","path":TARGET,"publicId":"GTM-ABC123"},
       "tag":[{"tagId":"1","name":tag_name,"firingTriggerId":["2"],"fingerprint":"ignored"}],
       "trigger":[{"triggerId":"2","name":"trigger"}] if trigger else []}
    return {"exportFormatVersion":2,"containerVersion":v}

class PlanningAndGtmTests(unittest.TestCase):
    def test_ideas_and_historical_no_transport(self):
        self.assertFalse(PLANNING&OPERATIONS.keys())
        self.assertFalse(PLANNING&HOSTS.keys())
        self.assertFalse(REAL_TRANSPORT_RELEASED)
        p=plan(CFG,"example","ads.keyword_ideas",BASE)
        self.assertTrue(p.url.endswith(":generateKeywordIdeas"))
        self.assertEqual(p.body["keywordSeed"]["keywords"],BASE["keywords"])
        self.assertEqual(p.body["geoTargetConstants"],["geoTargetConstants/2528"])
        self.assertNotIn("fixture keyword",json.dumps(p.preview()))
        h=plan(CFG,"example","ads.keyword_history",{**BASE,"start_month":"2025-07","end_month":"2026-10"})
        self.assertEqual(h.body["historicalMetricsOptions"]["yearMonthRange"]["start"],{"year":"2025","month":"JULY"})
        for delta in ({"geo_ids":[]},{"geo_ids":["1/evil"]},{"keywords":["x","X"]},{"keywords":["x\nz"]},{"network":"INVALID"}):
            with self.assertRaises(Blocked):
                plan(CFG,"example","ads.keyword_ideas",{**BASE,**delta})
        with self.assertRaises(Blocked):
            plan(CFG,"example","ads.keyword_history",{**BASE,"start_month":"2025-07","end_month":"2099-01"})
    def test_forecast_v26_inline_only(self):
        today=datetime.now(timezone.utc).date()
        q={"geo_ids":["2528"],"language_id":"1010","ad_groups":[[{"text":"fixture","match_type":"EXACT"}]],
           "daily_budget_micros":20000000,"max_cpc_bid_micros":1000000,"currency":"EUR",
           "start_date":(today+timedelta(days=2)).isoformat(),"end_date":(today+timedelta(days=30)).isoformat()}
        p=plan(CFG,"example","ads.keyword_forecast",q)
        self.assertTrue(p.url.endswith(":generateKeywordForecastMetrics"))
        c=p.body["campaign"]
        self.assertEqual(c["biddingStrategy"]["manualCpcBiddingStrategy"]["dailyBudgetMicros"],"20000000")
        self.assertEqual(c["adGroups"][0]["keywords"],[{"text":"fixture","matchType":"EXACT"}])
        self.assertNotIn("keywordPlanNetwork",c)
        for delta in ({"daily_budget_micros":True},{"start_date":today.isoformat()},{"ad_groups":[]},{"currency":"eur"},{"currency":"ZZZ"},{"extra":1}):
            with self.assertRaises(Blocked):
                plan(CFG,"example","ads.keyword_forecast",{**q,**delta})
    def test_recent_change_limit_and_privacy(self):
        today=datetime.now(timezone.utc).date()
        p=plan(CFG,"example","ads.change_history",{"window_days":14,"account_today":today.isoformat()})
        self.assertEqual(p.start,(today-timedelta(days=14)).isoformat())
        self.assertEqual(p.end,(today-timedelta(days=1)).isoformat())
        self.assertIn(p.start,p.body["query"])
        self.assertIn("change_event.change_date_time < '"+today.isoformat()+"'",p.body["query"])
        self.assertTrue(p.body["query"].endswith("LIMIT 10000"))
        self.assertNotIn("user_email",p.body["query"])
        for bad in (29,31,True,"14",0):
            with self.assertRaises(Blocked):
                plan(CFG,"example","ads.change_history",{"window_days":bad,"account_today":today.isoformat()})
        for days in (1,7,28):
            q=plan(CFG,"example","ads.change_history",{"window_days":days,"account_today":today.isoformat()})
            self.assertEqual(q.start,(today-timedelta(days=days)).isoformat())
        with self.assertRaises(Blocked):
            plan(CFG,"example","ads.change_history",{"window_days":14,"account_today":(today-timedelta(days=2)).isoformat()})
    def test_compare_and_unknown_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/"a.json";b=Path(tmp)/"b.json"
            a.write_text(json.dumps(export("private name")))
            b.write_text(json.dumps(export("new private name",False)))
            r=compare(a,b,TARGET)
            self.assertEqual(r["sections"]["tag"]["changed"],1)
            self.assertEqual(r["sections"]["trigger"]["removed"],1)
            self.assertIsNone(r["sections"]["variable"]["removed"])
            self.assertEqual(r["right_diagnostics"]["unresolved_trigger_references"],1)
            self.assertNotIn("private name",json.dumps(r))
            self.assertEqual(r["import_compatibility"],"NOT_RUN")
    def test_metadata_ignored_and_target_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/"a.json";b=Path(tmp)/"b.json"
            v=export();a.write_text(json.dumps(v))
            v["containerVersion"]["tag"][0]["fingerprint"]="changed"
            b.write_text(json.dumps(v))
            self.assertEqual(compare(a,b,TARGET)["sections"]["tag"]["unchanged"],1)
            v["containerVersion"]["tag"].append(v["containerVersion"]["tag"][0])
            b.write_text(json.dumps(v))
            with self.assertRaises(Blocked):
                compare(a,b,TARGET)
            v=export();v["containerVersion"]["container"]["publicId"]="GTM-XYZ123"
            b.write_text(json.dumps(v))
            with self.assertRaises(Blocked):
                compare(a,b,TARGET)
            with self.assertRaises(Blocked):
                compare(a,a,"accounts/1/containers/3")
    def test_cli_offline_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"fixture.json";f.write_text(json.dumps(BASE))
            out=io.StringIO()
            with patch("marketing_engine.cli.load_config",return_value=(None,CFG)),patch("marketing_engine.cli.execute") as live,redirect_stdout(out):
                rc=main(["planning-preview","--config","private","--client","example","--operation","ads.keyword_ideas","--parameters",str(f)])
            self.assertEqual(rc,0)
            live.assert_not_called()
            self.assertEqual(json.loads(out.getvalue())["status"],"KEYWORD_OR_CHANGE_PLAN_ONLY")
            self.assertNotIn("fixture keyword",out.getvalue())
            f.write_text(json.dumps(export()))
            out=io.StringIO()
            with patch("marketing_engine.cli.execute") as live,redirect_stdout(out):
                rc=main(["compare-gtm-exports","--left",str(f),"--right",str(f),"--expected-container",TARGET])
            self.assertEqual(rc,0)
            live.assert_not_called()
            self.assertTrue(json.loads(out.getvalue())["same_export_bytes"])

    def test_gtm_version_and_entity_path_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/"a.json";b=Path(tmp)/"b.json"
            v=export();a.write_text(json.dumps(v))
            for bad in (TARGET+"/versions/1","accounts/9/containers/2/versions/0"):
                v=export();v["containerVersion"]["path"]=bad;b.write_text(json.dumps(v))
                with self.assertRaises(Blocked):
                    compare(a,b,TARGET)
            v=export();entity=v["containerVersion"]["tag"][0]
            entity["workspaceId"]="3";entity["path"]=TARGET+"/workspaces/3/tags/1"
            b.write_text(json.dumps(v));self.assertEqual(compare(a,b,TARGET)["sections"]["tag"]["unchanged"],1)
            for path in (TARGET+"/workspaces/3/tags/2",TARGET+"/workspaces/4/tags/1",
                         "accounts/1/containers/9/workspaces/3/tags/1"):
                entity["path"]=path;b.write_text(json.dumps(v))
                with self.assertRaisesRegex(Blocked,"GTM_ENTITY_PATH_MISMATCH"):
                    compare(a,b,TARGET)
    def test_gtm_missing_sections_and_unrecognized_version_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/"a.json";b=Path(tmp)/"b.json"
            v=export();a.write_text(json.dumps(v))
            del v["containerVersion"]["trigger"]
            v["containerVersion"]["unknownSection"]=[{"private":"fixture"}]
            b.write_text(json.dumps(v))
            r=compare(a,b,TARGET)
            self.assertIsNone(r["sections"]["trigger"]["removed"])
            self.assertEqual(r["unrecognized_version_field_counts"],{"left":0,"right":1})
            self.assertEqual(r["target_binding"],"DECLARED_EXPORT_IDENTITY_ONLY")
            self.assertNotIn("unknownSection",json.dumps(r))

    def test_gtm_workspace_version_and_consent_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/"a.json";b=Path(tmp)/"b.json"
            v=export()
            v["containerVersion"]["builtInVariable"]=[{"type":"pageUrl"},{"type":"CLICK_URL"}]
            v["containerVersion"]["tag"][0]["consentSettings"]={}
            v["containerVersion"]["tag"][0]["workspaceId"]="3"
            v["containerVersion"]["tag"][0]["firingTriggerId"]=["2","99","99"]
            a.write_text(json.dumps(v))
            v["containerVersion"]["name"]="private new version name"
            v["containerVersion"]["tag"][0]["workspaceId"]="4"
            v["containerVersion"]["trigger"][0]["workspaceId"]="3"
            b.write_text(json.dumps(v))
            r=compare(a,b,TARGET)
            self.assertEqual(r["sections"]["builtInVariable"]["unchanged"],2)
            self.assertEqual(r["sections"]["tag"]["workspace_declaration_differences"],1)
            self.assertEqual(r["workspace_declarations"]["right"]["status"],"MIXED_DECLARATIONS")
            self.assertTrue(r["version_metadata_changed"]["name"])
            self.assertEqual(r["right_diagnostics"]["consent_settings_reported"],1)
            self.assertEqual(r["right_diagnostics"]["nonempty_consent_settings"],0)
            self.assertEqual(r["right_diagnostics"]["unresolved_trigger_references"],2)
            self.assertEqual(r["right_diagnostics"]["unresolved_unique_trigger_ids"],1)
            self.assertNotIn("private new version name",json.dumps(r))

    def test_planning_fixed_clock_month_and_forecast_edges(self):
        fixed=datetime(2026,12,1,0,0,tzinfo=timezone.utc)
        with patch("marketing_engine.planning.datetime") as clock:
            clock.now.return_value=fixed
            h=plan(CFG,"example","ads.keyword_history",{**BASE,"start_month":"2022-12","end_month":"2026-11"})
            self.assertEqual(h.body["historicalMetricsOptions"]["yearMonthRange"]["end"]["month"],"NOVEMBER")
            for start,end in (("2022-11","2026-11"),("2022-12","2026-12")):
                with self.assertRaises(Blocked):
                    plan(CFG,"example","ads.keyword_history",{**BASE,"start_month":start,"end_month":end})
            q={"geo_ids":["2528"],"language_id":"1010","ad_groups":[[{"text":"fixture","match_type":"EXACT"}]],
               "daily_budget_micros":20000000,"max_cpc_bid_micros":1000000,"currency":"EUR",
               "start_date":(fixed.date()+timedelta(days=2)).isoformat(),"end_date":(fixed.date()+timedelta(days=364)).isoformat()}
            self.assertEqual(plan(CFG,"example","ads.keyword_forecast",q).end,q["end_date"])
            with self.assertRaises(Blocked):
                plan(CFG,"example","ads.keyword_forecast",{**q,"end_date":(fixed.date()+timedelta(days=365)).isoformat()})
            with self.assertRaises(Blocked):
                plan(CFG,"example","ads.keyword_forecast",{**q,"start_date":(fixed.date()+timedelta(days=1)).isoformat()})


    def test_trigger_section_missing_is_not_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/"a.json"; b=Path(tmp)/"b.json"
            v=export(trigger=False); a.write_text(json.dumps(v))
            del v["containerVersion"]["trigger"]; b.write_text(json.dumps(v))
            r=compare(a,b,TARGET)
            self.assertEqual(r["left_diagnostics"]["unresolved_trigger_references"],1)
            self.assertEqual(r["left_diagnostics"]["trigger_reference_scope"],"UNRESOLVED_MAY_BE_BUILT_IN_OR_OMITTED")
            self.assertIsNone(r["right_diagnostics"]["unresolved_trigger_references"])
            self.assertEqual(r["right_diagnostics"]["trigger_reference_scope"],"TRIGGER_SECTION_UNREPORTED")
