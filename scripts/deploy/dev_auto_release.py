"""Automatic DEV release of the Feature 3, Feature 7, Feature 1 (credit), Feature 6 (social), Feature 5 status and Feature 2 AI cap database bundles.

Runs after the mandatory "RetailGrowthAI Part 1 CI" passes on a push to main.
It replaces the human steps (manual dispatch, typed commit SHA, typed
confirmation phrase, copied bundle/history hashes and backup reference) and
nothing else:

* every stage is still released by its own existing protected workflow and
  script, which keep all of their checks (exact main SHA, completed four-job
  main CI, exact bundle identity, exact history snapshot, atomic transaction,
  migration-ledger receipt, RLS/ACL verification, default-OFF activation);
* the orchestrator works out those inputs itself from the exact main commit
  and a READ-ONLY look at the DEV migration history;
* a fresh private logical backup (with full read-back verification) is made
  before every stage that changes the database;
* stages run one at a time in migration-version order and are idempotent:
  a stage whose ledger row already exists is skipped, so later merges to main
  do nothing (no backup, no dispatch, no cost).

No GPU, paid provider, feature activation, Y1/#249 resource or secret output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "saifsiddiqui59/RetailGrowthAI"
API = "https://api.github.com/repos/" + REPOSITORY
SELF_WORKFLOW = ".github/workflows/retail-dev-auto-release.yml"
MAIN_CI_JOBS = sorted([
    "Frontend build + contract tests",
    "FFmpeg codecs + renderer tests",
    "Python / uv + campaign contract tests",
    "Supabase isolation + authentication client tests",
])
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
SHA40 = re.compile(r"[a-f0-9]{40}")
LOGICAL_REF = "logical:retailgrowth-dev"
# Blob name written by feature3_dev_candidate_release.create_verified_logical_backup.
AUTO_BACKUP_REF = re.compile(r"feature3/([1-9][0-9]{0,19})-([1-9][0-9]{0,3})-[a-f0-9]{64}\.dump")
READ_ONLY = "-c default_transaction_read_only=on -c statement_timeout=15000"
HISTORY_SQL = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"

for sub in ("scripts/ops", "scripts/deploy"):
    if str(ROOT / sub) not in sys.path:
        sys.path.insert(0, str(ROOT / sub))


@dataclass(frozen=True)
class Stage:
    key: str
    version: str
    name: str
    workflow: str
    confirm: str
    # True: the stage's own workflow makes the verified private backup itself.
    self_backup: bool


def stages():
    """Ordered by migration version; versions and names come from the release scripts."""
    import credit_dev_protected_release as credit
    import feature3_dev_candidate_release as f3
    import feature7_protected_dev_release as f7
    import feature4_protected_dev_release as f4
    import feature7_final_output_dev_release as f7o
    import feature6_social_dev_release as f6
    import feature5_status_dev_release as f5s
    import feature2_ai_cap_dev_release as f2cap
    import feature7_auto_edit_dev_release as f7auto
    import feature7_owner_rights_dev_release as f7own
    import feature7_attach_draft_fix_dev_release as f7att
    import trial_quota_refund_dev_release as qref
    import feature5_gpu_reel_dev_release as f5reel
    import ad_reel_dev_release as adreel
    import ad_reel_motion_dev_release as admotion
    import self_model_dev_release as selfm
    import ad_reel_length_dev_release as adlength
    import ad_reel_long_dev_release as adlong
    import self_tryon_dev_release as selft
    import long_video_dev_release as longv
    import long_video_story_dev_release as longvs
    import long_video_standalone_dev_release as longstand
    import long_video_progress_dev_release as longprogress
    import long_video_draft_controls_dev_release as longdraft
    import long_video_manual_plan_dev_release as longmanual
    import long_video_cancel_dev_release as longcancel
    import feature7_shorts_dev_release as f7shorts
    import long_video_look_dev_release as longlook
    return (
        Stage("feature3", f3.VERSION, f3.NAME, "retailgrowthai-feature3-workstreams.yml", "YES-F3-DEV-APPLY", True),
        Stage("feature7", f7.VERSION, f7.NAME, "retail-dev-f7-private-release.yml", "YES-F7-DEV-APPLY", False),
        Stage("credit", credit.VERSION, credit.NAME, "credit-dev-readiness.yml", "YES-CREDIT-DEV-SCHEMA", False),
        Stage("feature4", f4.VERSION, f4.NAME, "retail-dev-f4-poster-sources-release.yml", f4.CONFIRM, False),
        Stage("feature7_final_output", f7o.VERSION, f7o.NAME, "retail-dev-f7-final-output-release.yml", f7o.CONFIRM, False),
        Stage("feature5_status", f5s.VERSION, f5s.NAME, "retail-dev-f5-status-release.yml", f5s.CONFIRM, False),
        Stage("feature6_social", f6.VERSION, f6.NAME, "retail-dev-f6-social-release.yml", f6.CONFIRM, False),
        Stage("feature2_ai_cap", f2cap.VERSION, f2cap.NAME, "retail-dev-f2-ai-cap-release.yml", f2cap.CONFIRM, False),
        Stage("feature7_auto_edit", f7auto.VERSION, f7auto.NAME, "retail-dev-f7-auto-edit-release.yml", f7auto.CONFIRM, False),
        Stage("feature7_owner_rights", f7own.VERSION, f7own.NAME, "retail-dev-f7-owner-rights-release.yml", f7own.CONFIRM, False),
        Stage("feature7_attach_draft", f7att.VERSION, f7att.NAME, "retail-dev-f7-attach-draft-release.yml", f7att.CONFIRM, False),
        Stage("trial_quota_refund", qref.VERSION, qref.NAME, "retail-dev-quota-refund-release.yml", qref.CONFIRM, False),
        Stage("feature5_gpu_reel", f5reel.VERSION, f5reel.NAME, "retail-dev-f5-gpu-reel-release.yml", f5reel.CONFIRM, False),
        Stage("ad_reel", adreel.VERSION, adreel.NAME, "retail-dev-ad-reel-release.yml", adreel.CONFIRM, False),
        Stage("ad_reel_motion", admotion.VERSION, admotion.NAME, "retail-dev-ad-reel-motion-release.yml",
              admotion.CONFIRM, False),
        Stage("self_model", selfm.VERSION, selfm.NAME, "retail-dev-self-model-release.yml", selfm.CONFIRM, False),
        Stage("ad_reel_length", adlength.VERSION, adlength.NAME, "retail-dev-ad-reel-length-release.yml",
              adlength.CONFIRM, False),
        Stage("ad_reel_long", adlong.VERSION, adlong.NAME, "retail-dev-ad-reel-long-release.yml", adlong.CONFIRM, False),
        Stage("self_tryon", selft.VERSION, selft.NAME, "retail-dev-self-tryon-release.yml", selft.CONFIRM, False),
        Stage("long_video", longv.VERSION, longv.NAME, "retail-dev-long-video-release.yml", longv.CONFIRM, False),
        Stage("long_video_story", longvs.VERSION, longvs.NAME, "retail-dev-long-video-story-release.yml",
              longvs.CONFIRM, False),
        Stage("long_video_standalone", longstand.VERSION, longstand.NAME, "retail-dev-long-video-standalone-release.yml",
              longstand.CONFIRM, False),
        Stage("long_video_progress", longprogress.VERSION, longprogress.NAME, "retail-dev-long-video-progress-release.yml", longprogress.CONFIRM, False),
        Stage("long_video_draft_controls", longdraft.VERSION, longdraft.NAME, "retail-dev-long-video-draft-controls-release.yml", longdraft.CONFIRM, False),
        Stage("long_video_manual_plan", longmanual.VERSION, longmanual.NAME, "retail-dev-long-video-manual-plan-release.yml", longmanual.CONFIRM, False),
        Stage("long_video_cancel", longcancel.VERSION, longcancel.NAME, "retail-dev-long-video-cancel-release.yml", longcancel.CONFIRM, False),
        Stage("feature7_shorts", f7shorts.VERSION, f7shorts.NAME, "retail-dev-f7-shorts-release.yml", f7shorts.CONFIRM, False),
        Stage("long_video_look", longlook.VERSION, longlook.NAME, "retail-dev-long-video-look-release.yml", longlook.CONFIRM, False),
    )


def bundle_identity(key):
    """Offline, exact-source identity each release script checks against its input."""
    if key == "feature3":
        import feature3_dev_candidate_release as f3
        return f3.bundle()[0]
    if key == "feature7":
        import feature7_protected_dev_release as f7
        return f7.build_bundle()[1]["bundle_sha256"]
    if key == "credit":
        import credit_dev_protected_release as credit
        return credit.manifest_and_entries()[0]["release_sha256"]
    if key == "feature4":
        import feature4_protected_dev_release as f4
        return f4.build_bundle()[1]["bundle_sha256"]
    if key == "feature7_final_output":
        import feature7_final_output_dev_release as f7o
        return f7o.build_bundle()[1]["bundle_sha256"]
    if key == "feature6_social":
        import feature6_social_dev_release as f6
        return f6.build_bundle()[1]["bundle_sha256"]
    if key == "feature5_status":
        import feature5_status_dev_release as f5s
        return f5s.build_bundle()[1]["bundle_sha256"]
    if key == "feature2_ai_cap":
        import feature2_ai_cap_dev_release as f2cap
        return f2cap.build_bundle()[1]["bundle_sha256"]
    if key == "feature7_auto_edit":
        import feature7_auto_edit_dev_release as f7auto
        return f7auto.build_bundle()[1]["bundle_sha256"]
    if key == "feature7_owner_rights":
        import feature7_owner_rights_dev_release as f7own
        return f7own.build_bundle()[1]["bundle_sha256"]
    if key == "feature7_attach_draft":
        import feature7_attach_draft_fix_dev_release as f7att
        return f7att.build_bundle()[1]["bundle_sha256"]
    if key == "trial_quota_refund":
        import trial_quota_refund_dev_release as qref
        return qref.build_bundle()[1]["bundle_sha256"]
    if key == "feature5_gpu_reel":
        import feature5_gpu_reel_dev_release as f5reel
        return f5reel.build_bundle()[1]["bundle_sha256"]
    if key == "ad_reel":
        import ad_reel_dev_release as adreel
        return adreel.build_bundle()[1]["bundle_sha256"]
    if key == "ad_reel_motion":
        import ad_reel_motion_dev_release as admotion
        return admotion.build_bundle()[1]["bundle_sha256"]
    if key == "self_model":
        import self_model_dev_release as selfm
        return selfm.build_bundle()[1]["bundle_sha256"]
    if key == "ad_reel_length":
        import ad_reel_length_dev_release as adlength
        return adlength.build_bundle()[1]["bundle_sha256"]
    if key == "ad_reel_long":
        import ad_reel_long_dev_release as adlong
        return adlong.build_bundle()[1]["bundle_sha256"]
    if key == "self_tryon":
        import self_tryon_dev_release as selft
        return selft.build_bundle()[1]["bundle_sha256"]
    if key == "long_video":
        import long_video_dev_release as longv
        return longv.build_bundle()[1]["bundle_sha256"]
    if key == "long_video_story":
        import long_video_story_dev_release as longvs
        return longvs.build_bundle()[1]["bundle_sha256"]
    if key == "long_video_standalone":
        import long_video_standalone_dev_release as longstand
        return longstand.build_bundle()[1]["bundle_sha256"]
    if key == "long_video_progress":
        import long_video_progress_dev_release as longprogress
        return longprogress.build_bundle()[1]["bundle_sha256"]
    if key == "long_video_draft_controls":
        import long_video_draft_controls_dev_release as longdraft
        return longdraft.build_bundle()[1]["bundle_sha256"]
    if key == "long_video_manual_plan":
        import long_video_manual_plan_dev_release as longmanual
        return longmanual.build_bundle()[1]["bundle_sha256"]
    if key == "long_video_cancel":
        import long_video_cancel_dev_release as longcancel
        return longcancel.build_bundle()[1]["bundle_sha256"]
    if key == "feature7_shorts":
        import feature7_shorts_dev_release as f7shorts
        return f7shorts.build_bundle()[1]["bundle_sha256"]
    if key == "long_video_look":
        import long_video_look_dev_release as longlook
        return longlook.build_bundle()[1]["bundle_sha256"]
    raise ValueError("Unknown stage")


def parse_history(raw):
    rows = raw.strip().splitlines()
    if (not rows or len(rows) > 250 or not all(ROW.fullmatch(r) for r in rows)
            or rows != sorted(rows) or len({r[:14] for r in rows}) != len(rows)):
        raise ValueError("Unrecognized DEV migration history")
    return rows


def history_sha256(rows):
    # Same digest the F3, F7 and credit scripts compare against.
    return hashlib.sha256(("\n".join(rows) + "\n").encode()).hexdigest()


def pending(rows, all_stages):
    """Stages whose exact ledger row is absent, in order; conflicting rows stop everything."""
    recorded = {r[:14]: r[15:] for r in rows}
    out = []
    for stage in all_stages:
        if stage.version in recorded:
            if recorded[stage.version] != stage.name:
                raise ValueError("Unexpected ledger row at " + stage.key + " version; reconcile manually")
            continue
        if stage.name in recorded.values():
            raise ValueError("Stage name recorded under another version; reconcile manually")
        out.append(stage)
    return out


def dispatch_inputs(stage, main_sha, bundle_sha, history_sha, backup_ref):
    if not SHA40.fullmatch(main_sha) or not re.fullmatch(r"[a-f0-9]{64}", bundle_sha) \
            or not re.fullmatch(r"[a-f0-9]{64}", history_sha):
        raise ValueError("Exact main, bundle and history identities required")
    if stage.self_backup:
        backup_ref = LOGICAL_REF
    elif not AUTO_BACKUP_REF.fullmatch(backup_ref or ""):
        raise ValueError("Fresh verified private backup required before " + stage.key)
    return {
        "release_mode": stage.confirm,
        "reviewed_main_sha": main_sha,
        "reviewed_bundle_sha256": bundle_sha,
        "reviewed_history_sha256": history_sha,
        "verified_backup_reference": backup_ref,
    }


# ---------------------------------------------------------------- GitHub API
def github(method, path, body=None):
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        raise ValueError("GH_TOKEN required")
    data = None if body is None else json.dumps(body).encode()
    req = Request(API + path, data=data, method=method, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "retailgrowthai-dev-auto-release",
    })
    try:
        with urlopen(req, timeout=30) as resp:
            raw = resp.read()
    except HTTPError as exc:
        raise RuntimeError("GitHub API " + method + " " + path.split("?")[0] + " failed: HTTP " + str(exc.code)) from None
    return json.loads(raw) if raw else {}


def main_tip():
    return github("GET", "/branches/main")["commit"]["sha"]


def require_main_ci(sha):
    """The exact commit's push CI must have completed with all four mandatory jobs green."""
    runs = github("GET", "/actions/workflows/frontend-bootstrap.yml/runs?branch=main&event=push&head_sha=" + sha + "&per_page=20")
    done = sorted(runs.get("workflow_runs", []), key=lambda r: r["id"])
    if not done or done[-1]["status"] != "completed" or done[-1]["conclusion"] != "success":
        raise ValueError("Main CI for the exact commit is not green")
    jobs = github("GET", "/actions/runs/" + str(done[-1]["id"]) + "/jobs?per_page=50")["jobs"]
    if sorted(j["name"] for j in jobs) != MAIN_CI_JOBS or not all(j["conclusion"] == "success" for j in jobs):
        raise ValueError("Main CI does not have exactly the four mandatory green jobs")


