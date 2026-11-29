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
