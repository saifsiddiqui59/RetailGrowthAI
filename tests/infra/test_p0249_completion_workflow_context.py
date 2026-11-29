"""Guard GitHub Actions context scope before protected dispatch."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/p0249-task3-task4-completion.yml"


class CompletionWorkflowContext(unittest.TestCase):
    def test_no_runner_context_at_job_level(self):
        # GitHub's jobs.<job_id>.env context list excludes runner and steps.
        # A YAML document may parse locally but be rejected by GitHub itself.
        text = WORKFLOW.read_text()
        blocks = re.findall(r"(?m)^    env:\n((?:^      [^\n]*\n)+)", text)
        self.assertTrue(blocks)
        for block in blocks:
            self.assertNotRegex(block, r"\$\{\{[^}]*\b(?:runner|steps|job)\.")
        self.assertIn('          RGAI_P0249_STAGE_ARTIFACT_DIR: ${{ runner.temp }}/stage-proof', text)
        self.assertIn('          path: ${{ runner.temp }}/stage-proof', text)

    def test_manual_and_protected_only(self):
        text = WORKFLOW.read_text()
        self.assertIn("on:\n  workflow_dispatch:", text)
        self.assertNotRegex(text, r"(?m)^  (?:push|pull_request|schedule|workflow_run):")
        self.assertEqual(text.count("    environment: dev"), 4)
        self.assertIn("group: rgai-p0249-y1-five-get-release", text)

    def test_planner_lane_does_not_wait_for_its_own_downstream_campaign(self):
        text = WORKFLOW.read_text()
        planner = text.split("  planner:\n", 1)[1].split("  task3:\n", 1)[0]
        self.assertIn("needs: preflight", planner)
        for job, end in (("task3", "task4"), ("task4", "completion")):
            body = text.split("  " + job + ":\n", 1)[1].split("  " + end + ":\n", 1)[0]
            self.assertIn("inputs.confirm != 'YES-P0249-DEV-TASK3-TASK4-HANDOFF-PLANNER'", body)
        self.assertIn('test "$TASK3" = skipped', text)
        self.assertIn('test "$TASK4" = skipped', text)
        self.assertIn("Tasks 3/4 remain OPEN.", text)
        self.assertIn('test "$TASK3" = success', text)
        self.assertIn('test "$TASK4" = success', text)

    def test_current_owner_requested_dispatch_defaults(self):
        text = WORKFLOW.read_text()
        self.assertIn("default: YES-P0249-DEV-TASK3-TASK4-READ-PLANNER-PROFILE", text)
        self.assertIn("default: '46258630570'", text)
        self.assertIn("reviewed_main_sha:\n        description: Exact reviewed current main SHA\n        required: true\n        type: string", text)

    def test_provider_profile_is_excluded_from_mutating_and_acceptance_lanes(self):
        text = WORKFLOW.read_text()
        self.assertIn("YES-P0249-DEV-TASK3-TASK4-READ-PLANNER-PROFILE", text)
        self.assertIn("Read-only provider profile passed; no worker activation", text)
        self.assertIn("if: inputs.confirm != 'YES-P0249-DEV-TASK3-TASK4-READ-PLANNER-PROFILE'", text)


    def test_provider_stage_is_explicit_and_skips_activation_and_acceptance_jobs(self):
        text = WORKFLOW.read_text()
        mode = "YES-P0249-DEV-TASK3-TASK4-STAGE-PROVIDER"
        for job, end in (("config", "planner"), ("task3", "task4"), ("task4", "completion")):
            body = text.split("  " + job + ":\n", 1)[1].split("  " + end + ":\n", 1)[0]
            self.assertIn("inputs.confirm != '" + mode + "'", body)
        planner = text.split("  planner:\n", 1)[1].split("  task3:\n", 1)[0]
        self.assertIn("inputs.confirm == '" + mode + "'", planner)
        self.assertIn("environment: dev", planner)
        self.assertIn("if: inputs.confirm != 'YES-P0249-DEV-TASK3-TASK4-READ-PLANNER-PROFILE'\n", planner)
        self.assertIn("Existing DEV provider staged inert; paid flags OFF; no worker handoff", text)
        self.assertIn('test "$CONFIG" = skipped', text)


    def test_task5_receipt_cannot_be_satisfied_by_profile_or_staging(self):
        text = WORKFLOW.read_text()
        planner = text.split("  planner:\n", 1)[1].split("  task3:\n", 1)[0]
        self.assertIn("name: Activate only the two planning listeners after protected drain\n        if: inputs.confirm == 'YES-P0249-DEV-TASK3-TASK4-HANDOFF-PLANNER'", planner)
        self.assertIn("name: Read profile or stage inert provider without activation\n        if: inputs.confirm != 'YES-P0249-DEV-TASK3-TASK4-HANDOFF-PLANNER'", planner)