def dispatch_and_wait(stage, inputs, sha, *, poll=30, limit=150 * 60):
    runs_path = "/actions/workflows/" + stage.workflow + "/runs?event=workflow_dispatch&branch=main&per_page=30"
    before = {r["id"] for r in github("GET", runs_path).get("workflow_runs", [])}
    github("POST", "/actions/workflows/" + stage.workflow + "/dispatches", {"ref": "main", "inputs": inputs})
    run = None
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        time.sleep(poll)
        if run is None:
            fresh = [r for r in github("GET", runs_path).get("workflow_runs", [])
                     if r["id"] not in before]
            if len(fresh) > 1:
                raise RuntimeError("More than one new " + stage.key + " run; reconcile manually")
            if fresh:
                run = fresh[0]
                if run["head_sha"] != sha:
                    # main moved after this release started: the dispatched run checks out
                    # the new tip and refuses it. Stop now instead of polling until the
                    # limit, which holds the concurrency group and blocks every newer release.
                    raise RuntimeError("main moved during the " + stage.key + " release (dispatched run "
                                       + str(run["id"]) + "); the next green main run retries")
                print("Dispatched " + stage.key + ": " + run["html_url"], flush=True)
                summary("- " + stage.key + ": [run " + str(run["id"]) + "](" + run["html_url"] + ")")
            continue
        run = github("GET", "/actions/runs/" + str(run["id"]))
        if run["status"] == "completed":
            if run["conclusion"] != "success":
                raise RuntimeError(stage.key + " release run did not succeed: " + str(run["conclusion"]))
            return run
    raise RuntimeError(stage.key + " release run did not finish in time; inspect it before any retry")


