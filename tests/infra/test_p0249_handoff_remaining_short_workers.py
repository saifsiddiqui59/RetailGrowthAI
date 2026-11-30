"""Offline six-worker handoff regressions; no Azure or tenant writes."""
import hashlib
import sys
import tempfile
from zipfile import ZipFile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ops/p0249-y1-cutover"))
import handoff_remaining_short_workers as m


def baseline():
    h = m.h
    old = {h.OWNER:m.PLANNER_RUN, h.BACKUP:"saved", **dict.fromkeys(h.DISABLE,"true"),
           **dict.fromkeys(m.parity.FLAGS,"true")}
    new = {h.OWNER:m.PLANNER_RUN, h.BACKUP:"saved", h.STAGE_OWNER:m.STAGE_RUN,
           h.MODE[0]:"false", h.MODE[1]:"true", **dict.fromkeys(h.DISABLE,"false"),
           **dict.fromkeys(m.FLAGS,"true"), **dict.fromkeys(m.parity.FLAGS,"true")}
    e = {"y1_exact_short_worker_index": True, "y1_long_render_indexed": False,
         "unknown_y1_index": False, "shared_exact_planning_storage": True,
         "duplicate_potential_consumers": [],
         "flex_worker_flags": {**dict.fromkeys(h.PAIR,m.DISABLED),
                               **dict.fromkeys(m.REMAINING,m.ACTIVE), m.LONG:m.ACTIVE},
         "y1_worker_flags": {**dict.fromkeys(h.PAIR,m.ACTIVE),
                             **dict.fromkeys(m.REMAINING,m.DISABLED), m.LONG:"NOT_INDEXED"}}
    return old,new,e


