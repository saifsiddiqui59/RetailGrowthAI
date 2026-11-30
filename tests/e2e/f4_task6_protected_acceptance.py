"""One protected Task 6 run, using existing signed plan/render contracts."""
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import Request
from zoneinfo import ZoneInfo

import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_campaign as campaign
import f4_reusable_dev_media as media
from f4_retained_campaign_execution import Subject
from f4_retained_plan_handoff import prepare_draft_pair, CONFIRM as ISSUE_CONFIRM
from f4_retained_campaign_adapters import signed_plan_api

ROOT = Path(__file__).resolve().parents[2]
Y1 = "https://rgai-dev-y1-p0249-d4e5ddbd.azurewebsites.net"
RG = "rg-retailgrowth-dev"
API = "rgai-dev-y1-p0249-d4e5ddbd"
FLEX = "rgai-dev-functions-d4e5ddbd"
WORKER = "rgai-dev-f4cpu-d4e5ddbd"
SUPABASE = fixtures.helper.SUPABASE
REPO = "saifsiddiqui59/RetailGrowthAI"
CONFIRM = "YES-RETAILGROWTHAI-DEV-F2-F4-TASK6"
TASK5_PATH = ".github/workflows/retail-dev-f2-f4-task5-acceptance.yml"
TASK5_ACCEPTANCE_STEP = "Verify active planner, submit retained pair once, verify saved drafts and Y1 isolation"
MAX_CPU_PACKAGE_BYTES = 1024 * 1024 * 1024
CPU_RELEASE_PATH = ".github/workflows/retail-dev-feature4-cpu-zip-once.yml"
CPU_CONTAINER = "retailgrowth-f4cpu-packages"
CPU_STORAGE = "rgaid4e5ddbdf0d21d96"
CPU_BLOB = "released-package.zip"
F4_ROUTES = {"issue_feature4_creative_plan", "read_feature4_creative_plan",
             "review_feature4_creative_plan", "revoke_feature4_creative_plan",
             "create_feature4_render", "get_feature4_render", "download_feature4_render"}
TRIGGERS = {"feature4_cpu_render_message", "feature4_cpu_poison_message",
            "feature4_cpu_dispatch_timer"}
FLAGS = ("RETAIL_FEATURE4_PLAN_ISSUE_ENABLED", "RETAIL_FEATURE4_PLAN_REVIEW_ENABLED",
         "RETAIL_FEATURE4_CPU_WORKER_ENABLED", "RETAIL_FEATURE4_CPU_RENDER_ENABLED")
SHA = re.compile(r"[0-9a-f]{64}")
require = fixtures.require


def validate_task5(run, run_id, jobs):
    require(isinstance(run, dict) and str(run.get("id")) == run_id and
            run.get("path") == TASK5_PATH and run.get("head_branch") == "main" and
            run.get("event") == "workflow_dispatch" and run.get("status") == "completed" and
            run.get("conclusion") == "success" and run.get("run_attempt") == 1 and
            isinstance(run.get("head_sha"), str) and re.fullmatch(r"[0-9a-f]{40}", run["head_sha"]) and
            (run.get("repository") or {}).get("full_name") == REPO and
            (run.get("head_repository") or {}).get("full_name") == REPO,
            "TASK5_PROTECTED_SUCCESS_REQUIRED")
    require(isinstance(jobs, dict) and jobs.get("total_count") == 1 and
            isinstance(jobs.get("jobs"), list) and len(jobs["jobs"]) == 1,
            "TASK5_ACCEPTANCE_JOB_REQUIRED")
    job = jobs["jobs"][0]
    require(isinstance(job, dict) and job.get("name") == "task5" and
            str(job.get("run_id")) == run_id and job.get("head_sha") == run["head_sha"] and
            job.get("run_attempt") == 1 and job.get("status") == "completed" and
            job.get("conclusion") == "success" and isinstance(job.get("steps"), list),
            "TASK5_ACCEPTANCE_JOB_REQUIRED")
    matches = [step for step in job["steps"] if isinstance(step, dict) and
               step.get("name") == TASK5_ACCEPTANCE_STEP]
    require(len(matches) == 1 and matches[0].get("status") == "completed" and
            matches[0].get("conclusion") == "success", "TASK5_ACCEPTANCE_STEP_REQUIRED")


CPU_RELEASE_JOB = "refresh-native-cpu-zip"
CPU_RELEASE_STEPS = (
    "Verify exact isolated idle host, closed render ingress and reviewed rollback ZIP",
    "Publish exact reviewed ZIP only to existing idle isolated F4 DEV worker",
    "Verify successful OneDeploy, exact active bytes and exclusive private index",
    "Retain genuine active CPU release receipt only",
)


