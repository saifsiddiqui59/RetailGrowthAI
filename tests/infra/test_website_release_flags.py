"""Offline tests for the single DEV website flag source (frontend/.env.production)."""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("website_release_flags", ROOT / "scripts/deploy/website_release_flags.py")
w = importlib.util.module_from_spec(spec)
sys.modules["website_release_flags"] = w
spec.loader.exec_module(w)
ENV = (ROOT / "frontend/.env.production").read_text()
WF = (ROOT / ".github/workflows/retail-dev-website-release.yml").read_text()


def test_repo_env_passes_policy_and_points_at_y1():
    declared = w.check(ENV)
    assert "rgai-dev-functions-d4e5ddbd" not in ENV
    assert "VITE_CAMPAIGN_API_BASE_URL=" + w.Y1_ORIGIN in ENV.splitlines()
    for key in w.MUST_BE_OFF:
        assert declared[key] is False


def test_every_flag_read_by_the_frontend_is_declared():
    import re
    used = set()
    for f in (ROOT / "frontend/src").rglob("*"):
        if f.suffix in (".js", ".jsx", ".mjs") and ".test." not in f.name:
            used |= set(re.findall(r"VITE_(?:FEATURE|PART2)[A-Z0-9_]+", f.read_text()))
    assert used <= set(w.FLAGS), sorted(used - set(w.FLAGS))


BAD = [
    (ENV.replace(w.Y1_ORIGIN, "https://rgai-dev-functions-d4e5ddbd.azurewebsites.net"), "FORBIDDEN_MARKER"),
    (ENV.replace("VITE_PART2_SOCIAL_ENABLED=false", "VITE_PART2_SOCIAL_ENABLED=true"), "MUST_BE_OFF"),
    (ENV.replace("VITE_FEATURE3_MODEL_REVIEW_ENABLED=false", "VITE_FEATURE3_MODEL_REVIEW_ENABLED=true"), "MUST_BE_OFF"),
    (ENV.replace("VITE_FEATURE7_PRIVATE_REVIEW_ENABLED=true\n", ""), "FLAG_NOT_DECLARED"),
    (ENV + "VITE_FEATURE9_NEW_ENABLED=true\n", "UNKNOWN_FLAG"),
    (ENV + "VITE_FEATURE2_CREATIVE_PLAN_ENABLED=true\n", "DUPLICATE_ENV_KEY"),
    (ENV + "x=sb_secret_abc\n", "FORBIDDEN_MARKER"),
]


class PolicyRejects(unittest.TestCase):
    def test_policy_rejects(self):
        for bad, code in BAD:
            with self.subTest(code=code):
                with self.assertRaisesRegex(ValueError, code):
                    w.check(bad)


def test_backend_off_only_turns_flags_off_and_ignores_other_settings():
    declared = w.check(ENV)
    backend = w.backend_flags([
        {"name": "RETAIL_FEATURE2_CREATIVE_PLAN_ENABLED", "value": "true"},
        {"name": "RETAIL_FEATURE4_PLAN_REVIEW_ENABLED", "value": "True"},
        {"name": "RETAIL_FEATURE3_MODEL_REVIEW_ENABLED", "value": "true"},
        {"name": "RETAIL_SUPABASE_SERVICE_ROLE_KEY", "value": "secret"},
    ])
    assert "RETAIL_SUPABASE_SERVICE_ROLE_KEY" not in backend
    flags, rows = w.effective(declared, backend)
    assert flags["VITE_FEATURE2_CREATIVE_PLAN_ENABLED"] is True
    assert flags["VITE_FEATURE4_PLAN_REVIEW_ENABLED"] is True
    assert flags["VITE_FEATURE4_PLAN_ISSUE_ENABLED"] is False
    assert flags["VITE_FEATURE4_CPU_RENDER_ENABLED"] is False
    assert flags["VITE_FEATURE3_V2_ENABLED"] is False
    # Declared off stays off even when the backend is on.
    assert flags["VITE_FEATURE3_MODEL_REVIEW_ENABLED"] is False
    assert flags["VITE_FEATURE5_PREMIUM_MOTION_ENABLED"] is True
    assert flags[w.MODE] == "mock"


def test_real_ai_label_needs_y1_real_ai():
    declared = w.check(ENV)
    flags, _ = w.effective(declared, {w.REAL_AI: True})
    assert flags[w.MODE] == declared[w.MODE]
    flags, _ = w.effective(dict(declared, **{w.MODE: "mock"}), {w.REAL_AI: True})
    assert flags[w.MODE] == "mock"


def test_build_id_changes_with_tree_and_flags():
    declared = w.check(ENV)
    a, _ = w.effective(declared, {})
    b, _ = w.effective(declared, {"RETAIL_FEATURE2_CREATIVE_PLAN_ENABLED": True})
    assert w.build_id("t1", a) != w.build_id("t2", a) != w.build_id("t2", b)


def test_workflow_is_the_single_guarded_release():
    assert "frontend/.env.production" in WF or "website_release_flags.py" in WF
    assert "--expected y1" in WF and "rgai-build.json" in WF
    assert "appsettings set" not in WF and "appsettings delete" not in WF
    assert "rgai-dev-website-release" in WF and "cancel-in-progress: false" in WF
    for forbidden in ("staticwebapp create", "functionapp create", "gpu", "GPU_ENABLED=true"):
        assert forbidden not in WF


class WebsiteFlags(unittest.TestCase):
    def test_repo_env_passes_policy_and_points_at_y1(self):
        test_repo_env_passes_policy_and_points_at_y1()

    def test_every_flag_read_by_the_frontend_is_declared(self):
        test_every_flag_read_by_the_frontend_is_declared()

    def test_backend_off_only_turns_flags_off_and_ignores_other_settings(self):
        test_backend_off_only_turns_flags_off_and_ignores_other_settings()

    def test_real_ai_label_needs_y1_real_ai(self):
        test_real_ai_label_needs_y1_real_ai()

    def test_build_id_changes_with_tree_and_flags(self):
        test_build_id_changes_with_tree_and_flags()

    def test_workflow_is_the_single_guarded_release(self):
        test_workflow_is_the_single_guarded_release()

if __name__ == "__main__":
    unittest.main()
