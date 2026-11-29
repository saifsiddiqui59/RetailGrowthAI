"""No-network regressions: worker flags are not queue drain proof."""
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ops/p0249-y1-cutover"))
import inspect_worker_ownership as m

class WorkerInventoryTests(unittest.TestCase):
    def test_worker_setting_classifications(self):
        w = "render_campaign_reel"
        key = "AzureWebJobs." + w + ".Disabled"
        self.assertEqual(m.classify({w}, {}, w), "INDEXED_POTENTIAL_CONSUMER")
        self.assertEqual(m.classify({w}, {key: "true"}, w), "INDEXED_DISABLED_SETTING")
        self.assertEqual(m.classify(set(), {key: "false"}, w), "NOT_INDEXED")
        self.assertEqual(m.classify({w}, {key: "secret"}, w), "INVALID_FLAG")
        self.assertEqual(m.classify({w}, {key: "true", key.lower(): "false"}, w), "AMBIGUOUS")
    def test_nine_exact_workers(self):
        self.assertEqual(len(m.WORKERS), 9)
    def test_wrong_scope_never_reads(self):
        with self.assertRaisesRegex(RuntimeError, "SCOPE"):
            m.inventory(env={}, reader=lambda *_: self.fail("unexpected Azure read"))
    def test_exact_scope_inventory_is_never_handoff_permission(self):
        sub = "synthetic"
        def read(*args):
            if args == ("account", "show"): return {"id": sub}
            if args[:2] == ("group", "show"):
                return {"name": m.RG, "location": "centralindia", "tags": {"app":"RetailGrowthAI","environment":"dev"}}
            app = args[args.index("-n")+1]
            if args[:2] == ("resource", "show"):
                return {"name":app,"id":"/subscriptions/"+sub+"/resourceGroups/"+m.RG+"/providers/Microsoft.Web/sites/"+app,"properties":{"state":"Running"}}
            if args[:3] == ("functionapp","function","list"):
                names = m.ALL_HTTP_FUNCTIONS if app == m.Y1 else m.WORKERS
                return [{"name":app+"/"+n} for n in names]
            if args[:3] == ("functionapp","config","appsettings"):
                return [{"name":"RETAIL_STORAGE","value":"PRIVATE_SYNTHETIC"}]
            self.fail("unapproved command")
        env={"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":"saifsiddiqui59/RetailGrowthAI","GITHUB_REF":"refs/heads/main","AZURE_SUBSCRIPTION_ID":sub}
        result=m.inventory(env,read)
        self.assertTrue(result["y1_exact_http_only"])
        self.assertFalse(result["handoff_authorized"])
        self.assertFalse(result["drain_proven"])
        self.assertFalse(result["duplicate_potential_consumers"])
        self.assertNotIn("PRIVATE_SYNTHETIC", str(result))


class PlannerQueueMetadataTests(unittest.TestCase):
    sub = "00000000-0000-4000-8000-000000000001"
    storage = "DefaultEndpointsProtocol=https;AccountName=" + m.STORAGE + ";AccountKey=synthetic-key==;EndpointSuffix=core.windows.net"
    def response(self, queue, count):
        return {"id": m.queue_resource_id(self.sub, queue), "name": queue,
                "properties": {"approximateMessageCount": count}}
    def test_exact_storage_rejects_foreign_endpoint_duplicate_key_and_sas(self):
        self.assertTrue(m.exact_storage_connection(self.storage))
        for value in (self.storage.replace(m.STORAGE, "foreign"),
                      self.storage + ";QueueEndpoint=https://foreign.invalid",
                      self.storage + ";accountname=" + m.STORAGE,
                      self.storage + ";SharedAccessSignature=synthetic",
                      self.storage.replace("https", "http")):
            self.assertFalse(m.exact_storage_connection(value))
    def test_storage_mismatch_never_reads_queues(self):
        result = m.planner_queue_inventory(self.sub, {"RETAIL_STORAGE":self.storage},
            {"RETAIL_STORAGE":self.storage+"different"}, lambda *_:self.fail("unexpected queue read"))
        self.assertFalse(result["shared_exact_planning_storage"])
        self.assertFalse(result["planning_queues_zero_snapshot"])
        self.assertFalse(result["planner_activation_authorized"])
    def test_exact_counts_and_flags_are_diagnostic_only(self):
        settings = {"RETAIL_STORAGE":self.storage, "RETAIL_ENABLE_MOCK_CAMPAIGNS":"true",
                    "RETAIL_ENABLE_DEV_RETAINED_FIXTURE_PLANNER":"true"}
        calls = []
        def reader(sub,queue):
            calls.append((sub,queue))
            return 0
        result = m.planner_queue_inventory(self.sub, settings, settings, reader)
        self.assertEqual(calls, [(self.sub,q) for q in m.PLANNING_QUEUES])
        self.assertTrue(result["planning_queues_zero_snapshot"])
        self.assertTrue(result["y1_retained_planner_flags_set"])
        self.assertFalse(result["planner_activation_authorized"])
        self.assertNotIn("synthetic-key",str(result))
        for count in (2, None, False, -1, "0"):
            self.assertFalse(m.planner_queue_inventory(self.sub,settings,settings,
                lambda *_:count)["planning_queues_zero_snapshot"])
    def test_response_requires_exact_resource_and_nonnegative_integer(self):
        q = m.PLANNING_QUEUES[0]
        self.assertEqual(m.exact_queue_count(self.response(q,0),self.sub,q),0)
        for count in (None, False, "0", -1, 2147483648):
            with self.assertRaises(RuntimeError):
                m.exact_queue_count(self.response(q,count),self.sub,q)
        with self.assertRaises(RuntimeError):
            m.exact_queue_count(self.response(m.PLANNING_QUEUES[1],0),self.sub,q)
    def test_only_exact_arm_get_no_credentials(self):
        import json
        from types import SimpleNamespace
        q=m.PLANNING_QUEUES[0]
        def runner(args, **kwargs):
            self.assertEqual(args,("az","rest","--method","get","--url",
                "https://management.azure.com"+m.queue_resource_id(self.sub,q)+"?api-version=2025-08-01","--output","json"))
            self.assertTrue(kwargs["capture_output"])
            return SimpleNamespace(returncode=0,stdout=json.dumps(self.response(q,3)))
        self.assertEqual(m.read_queue_metadata(self.sub,q,runner),3)
        with self.assertRaises(RuntimeError):
            m.read_queue_metadata(self.sub,"foreign",lambda *_:self.fail("unexpected read"))
        def denied(*args,**kwargs):
            raise RuntimeError("sensitive upstream diagnostic")
        with self.assertRaisesRegex(RuntimeError,"^PLANNER_QUEUE_METADATA_UNAVAILABLE$"):
            m.read_queue_metadata(self.sub,q,denied)
    def test_duplicate_flag_cannot_pass(self):
        key="RETAIL_ENABLE_MOCK_CAMPAIGNS"
        self.assertFalse(m.planner_flag({key:"true",key.lower():"false"},key))
