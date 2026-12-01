import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "e2e"))
import f1_credit_two_shop_acceptance as acc  # noqa: E402

A, B = "fc000000-0000-4000-8000-0000000000a1", "fc000000-0000-4000-8000-0000000000b1"
UA, UB = "fc000000-0000-4000-8000-0000000000a2", "fc000000-0000-4000-8000-0000000000b2"


def fake_server(pilot=A, leak=None, drift=False):
    calls = []
    def request(url, method="GET", data=None, headers=None, expected=(200,), timeout=20):
        name = url.rsplit("/", 1)[1]
        me = headers["who"]
        own = A if me == "a" else B
        calls.append((me, name, data))
        shop = (data or {}).get("p_shop")
        status, body = 403, None
        if name in ("retail_credit_owner_summary", "retail_credit_estimate") and (shop == own or leak == name):
            on = shop == pilot
            if name == "retail_credit_owner_summary":
                n = sum(1 for c in calls if c[1] == name and c[0] == me)
                bal = 990 - (5 if drift and n > 1 else 0)
                body = {"shop_id": shop, "enabled": on, "allowance": 1000 if on else 100,
                        "balance": bal if on else None, "grants": []}
            else:
                body = {"shop_id": shop, "operation": data["p_operation"], "enabled": on, "credits": 10 if on else None}
            status = 200
        if status not in expected:
            raise RuntimeError("DEV_TEST_UNEXPECTED_HTTP_" + str(status))
        return status, body, {}, 0
    return request, calls


SUBJECTS = [({"who": "a"}, A, UA), ({"who": "b"}, B, UB)]


class Acceptance(unittest.TestCase):
    def test_pilot_and_control_pass_with_all_boundaries_denied(self):
        req, calls = fake_server()
        with mock.patch.object(acc.fx.helper, "request", req):
            self.assertEqual(acc.run(SUBJECTS, A), [("PILOT", 990), ("CONTROL", None)])
        names = {c[1] for c in calls}
        self.assertTrue({"retail_credit_reserve", "retail_credit_admin_grant", "retail_credit_admin_watch"} <= names)

    def test_cross_tenant_leak_fails(self):
        req, _ = fake_server(leak="retail_credit_owner_summary")
        with mock.patch.object(acc.fx.helper, "request", req):
            with self.assertRaises(RuntimeError):
                acc.run(SUBJECTS, A)

    def test_balance_change_during_read_only_run_fails(self):
        req, _ = fake_server(drift=True)
        with mock.patch.object(acc.fx.helper, "request", req):
            with self.assertRaisesRegex(RuntimeError, "BALANCE_CHANGED"):
                acc.run(SUBJECTS, A)

    def test_pilot_must_be_a_fixture_shop(self):
        with self.assertRaisesRegex(RuntimeError, "PILOT_NOT_A_RETAINED"):
            acc.run(SUBJECTS, "fc000000-0000-4000-8000-0000000000c1")

    def test_guard_refuses_outside_protected_dispatch(self):
        with self.assertRaisesRegex(RuntimeError, "PROTECTED_DEV_GUARD"):
            acc.guard({"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/feature"})


if __name__ == "__main__":
    unittest.main()
