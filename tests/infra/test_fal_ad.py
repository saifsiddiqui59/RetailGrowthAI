import json, subprocess, sys, unittest
from pathlib import Path

S = Path(__file__).resolve().parents[2] / "scripts/ops/fal_ad/fal_ad.py"


def run(*a):
    return subprocess.run([sys.executable, str(S), *a, "--out", "/tmp/muse_t", "--dry-run"], capture_output=True, text=True)


class FalAdGuards(unittest.TestCase):
    def test_sheet_within_cap(self):
        r = run("sheet", "--cap-inr", "100"); self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("WORST_CASE_INR=28.5", r.stdout)

    def test_cap_refuses(self):
        self.assertIn("REFUSED", run("shot", "--refs", "https://x/a.png", "--cap-inr", "30").stderr)

    def test_shot_needs_https_refs(self):
        self.assertIn("REFUSED", run("shot", "--cap-inr", "100").stderr)
        self.assertEqual(run("shot", "--refs", "https://x/a.png", "--cap-inr", "100").returncode, 0)

    def test_spec_has_no_personal_data(self):
        txt = (S.parent / "spec.json").read_text()
        self.assertNotIn("@gmail", txt); json.loads(txt)


if __name__ == "__main__":
    unittest.main()