def validate_worker_release(run, receipt, run_id, jobs):
    """Only a real protected release can attest active source; CI/inventory cannot."""
    require(isinstance(run, dict) and isinstance(receipt, dict) and
            str(run.get("id")) == run_id and run.get("path") == CPU_RELEASE_PATH and
            run.get("event") == "workflow_dispatch" and
            run.get("head_branch") == "main" and run.get("status") == "completed" and
            run.get("conclusion") == "success" and run.get("run_attempt") == 1 and
            (run.get("repository") or {}).get("full_name") == REPO and
            (run.get("head_repository") or {}).get("full_name") == REPO,
            "CPU_RELEASE_PROVENANCE_REQUIRED")
    require(isinstance(jobs,dict) and jobs.get("total_count")==1 and
            isinstance(jobs.get("jobs"),list) and len(jobs["jobs"])==1,
            "CPU_RELEASE_EXECUTED_JOB_REQUIRED")
    job=jobs["jobs"][0]
    require(isinstance(job,dict) and job.get("name")==CPU_RELEASE_JOB and
            str(job.get("run_id"))==run_id and job.get("head_sha")==run.get("head_sha") and
            job.get("run_attempt")==1 and job.get("status")=="completed" and
            job.get("conclusion")=="success" and isinstance(job.get("steps"),list),
            "CPU_RELEASE_EXECUTED_JOB_REQUIRED")
    ordered=[]
    for name in CPU_RELEASE_STEPS:
        matches=[(i,step) for i,step in enumerate(job["steps"])
                 if isinstance(step,dict) and step.get("name")==name]
        require(len(matches)==1 and matches[0][1].get("status")=="completed" and
                matches[0][1].get("conclusion")=="success","CPU_RELEASE_EXECUTED_STEP_REQUIRED")
        ordered.append(matches[0][0])
    require(ordered==sorted(set(ordered)),"CPU_RELEASE_EXECUTED_STEP_REQUIRED")
    require(set(receipt) == {"schema_version","run_id","source_sha","worker_app",
                            "package_sha256","deployment_storage_sha256","blob_etag","blob_size",
                            "active_package_verified","cpu_only_verified"} and
            type(receipt["schema_version"]) is int and receipt["schema_version"] == 1 and
            receipt["run_id"] == run_id and receipt["source_sha"] == run.get("head_sha") and
            isinstance(receipt["source_sha"],str) and re.fullmatch(r"[0-9a-f]{40}",receipt["source_sha"]) and
            receipt["worker_app"] == WORKER and
            isinstance(receipt["package_sha256"],str) and SHA.fullmatch(receipt["package_sha256"]) and
            isinstance(receipt["deployment_storage_sha256"],str) and SHA.fullmatch(receipt["deployment_storage_sha256"]) and
            isinstance(receipt["blob_etag"],str) and re.fullmatch(r'"?0x[0-9A-Fa-f]+"?',receipt["blob_etag"]) and
            type(receipt["blob_size"]) is int and 0 < receipt["blob_size"] <= MAX_CPU_PACKAGE_BYTES and
            receipt["active_package_verified"] is True and receipt["cpu_only_verified"] is True,
            "CPU_ACTIVE_RELEASE_RECEIPT_REQUIRED")
    return receipt


def read_receipt(path):
    p = Path(path)
    require(p.is_file() and not p.is_symlink() and p.stat().st_size <= 65536,
            "CPU_RELEASE_RECEIPT_REQUIRED")
    return json.loads(p.read_text())


def worker_receipt(env):
    return validate_worker_release(read_receipt(env["RGAI_TASK6_CPU_RUN_JSON"]),
        read_receipt(env["RGAI_TASK6_CPU_RECEIPT"]), env["RGAI_TASK6_CPU_RUN_ID"],
        read_receipt(env["RGAI_TASK6_CPU_JOBS_JSON"]))


def guard(env):
    require(env.get("RGAI_TASK6_CONFIRM") == CONFIRM and
            env.get("RGAI_TASK6_MODE") in ("SUBMIT_ABSENT_ONCE", "VERIFY_EXISTING") and
            env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_REPOSITORY") == REPO and
            env.get("GITHUB_REF") == "refs/heads/main" and
            env.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and
            env.get("GITHUB_RUN_ATTEMPT") == "1" and
            re.fullmatch(r"[0-9a-f]{40}", env.get("GITHUB_SHA", "")) and
            env["GITHUB_SHA"] == env.get("RGAI_REVIEWED_MAIN_SHA"),
            "PROTECTED_TASK6_SCOPE_REQUIRED")


