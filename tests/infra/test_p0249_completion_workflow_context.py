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

    def test_manual_protected_jobs_and_pull_request_offline_only(self):
        text = WORKFLOW.read_text()
        self.assertIn("on:\n  workflow_dispatch:", text)
        self.assertIn("  pull_request:\n    branches: [main]", text)
        self.assertNotRegex(text, r"(?m)^  (?:push|pull_request_target|schedule|workflow_run):")
        self.assertEqual(text.count("    environment: dev"), 4)
        self.assertIn("rgai-p0249-y1-five-get-release", text)
        jobs = dict((name, body) for name, body in re.findall(r"(?ms)^  (\w+):\n(.*?)(?=^  \w+:\n|\Z)", text.split("jobs:\n", 1)[1]))
        for name in ("preflight", "cpu_build", "config", "planner", "task3", "task4", "completion"):
            self.assertIn("github.event_name == 'workflow_dispatch'", jobs[name])
        build = jobs["frontend_build"]
        self.assertIn("github.event_name == 'pull_request' && needs.preflight.result == 'skipped'", build)
        self.assertNotIn("environment: dev", build)
        self.assertNotIn("secrets.", build)
        self.assertNotIn("id-token: write", build)
        self.assertNotIn("packages: write", build)

    def test_both_builds_use_one_resolved_lock_and_ci(self):
        build = WORKFLOW.read_text().split("  frontend_build:\n",1)[1].split("  config:\n",1)[0]
        self.assertIn("if [ ! -f package-lock.json ]; then", build)
        self.assertIn("npm install --package-lock-only --ignore-scripts --no-audit --no-fund", build)
        self.assertEqual(build.count("npm ci --no-audit --no-fund"), 1)
        self.assertEqual(build.count("npm run build -- --outDir"), 2)
        self.assertIn("cmp package-lock.json", build)
        self.assertIn("dependencies.lock.json", build)
        self.assertIn("git diff --exit-code -- .env.production package.json", build)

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
        self.assertIn("default: YES-P0249-DEV-TASK3-TASK4-HANDOFF-LONG-CPU", text)
        self.assertIn("default: '46275139568'", text)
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

    def test_consolidated_mode_serializes_config_then_both_readbacks_without_planner_replay(self):
        text = WORKFLOW.read_text()
        mode = "YES-P0249-DEV-TASK3-TASK4-CONSOLIDATED-READBACK"
        self.assertIn("default: YES-P0249-DEV-TASK3-TASK4-HANDOFF-LONG-CPU", text)
        planner = text.split("  planner:\n", 1)[1].split("  task3:\n", 1)[0]
        self.assertNotIn(mode, planner)
        task3 = text.split("  task3:\n", 1)[1].split("  task4:\n", 1)[0]
        self.assertIn("needs: [preflight, config, planner]", task3)
        for setting in ("RGAI_P0249_REVOKED_VIEWER_CONFIRM", "RGAI_P0249_SAVED_WRITE_CONFIRM"):
            line = next(line for line in task3.splitlines() if setting in line)
            self.assertIn("needs.config.result == 'success'", line)
            self.assertIn(mode, line)
        self.assertIn("Require full Task 3 hosted acceptance (not yet implemented)", text)
        self.assertIn("Require full Task 4 hosted acceptance (not yet implemented)", text)

    def test_cpu_release_build_is_unprivileged_and_protected_handoff_is_isolated(self):
        text = WORKFLOW.read_text()
        mode = "YES-P0249-DEV-TASK3-TASK4-HANDOFF-LONG-CPU"
        build = text.split("  cpu_build:\n",1)[1].split("  config:\n",1)[0]
        self.assertIn("build_cpu_release_image.sh", build)
        self.assertNotIn("environment: dev", build)
        self.assertNotIn("id-token: write", build)
        self.assertNotIn("secrets.", build)
        config = text.split("  config:\n",1)[1].split("  planner:\n",1)[0]
        self.assertIn("needs.cpu_build.result == 'success'",config)
        self.assertIn("environment: dev",config)
        self.assertIn("release_long_cpu.py",config)
        for job, end in (("task3","task4"),("task4","completion")):
            self.assertIn("inputs.confirm != '" + mode + "'",
                          text.split("  " + job + ":\n",1)[1].split("  " + end + ":\n",1)[0])
        self.assertIn("same-run hosted signed POST/PATCH",text)
        self.assertIn("RGAI_P0249_CPU_OUTPUT_CONFIRM: YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE",config)
        self.assertIn("Install FFprobe for consolidated hosted private output checks",config)

    def test_remaining_short_batch_reuses_config_and_never_replays_planner(self):
        text = WORKFLOW.read_text()
        mode = "YES-P0249-DEV-TASK3-TASK4-HANDOFF-REMAINING-SHORT"
        config = text.split("  config:\n",1)[1].split("  planner:\n",1)[0]
        self.assertIn("environment: dev",config)
        self.assertIn("Transfer remaining six short listeners after protected Task5 and drain",config)
        self.assertIn("if: inputs.confirm == '" + mode + "'",config)
        self.assertIn("actions: read",config)
        self.assertNotIn(mode,text.split("  planner:\n",1)[1].split("  task3:\n",1)[0])
        self.assertIn("All eight short listeners transferred; long CPU and Tasks 3/4 remain OPEN.",text)


    def test_new_cpu_infrastructure_cost_is_opt_in_not_default(self):
        text=WORKFLOW.read_text()
        self.assertIn("approve_new_cpu_infra:",text)
        self.assertRegex(text,r"(?s)approve_new_cpu_infra:.*?type: boolean\n        default: false")
        self.assertIn("inputs.approve_new_cpu_infra && 'YES-P0249-DEV-CONSUMPTION-CPU-GHCR' || 'NO'",text)

    def test_frontend_build_is_parallel_unprivileged_and_precedes_protected_handoff(self):
        text=WORKFLOW.read_text()
        build=text.split('  frontend_build:\n',1)[1].split('  config:\n',1)[0]
        self.assertIn('needs: preflight',build)
        self.assertNotIn('environment: dev',build)
        self.assertNotIn('secrets.',build)
        self.assertIn('verify_p0249_local_swa_build.py',build)
        self.assertIn("needs.frontend_build.result == 'success'",text)

    def test_swa_mutation_depends_on_same_run_private_acceptance(self):
        text=WORKFLOW.read_text()
        self.assertEqual(text.count("inputs.confirm == 'YES-P0249-DEV-TASK3-TASK4-HANDOFF-LONG-CPU' && steps.long_cpu.outputs.full_acceptance == 'true'"), 2)
        self.assertNotIn("switch_frontend_after_acceptance", text)
        self.assertNotIn("SWITCH_FRONTEND", text)
        self.assertIn("inputs:\n      reviewed_main_sha:", text)
        self.assertIn('P0249_SWA_UPLOAD_UNCERTAIN=READONLY_RECONCILE_NO_REPLAY',text)
        self.assertIn('skip_app_build: true',text)
        self.assertIn('test "$FULL_ACCEPTANCE" = true',text)
        self.assertIn('test "$SWA_CUTOVER" = true',text)


    def test_step_names_with_colon_space_are_quoted_yaml_scalars(self):
        # GitHub rejected the merged workflow before any jobs started.
        # YAML plain scalars cannot contain ': ' (mapping separator).
        for line in WORKFLOW.read_text().splitlines():
            match = re.match(r"^\s*-\s*name:\s+(.+)$", line)
            if match:
                value = match.group(1)
                if ": " in value:
                    self.assertTrue(value.startswith(("'", '"')) and value.endswith(value[0]), line)

    def test_ghcr_only_protected_publish_and_no_acr(self):
        text=WORKFLOW.read_text()
        self.assertEqual(text.count("packages: write"),1)
        config=text.split("  config:\n",1)[1].split("  planner:\n",1)[0]
        self.assertIn("environment: dev",config)
        self.assertIn("packages: write",config)
        self.assertIn("RGAI_GHCR_PULL_TOKEN: ${{ secrets.RGAI_GHCR_PULL_TOKEN }}",config)
        self.assertIn("RGAI_GHCR_PUBLISH_TOKEN: ${{ github.token }}",config)
        self.assertNotIn("BASIC-ACR",text)
        template=(ROOT/"infra/azure/p0249-cpu-infrastructure.bicep").read_text()
        self.assertEqual(template.count("\nresource "),1)
        self.assertIn("Microsoft.App/managedEnvironments@",template)
        self.assertNotIn("Microsoft.ContainerRegistry/",template)
        self.assertNotIn("Microsoft.Authorization/roleAssignments@",template)
