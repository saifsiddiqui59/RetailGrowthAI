"""Offline guards for the DEV pilot walk-through runner and workflow."""
import os
import re
import sys
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(ROOT, "tests", "e2e"), os.path.join(ROOT, "ai-agents", "src")]

import pilot_dev_walkthrough_once as walk  # noqa: E402

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "retail-dev-pilot-walkthrough-once.yml")


class WalkthroughGuards(unittest.TestCase):
    def test_ids_are_random_hex_accepted_by_telemetry(self):
        self.assertRegex(walk.SESSION, r"^[a-f0-9]{32}$")
        self.assertRegex(walk.THREAD, r"^[a-f0-9]{32}$")

    def test_refuses_foreign_hosts(self):
        with self.assertRaises(walk.StepFailed):
            walk.call("https://example.com/x")

    def test_brief_is_not_the_free_canary_brief(self):
        import f4_reusable_dev_campaign as campaign
        self.assertNotEqual(walk.BRIEF, campaign.BRIEF)

    def test_requires_confirm(self):
        old = os.environ.pop("RGAI_WALKTHROUGH_CONFIRM", None)
        try:
            with self.assertRaises(walk.StepFailed):
                walk.main()
        finally:
            if old is not None:
                os.environ["RGAI_WALKTHROUGH_CONFIRM"] = old

    def test_workflow_is_dev_main_dispatch_only_and_gpu_free(self):
        text = open(WORKFLOW).read()
        self.assertIn("workflow_dispatch", text)
        self.assertNotIn("pull_request", text)
        self.assertNotIn("push:", text)
        self.assertIn("refs/heads/main", text)
        self.assertIn("environment: dev", text)
        self.assertNotRegex(text.lower(), r"gpu_enabled|vm start|az vm")
        self.assertFalse(re.search(r"az (group|resource|vm) create", text))


    def test_rerender_is_owner_approved_reel_only_mode(self):
        wf = open(os.path.join(ROOT, ".github/workflows/retail-dev-pilot-walkthrough-once.yml")).read()
        self.assertIn("RGAI_RERENDER_CAMPAIGN_ID: ${{ inputs.rerender_campaign_id }}", wf)
        src = open(os.path.join(ROOT, "tests/e2e/pilot_dev_walkthrough_once.py")).read()
        # Refund only ONE render slot, only of a FAILED reel job of the pilot shop.
        self.assertIn('"status": "eq.FAILED"', src)
        # Through the audited, idempotent service-only refund, never a raw DELETE.
        self.assertIn('{"p_operation": "render", "p_job_id": jobs[0]["id"]}', src)
        self.assertNotIn("shop_usage_reservations", src)
        self.assertIn("RERENDER_AND_REUSE_ARE_EXCLUSIVE", src)

if __name__ == "__main__":
    unittest.main()


class WorkflowShell(unittest.TestCase):
    def test_every_run_step_is_valid_bash(self):
        import subprocess
        lines = open(WORKFLOW).read().splitlines()
        blocks, i = [], 0
        while i < len(lines):
            line = lines[i]
            if line.strip() in ("run: |", "run: |-"):
                indent = len(line) - len(line.lstrip())
                body, i = [], i + 1
                while i < len(lines) and (not lines[i].strip() or
                                          len(lines[i]) - len(lines[i].lstrip()) > indent):
                    body.append(lines[i][indent + 2:])
                    i += 1
                blocks.append("\n".join(body))
                continue
            i += 1
        self.assertGreaterEqual(len(blocks), 3)
        for block in blocks:
            out = subprocess.run(["bash", "-n"], input=block, text=True, capture_output=True)
            self.assertEqual(out.returncode, 0, out.stderr)


class WalkthroughRpcSignatures(unittest.TestCase):
    def test_f7_rpc_calls_match_the_sql_signatures(self):
        src = open(os.path.join(ROOT, "tests", "e2e", "pilot_dev_walkthrough_once.py")).read()
        sql = open(os.path.join(ROOT, "supabase", "candidates", "feature7_private_release_fences_20261130.sql")).read()
        self.assertIn("feature7_review_source(p_id uuid,p_asset uuid,p_revision integer,p_draft text,p_candidate text)", sql)
        call = src.split('rpc("feature7_review_source"', 1)[1].split("})", 1)[0]
        for arg in ("p_id", "p_asset", "p_revision", "p_draft", "p_candidate"):
            self.assertIn('"%s"' % arg, call)
        self.assertIn('rpc("feature7_request_owned_auto_edit"', src)


class WalkthroughResult(unittest.TestCase):
    def test_deliberate_skips_pass_and_any_fail_fails(self):
        import pilot_dev_walkthrough_once as walk
        with unittest.mock.patch.dict(os.environ, {"RUNNER_TEMP": "/tmp", "GITHUB_OUTPUT": "", "GITHUB_STEP_SUMMARY": ""}):
            walk.STEPS[:] = [{"step": "1-4", "result": "SKIP", "detail": "reuse"},
                             {"step": "5", "result": "PASS", "detail": ""}]
            self.assertEqual(walk.write_report(), 0)
            walk.STEPS.append({"step": "6", "result": "FAIL", "detail": "x"})
            self.assertEqual(walk.write_report(), 1)
            walk.STEPS[:] = []
            self.assertEqual(walk.write_report(), 1)
