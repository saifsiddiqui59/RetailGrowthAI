"""Source and mocked staging tests. No Azure, no network."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ops" / "p0249-y1-cutover"))
import stage_inert_short_workers as m

URL = "https://" + m.guard.STORAGE + ".blob.core.windows.net/private/"
RUN = "123456789"

class InertStageTests(unittest.TestCase):
    def base(self):
        return {m.HTTP_OWNER:"46234022837", m.FIVE_BACKUP:URL+"five.zip",
                "WEBSITE_RUN_FROM_PACKAGE":URL+"38.zip",
                "SCM_DO_BUILD_DURING_DEPLOYMENT":"true",
                "ENABLE_ORYX_BUILD":"true"}

    def test_exact_baseline_and_missing_flags(self):
        s = self.base()
        saved = m.baseline(s,m.ALL_HTTP_FUNCTIONS)
        self.assertEqual(set(json.loads(saved[m.ABSENT])),set(m.FLAGS))
        self.assertEqual(len(m.FLAGS),9)
        for bad in ({**s,m.OWNER:RUN}, {**s,m.FLAGS[0]:"false"},
                    {**s,m.HTTP_OWNER:"other"}, {**s,"WEBSITE_RUN_FROM_PACKAGE":"https://foreign.invalid/abc.zip"}):
            with self.assertRaises(RuntimeError):
                m.baseline(bad,m.ALL_HTTP_FUNCTIONS)
        with self.assertRaises(RuntimeError):
            m.baseline(s,m.EXPECTED_FULL_Y1_INDEX)

    def test_owned_rejects_missing_flags_foreign_owner_and_unsafe_backup(self):
        s=self.base()
        s.update(m.baseline(s,m.ALL_HTTP_FUNCTIONS))
        s.update({m.OWNER:RUN,**{k:"true" for k in m.FLAGS}})
        self.assertEqual(set(m.owned(s,RUN)),set(m.FLAGS))
        for bad in ({**s,m.OWNER:"other"}, {**s,m.FLAGS[0]:"false"},
                    {**s,m.ABSENT:'["RETAIL_STORAGE"]'}, {**s,m.BACKUP:"https://foreign.invalid/pkg"}):
            with self.assertRaises(RuntimeError):
                m.owned(bad,RUN)

    def test_settings_file_no_secret_argv_and_only_y1(self):
        seen=[]
        def runner(args, **kw):
            self.assertIn(m.Y1,args)
            self.assertNotIn(m.guard.FLEX_SITE,args)
            self.assertNotIn(URL+"38.zip",str(args))
            path=Path(args[args.index("--settings")+1][1:])
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(json.loads(path.read_text())[0]["value"],URL+"38.zip")
            seen.append(path)
            return SimpleNamespace(returncode=0)
        m.write({m.BACKUP:URL+"38.zip"},runner)
        self.assertFalse(seen[0].exists())
        for vals in ({"RETAIL_STORAGE":"fake"}, {m.FLAGS[0]:"false"}):
            with self.assertRaises(RuntimeError):
                m.write(vals,lambda *_:self.fail("unexpected write"))

    def test_verify_fails_if_any_flag_missing_no_mutation(self):
        s=self.base()
        s.update(m.baseline(s,m.ALL_HTTP_FUNCTIONS))
        s.update({m.OWNER:RUN,**{k:"true" for k in m.FLAGS}})
        del s[m.FLAGS[0]]
        with patch.object(m.guard,"verify"), patch.object(m,"settings",return_value=s), patch.object(m,"write") as write:
            with self.assertRaises(RuntimeError):
                m.verify(RUN)
            write.assert_not_called()

    def test_protected_workflow_no_push_or_auto_activation(self):
        text=(ROOT/".github/workflows/p0249-y1-stage-inert-46-protected.yml").read_text()
        for x in ("workflow_dispatch:", "environment: dev", "YES-P0249-DEV-Y1-STAGE-46-ALL-DISABLED",
                  "stage_inert_short_workers.py prepare", "stage_inert_short_workers.py verify",
                  "stage_inert_short_workers.py rollback", "source.sha", "sha256sum --check --status"):
            self.assertIn(x,text)
        for x in ("\n  push:", "\n  pull_request:", "functionapp stop", "Disabled=false", "WineShopPOS"):
            self.assertNotIn(x,text)

    def test_prepare_writes_all_disabled_flags_and_backup_before_publish(self):
        s=self.base()
        after={**s,**m.baseline(s,m.ALL_HTTP_FUNCTIONS),m.OWNER:RUN,**{k:"true" for k in m.FLAGS}}
        with patch.object(m.guard,"verify"), patch.object(m.guard,"probe"), \
             patch.object(m,"connection_proof",return_value={"y1_exact_http_only_index":True}), \
             patch.object(m,"settings",side_effect=[s,s,s,after]), \
             patch.object(m,"index",return_value=m.ALL_HTTP_FUNCTIONS), patch.object(m,"write") as write, \
             patch.object(m,"remove_package_pointer") as remote:
            m.prepare(RUN)
        remote.assert_called_once_with(RUN)
        write.assert_called_once_with({**m.baseline(s,m.ALL_HTTP_FUNCTIONS),m.OWNER:RUN,**{k:"true" for k in m.FLAGS}})

    def test_rollback_never_removes_flags_before_exact_38_and_health(self):
        s=self.base()
        initial={**s,**m.baseline(s,m.ALL_HTTP_FUNCTIONS),m.OWNER:RUN,**{k:"true" for k in m.FLAGS},
                 "WEBSITE_RUN_FROM_PACKAGE":URL+"46.zip"}
        restored={**initial,"WEBSITE_RUN_FROM_PACKAGE":URL+"38.zip"}
        calls=[]
        with patch.object(m.guard,"verify"), patch.object(m.guard,"probe",side_effect=lambda:calls.append("health")), \
             patch.object(m,"settings",side_effect=[initial,restored,restored,s]), \
             patch.object(m,"index",side_effect=[m.EXPECTED_FULL_Y1_INDEX,m.ALL_HTTP_FUNCTIONS,m.ALL_HTTP_FUNCTIONS,m.ALL_HTTP_FUNCTIONS]), \
             patch.object(m,"write",side_effect=lambda v:calls.append(("write",v))), \
             patch.object(m,"remove",side_effect=lambda v:calls.append(("remove",v))), \
             patch.object(m.subprocess,"run",return_value=SimpleNamespace(returncode=0)):
            m.rollback(RUN)
        self.assertEqual(calls[0],("write",{"WEBSITE_RUN_FROM_PACKAGE":URL+"38.zip"}))
        self.assertEqual(calls[1],"health")
        self.assertEqual(calls[2][0],"remove")
        self.assertEqual(set(calls[2][1]),set(m.FLAGS)|set(m.MARKERS))
        self.assertEqual(calls[3],"health")

    def test_remote_build_pointer_removal_requires_owned_disabled_baseline(self):
        s=self.base()
        before={**s,**m.baseline(s,m.ALL_HTTP_FUNCTIONS),m.OWNER:RUN,**{k:"true" for k in m.FLAGS}}
        after={k:v for k,v in before.items() if k!="WEBSITE_RUN_FROM_PACKAGE"}
        with patch.object(m,"settings",side_effect=[before,after]), \
             patch.object(m,"index",return_value=m.ALL_HTTP_FUNCTIONS), patch.object(m,"mutate") as change:
            m.remove_package_pointer(RUN)
        change.assert_called_once_with(["delete","--setting-names","WEBSITE_RUN_FROM_PACKAGE"])
        for invalid in ({**before,m.OWNER:"other"},{**before,m.FLAGS[0]:"false"},
                        {**before,"WEBSITE_RUN_FROM_PACKAGE":URL+"other.zip"}):
            with patch.object(m,"settings",return_value=invalid), \
                 patch.object(m,"index",return_value=m.ALL_HTTP_FUNCTIONS), patch.object(m,"mutate") as change:
                with self.assertRaises(RuntimeError):
                    m.remove_package_pointer(RUN)
                change.assert_not_called()

    def test_rollback_from_absent_active_pointer_preserves_backup(self):
        s=self.base()
        initial={**s,**m.baseline(s,m.ALL_HTTP_FUNCTIONS),m.OWNER:RUN,**{k:"true" for k in m.FLAGS}}
        del initial["WEBSITE_RUN_FROM_PACKAGE"]
        restored={**initial,"WEBSITE_RUN_FROM_PACKAGE":URL+"38.zip"}
        with patch.object(m.guard,"verify"), patch.object(m.guard,"probe"), \
             patch.object(m,"settings",side_effect=[initial,restored,restored,s]), \
             patch.object(m,"index",side_effect=[set(),m.ALL_HTTP_FUNCTIONS,m.ALL_HTTP_FUNCTIONS,m.ALL_HTTP_FUNCTIONS]), \
             patch.object(m,"write") as write, patch.object(m,"remove"), \
             patch.object(m.subprocess,"run",return_value=SimpleNamespace(returncode=0)):
            m.rollback(RUN)
        write.assert_called_once_with({"WEBSITE_RUN_FROM_PACKAGE":URL+"38.zip"})


    def test_refresh_exact_previous_inert_stage_only(self):
        base = self.base()
        old = {**base, **m.baseline(base,m.ALL_HTTP_FUNCTIONS),m.OWNER:m.PRIOR_STAGE,
               **dict.fromkeys(m.FLAGS,"true"),"WEBSITE_RUN_FROM_PACKAGE":URL+"46.zip"}
        evidence = {"y1_exact_short_worker_index":True,"duplicate_potential_consumers":[],
                    "shared_exact_planning_storage":True,"planning_queues_zero_snapshot":True,
                    "y1_long_render_indexed":False,
                    "y1_worker_flags":dict.fromkeys(m.WORKERS-{"render_campaign_reel"},"INDEXED_DISABLED_SETTING"),
                    "flex_worker_flags":dict.fromkeys(m.WORKERS,"INDEXED_POTENTIAL_CONSUMER")}
        with patch.object(m,"settings",return_value=old), patch.object(m,"index",return_value=m.EXPECTED_FULL_Y1_INDEX), \
             patch.object(m,"inventory",return_value=evidence), patch.object(m.guard,"probe"), patch.object(m,"rollback") as restore:
            m.reconcile_previous_inert_stage()
            restore.assert_called_once_with(m.PRIOR_STAGE)
        for bad in ({**old,m.PLANNER_MARKERS[0]:"other"},{**old,m.FLAGS[0]:"false"}):
            with patch.object(m,"settings",return_value=bad), patch.object(m,"rollback") as restore:
                with self.assertRaises(RuntimeError):
                    m.reconcile_previous_inert_stage()
                restore.assert_not_called()
        with patch.object(m,"settings",return_value=old), patch.object(m,"index",return_value=m.EXPECTED_FULL_Y1_INDEX), \
             patch.object(m,"inventory",return_value={**evidence,"duplicate_potential_consumers":["plan_campaign"]}), \
             patch.object(m,"rollback") as restore:
            with self.assertRaises(RuntimeError):
                m.reconcile_previous_inert_stage()
            restore.assert_not_called()



    def test_verified_prior_stages_include_latest_success_and_refuse_unknown(self):
        self.assertEqual(m.PRIOR_STAGE, "46258630570")
        self.assertEqual(m.VERIFIED_PRIOR_STAGES, {"46254795341", "46258630570"})
        base = self.base()
        for prior in m.VERIFIED_PRIOR_STAGES:
            old = {**base, **m.baseline(base, m.ALL_HTTP_FUNCTIONS), m.OWNER: prior,
                   **dict.fromkeys(m.FLAGS, "true"), "WEBSITE_RUN_FROM_PACKAGE": URL + "46.zip"}
            evidence = {"y1_exact_short_worker_index": True, "duplicate_potential_consumers": [],
                        "shared_exact_planning_storage": True, "planning_queues_zero_snapshot": True,
                        "y1_long_render_indexed": False,
                        "y1_worker_flags": dict.fromkeys(m.WORKERS - {"render_campaign_reel"}, "INDEXED_DISABLED_SETTING"),
                        "flex_worker_flags": dict.fromkeys(m.WORKERS, "INDEXED_POTENTIAL_CONSUMER")}
            with patch.object(m, "settings", return_value=old), patch.object(m, "index", return_value=m.EXPECTED_FULL_Y1_INDEX), \
                 patch.object(m, "inventory", return_value=evidence), patch.object(m.guard, "probe"), patch.object(m, "rollback") as restore:
                m.reconcile_previous_inert_stage()
                restore.assert_called_once_with(prior)
        with patch.object(m, "settings", return_value={**old, m.OWNER: "46272652720"}), patch.object(m, "rollback") as restore:
            with self.assertRaisesRegex(RuntimeError, "PRIOR_STAGE_OWNER_NOT_VERIFIED"):
                m.reconcile_previous_inert_stage()
            restore.assert_not_called()

    def test_new_run_rollback_never_touches_prior_owned_inert_stage(self):
        base = self.base()
        prior = {**base, **m.baseline(base, m.ALL_HTTP_FUNCTIONS), m.OWNER: m.PRIOR_STAGE,
                 **dict.fromkeys(m.FLAGS, "true"), "WEBSITE_RUN_FROM_PACKAGE": URL + "46.zip"}
        with patch.object(m.guard, "verify"), patch.object(m.guard, "probe"), \
             patch.object(m, "settings", return_value=prior), patch.object(m, "index", return_value=m.EXPECTED_FULL_Y1_INDEX), \
             patch.object(m, "write") as write, patch.object(m, "remove") as remove:
            m.rollback(RUN)
            write.assert_not_called()
            remove.assert_not_called()
        for bad in ({**prior, m.OWNER: "46272652720"},
                    {**prior, m.FLAGS[0]: "false"},
                    {**prior, m.PLANNER_MARKERS[0]: "other"}):
            with patch.object(m.guard, "verify"), patch.object(m, "settings", return_value=bad), \
                 patch.object(m, "index", return_value=m.EXPECTED_FULL_Y1_INDEX), patch.object(m, "write") as write:
                with self.assertRaises(RuntimeError):
                    m.rollback(RUN)
                write.assert_not_called()
