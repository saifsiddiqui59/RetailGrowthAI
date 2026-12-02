"""HTTP telemetry stays useful under errors without carrying customer data."""
import json
from pathlib import Path
import re
import sys
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "azure-functions/campaign-api"))
from request_diagnostics import RequestDiagnostics, otel_context, retry_advice, route_name, shop_key

CID = "a1111111-1111-4111-8111-111111111111"
DID = "b2222222-2222-4222-8222-222222222222"


class Capture:
    def __init__(self): self.rows = []
    def info(self, message): self.rows.append(json.loads(message))


class DiagnosticsTests(unittest.TestCase):
    def test_route_names_are_fixed_and_do_not_include_ids_or_queries(self):
        self.assertEqual(route_name("PATCH", f"/api/campaigns/{CID}/days/{DID}"), "campaign.day.save")
        self.assertEqual(route_name("GET", f"/poster-jobs/{CID}/download"), "poster.download")
        self.assertEqual(route_name("GET", f"/api/campaigns/{CID}/days/{DID}/posters"), "poster.list")
        self.assertEqual(route_name("POST", f"/api/poster-drafts/{DID}/select"), "poster.select")
        self.assertEqual(route_name("POST", f"/poster-jobs/{DID}/select"), "unknown")
        self.assertEqual(route_name("GET", f"/campaigns/{CID}/posters"), "unknown")
        for path in ("https://bad.example/a?token=secret", "/campaigns/person@email.test",
                     f"/campaigns/{CID}?token=secret", "/campaigns/../secret", None,
                     "/" + "a" * 513):
            self.assertEqual(route_name("GET", path), "unknown")

    def test_secrets_in_payload_or_path_cannot_reach_log(self):
        logger = Capture()
        clock = iter((10.0, 10.125)).__next__
        item = RequestDiagnostics("GET", "/unknown?token=private", clock=clock, logger=logger)
        headers = item.complete(503, {"error": "email@private.test", "jwt": "Bearer secret",
                                      "url": "https://private.test/?token=secret"})
        self.assertEqual(logger.rows[0]["error_code"], "OTHER")
        self.assertEqual(logger.rows[0]["route"], "unknown")
        self.assertEqual(logger.rows[0]["latency_ms"], 125)
        self.assertNotIn("private", json.dumps(logger.rows))
        self.assertTrue(re.fullmatch("[0-9a-f]{32}", headers["X-Request-ID"]))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["Access-Control-Expose-Headers"], "X-Request-ID")
        self.assertEqual(headers["Retry-After"], "2")

    def test_malformed_json_denial_and_config_failure_have_safe_headers(self):
        for code, error, outcome in ((400, "INVALID_REQUEST", "failed"),
                                      (401, "UNAUTHORIZED", "denied"),
                                      (503, "SERVICE_NOT_CONFIGURED", "failed")):
            logger = Capture()
            item = RequestDiagnostics("POST", "/campaigns", logger=logger)
            headers = item.complete(code, {"error": error})
            self.assertEqual(logger.rows[0]["status"], outcome)
            self.assertEqual(logger.rows[0]["status_code"], code)
            self.assertEqual(logger.rows[0]["error_code"], error)
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertNotIn("Retry-After", headers)

    def test_no_automatic_mutation_replay_even_if_server_has_idempotency(self):
        for method in ("POST", "PATCH", "PUT", "DELETE", "OTHER"):
            self.assertEqual(retry_advice(method, 503), "reconcile_first")
        for method in ("GET", "HEAD"):
            for code in (502, 503, 504):
                self.assertEqual(retry_advice(method, code), "bounded_read")
        for code in (200, 400, 401, 403, 409, 429, 500):
            self.assertEqual(retry_advice("GET", code), "none")

    def test_exactly_one_event_even_if_complete_called_twice(self):
        logger = Capture()
        item = RequestDiagnostics("GET", f"/campaigns/{CID}", logger=logger)
        original = item.complete(200, {"days": [{"private": "copy"}]})
        original["X-Request-ID"] = "caller-mutated"
        repeated = item.complete(500, {"error": "INTERNAL_ERROR"})
        self.assertEqual(len(logger.rows), 1)
        self.assertEqual(logger.rows[0]["status_code"], 200)
        self.assertNotEqual(repeated["X-Request-ID"], "caller-mutated")

    def test_negative_or_unbounded_clock_does_not_corrupt_metrics(self):
        for stop, expected in ((-4.0, 0), (float("inf"), 0), (10**20, 86_400_000)):
            logger = Capture()
            item = RequestDiagnostics("GET", "/unknown", logger=logger,
                                      clock=iter((0.0, stop)).__next__)
            item.complete(404)
            self.assertEqual(logger.rows[0]["latency_ms"], expected)

    def test_invalid_status_and_untrusted_method_never_enter_log(self):
        logger = Capture()
        item = RequestDiagnostics("GET\nAuthorization: secret", "/campaigns", logger=logger)
        for value in (True, "503", 0, 999):
            with self.assertRaises(ValueError): item.complete(value)
        self.assertFalse(logger.rows)
        item.complete(404, {"error": {"Authorization": "secret"}})
        self.assertEqual(logger.rows[0]["method"], "OTHER")
        self.assertNotIn("secret", json.dumps(logger.rows))


    def test_otel_session_and_thread_ids_are_kept_only_when_random_hex(self):
        sid, tid, span = "a" * 32, "0123456789abcdef" * 2, "b" * 16
        good = {"traceparent": f"00-{tid}-{span}-01",
                "baggage": f"rgai.session_id={sid},rgai.thread_id={tid};p=1,other=x"}
        self.assertEqual(otel_context(good), {"otel_trace_id": tid, "session_id": sid,
                                              "thread_id": tid})
        for bad in ({"traceparent": "00-" + "0" * 32 + "-" + span + "-01"},
                    {"traceparent": f"ff-{tid}-{span}-01"},
                    {"baggage": "rgai.session_id=person@email.test"},
                    {"baggage": "rgai.thread_id=Bearer%20secret"},
                    {"baggage": "rgai.session_id=" + "A" * 32},
                    {"baggage": "x=" + "y" * 600 + ",rgai.session_id=" + sid},
                    {}, None):
            found = otel_context(bad)
            self.assertEqual(found, {"otel_trace_id": "", "session_id": "", "thread_id": ""})

    def test_event_carries_stage_ids_and_pseudonymous_shop_never_raw(self):
        sid, tid = "c" * 32, "d" * 32
        shop = "e3333333-3333-4333-8333-333333333333"
        logger = Capture()
        item = RequestDiagnostics("GET", f"/api/render-jobs/{CID}/download", logger=logger,
                                  headers={"baggage": f"rgai.session_id={sid},rgai.thread_id={tid}"})
        with unittest.mock.patch.dict("os.environ", {"RETAIL_SUPABASE_SERVICE_ROLE_KEY": "k"}):
            item.complete(200, {"shop_id": shop, "url": "https://signed.test/?sig=secret"})
        row = logger.rows[0]
        self.assertEqual(row["schema_version"], 2)
        self.assertEqual((row["stage"], row["session_id"], row["thread_id"]),
                         ("download", sid, tid))
        self.assertRegex(row["shop_key"], "^[0-9a-f]{16}$")
        self.assertEqual(row["shop_key"], shop_key(shop, "k"))
        self.assertNotEqual(row["shop_key"], shop_key(shop, "other"))
        self.assertNotIn(shop, json.dumps(row))
        self.assertNotIn("secret", json.dumps(row))

    def test_shop_key_absent_on_errors_bad_ids_or_without_server_secret(self):
        shop = "e3333333-3333-4333-8333-333333333333"
        self.assertEqual(shop_key(shop, ""), "")
        self.assertEqual(shop_key("not-a-uuid", "k"), "")
        self.assertEqual(shop_key(shop.replace("-", ""), "k"), "")
        logger = Capture()
        RequestDiagnostics("GET", f"/campaigns/{CID}", logger=logger).complete(
            403, {"error": "FORBIDDEN", "shop_id": shop})
        self.assertEqual(logger.rows[0]["shop_key"], "")
        self.assertEqual(logger.rows[0]["stage"], "brief")

    def test_flow_stages_cover_brief_plan_poster_reel_edit_download(self):
        stages = {}
        for method, path in (("POST", "/campaigns"),
                             ("POST", f"/campaigns/{CID}/feature4-plans"),
                             ("POST", f"/poster-drafts/{DID}/renders"),
                             ("POST", f"/campaigns/{CID}/feature4-renders"),
                             ("PATCH", f"/campaigns/{CID}/days/{DID}"),
                             ("GET", f"/poster-jobs/{CID}/download")):
            logger = Capture()
            RequestDiagnostics(method, path, logger=logger).complete(200)
            stages[logger.rows[0]["stage"]] = logger.rows[0]["route"]
        self.assertEqual(set(stages), {"brief", "plan", "poster", "reel", "edit", "download"})


if __name__ == "__main__": unittest.main()
