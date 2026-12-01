"""Offline HTTP boundary tests for retailer Premium AI Motion. No DB, GPU or network."""
import json
import unittest
from uuid import uuid4

from feature5_motion.native_http import (
    NativeMotionHttp, MotionHttpDenied, postgrest_status_reader,
)
from feature5_motion.wan22_motion_adapter import WanCompatibilityError

AUTH = {"Authorization": "Bearer header.payload.signature"}


def ids():
    return {k: str(uuid4()) for k in ("shop_id", "campaign_id", "approval_id", "job_id")}


class Admission:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result
        self.error = error

    def admit(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return kwargs["job_id"] if self.result is None else self.result


def row(**over):
    base = {"job_id": str(uuid4()), "campaign_id": str(uuid4()), "status": "QUEUED",
            "created_at": "2026-12-01T09:30:00.123456+00:00", "output_ready": False,
            "output_asset_id": None}
    base.update(over)
    return base


class SubmitTests(unittest.TestCase):
    def test_disabled_by_default(self):
        adm = Admission()
        status, headers, body = NativeMotionHttp(admission=adm).submit(
            method="POST", headers=AUTH, body=json.dumps(ids()).encode())
        self.assertEqual((status, body), (503, {"error": "premium_motion_disabled"}))
        self.assertEqual(adm.calls, [])
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_enabled_without_admission_stays_disabled(self):
        status, _, _ = NativeMotionHttp(enabled=True).submit(method="POST", headers=AUTH, body=b"{}")
        self.assertEqual(status, 503)

    def test_truthy_non_bool_flag_does_not_enable(self):
        status, _, _ = NativeMotionHttp(admission=Admission(), enabled="true").submit(
            method="POST", headers=AUTH, body=json.dumps(ids()).encode())
        self.assertEqual(status, 503)

    def test_admits_identifiers_only(self):
        adm = Admission()
        req = ids()
        status, _, body = NativeMotionHttp(admission=adm, enabled=True).submit(
            method="POST", headers=AUTH, body=json.dumps(req).encode())
        self.assertEqual((status, body), (202, {"job_id": req["job_id"], "status": "QUEUED"}))
        self.assertEqual(adm.calls, [dict(req, token="header.payload.signature")])

    def test_rejects_extra_or_missing_fields(self):
        api = NativeMotionHttp(admission=Admission(), enabled=True)
        for extra in ({"package": {}}, {"amount": "1"}, {"prompt": "x"}, {"actor_id": str(uuid4())}):
            req = dict(ids(), **extra)
            status, _, _ = api.submit(method="POST", headers=AUTH, body=json.dumps(req).encode())
            self.assertEqual(status, 400, extra)
        req = ids()
        req.pop("approval_id")
        self.assertEqual(api.submit(method="POST", headers=AUTH, body=json.dumps(req).encode())[0], 400)

    def test_rejects_bad_identifiers_and_bodies(self):
        api = NativeMotionHttp(admission=Admission(), enabled=True)
        bad = ids()
        bad["shop_id"] = bad["shop_id"].upper()
        for body in (json.dumps(bad).encode(), b"", b"[]", b"{", b"\xff\xfe",
                     b" " * 4097, json.dumps(dict(ids(), job_id="1")).encode()):
            self.assertEqual(api.submit(method="POST", headers=AUTH, body=body)[0], 400)
        self.assertEqual(api.submit(method="POST", headers=AUTH, body="{}")[0], 400)

    def test_requires_bearer_and_post(self):
        api = NativeMotionHttp(admission=Admission(), enabled=True)
        body = json.dumps(ids()).encode()
        for headers in ({}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer "},
                        {"Authorization": "Bearer a b"}, {"authorization": "Bearer x", "Authorization": "Bearer y"},
                        {"Authorization": "Bearer " + "a" * 16385}, None):
            self.assertEqual(api.submit(method="POST", headers=headers, body=body)[0], 401)
        self.assertEqual(api.submit(method="GET", headers=AUTH, body=body)[0], 405)

    def test_route_shop_must_match_body(self):
        adm = Admission()
        req = ids()
        api = NativeMotionHttp(admission=adm, enabled=True)
        self.assertEqual(api.submit(method="POST", headers=AUTH, body=json.dumps(req).encode(),
                                    route_shop_id=str(uuid4()))[0], 400)
        self.assertEqual(adm.calls, [])
        self.assertEqual(api.submit(method="POST", headers=AUTH, body=json.dumps(req).encode(),
                                    route_shop_id=req["shop_id"])[0], 202)

    def test_denial_is_generic(self):
        for err in (WanCompatibilityError("Feature tenant denied: secret detail"), ValueError("x")):
            status, _, body = NativeMotionHttp(admission=Admission(error=err), enabled=True).submit(
                method="POST", headers=AUTH, body=json.dumps(ids()).encode())
            self.assertEqual((status, body), (409, {"error": "premium_motion_not_admitted"}))
            self.assertNotIn("secret", json.dumps(body))

    def test_infrastructure_failure_and_identity_mismatch(self):
        status, _, body = NativeMotionHttp(admission=Admission(error=OSError("db host x")), enabled=True).submit(
            method="POST", headers=AUTH, body=json.dumps(ids()).encode())
        self.assertEqual((status, body), (503, {"error": "premium_motion_unavailable"}))
        status, _, _ = NativeMotionHttp(admission=Admission(result=str(uuid4())), enabled=True).submit(
            method="POST", headers=AUTH, body=json.dumps(ids()).encode())
        self.assertEqual(status, 503)


class StatusTests(unittest.TestCase):
    def api(self, rows=None, error=None):
        self.calls = []

        def read(token, shop, limit):
            self.calls.append((token, shop, limit))
            if error:
                raise error
            return rows if rows is not None else []
        return NativeMotionHttp(read_status=read, enabled=True)

    def test_disabled_by_default(self):
        status, _, _ = NativeMotionHttp(read_status=lambda *a: []).status(
            method="GET", headers=AUTH, query={"shop_id": str(uuid4())})
        self.assertEqual(status, 503)

    def test_returns_safe_rows(self):
        shop = str(uuid4())
        asset = str(uuid4())
        rows = [row(), row(status="SUCCEEDED", output_ready=True, output_asset_id=asset)]
        status, _, body = self.api(rows).status(method="GET", headers=AUTH, query={"shop_id": shop, "limit": "5"})
        self.assertEqual(status, 200)
        self.assertEqual(body["jobs"][1]["output_asset_id"], asset)
        self.assertEqual(self.calls, [("header.payload.signature", shop, 5)])

    def test_rejects_leaky_or_malformed_rows(self):
        shop = {"shop_id": str(uuid4())}
        for bad in ([row(binding_sha256="a" * 64)], [row(status="queued")], [row(output_asset_id=str(uuid4()))],
                    [row(status="QUEUED", output_ready=True, output_asset_id=str(uuid4()))],
                    [row(output_ready=1)], [row(created_at="yesterday")], {"jobs": []}, [row()] * 2):
            status, _, body = self.api(bad).status(method="GET", headers=AUTH, query=shop)
            self.assertEqual((status, body), (503, {"error": "premium_motion_unavailable"}), bad)
        dup = row()
        self.assertEqual(self.api([dup, dict(dup)]).status(method="GET", headers=AUTH,
                         query=dict(shop, limit="5"))[0], 503)

    def test_query_validation(self):
        api = self.api()
        for q in ({}, {"shop_id": "x"}, {"shop_id": str(uuid4()), "limit": "0"},
                  {"shop_id": str(uuid4()), "limit": "51"}, {"shop_id": str(uuid4()), "limit": 5},
                  {"shop_id": str(uuid4()), "extra": "1"}, None):
            self.assertEqual(api.status(method="GET", headers=AUTH, query=q)[0], 400, q)
        self.assertEqual(self.calls, [])
        self.assertEqual(api.status(method="POST", headers=AUTH, query={"shop_id": str(uuid4())})[0], 405)
        self.assertEqual(api.status(method="GET", headers={}, query={"shop_id": str(uuid4())})[0], 401)

    def test_denial_and_outage(self):
        q = {"shop_id": str(uuid4())}
        self.assertEqual(self.api(error=MotionHttpDenied()).status(method="GET", headers=AUTH, query=q)[:3:2],
                         (403, {"error": "forbidden"}))
        self.assertEqual(self.api(error=OSError()).status(method="GET", headers=AUTH, query=q)[0], 503)


class PostgrestReaderTests(unittest.TestCase):
    def test_calls_rpc_as_end_user(self):
        sent = []

        def post(url, headers, body):
            sent.append((url, headers, json.loads(body)))
            return 200, []
        read = postgrest_status_reader(supabase_url="https://example.supabase.co",
                                       publishable_key="sb_publishable_x", post_json=post)
        shop = str(uuid4())
        self.assertEqual(read("user.jwt", shop, 7), [])
        url, headers, body = sent[0]
        self.assertEqual(url, "https://example.supabase.co/rest/v1/rpc/feature5_motion_jobs")
        self.assertEqual(headers["Authorization"], "Bearer user.jwt")
        self.assertEqual(body, {"p_shop": shop, "p_limit": 7})

    def test_maps_denial_and_outage(self):
        for code, exc in ((401, MotionHttpDenied), (403, MotionHttpDenied), (500, RuntimeError), (400, RuntimeError)):
            read = postgrest_status_reader(supabase_url="https://example.supabase.co",
                                           publishable_key="k", post_json=lambda *a, c=code: (c, {}))
            with self.assertRaises(exc):
                read("t", str(uuid4()), 1)

    def test_requires_https_origin(self):
        for url in ("http://example.supabase.co", "https://example.supabase.co/path", "https://u@x.co", None):
            with self.assertRaises(ValueError):
                postgrest_status_reader(supabase_url=url, publishable_key="k", post_json=lambda *a: None)


if __name__ == "__main__":
    unittest.main()