def az(*args):
    try:
        p = subprocess.run(("az", *args, "--output", "json"), capture_output=True,
                           text=True, timeout=35, check=False)
        require(p.returncode == 0 and len(p.stdout) <= 2_000_000, "AZURE_READ_FAILED")
        return json.loads(p.stdout)
    except Exception:
        raise RuntimeError("F4_LIVE_INVENTORY_UNAVAILABLE") from None


def settings(items):
    require(isinstance(items, list) and len(items) <= 500, "F4_SETTINGS_INVALID")
    out = {}
    for item in items:
        name, value = item.get("name"), item.get("value")
        require(isinstance(name, str) and name.lower() not in out and
                isinstance(value, str), "F4_SETTINGS_INVALID")
        out[name.lower()] = value
    return out


def check_runtime(apps, *, subscription):
    """Current scoped runtime readiness, not a deployment or an MP4 pass."""
    require(set(apps) == {API, FLEX, WORKER}, "F4_RUNTIME_SCOPE")
    for name, (site, config, names) in apps.items():
        want = ("/subscriptions/" + subscription + "/resourceGroups/" + RG +
                "/providers/Microsoft.Web/sites/" + name).lower()
        require(site.get("name") == name and str(site.get("id", "")).lower() == want,
                "F4_RUNTIME_SCOPE")
        tags = {str(k).lower(): str(v).lower() for k,v in (site.get("tags") or {}).items()}
        require(tags.get("app") == "retailgrowthai" and tags.get("environment") == "dev",
                "F4_RUNTIME_SCOPE")
        states = [v for v in (site.get("state"), (site.get("properties") or {}).get("state")) if v is not None]
        require(states and len(set(states)) == 1 and states[0] in ("Running", "Stopped"),
                "F4_RUNTIME_STATE")
        if name != FLEX:
            require(states[0] == "Running", "F4_RUNTIME_STATE")
        require(isinstance(names, set), "F4_RUNTIME_INDEX")
    api, old, private = apps[API][1], apps[FLEX][1], apps[WORKER][1]
    require(F4_ROUTES <= apps[API][2] and apps[WORKER][2] == TRIGGERS and
            not (TRIGGERS & (apps[API][2] | apps[FLEX][2])), "F4_PRIVATE_TRIGGER_INDEX")
    require(all(api.get(k.lower()) == "true" for k in FLAGS) and
            private.get("retail_feature4_cpu_worker_enabled") == "true" and
            private.get("retail_feature4_cpu_render_enabled") in (None, "false"),
            "F4_RUNTIME_FLAGS_OFF")
    for trigger in TRIGGERS:
        require(private.get(("AzureWebJobs." + trigger + ".Disabled").lower(), "false").lower()
                in ("false", "0"), "F4_PRIVATE_TRIGGER_DISABLED")
    # The original host must not accept F4 render writes after Y1 is selected.
    require(old.get("retail_feature4_cpu_render_enabled", "false").lower() == "false",
            "F4_OLD_RENDER_API_ACTIVE")
    for k in ("retail_supabase_url", "retail_supabase_service_role_key", "retail_storage"):
        require(bool(api.get(k)) and api[k] == private.get(k), "F4_BACKEND_MISMATCH")
    require(api["retail_supabase_url"] == SUPABASE and
            api.get("retail_supabase_publishable_key") == fixtures.helper.PUBLIC,
            "F4_BACKEND_MISMATCH")
    worker = apps[WORKER][0]
    tags = {str(k).lower(): str(v).lower() for k,v in worker["tags"].items()}
    cfg = (worker.get("properties") or {}).get("functionAppConfig") or {}
    scale, runtime = cfg.get("scaleAndConcurrency") or {}, cfg.get("runtime") or {}
    require(tags.get("purpose") == "feature4-cpu-private-worker" and
            scale.get("maximumInstanceCount") == 1 and scale.get("instanceMemoryMB") == 2048 and
            runtime.get("name") == "python" and runtime.get("version") == "3.11",
            "F4_CPU_WORKER_SCOPE")
    return True


def blob_identity(row, receipt):
    props = row.get("properties") or {}
    require(row.get("name") == CPU_BLOB and props.get("etag") == receipt["blob_etag"] and
            type(props.get("contentLength")) is int and
            props["contentLength"] == receipt["blob_size"], "CPU_RELEASE_BLOB_CHANGED")