class RemainingShortTests(unittest.TestCase):
    def test_exact_six_only_and_off_modes(self):
        old,new,e=baseline()
        self.assertEqual(len(m.REMAINING),6)
        self.assertFalse(set(m.REMAINING)&(set(m.h.PAIR)|{m.LONG}))
        m.validate_configuration(old,new,e)
        for key in ("RETAIL_NOTIFICATIONS_ENABLED","RETAIL_FEATURE2_COLLECTION_ENABLED",m.h.METERED_FLAG):
            with self.assertRaises(RuntimeError):
                m.validate_configuration({**old,key:"true"},new,e)
        with self.assertRaises(RuntimeError):
            m.validate_configuration(old,{**new,m.h.OWNER:"123"},e)
        with self.assertRaises(RuntimeError):
            m.validate_configuration(old,new,{**e,"duplicate_potential_consumers":["render_poison"]})

    def test_historical_admin_member_requires_exact_blob_and_other_members_current(self):
        key = "azure-functions/campaign-api/admin_store.py"
        historical = b"reviewed stage source"
        digest = hashlib.sha1(b"blob " + str(len(historical)).encode("ascii")
                              + bytes([0]) + historical).hexdigest()
        self.assertEqual(m.STAGE_MEMBER_BLOBS, {key: "61de1a8f77e89d1447bf16be75054fc9914c06d1"})
        data = {m.h.MEMBER: m.h.strip_only_long_render_trigger(m.h.ORIGINAL.read_bytes()),
                "host.json": m.h.SHORT_HOST.read_bytes()}
        for name in ("admin_store.py", "tenant_store.py", "queue_adapter.py", "recovery_runtime.py",
                     "poster_admin.py", "poster_queue.py", "poster_worker.py", "private_poster_media.py",
                     "notification_store.py", "notification_worker.py", "feature2_store.py"):
            member = "azure-functions/campaign-api/" + name
            data[member] = (m.h.ROOT / member).read_bytes()
        for name in ("trend_runtime.py", "trend_intelligence.py"):
            data["ai_agents/" + name] = (m.h.ROOT / "ai-agents/src/ai_agents" / name).read_bytes()
        data[key] = historical
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "active.zip"
            def write(values):
                with ZipFile(package, "w") as archive:
                    for name, value in values.items():
                        archive.writestr(name, value)
            with patch.object(m, "STAGE_MEMBER_BLOBS", {key: digest}):
                write(data)
                m.verify_remaining_sources(package)
                for changed in ({key: historical + b"tampered"},
                                {"azure-functions/campaign-api/poster_worker.py": b"tampered"}):
                    write({**data, **changed})
                    with self.assertRaisesRegex(RuntimeError, "SHORT_ACTIVE_SOURCE_DRIFT"):
                        m.verify_remaining_sources(package)

    def test_existing_free_rss_is_preserved_without_new_sources(self):
        old,new,e=baseline()
        old.update({m.COLLECT:"true",m.RSS:"true"})
        self.assertEqual(m.trend_handoff_plan(old,new),{m.COLLECT:"true",m.RSS:"true"})
        m.validate_configuration(old,new,e)
        for patch in ({m.YOUTUBE:"true"},{m.EMAIL:"true"},{m.COLLECT:"1"},
                      {"RETAIL_YOUTUBE_DATA_API_KEY":"synthetic"}):
            with self.assertRaises(RuntimeError):
                m.trend_handoff_plan(old,{**new,**patch})
        with self.assertRaises(RuntimeError):
            m.trend_handoff_plan({**old,m.RSS:"false"},new)
        with self.assertRaises(RuntimeError):
            m.trend_handoff_plan(baseline()[0],{**new,m.COLLECT:"true"})

    def test_free_rss_flags_only_written_with_target_listener_after_drain(self):
        old,new,_=baseline()
        old.update({m.COLLECT:"true",m.RSS:"true"})
        state={m.FLEX:dict(old),m.Y1:dict(new)}
        events=[]
        def mutate(app,values,remove=()):
            events.append((app,dict(values)))
            state[app].update(values)
            for k in remove: state[app].pop(k)
        with patch.object(m,"settings",side_effect=lambda app:dict(state[app])), \
             patch.object(m,"change",side_effect=mutate), \
             patch.object(m,"drain",side_effect=lambda *a,**kw:events.append(("drain",a[1]))), \
             patch.object(m.h.guard,"probe"),patch.object(m,"inventory"), \
             patch.object(m,"validate_configuration"),patch.object(m,"idle"):
            m.transfer({},"999",old,new)
        self.assertNotIn(m.COLLECT,events[0][1])
        self.assertEqual(events[1],("drain",1800))
        self.assertEqual(events[2][1][m.COLLECT],"true")
        self.assertEqual(events[2][1][m.RSS],"true")
        self.assertEqual(events[2][1]["AzureWebJobs.feature2_collect_india_trends.Disabled"],"false")

    def test_no_mutation_of_planner_long_or_unknown_setting(self):
        cli=Mock()
        for key in (*m.h.DISABLE,"AzureWebJobs.render_campaign_reel.Disabled","RETAIL_STORAGE"):
            with self.assertRaises(RuntimeError):
                m.change(m.Y1,{key:"false"},runner=cli)
        cli.assert_not_called()

    def test_receipt_rejects_stale_or_failed_task5(self):
        meta={"id":123,"path":m.TASK5_PATH,"head_branch":"main","event":"workflow_dispatch",
              "run_attempt":1,"status":"completed","conclusion":"success","head_sha":"a"*40,
              "repository":{"full_name":m.REPO},"head_repository":{"full_name":m.REPO}}
        m.successful_run(meta,"123",m.TASK5_PATH)
        for field,value in (("conclusion","failure"),("event","push"),("head_branch","other"),("run_attempt",2)):
            with self.assertRaises(RuntimeError):
                m.successful_run({**meta,field:value},"123",m.TASK5_PATH)

    def test_transfer_preserves_planner_and_long_and_drains_before_activation(self):
        old,new,_=baseline()
        state={m.FLEX:dict(old),m.Y1:dict(new)}
        events=[]
        def mutate(app,values,remove=()):
            events.append((app,"write"))
            state[app].update(values)
            for k in remove: state[app].pop(k)
            self.assertEqual(state[m.FLEX][m.h.OWNER],m.PLANNER_RUN)
            self.assertEqual(state[m.Y1][m.h.OWNER],m.PLANNER_RUN)
        with patch.object(m,"settings",side_effect=lambda app:dict(state[app])), \
             patch.object(m,"change",side_effect=mutate), \
             patch.object(m,"drain",side_effect=lambda *a,**kw:events.append(("drain",a[1]))), \
             patch.object(m.h.guard,"probe"),patch.object(m,"inventory"), \
             patch.object(m,"validate_configuration"),patch.object(m,"idle"):
            m.transfer({},"999",old,new)
        self.assertEqual(events,[(m.FLEX,"write"),("drain",1800),(m.Y1,"write")])
        self.assertTrue(all(state[m.Y1][k]=="false" for k in m.FLAGS))

    def test_failed_drain_restores_flex_and_never_activates_target(self):
        old,new,_=baseline()
        state={m.FLEX:dict(old),m.Y1:dict(new)}
        def mutate(app,values,remove=()):
            self.assertEqual(app,m.FLEX)
            state[app].update(values)
            for k in remove: state[app].pop(k)
        with patch.object(m,"settings",side_effect=lambda app:dict(state[app])), \
             patch.object(m,"change",side_effect=mutate), \
             patch.object(m,"drain",side_effect=RuntimeError("synthetic")),patch.object(m,"idle"):
            with self.assertRaisesRegex(RuntimeError,"synthetic"):
                m.transfer({},"999",old,new)
        self.assertEqual(state,{m.FLEX:old,m.Y1:new})

    def test_receipt_blocks_before_cloud_or_settings(self):
        with patch.object(m.h,"trusted",return_value=("999",m.STAGE_RUN)), \
             patch.object(m,"verify_receipts",side_effect=RuntimeError("no task5")), \
             patch.object(m.h.guard,"verify") as verify,patch.object(m,"change") as write:
            with self.assertRaises(RuntimeError):
                m.run({"RGAI_P0249_SHORT_CONFIRM":m.CONFIRM})
            verify.assert_not_called()
            write.assert_not_called()