# ---------------------------------------------------------------- database
def read_history():
    import feature3_dev_candidate_release as f3
    import dev_db_connection
    # A stage run that was dispatched in between re-issued the temporary login password.
    dev_db_connection.reset_login()
    env = f3.pg_environment(os.environ.get("RETAIL_SUPABASE_DB_URL", ""))
    env["PGOPTIONS"] = (env.get("PGOPTIONS", "") + " " + READ_ONLY).strip()
    proc = subprocess.run(["psql", "-X", "-qAt", "-w", "-v", "ON_ERROR_STOP=1", "-f", "-"],
                          input=dev_db_connection.session_sql(env) + HISTORY_SQL,
                          text=True, env=env, capture_output=True, timeout=60)
    if proc.returncode:
        import dev_db_connection
        raise RuntimeError("Read-only DEV migration history unavailable: "
                           + dev_db_connection.failure_category(proc.stderr)
                           + " (dev RETAIL_SUPABASE_ACCESS_TOKEN or RETAIL_SUPABASE_DB_URL)")
    return parse_history(proc.stdout), env


def fresh_backup(env):
    import feature3_dev_candidate_release as f3
    # Same identity as the release (session role postgres when using the access token), read-only.
    pg_env = dict(env)
    pg_env["PGOPTIONS"] = pg_env["PGOPTIONS"].replace("-c statement_timeout=15000", "").strip()
    return f3.create_verified_logical_backup(pg_env, {
        "F3_BACKUP_AZURE_SUBSCRIPTION": os.environ.get("AZURE_SUBSCRIPTION_ID", ""),
        "GITHUB_RUN_ID": os.environ.get("GITHUB_RUN_ID", ""),
        "GITHUB_RUN_ATTEMPT": os.environ.get("GITHUB_RUN_ATTEMPT", ""),
    })["blob"]