def verify_worker_blob(receipt, *, cli=az, runner=subprocess.run, verify=None):
    """Read actual immutable bytes; do not equate a candidate blob with active runtime.

    The protected release receipt is still required. Use its exact ETag with
    Entra read-only authorization, then independently validate all sealed
    package digests and current reviewed worker source. Never execute the ZIP.
    """
    if verify is None:
        sys.path.insert(0, str(ROOT / "scripts" / "deploy"))
        from verify_feature4_cpu_candidate import verify_reviewed_native_package
        verify = verify_reviewed_native_package
    args = ("--account-name", CPU_STORAGE, "--container-name", CPU_CONTAINER,
            "--name", CPU_BLOB, "--auth-mode", "login")
    try:
        before = cli("storage", "blob", "show", *args)
        blob_identity(before, receipt)
        with tempfile.TemporaryDirectory(prefix="rgai-task6-cpu-readback-") as tmp:
            dest = Path(tmp) / "worker.zip"
            out = runner(("az","storage","blob","download",*args,
                          "--if-match",receipt["blob_etag"],"--file",str(dest),
                          "--no-progress","--only-show-errors","-o","none"),
                         capture_output=True, timeout=180, check=False)
            require(out.returncode == 0 and dest.is_file() and not dest.is_symlink() and
                    dest.stat().st_size == receipt["blob_size"], "CPU_RELEASE_DOWNLOAD_UNVERIFIED")
            proof = verify(dest)
            require(proof.get("bytes") == receipt["blob_size"] and
                    proof.get("verified_sha256") == receipt["package_sha256"],
                    "CPU_RELEASE_BYTES_MISMATCH")
            blob_identity(cli("storage","blob","show",*args),receipt)
    except Exception:
        raise RuntimeError("CPU_RELEASE_BYTES_UNVERIFIED") from None
    return True


