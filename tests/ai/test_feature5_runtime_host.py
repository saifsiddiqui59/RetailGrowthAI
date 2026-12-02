"""Offline route, catalog and worker boundary tests; no cloud or inference."""
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from feature5_motion.native_job_admission import NativeJobAdmission
from feature5_motion.release_readiness import CATALOG_SQL, FACTS, evaluate_catalog, inspect_catalog
from feature5_motion.runtime_host import MotionHost, MotionWorker, RuntimeFlags, register_motion_route

SHOP="11111111-1111-4111-8111-111111111111"
OTHER="22222222-2222-4222-8222-222222222222"
JOB="33333333-3333-4333-8333-333333333333"
ATTEMPT="44444444-4444-4444-8444-444444444444"
HEADERS={"Authorization":"Bearer synthetic.jwt.token"}


class CatalogTests(TestCase):
    def test_missing_migrations_are_not_ready(self):
        facts={k:True for k in FACTS}
        for key in ("f7_receipt","credit_receipt","private_tables","internal_functions","private_media"):
            changed={**facts,key:False}
            self.assertFalse(evaluate_catalog(changed)["worker_schema_ready"])
            self.assertFalse(evaluate_catalog(changed)["status_schema_ready"])
        self.assertFalse(evaluate_catalog({**facts,"status_receipt":False})["status_schema_ready"])
        self.assertFalse(evaluate_catalog(facts)["activation_authorized"])
        self.assertFalse(evaluate_catalog(facts)["gpu_authorized"])
        with self.assertRaises(ValueError):
            evaluate_catalog({**facts,"credit_receipt":1})

    def test_catalog_transaction_rolls_back(self):
        # Use a real context manager mock so DB-API calls are inspectable.
        from unittest.mock import MagicMock
        conn=MagicMock(autocommit=False)
        cur=conn.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[({k:True for k in FACTS},),None]
        self.assertTrue(inspect_catalog(lambda:conn)["status_schema_ready"])
        self.assertEqual([c.args[0] for c in cur.execute.call_args_list],
                         ["SET TRANSACTION READ ONLY","SET LOCAL statement_timeout = '15000ms'",CATALOG_SQL])
        conn.rollback.assert_called_once()
        conn.close.assert_called_once()
        conn.commit.assert_not_called()


class HostTests(TestCase):
    def test_status_enabled_independently_while_gpu_off(self):
        read=Mock(return_value=[])
        verify=Mock(return_value=True)
        host=MotionHost(flags=RuntimeFlags(status=True),read_status=read,verify_release=verify)
        self.assertEqual(host.handle(method="GET",headers=HEADERS,shop_id=SHOP,query={})[0],200)
        read.assert_called_once_with("synthetic.jwt.token",SHOP,20)
        self.assertEqual(host.handle(method="POST",headers=HEADERS,shop_id=SHOP,query={},body=b"{}")[0],503)
        self.assertEqual(host.handle(method="GET",headers=HEADERS,shop_id=SHOP,query={"shop_id":OTHER})[0],400)
        self.assertEqual(host.handle(method="GET",headers={},shop_id=SHOP,query={})[0],401)
        self.assertEqual(verify.call_args_list[0].args,("STATUS",))

    def test_disabled_and_unverified_release_never_reads(self):
        read=Mock()
        for host in (MotionHost(read_status=read),
                     MotionHost(flags=RuntimeFlags(status=True),read_status=read,verify_release=lambda m:False)):
            self.assertEqual(host.handle(method="GET",headers=HEADERS,shop_id=SHOP,query={})[0],503)
        read.assert_not_called()

    def test_path_body_mismatch_is_rejected_before_admission(self):
        admission=NativeJobAdmission(connection_factory=Mock(),verify_user=Mock(),
             read_locked_package=Mock(),verify_locked_authorization=Mock(),enabled=True)
        host=MotionHost(flags=RuntimeFlags(admission=True,worker=True,gpu=True),
                        admission=admission,verify_release=lambda mode:True)
        body=json.dumps({"shop_id":OTHER,"job_id":JOB,"campaign_id":SHOP,"approval_id":ATTEMPT}).encode()
        with patch.object(admission,"admit") as admit:
            self.assertEqual(host.handle(method="POST",headers=HEADERS,shop_id=SHOP,query={},body=body)[0],400)
            admit.assert_not_called()

    def test_explicit_registration_only(self):
        class App:
            def route(self,**kw):
                self.route_options=kw
                return lambda fn:fn
            def function_name(self,**kw):
                self.name=kw["name"]
                return lambda fn:fn
        app=App()
        handler=register_motion_route(app,lambda body,**kw:(json.loads(body),kw),lambda:MotionHost())
        req=Mock(method="GET",headers=HEADERS,route_params={"shop_id":SHOP},params={})
        payload,meta=handler(req)
        self.assertEqual(meta["status_code"],503)
        self.assertEqual(meta["headers"]["Cache-Control"],"no-store")
        self.assertEqual(app.route_options["methods"],["GET","POST"])
        self.assertEqual(payload["error"],"premium_motion_disabled")


