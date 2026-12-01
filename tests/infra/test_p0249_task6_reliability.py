"""Offline tests for the #249 Task 6 two-shop E2E and reliability runner."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests/e2e"), str(ROOT / "ai-agents/src")]
import p0249_task6_reliability as m

RJ = ["00000000-0000-4000-8000-0000000000e%d" % i for i in range(2)]
PJ = ["00000000-0000-4000-8000-0000000000f%d" % i for i in range(2)]
PID = ["00000000-0000-4000-8000-0000000000a%d" % i for i in range(2)]


def plan():
    out = []
    for i in range(2):
        rs = {"job_id": RJ[i], "status": "SUCCEEDED"}
        out.append({"token": "tok%d" % i, "shop": i, "campaign_id": "c%d" % i, "day_id": "d%d" % i,
                    "render_job": RJ[i], "poster_job": PJ[i], "poster_id": PID[i],
                    "routes": (("campaign", "/api/campaigns/c%d" % i, None),
                               ("render_status", "/api/render-jobs/" + RJ[i], rs))})
    return out


class Task6Tests(unittest.TestCase):
    def test_nearest_rank_percentiles(self):
        values = list(range(1, 101))
        self.assertEqual((m.percentile(values, 50), m.percentile(values, 95),
                          m.percentile(values, 99)), (50, 95, 99))
        self.assertEqual(m.percentile([7], 99), 7)
        with self.assertRaises(RuntimeError):
            m.percentile([], 95)

    def _get(self, statuses=None):
        calls = []
        def get(path, token):
            calls.append((path, token))
            status = (statuses or {}).get(len(calls), 200)
            body = ({"job_id": path.rsplit("/", 1)[1], "status": "SUCCEEDED"}
                    if "render-jobs" in path else {"id": "x"})
            return status, body, 100.0 + len(calls) % 7
        return get, calls

    def test_measure_reports_windows_and_idles_once(self):
        get, calls = self._get()
        sleeps, lines = [], []
        result = m.measure(plan(), lines.append, get, sleeps.append, rounds=3)
        self.assertEqual(sleeps.count(m.IDLE_SECONDS), 1)
        self.assertEqual(result["warm"]["n"], 12)
        self.assertEqual(result["post_idle_first"]["n"], 4)
        self.assertEqual(result["all"]["n"], 28)
        self.assertEqual(result["all"]["5xx"], 0)
        self.assertTrue(any(l.startswith("P0249_TASK6_LATENCY_ALL=") for l in lines))
        self.assertTrue(any(l.startswith("P0249_TASK6_ROUTE_RENDER_STATUS=") for l in lines))

    def test_any_503_or_transport_failure_fails(self):
        for status in (503, 502, 0):
            get, _ = self._get({5: status})
            with self.assertRaisesRegex(RuntimeError, "GATEWAY_OR_TRANSPORT"):
                m.measure(plan(), lambda _: None, get, lambda _: None, rounds=2)

    def test_wrong_status_body_fails(self):
        def get(path, token):
            return 200, {"job_id": "other", "status": "SUCCEEDED"}, 10.0
        with self.assertRaisesRegex(RuntimeError, "SIGNED_READ_MISMATCH"):
            m.measure(plan(), lambda _: None, get, lambda _: None, rounds=1)

    def test_duplicates_must_return_same_job_and_deny_foreign(self):
        p = plan()
        subjects = [object(), object()]
        def send(path, token, body):
            i = 0 if path.startswith("/api/campaigns/c0") or PID[0] in path else 1
            if token != "tok%d" % i:
                return m.denials.NOT_FOUND
            if path.endswith("/renders") and "campaigns" in path:
                return 200, {"job_id": RJ[i], "status": "SUCCEEDED"}
            return 202, {"job_id": PJ[i], "status": "QUEUED"}
        with patch.object(m.denials, "validate_subjects", return_value=["tok0", "tok1"]), \
             patch.object(m, "targets", return_value=p):
            self.assertEqual(m.duplicates(subjects, p, send),
                             {"duplicate_same_job": 4, "foreign_duplicate_denied": 4})
            def new_job(path, token, body):
                r = send(path, token, body)
                return (202, {"job_id": "new", "status": "QUEUED"}) if r[0] == 200 else r
            with self.assertRaisesRegex(RuntimeError, "DUPLICATE_RENDER_NOT_IDEMPOTENT"):
                m.duplicates(subjects, p, new_job)
            def leaky(path, token, body):
                return 200, {"job_id": RJ[0], "status": "SUCCEEDED"}
            with self.assertRaisesRegex(RuntimeError, "FOREIGN_DUPLICATE"):
                m.duplicates(subjects, p, leaky)

    def test_expired_waits_past_exp_then_requires_401(self):
        p = plan()
        slept = []
        with patch.object(m, "token_exp", return_value=1000):
            out = m.expired(p, lambda _: None, lambda path, tok: (401, {"error": "UNAUTHORIZED"}, 1.0),
                            slept.append, now=lambda: 400)
            self.assertEqual(out, {"expired_denied": 4})
            self.assertEqual(slept, [1000 + m.EXPIRY_GRACE_SECONDS - 400])
            with self.assertRaisesRegex(RuntimeError, "EXPIRED_TOKEN_NOT_DENIED"):
                m.expired(p, lambda _: None, lambda path, tok: (200, {}, 1.0), slept.append,
                          now=lambda: 400)
            with self.assertRaisesRegex(RuntimeError, "TOKEN_LIFETIME_UNBOUNDED"):
                m.expired(p, lambda _: None, None, slept.append, now=lambda: -5000)

    def test_run_requires_confirm_reviewed_sha_and_first_attempt(self):
        sha = "a" * 40
        good = {"RGAI_P0249_TASK6_CONFIRM": m.CONFIRM, "GITHUB_SHA": sha,
                "RGAI_REVIEWED_MAIN_SHA": sha, "GITHUB_RUN_ATTEMPT": "1"}
        for key, value in (("RGAI_P0249_TASK6_CONFIRM", "NO"), ("RGAI_REVIEWED_MAIN_SHA", "b" * 40),
                           ("GITHUB_RUN_ATTEMPT", "2")):
            with patch.object(m, "signed_pair") as signed:
                with self.assertRaisesRegex(RuntimeError, "EXACT_CONFIRM"):
                    m.run({**good, key: value}, send=lambda *a: None)
                signed.assert_not_called()

    def test_workflow_is_manual_protected_and_azure_free(self):
        text = (ROOT / ".github/workflows/p0249-task6-reliability-protected.yml").read_text()
        self.assertIn("workflow_dispatch:", text)
        self.assertNotIn("\n  push:", text)
        self.assertIn("environment: dev", text)
        self.assertIn('default: "NO"', text)
        self.assertNotIn("azure/login", text)
        self.assertIn("p0249_task6_reliability.py", text)


if __name__ == "__main__":
    unittest.main()