# ---------------------------------------------------------------- commands
def summary(line):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def hosted_gate():
    e = os.environ
    if (e.get("GITHUB_REPOSITORY") != REPOSITORY or e.get("GITHUB_REF") != "refs/heads/main"
            or e.get("GITHUB_EVENT_NAME") not in ("workflow_run", "workflow_dispatch")
            or e.get("GITHUB_WORKFLOW_REF", "").split("@")[0] != REPOSITORY + "/" + SELF_WORKFLOW):
        raise ValueError("Automatic DEV release runs only from its own main workflow")


def cmd_plan(_args):
    print(json.dumps([{"stage": s.key, "version": s.version, "name": s.name, "workflow": s.workflow,
                       "bundle_sha256": bundle_identity(s.key)} for s in stages()], indent=1))


def cmd_run(args):
    hosted_gate()
    sha = args.sha
    if not SHA40.fullmatch(sha or ""):
        raise ValueError("Exact 40-character main commit required")
    summary("## Automatic DEV release\nCommit: `" + sha + "`")
    for _ in range(len(stages())):
        rows, env = read_history()
        todo = pending(rows, stages())
        if not todo:
            summary("All Feature 3, Feature 7, credit, Feature 4, Feature 7 final-output, Feature 6 social and Feature 5 status DEV bundles are recorded. Nothing to do.")
            print("Nothing pending", flush=True)
            return
        stage = todo[0]
        if main_tip() != sha:
            summary("Main moved past this commit; the newer commit's run takes over.")
            print("Superseded by a newer main commit", flush=True)
            return
        require_main_ci(sha)
        backup = "" if stage.self_backup else fresh_backup(env)
        if backup:
            summary("- fresh verified private backup before " + stage.key + ": `" + backup + "`")
        inputs = dispatch_inputs(stage, sha, bundle_identity(stage.key), history_sha256(rows), backup)
        dispatch_and_wait(stage, inputs, sha)
        after, _ = read_history()
        if stage in pending(after, stages()):
            raise RuntimeError(stage.key + " run succeeded but its ledger row is absent; do not replay")
        summary("- " + stage.key + " recorded in DEV migration ledger")
    print("All stages processed", flush=True)