class WorkerTests(TestCase):
    def setUp(self):
        self.admission=NativeJobAdmission(connection_factory=Mock(),verify_user=Mock(),
            read_locked_package=Mock(),verify_locked_authorization=Mock(),enabled=True)
        self.scope=Mock(return_value=True)
        self.resolve=Mock()
        self.runtime=Mock(return_value=True)

    def worker(self,flags=RuntimeFlags(),**kw):
        args=dict(flags=flags,admission=self.admission,verify_release=lambda m:True,
                  verify_worker_scope=self.scope,verify_protected_runtime=self.runtime,
                  verify_first_frame=Mock(),resolve_recovery=self.resolve)
        args.update(kw)
        return MotionWorker(**args)

    def test_gpu_off_never_touches_queue_or_recovery(self):
        worker=self.worker(RuntimeFlags(worker=True))
        with patch.object(self.admission,"ready_jobs") as ready:
            self.assertEqual(worker.poll_once(shop_id=SHOP),{"state":"DISABLED"})
            self.assertEqual(worker.recover_once(shop_id=SHOP,job_id=JOB,attempt_token=ATTEMPT),{"state":"DISABLED"})
            ready.assert_not_called()
        self.resolve.assert_not_called()
        self.runtime.assert_not_called()

    def test_one_db_selected_job_and_no_retry_after_error(self):
        worker=self.worker(RuntimeFlags(worker=True,gpu=True))
        with patch.object(self.admission,"ready_jobs",return_value=(JOB,)) as ready, \
             patch.object(worker._invocation,"submit_once",side_effect=RuntimeError("lost ACK")) as submit:
            self.assertEqual(worker.poll_once(shop_id=SHOP),{"state":"RECONCILIATION_REQUIRED"})
            ready.assert_called_once_with(shop_id=SHOP,limit=1)
            submit.assert_called_once()
            self.assertEqual(submit.call_args.kwargs["job_id"],JOB)

    def test_untrusted_recovery_metadata_denied(self):
        self.resolve.return_value={"private_output_root":"/untrusted"}
        worker=self.worker(RuntimeFlags(worker=True,gpu=True))
        with patch.object(worker._invocation,"recover_once") as recover:
            self.assertEqual(worker.recover_once(shop_id=SHOP,job_id=JOB,attempt_token=ATTEMPT),{"state":"DISABLED"})
            recover.assert_not_called()

    def test_maintenance_is_separate_from_gpu(self):
        worker=self.worker(RuntimeFlags(maintenance=True))
        with patch.object(worker._invocation,"expire_once",return_value=(JOB,)) as expire:
            self.assertEqual(worker.expire_once(shop_id=SHOP),{"state":"EXPIRED_HELD","count":1})
            expire.assert_called_once_with(shop_id=SHOP,limit=10)
    def test_scope_is_rechecked_at_actual_runtime_boundary(self):
        worker=self.worker(RuntimeFlags(worker=True,gpu=True))
        self.assertTrue(worker._invocation._verify("SUBMIT",SHOP,JOB,ATTEMPT))
        self.scope.return_value=False
        self.assertFalse(worker._invocation._verify("SUBMIT",SHOP,JOB,ATTEMPT))
        self.runtime.assert_called_once_with("SUBMIT",SHOP,JOB,ATTEMPT)

    def test_release_revocation_blocks_next_runtime_boundary(self):
        release=Mock(return_value=True)
        worker=self.worker(RuntimeFlags(worker=True,gpu=True),verify_release=release)
        self.assertTrue(worker._invocation._verify("RECOVER",SHOP,JOB,ATTEMPT))
        release.return_value=False
        self.assertFalse(worker._invocation._verify("RECOVER",SHOP,JOB,ATTEMPT))
        self.runtime.assert_called_once_with("RECOVER",SHOP,JOB,ATTEMPT)


class DuplicateJsonTests(TestCase):
    def test_duplicate_submit_keys_denied_without_admission(self):
        admission=NativeJobAdmission(connection_factory=Mock(),verify_user=Mock(),
             read_locked_package=Mock(),verify_locked_authorization=Mock(),enabled=True)
        host=MotionHost(flags=RuntimeFlags(admission=True,worker=True,gpu=True),
                        admission=admission,verify_release=lambda mode:True)
        body=('{"shop_id":"'+SHOP+'","shop_id":"'+SHOP+'","job_id":"'+JOB+
              '","campaign_id":"'+SHOP+'","approval_id":"'+ATTEMPT+'"}').encode()
        with patch.object(admission,"admit") as admit:
            self.assertEqual(host.handle(method="POST",headers=HEADERS,shop_id=SHOP,query={},body=body)[0],400)
            admit.assert_not_called()


class StatusReceiptVersionTests(TestCase):
    def test_catalog_status_receipt_matches_release_script(self):
        import importlib.util, pathlib
        root=pathlib.Path(__file__).resolve().parents[2]
        spec=importlib.util.spec_from_file_location("f5s",root/"scripts/deploy/feature5_status_dev_release.py")
        f5s=importlib.util.module_from_spec(spec); spec.loader.exec_module(f5s)
        from feature5_motion import release_readiness as rr
        self.assertIn((f5s.VERSION,f5s.NAME),rr.RECEIPTS)
        self.assertIn("version='"+f5s.VERSION+"' and name='"+f5s.NAME+"'",rr.CATALOG_SQL)