def readiness(env, *, full_package=False):
    guard(env)
    sub = env.get("AZURE_SUBSCRIPTION_ID", "")
    require(re.fullmatch(r"[0-9a-fA-F-]{36}", sub) and
            str(az("account", "show").get("id", "")).lower() == sub.lower(),
            "F4_AZURE_SCOPE")
    group = az("group", "show", "-g", RG)
    tags = {str(k).lower():str(v).lower() for k,v in (group.get("tags") or {}).items()}
    require(group.get("name") == RG and tags.get("app") == "retailgrowthai" and
            tags.get("environment") == "dev" and
            str(group.get("location", "")).lower().replace(" ", "") == "centralindia",
            "F4_AZURE_SCOPE")
    apps = {}
    for name in (API, FLEX, WORKER):
        site = az("resource", "show", "-g", RG, "-n", name,
                  "--resource-type", "Microsoft.Web/sites", "--api-version", "2024-11-01")
        config = settings(az("functionapp", "config", "appsettings", "list", "-g", RG, "-n", name))
        listed = az("functionapp", "function", "list", "-g", RG, "-n", name)
        require(isinstance(listed, list) and all(isinstance(x.get("name"), str)
                and x["name"].startswith(name + "/") for x in listed), "F4_RUNTIME_INDEX")
        names = {x["name"].split("/", 1)[1] for x in listed}
        require(len(names) == len(listed), "F4_RUNTIME_INDEX")
        apps[name] = (site, config, names)
    check_runtime(apps, subscription=sub)
    # Bind the current worker deployment configuration to the same protected
    # release. A matching storage configuration alone is not active-byte proof.
    receipt = worker_receipt(env)
    deployment = ((apps[WORKER][0].get("properties") or {}).get("functionAppConfig") or {}).get("deployment")
    storage = deployment.get("storage") if isinstance(deployment,dict) else None
    require(isinstance(storage,dict) and hashlib.sha256(json.dumps(storage,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest() ==
            receipt["deployment_storage_sha256"], "CPU_RELEASE_STORAGE_CHANGED")
    # The prior protected attestation is necessary; independently check its
    # unchanged exact deployment object via Entra read (no keys/SAS fallback).
    require(storage.get("type","").lower() == "blobcontainer" and
            storage.get("value") == "https://rgaid4e5ddbdf0d21d96.blob.core.windows.net/retailgrowth-f4cpu-packages",
            "CPU_RELEASE_STORAGE_CHANGED")
    blob = az("storage","blob","show","--account-name","rgaid4e5ddbdf0d21d96",
              "--container-name","retailgrowth-f4cpu-packages","--name","released-package.zip",
              "--auth-mode","login")
    blob_identity(blob, receipt)
    if full_package:
        require(verify_worker_blob(receipt) is True, "CPU_RELEASE_BYTES_UNVERIFIED")
    # Require the established exact private queue account, and real ARM
    # existence for BOTH F4 queues. No queue message read or mutation.
    from inspect_worker_ownership import exact_storage_connection, STORAGE
    require(exact_storage_connection(apps[API][1]["retail_storage"]), "F4_QUEUE_SCOPE")
    for queue in ("retail-feature4-cpu-render", "retail-feature4-cpu-render-poison"):
        rid = ("/subscriptions/" + sub + "/resourceGroups/" + RG +
               "/providers/Microsoft.Storage/storageAccounts/" + STORAGE +
               "/queueServices/default/queues/" + queue)
        row = az("rest", "--method", "get", "--url",
                 "https://management.azure.com" + rid + "?api-version=2025-08-01")
        require(str(row.get("id", "")).lower() == rid.lower() and row.get("name") == queue,
                "F4_QUEUE_SCOPE")
        count = (row.get("properties") or {}).get("approximateMessageCount")
        require(type(count) is int and count >= 0 and
                (not queue.endswith("-poison") or count == 0), "F4_QUEUE_NOT_READY")
    return True


def permit_path(shop_id, stage):
    require(stage in ("issue", "review", "render", "revoke"), "INVALID_PERMIT_STAGE")
    sid = fixtures.canonical(shop_id)
    # Exact deterministic create-only object in existing private DEV uploads.
    # Never register it as a media asset or use it as render input.
    return sid + "/uploads/" + str(uuid.uuid5(uuid.NAMESPACE_URL,
        fixtures.MARK + ":task6:one-use:" + stage + ":" + sid)) + ".png"


def claim(subject, stage, mode):
    if mode != "SUBMIT_ABSENT_ONCE":
        return False
    require(fixtures.validate_memberships(subject.bearer, subject.shop["id"]) and
            fixtures.read_shop(subject.bearer, subject.shop["id"]) == [subject.shop],
            "RETAINED_OWNER_REQUIRED")
    path = permit_path(subject.shop["id"], stage)
    base = SUPABASE + "/storage/v1/object/"
    raw = media.png(subject.slot)
    headers = {**subject.bearer, "Content-Type": "image/png", "x-upsert": "false"}
    request = Request(base + media.BUCKET + "/" + path, headers=headers, data=raw, method="POST")
    try:
        with fixtures.helper.NO_REDIRECT_OPENER.open(request, timeout=25) as response:
            require(response.status in (200, 201) and response.geturl() == request.full_url,
                    "PERMIT_WRITE_UNCONFIRMED")
            require(len(response.read(4097)) <= 4096, "PERMIT_WRITE_UNCONFIRMED")
    except HTTPError as exc:
        exc.close()
        # Includes conflict or an ambiguous ACK; never retry.
        return False
    except Exception:
        raise RuntimeError("PERMIT_WRITE_UNCONFIRMED") from None
    get = Request(base + "authenticated/" + media.BUCKET + "/" + path,
                  headers=subject.bearer, method="GET")
    try:
        with fixtures.helper.NO_REDIRECT_OPENER.open(get, timeout=25) as response:
            require(response.status == 200 and response.geturl() == get.full_url and
                    response.read(len(raw)+1) == raw, "PERMIT_READBACK_UNCONFIRMED")
    except Exception:
        raise RuntimeError("PERMIT_READBACK_UNCONFIRMED") from None
    return True


def review(subject, item, *, mode, verify):
    pid = item["plan_id"]
    path = "/api/feature4-creative-plans/" + pid
    code, prior = signed_plan_api(subject.bearer, Y1, "GET", path, None)
    require(code == 200 and prior["plan_id"] == pid and
            prior["shop_id"] == subject.shop["id"] and prior["campaign_id"] == item["campaign_id"] and
            SHA.fullmatch(prior.get("proposal_sha256", "")), "PLAN_REVIEW_SCOPE")
    if prior["status"] == "DRAFT":
        require(verify() is True and claim(subject, "review", mode), "REVIEW_PERMIT_REQUIRED")
        current = signed_plan_api(subject.bearer, Y1, "GET", path, None)
        require(current == (200, prior), "PLAN_CHANGED_BEFORE_REVIEW")
        body = json.dumps({"expected_source_sha256": prior["proposal_sha256"]}).encode()
        req = Request(Y1 + path + "/review", data=body, method="POST",
                      headers={"Authorization": subject.bearer["Authorization"],
                               "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with fixtures.helper.NO_REDIRECT_OPENER.open(req, timeout=25) as res:
                require(res.status == 200 and res.geturl() == req.full_url, "REVIEW_UNCONFIRMED")
                raw = res.read(65537)
                require(len(raw) <= 65536, "REVIEW_UNCONFIRMED")
                result = json.loads(raw)
                require(result.get("plan_id") == pid and result.get("shop_id") == subject.shop["id"] and
                        result.get("campaign_id") == item["campaign_id"] and
                        result.get("status") == "APPROVED" and SHA.fullmatch(result.get("review_hash", "")),
                        "REVIEW_UNCONFIRMED")
        except Exception:
            raise RuntimeError("REVIEW_UNCERTAIN_RECONCILE_ONLY") from None
    code, approved = signed_plan_api(subject.bearer, Y1, "GET", path, None)
    require(code == 200 and approved["plan_id"] == pid and approved["shop_id"] == subject.shop["id"] and
            approved["campaign_id"] == item["campaign_id"] and
            approved["proposal"] == prior["proposal"] and
            approved["proposal_sha256"] == prior["proposal_sha256"] and
            approved["status"] == "APPROVED" and SHA.fullmatch(approved.get("review_hash", "")),
            "SIGNED_APPROVAL_REQUIRED")
    return approved


def verify_render_receipts(stdout, subjects, plans, key):
    lines = [line.removeprefix("TASK6_PRIVATE_RESULT=") for line in stdout.splitlines()
             if line.startswith("TASK6_PRIVATE_RESULT=")]
    require(len(lines) == 1 and len(lines[0]) <= 8192, "TASK6_PRIVATE_RECEIPT_REQUIRED")
    pair = json.loads(lines[0])
    require(isinstance(pair, dict) and set(pair) == {"a","b"}, "TASK6_PRIVATE_RECEIPT_REQUIRED")
    for s in subjects:
        item = pair[s.slot]
        job = fixtures.canonical(item.get("job_id"))
        require(item == {"campaign_id":plans[s.slot]["campaign_id"],"plan_id":plans[s.slot]["plan_id"],
                         "job_id":job,"status":"SUCCEEDED"}, "TASK6_PRIVATE_RECEIPT_MISMATCH")
        # Read back exactly one actual reservation for each exact synthetic
        # job. Never insert, refund or otherwise alter the billing ledger.
        query = urlencode({"select":"shop_id,operation,job_id","job_id":"eq."+job,"limit":2})
        _, rows, _, _ = fixtures.helper.request(SUPABASE+"/rest/v1/shop_usage_reservations?"+query,
            headers=fixtures.helper.admin_headers(key), expected=(200,), timeout=25)
        require(rows == [{"shop_id":s.shop["id"],"operation":"render","job_id":job}],
                "TASK6_SINGLE_QUOTA_RESERVATION_REQUIRED")
        jobs = fixtures.user_call(s.bearer,"/rest/v1/feature4_cpu_render_jobs?"+urlencode({
            "select":"id,shop_id,campaign_id,plan_id,status","plan_id":"eq."+item["plan_id"],"limit":2}))
        require(jobs == [{"id":job,"shop_id":s.shop["id"],"campaign_id":item["campaign_id"],
                          "plan_id":item["plan_id"],"status":"SUCCEEDED"}], "TASK6_SINGLE_JOB_REQUIRED")
    require(pair["a"]["job_id"] != pair["b"]["job_id"], "DISTINCT_RENDER_JOBS_REQUIRED")
    return pair


def finalize_revocation(subject, item, *, mode, verify):
    """Last step only: revoke synthetic B plan after positive evidence.
    Leave shop A's approved render available for later Y1 validation.
    """
    require(subject.slot == "b" and verify() is True, "FINAL_REVOKE_SCOPE")
    pid, job = fixtures.canonical(item["plan_id"]), fixtures.canonical(item["job_id"])
    path = "/api/feature4-creative-plans/"+pid
    code, prior = signed_plan_api(subject.bearer,Y1,"GET",path,None)
    require(code == 200 and prior.get("shop_id") == subject.shop["id"] and
            prior.get("plan_id") == pid and prior.get("status") == "APPROVED" and
            prior.get("campaign_id") == item["campaign_id"] and
            isinstance(prior.get("proposal_sha256"),str) and SHA.fullmatch(prior["proposal_sha256"]),
            "FINAL_REVOKE_SCOPE")
    require(claim(subject,"revoke",mode), "FINAL_REVOKE_PERMIT_REQUIRED")
    require(signed_plan_api(subject.bearer,Y1,"GET",path,None) == (200,prior),
            "PLAN_CHANGED_BEFORE_REVOKE")
    req = Request(Y1+path+"/revoke",method="POST",data=b"{}",
                  headers={"Authorization":subject.bearer["Authorization"],
                           "Content-Type":"application/json","Accept":"application/json"})
    try:
        with fixtures.helper.NO_REDIRECT_OPENER.open(req,timeout=25) as res:
            require(res.status == 200 and res.geturl() == req.full_url,"REVOKE_UNCONFIRMED")
            raw = res.read(65537)
            require(len(raw) <= 65536,"REVOKE_UNCONFIRMED")
            require(json.loads(raw) == {"plan_id":pid,"shop_id":subject.shop["id"],"status":"REVOKED"},
                    "REVOKE_UNCONFIRMED")
    except Exception:
        # A response can be lost after the database commits. Never replay
        # this POST. Accept only exact signed readback plus download denial.
        pass
    try:
        code, after = signed_plan_api(subject.bearer,Y1,"GET",path,None)
        require(code == 200 and after.get("status") == "REVOKED" and
                after.get("plan_id") == pid and after.get("shop_id") == subject.shop["id"] and
                after.get("campaign_id") == prior.get("campaign_id") == item["campaign_id"] and
                after.get("proposal_sha256") == prior.get("proposal_sha256") and
                after.get("proposal") == prior.get("proposal"),
                "REVOCATION_NOT_PERSISTED")
    except Exception:
        raise RuntimeError("REVOKE_UNCERTAIN_RECONCILE_ONLY") from None
    download = Request(Y1+"/api/feature4-render-jobs/"+job+"/download",method="GET",
                       headers={"Authorization":subject.bearer["Authorization"]})
    try:
        with fixtures.helper.NO_REDIRECT_OPENER.open(download,timeout=25):
            raise RuntimeError("REVOKED_DOWNLOAD_VISIBLE")
    except HTTPError as exc:
        try:
            require(exc.code == 404 and exc.geturl() == download.full_url,
                    "REVOKED_DOWNLOAD_NOT_DENIED")
        finally:
            exc.close()


def run(env):
    guard(env)
    path = Path(env["RGAI_TASK5_RUN_JSON"])
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536,
            "TASK5_RUN_RECEIPT_REQUIRED")
    validate_task5(json.loads(path.read_text()), env["RGAI_TASK5_RUN_ID"],
                   read_receipt(env["RGAI_TASK5_JOBS_JSON"]))
    require(readiness(env, full_package=True) is True, "LIVE_F4_READINESS_REQUIRED")
    print("F2F4_TASK6_STAGE=SEALED_CPU_PACKAGE_READBACK:PASS", flush=True)
    print("F2F4_TASK6_STAGE=Y1_F4_RUNTIME_READY", flush=True)
    key = fixtures.preflight({**env, "RGAI_REUSABLE_FIXTURES_CONFIRM": fixtures.CONFIRM})
    inventory = fixtures.inventory(key)
    require(set(inventory) == {email for _, email, _ in fixtures.ACCOUNTS} and
            len(set(inventory.values())) == 2, "RETAINED_PAIR_REQUIRED")
    for _, email, _ in fixtures.ACCOUNTS:
        fixtures.verify_account(fixtures.admin(key, "/" + inventory[email]), email, inventory[email])
    subjects, credentials = [], []
    mode = env["RGAI_TASK6_MODE"]
    try:
        for slot, email, name in fixtures.ACCOUNTS:
            uid = inventory[email]
            password = secrets.token_urlsafe(36)
            fixtures.verify_account(fixtures.admin(key, "/" + uid, method="PUT",
                                    data={"password":password}), email, uid)
            bearer = fixtures.sign_in(email, password, uid)
            shop = fixtures.expected_shop(slot, name, uid)
            subjects.append(Subject(bearer, shop, slot, datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()))
            credentials.append({"slot":slot,"email":email,"password":password,
                                "apiToken":bearer["Authorization"].removeprefix("Bearer ")})
            state = fixtures.user_call(bearer, "/rest/v1/rpc/retail_onboarding_status", method="POST", data={})
            require(isinstance(state,dict) and state.get("status") == "APPROVED", "NORMAL_ONBOARDING_REQUIRED")
        pair = campaign.read_saved_pair([(s.bearer,s.shop,s.slot,s.start_date) for s in subjects])
        require(len(pair) == 2, "TASK5_SAVED_PAIR_REQUIRED")
        print("F2F4_TASK6_STAGE=TASK5_SAVED_PAIR_REVERIFIED", flush=True)
        by_shop = {s.shop["id"]:s for s in subjects}
        plans = prepare_draft_pair(subjects, api_origin=Y1, consent=ISSUE_CONFIRM,
            contract=campaign, verify_live_readiness=lambda origin: origin == Y1 and readiness(env),
            claim_issue=lambda sid: claim(by_shop[sid], "issue", mode))
        for s, cred in zip(subjects, credentials):
            item = plans[s.slot]
            review(s, item, mode=mode, verify=lambda: readiness(env))
            cred.update(shopId=s.shop["id"], ownerId=s.shop["owner_user_id"],
                        campaignId=item["campaign_id"], dayId=item["day_id"], planId=item["plan_id"],
                        permitPath=permit_path(s.shop["id"], "render"),
                        permitPng=media.png(s.slot).hex())
        print("F2F4_TASK6_STAGE=TWO_SIGNED_APPROVED_PLANS", flush=True)
        # No service-role key, password/JWT argv, artifacts, or verbose browser
        # diagnostics. Pass the dedicated credentials via a private stdin pipe.
        child_env = {k:v for k,v in env.items() if k in (
            "PATH","HOME","GITHUB_ACTIONS","GITHUB_REPOSITORY","GITHUB_REF","GITHUB_EVENT_NAME",
            "GITHUB_RUN_ATTEMPT","GITHUB_SHA","RGAI_TASK6_CONFIRM","RGAI_TASK6_MODE",
            "RGAI_REVIEWED_MAIN_SHA","AZURE_SUBSCRIPTION_ID","AZURE_CONFIG_DIR",
            "PYTHONPATH","PLAYWRIGHT_BROWSERS_PATH","XDG_CACHE_HOME","LANG","LC_ALL",
            "RGAI_TASK6_CPU_RUN_JSON","RGAI_TASK6_CPU_RECEIPT","RGAI_TASK6_CPU_RUN_ID",
            "RGAI_TASK6_CPU_JOBS_JSON")}
        proc = subprocess.run(("node", str(ROOT/"frontend/e2e/feature4-task6-protected.mjs")),
            input=json.dumps(credentials), text=True, env=child_env, cwd=ROOT,
            capture_output=True, timeout=2400, check=False)
        # Emit positive backend evidence only after exact persisted job and
        # quota readback. A child marker alone must not authorize Y1 cutover.
        lines = proc.stdout.splitlines()
        backend = "F2F4_TASK6_STAGE=TWO_PRIVATE_MP4_AND_FOREIGN_DENIAL"
        browser = "F2F4_TASK6_STAGE=TWO_Y1_BROWSER_PREVIEWS"
        require(lines.count(backend) == 1, "TASK6_BACKEND_EVIDENCE_REQUIRED")
        receipts = verify_render_receipts(proc.stdout, subjects, plans, key)
        print(backend, flush=True)
        print("F2F4_TASK6_STAGE=ONE_JOB_AND_QUOTA_PER_SHOP", flush=True)
        require(proc.returncode == 0 and lines.count(browser) == 1 and
                lines.index(backend) < lines.index(browser), "TASK6_RENDER_OR_PREVIEW_FAILED")
        print(browser, flush=True)
        # This explicit synthetic-only finalization consumes no extra render.
        # Recovery mode can verify positive evidence but cannot mutate/revoke.
        finalize_revocation(next(s for s in subjects if s.slot=="b"), receipts["b"],
                            mode=mode, verify=lambda:readiness(env))
        print("F2F4_TASK6_STAGE=REVOKED_B_DOWNLOAD_DENIED", flush=True)
    finally:
        primary = sys.exc_info()[0] is not None
        cleanup = False
        for s in subjects:
            try:
                fixtures.user_call(s.bearer, "/auth/v1/logout?scope=local", method="POST", expected=(200,204))
            except Exception:
                cleanup = True
        if cleanup and not primary:
            raise RuntimeError("TASK6_LOGOUT_FAILED")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--readiness-only"]:
            require(readiness(os.environ) is True, "LIVE_F4_READINESS_REQUIRED")
        elif not sys.argv[1:]:
            run(os.environ)
            print("F2F4_TASK6_HOSTED_ACCEPTANCE=PASS_TWO_PRIVATE_CPU_RENDERS", flush=True)
        else:
            raise RuntimeError("INVALID_TASK6_MODE")
    except Exception:
        print("F2F4_TASK6_HOSTED_ACCEPTANCE=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