def cmd_verify_backup_ref(_args):
    """Used inside the credit protected job: accept a backup made by the in-progress orchestrator run."""
    ref = os.environ.get("BACKUP_REF", "")
    match = AUTO_BACKUP_REF.fullmatch(ref)
    if not match:
        print("Not an automatic release backup reference; the protected variable applies", flush=True)
        return
    run = github("GET", "/actions/runs/" + match[1])
    if (run.get("path") != SELF_WORKFLOW or run.get("head_branch") != "main"
            or run.get("head_sha") != os.environ.get("GITHUB_SHA") or run.get("status") != "in_progress"
            or str(run.get("run_attempt")) != match[2]
            or run.get("repository", {}).get("full_name") != REPOSITORY):
        raise ValueError("Backup reference is not from the in-progress automatic release of this exact commit")
    env_file = os.environ.get("GITHUB_ENV")
    if not env_file:
        raise ValueError("GITHUB_ENV required")
    with open(env_file, "a", encoding="utf-8") as fh:
        fh.write("AUTO_VERIFIED_BACKUP_REF=" + ref + "\n")
    print("Automatic release backup reference verified", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    run = sub.add_parser("run")
    run.add_argument("--sha", required=True)
    sub.add_parser("verify-backup-ref")
    args = parser.parse_args(argv)
    {"plan": cmd_plan, "run": cmd_run, "verify-backup-ref": cmd_verify_backup_ref}[args.cmd](args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print("BLOCKED: " + str(exc), file=sys.stderr)
        raise SystemExit(2) from None
