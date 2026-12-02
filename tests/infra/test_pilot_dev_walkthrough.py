"""Offline guards for the DEV pilot walk-through runner and workflow."""
import os
import re
import sys
import unittest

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


if __name__ == "__main__":
    unittest.main()


class WorkflowShell(unittest.TestCase):
    def test_every_run_step_is_valid_bash(self):
        import subprocess
        import yaml
        steps = yaml.safe_load(open(WORKFLOW))["jobs"]["walkthrough"]["steps"]
        for step in steps:
            if "run" in step:
                out = subprocess.run(["bash", "-n"], input=step["run"], text=True,
                                     capture_output=True)
                self.assertEqual(out.returncode, 0, step.get("name", "") + out.stderr)
