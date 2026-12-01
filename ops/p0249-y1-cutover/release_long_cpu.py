#!/usr/bin/env python3
"""Protected DEV-only publication, inert stage and single-owner long render handoff.

Private GHCR only; Consumption environment requires explicit consent. No ACR or GPU.
Every cloud write is one attempt, with exact readback or fail-closed markers.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import handoff_retained_planner as h
import handoff_remaining_short_workers as short
import verify_task4_runtime_config as runtime
from inspect_worker_ownership import exact_storage_connection, inventory
from retirement_gate import RG, FLEX, Y1, SUPABASE

CONFIRM = "YES-P0249-DEV-TASK3-TASK4-HANDOFF-LONG-CPU"
SHORT_RUN = "46389977083"
SHORT_SHA = "ac2bfda26a6aa152a5e0e06bf2b23e0eb9ed2140"
FLAG = "AzureWebJobs.render_campaign_reel.Disabled"
OWNER = "RGAI_P0249_LONG_HANDOFF_RUN_ID"
BACKUP = "RGAI_P0249_LONG_HANDOFF_BASELINE"
PURPOSE = "p0249-cpu-render"
BASE = "python@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64"
SNAPSHOT = "20261130T000000Z"
REPOSITORY = "saifsiddiqui59/retailgrowthai-p0249-cpu-render"
REGISTRY = "ghcr.io"
GHCR_OWNER = "saifsiddiqui59"
GHCR_PACKAGE = "retailgrowthai-p0249-cpu-render"
GHCR_SOURCE_REPOSITORY = "saifsiddiqui59/RetailGrowthAI"
GHCR_SECRET = "retail-ghcr-pull"
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
require = h.require


COMMAND_STEP = re.compile(r"[a-z][a-z-]{0,30}")
ERROR_CODE = re.compile(r"(?:\(|\"code\"\s*:\s*\")([A-Z][A-Za-z]{2,79})(?:\)|\")")


def command_failure_report(args, stderr):
    """Sanitized failure marker: fixed CLI verbs and provider error codes only.

    Never prints arguments, messages, resource IDs, URLs or credentials.
    """
    step = []
    for item in args[:4] if isinstance(args, (list, tuple)) else ():
        if not isinstance(item, str) or COMMAND_STEP.fullmatch(item) is None:
            break
        step.append(item)
    text = stderr if isinstance(stderr, str) else ""
    codes = sorted(set(ERROR_CODE.findall(text)))[:6]
    report = {"step": " ".join(step) or "unknown", "codes": codes}
    if report["step"] in ("az deployment group validate", "az deployment group what-if"):
        # The secret-free CPU template is the only input to these two steps.
        # Keep the innermost provider message, with identifiers redacted.
        report["detail"] = template_failure_detail(text)
    return "P0249_CPU_COMMAND_FAILURE=" + json.dumps(report, sort_keys=True)


def template_failure_detail(text):
    found = re.findall(r'"message"\s*:\s*"((?:[^"\\]|\\.){1,600})"', text)
    detail = found[-1] if found else ""
    for pattern in (r"/subscriptions/[^\s'\",]*",
                    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                    r"https?://\S+", r"[A-Za-z0-9+/=_-]{24,}"):
        detail = re.sub(pattern, "<redacted>", detail)
    return re.sub(r"[^ -~]", "", detail)[:300]


def command(args, *, timeout=60, runner=subprocess.run):
    # Do not print subprocess output: Azure responses can contain secrets.
    result = runner(args, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode != 0:
        print(command_failure_report(args, result.stderr), flush=True)
    require(result.returncode == 0, "CPU_COMMAND_FAILED")
    require(len(result.stdout) <= 2_000_000, "CPU_RESPONSE_TOO_LARGE")
    return result.stdout


def az_json(*args):
    return json.loads(command(["az", *args, "--output", "json", "--only-show-errors"]))


def arm(resource, method="get", body=None):
    # Only callers construct exact same-subscription resource paths.
    args = ["az", "rest", "--method", method, "--url",
            "https://management.azure.com" + resource + "?api-version=" + runtime.API_VERSION,
            "--output", "json", "--only-show-errors"]
    if body is not None:
        with tempfile.TemporaryDirectory(prefix="rgai-cpu-arm-") as folder:
            path = Path(folder) / "body.json"
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as file:
                json.dump(body, file)
            raw = command([*args, "--body", "@" + str(path)], timeout=180)
    else:
        raw = command(args)
    return json.loads(raw) if raw.strip() else {}


def root(subscription):
    require(runtime.UUID.fullmatch(subscription) is not None, "CPU_SUBSCRIPTION_INVALID")
    return "/subscriptions/" + subscription + "/resourceGroups/" + RG


def resource_id(subscription, kind, name):
    require(re.fullmatch(r"[a-zA-Z0-9-]{1,80}", name) is not None,
            "CPU_RESOURCE_NAME_INVALID")
    return root(subscription) + "/providers/" + kind + "/" + name


INFRA_TYPES = (
    ("Microsoft.App/managedEnvironments", "ENVIRONMENT"),
    ("Microsoft.ContainerRegistry/registries", "REGISTRY"),
    ("Microsoft.ManagedIdentity/userAssignedIdentities", "PULL_IDENTITY"),
)


def normalized_tags(row):
    raw = row.get("tags") or {}
    require(isinstance(raw, dict) and all(isinstance(k,str) and isinstance(v,str)
            for k,v in raw.items()), "CPU_RESOURCE_TAGS_INVALID")
    tags = {k.casefold(): v for k,v in raw.items()}
    require(len(tags) == len(raw), "CPU_RESOURCE_TAG_CASE_AMBIGUOUS")
    return tags


def classify_resource(row, subscription, kind):
    require(isinstance(row,dict), "CPU_RESOURCE_LIST_INVALID")
    name = row.get("name")
    require(isinstance(name,str), "CPU_RESOURCE_NAME_INVALID")
    expected = resource_id(subscription,kind,name)
    require(str(row.get("id","")).casefold()==expected.casefold()
            and str(row.get("type","")).casefold()==kind.casefold(),
            "CPU_RESOURCE_SCOPE_MISMATCH")
    tags = normalized_tags(row)
    is_dev = (tags.get("app","").casefold()=="retailgrowthai"
              and tags.get("environment","").casefold()=="dev")
    central = str(row.get("location","")).replace(" ","").casefold()=="centralindia"
    purpose = tags.get("purpose")==PURPOSE
    return {"name": name if is_dev else None, "dev_tags":is_dev,
            "central_india":central,"cpu_purpose":purpose,
            "eligible":is_dev and central and purpose}


def classified_rows(rows,subscription,kind):
    require(isinstance(rows,list) and len(rows)<=200, "CPU_RESOURCE_LIST_INVALID")
    profiles = [classify_resource(row,subscription,kind) for row in rows]
    require(len({row["id"].casefold() for row in rows})==len(rows),
            "CPU_RESOURCE_DUPLICATE_ID")
    return profiles


def selected_resource(rows, subscription, kind, label):
    profiles=classified_rows(rows,subscription,kind)
    candidates=[row for row,profile in zip(rows,profiles) if profile["eligible"]]
    require(bool(candidates), "CPU_EXISTING_"+label+"_MISSING")
    require(len(candidates)==1, "CPU_EXISTING_"+label+"_AMBIGUOUS")
    return candidates[0]


def read_infra_inventory(subscription, reader=None, report=print):
    """Only exact resource-group GET/list. No raw tags, IDs or credentials."""
    reader = az_json if reader is None else reader
    result={}
    for kind,label in INFRA_TYPES:
        rows=reader("resource","list","-g",RG,"--resource-type",kind)
        profiles=classified_rows(rows,subscription,kind)
        count=sum(row["eligible"] for row in profiles)
        summary={"total":len(rows),"eligible":count,"resources":profiles,
                 "status":"MISSING" if count==0 else ("UNIQUE" if count==1 else "AMBIGUOUS")}
        report("P0249_CPU_INFRA_"+label+"="+json.dumps(summary,sort_keys=True))
        result[kind]=rows
    return result


def inspect_cpu_infra(env):
    require(env.get("GITHUB_ACTIONS")=="true" and
            env.get("GITHUB_REPOSITORY")=="saifsiddiqui59/RetailGrowthAI" and
            env.get("GITHUB_REF")=="refs/heads/main" and
            env.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and
            env.get("GITHUB_SHA")==env.get("REVIEWED_MAIN_SHA") and
            re.fullmatch(r"[0-9a-f]{40}",env.get("GITHUB_SHA","")) is not None and
            env.get("RGAI_CPU_INFRA_INVENTORY_ONLY")=="YES",
            "CPU_INVENTORY_SCOPE_INVALID")
    sub=env["AZURE_SUBSCRIPTION_ID"]
    require(h.guard.group_scoped()==sub,"CPU_INVENTORY_SCOPE_INVALID")
    rows=read_infra_inventory(sub)
    # A fully readable inventory can successfully report missing resources;
    # it never authorizes deployment or counts as hosted acceptance.
    try:
        discover(sub,rows=rows)
        print("P0249_CPU_INFRA_READINESS=EXISTING_INFRA_VERIFIED",flush=True)
    except RuntimeError as exc:
        reason=str(exc)
        require(re.fullmatch(r"CPU_[A-Z0-9_]{1,90}",reason) is not None,
                "CPU_INVENTORY_READ_FAILED")
        print("P0249_CPU_INFRA_READINESS=BLOCKED_"+reason,flush=True)
    print("P0249_CPU_INFRA_READONLY_COMPLETE=true",flush=True)


def discover(subscription, *, rows=None):
    rows=read_infra_inventory(subscription) if rows is None else rows
    kind=INFRA_TYPES[0][0]
    item=selected_resource(rows[kind],subscription,kind,"ENVIRONMENT")
    require(item["name"]==ENV_NAME,"CPU_ENVIRONMENT_NAME_UNVERIFIED")
    live=az_json("resource","show","--ids",item["id"],"--api-version",runtime.API_VERSION)
    props=live.get("properties",{})
    profiles=props.get("workloadProfiles")
    require(live.get("id","").lower()==item["id"].lower()
            and props.get("provisioningState")=="Succeeded"
            and isinstance(profiles,list) and len(profiles)==1
            and profiles[0].get("name")=="Consumption"
            and profiles[0].get("workloadProfileType")=="Consumption"
            and not profiles[0].get("minimumCount") and not profiles[0].get("maximumCount")
            and not props.get("zoneRedundant")
            and (props.get("appLogsConfiguration") or {}).get("destination") in (None,"","none"),
            "CPU_ENVIRONMENT_NOT_CONSUMPTION_ONLY")
    print("P0249_CPU_EXISTING_INFRA=VERIFIED_GHCR_NO_ACR_REQUIRED",flush=True)
    return item["id"]


INFRA_CONFIRM="YES-P0249-DEV-CONSUMPTION-CPU-GHCR"
INVENTORY_RUN="46501659830"
INVENTORY_SHA="133a03ce7604fdaa6f4a4f51a0ffea088aae4be4"
INFRA_PATH=".github/workflows/p0249-y1-worker-ownership-readonly.yml"
ENV_NAME="rgai-dev-p0249-cpu-env"


def verify_inventory_receipt(env):
    row=short.github_read(env,"/actions/runs/"+INVENTORY_RUN)
    short.successful_run(row,INVENTORY_RUN,INFRA_PATH)
    require(row.get("head_sha")==INVENTORY_SHA,"CPU_INVENTORY_RECEIPT_SHA_MISMATCH")
    short.successful_step(row,short.github_read(env,"/actions/runs/"+INVENTORY_RUN+
        "/attempts/1/jobs?per_page=30"),"inventory",
        "Inspect CPU environment, registry and identity (read only)")


def verify_preview(preview, expected):
    changes=preview.get("changes") if isinstance(preview,dict) else None
    if changes is None and isinstance(preview,dict):
        changes=(preview.get("properties") or {}).get("changes")
    require(isinstance(changes,list),"CPU_INFRA_PREVIEW_INVALID")
    creates=[]
    for change in changes:
        require(isinstance(change,dict),"CPU_INFRA_PREVIEW_INVALID")
        rid=str(change.get("resourceId","")).casefold()
        typ=change.get("changeType")
        if typ in ("Ignore","NoChange") and rid!=expected.casefold():
            continue
        require(typ=="Create" and rid==expected.casefold(),"CPU_INFRA_PREVIEW_UNSAFE_CHANGE")
        creates.append(rid)
    require(len(creates)==1,"CPU_INFRA_PREVIEW_NOT_EXACT_ONE_CREATE")


def infrastructure_plan(env,rows):
    sub=env["AZURE_SUBSCRIPTION_ID"]
    kind=INFRA_TYPES[0][0]
    profiles=classified_rows(rows[kind],sub,kind)
    count=sum(p["eligible"] for p in profiles)
    if count==1:
        discover(sub,rows=rows)
        return False
    require(count==0 and all(p["name"]=="rgai-f5-gpu-canary-eastus" and not p["central_india"]
            and not p["cpu_purpose"] for p in profiles),"CPU_INFRA_PARTIAL_OR_FOREIGN_RECONCILE_ONLY")
    require(env.get("RGAI_P0249_NEW_INFRA_CONFIRM")==INFRA_CONFIRM,
            "CPU_NEW_CONSUMPTION_ENVIRONMENT_APPROVAL_REQUIRED")
    verify_inventory_receipt(env)
    return True


def provision_if_missing(env,rows):
    if not infrastructure_plan(env,rows):
        return
    sub=env["AZURE_SUBSCRIPTION_ID"]
    expected=resource_id(sub,INFRA_TYPES[0][0],ENV_NAME)
    template=str(h.ROOT/"infra/azure/p0249-cpu-infrastructure.bicep")
    args=("-g",RG,"--name","p0249-cpu-infra-"+env["GITHUB_RUN_ID"],
          "--template-file",template,"--mode","Incremental")
    validation=json.loads(command(["az","deployment","group","validate",*args,
                                   "--output","json","--only-show-errors"],timeout=240))
    require(isinstance(validation,dict) and not validation.get("error"),"CPU_INFRA_ARM_VALIDATION_FAILED")
    preview=json.loads(command(["az","deployment","group","what-if",*args,"--result-format","FullResourcePayloads",
                                "--no-pretty-print","--output","json","--only-show-errors"],timeout=300))
    verify_preview(preview,expected)
    fresh=read_infra_inventory(sub)
    require(all(sorted(fresh[k],key=lambda x:x["id"])==sorted(rows[k],key=lambda x:x["id"])
                for k in rows),"CPU_INFRA_INVENTORY_CHANGED")
    print("P0249_CPU_INFRA_PREVIEW=ONE_CONSUMPTION_ENVIRONMENT_NO_ACR",flush=True)
    try:
        result=json.loads(command(["az","deployment","group","create",*args,
                                  "--output","json","--only-show-errors"],timeout=1800))
        require((result.get("properties") or {}).get("provisioningState")=="Succeeded",
                "CPU_INFRA_DEPLOYMENT_UNVERIFIED")
    except Exception:
        print("P0249_CPU_INFRA_RECONCILE=NO_BLIND_REPLAY",flush=True)
        raise RuntimeError("CPU_INFRA_CREATE_UNCERTAIN") from None
    print("P0249_CPU_INFRA_CREATED=ENVIRONMENT_ONLY_NO_ACR",flush=True)


def job_list(subscription):
    data = arm(root(subscription) + "/providers/Microsoft.App/jobs")
    require(isinstance(data.get("value"), list) and not data.get("nextLink"),
            "CPU_JOB_INVENTORY_INCOMPLETE")
    return data["value"]


def arm_clean(value):
    """ARM readback adds empty optional fields (for example registry identity "").

    Drop None/"" dict values recursively before exact comparison; real values
    are still compared exactly.
    """
    if isinstance(value, dict):
        return {k: arm_clean(v) for k, v in value.items() if v is not None and v != ""}
    if isinstance(value, list):
        return [arm_clean(v) for v in value]
    return value


def inert_prior_job(row):
    tags = row.get("tags") or {}
    cfg = (row.get("properties") or {}).get("configuration") or {}
    return (tags.get("activation") == "disabled-manual-only" and tags.get("issue") == "249"
            and tags.get("app") == "RetailGrowthAI" and tags.get("environment") == "dev"
            and cfg.get("triggerType") == "Manual" and not cfg.get("eventTriggerConfig"))


def check_jobs(subscription, *, expect_target, allow_inert=False):
    target = []
    for row in job_list(subscription):
        require(isinstance(row, dict), "CPU_JOB_INVENTORY_INCOMPLETE")
        if row.get("id", "").lower() == runtime.job_id(subscription).lower():
            target.append(row)
            continue
        cfg = (row.get("properties") or {}).get("configuration")
        require(isinstance(cfg, dict), "CPU_OTHER_JOB_CONFIGURATION_UNVERIFIED")
        if cfg.get("triggerType") == "Event":
            rules = ((cfg.get("eventTriggerConfig") or {}).get("scale") or {}).get("rules")
            require(isinstance(rules, list), "CPU_OTHER_JOB_RULES_UNVERIFIED")
            require(not any((rule.get("metadata") or {}).get("queueName") == "retail-reel-render"
                            for rule in rules), "CPU_OTHER_RENDER_CONSUMER")
    if allow_inert and not expect_target and len(target) == 1 and inert_prior_job(target[0]):
        # A failed earlier run may leave only its disabled manual-trigger stage.
        # It never consumed the queue; with zero executions the PUT replaces it.
        no_executions(subscription)
        print("P0249_CPU_PRIOR_INERT_JOB=MANUAL_ZERO_EXECUTIONS_REPLACEABLE", flush=True)
        return
    require(len(target) == int(expect_target), "CPU_PRIOR_JOB_RECONCILIATION_REQUIRED")


def image_archive(folder, sha):
    folder = Path(folder)
    def read(name):
        file = folder / name
        require(file.is_file() and not file.is_symlink() and file.stat().st_size <= 2_000_000,
                "CPU_IMAGE_EVIDENCE_INVALID")
        return file.read_text().strip()
    require(read("source.sha") == sha and read("base-image.txt") == BASE
            and read("debian-snapshot.txt") == SNAPSHOT, "CPU_IMAGE_SOURCE_UNVERIFIED")
    require(bool(read("debian-packages.txt")) and bool(read("python-packages.txt")),
            "CPU_IMAGE_PACKAGE_INVENTORY_MISSING")
    image_id = read("image-id.txt")
    line = read("image-archive.sha256")
    require(DIGEST.fullmatch(image_id) is not None
            and re.fullmatch(r"[a-f0-9]{64}  cpu-image\.tar\.gz", line) is not None,
            "CPU_IMAGE_EVIDENCE_INVALID")
    archive = folder / "cpu-image.tar.gz"
    require(archive.is_file() and not archive.is_symlink() and 0 < archive.stat().st_size <= 2_000_000_000,
            "CPU_IMAGE_ARCHIVE_INVALID")
    with archive.open("rb") as file:
        actual = hashlib.file_digest(file, "sha256").hexdigest()
    require(actual == line[:64], "CPU_IMAGE_ARCHIVE_DIGEST_MISMATCH")
    return archive, image_id


def github_package_read(token,path,*,missing=False):
    from urllib.request import Request,build_opener
    from urllib.error import HTTPError
    require(path in ("/user","/users/"+GHCR_OWNER+"/packages/container/"+GHCR_PACKAGE),
            "CPU_GHCR_API_PATH_INVALID")
    request=Request("https://api.github.com"+path,headers={
        "Authorization":"Bearer "+token,"Accept":"application/vnd.github+json",
        "X-GitHub-Api-Version":"2022-11-28"})
    try:
        with build_opener(h.NoRedirect()).open(request,timeout=30) as response:
            require(response.geturl()==request.full_url and response.status==200,"CPU_GHCR_API_UNVERIFIED")
            raw=response.read(65537)
            require(len(raw)<=65536,"CPU_GHCR_API_OVERSIZED")
            return json.loads(raw),response.headers.get("X-OAuth-Scopes","")
    except HTTPError as exc:
        if missing and exc.code==404 and exc.geturl()==request.full_url:
            return None,""
        raise RuntimeError("CPU_GHCR_API_UNAVAILABLE") from None
    except Exception:
        raise RuntimeError("CPU_GHCR_API_UNAVAILABLE") from None


def verify_private_package(token,*,missing=False):
    package,_=github_package_read(token,"/users/"+GHCR_OWNER+"/packages/container/"+GHCR_PACKAGE,missing=missing)
    if package is None and missing:
        return
    require(isinstance(package,dict)
            and package.get("name")==GHCR_PACKAGE and package.get("package_type")=="container"
            and (package.get("owner") or {}).get("login","").casefold()==GHCR_OWNER,
            "CPU_GHCR_PACKAGE_NOT_PRIVATE")
    visibility=package.get("visibility")
    if visibility=="private":
        return
    # GHCR packages published by GITHUB_TOKEN from a public repository inherit
    # public visibility, and a public package can never be made private again.
    # The image is a credential-free build of that already-public source
    # (build_cpu_release_image.sh), so public visibility is accepted only when
    # GitHub itself links the package to exactly this public repository.
    repo=package.get("repository") if isinstance(package.get("repository"),dict) else {}
    require(visibility=="public" and str(repo.get("full_name","")).casefold()==GHCR_SOURCE_REPOSITORY.casefold()
            and repo.get("private") is False and repo.get("visibility") in (None,"public"),
            "CPU_GHCR_PACKAGE_NOT_PRIVATE")
    print("P0249_CPU_GHCR_PACKAGE_VISIBILITY=PUBLIC_LINKED_TO_PUBLIC_SOURCE",flush=True)


def pull_credentials(env):
    token=env.get("RGAI_GHCR_PULL_TOKEN","")
    require(re.fullmatch(r"ghp_[A-Za-z0-9]{36,200}",token or "") is not None,
            "CPU_GHCR_READ_PACKAGES_SECRET_REQUIRED")
    user,scopes=github_package_read(token,"/user")
    require(isinstance(user,dict) and isinstance(user.get("login"),str)
            and user["login"].casefold()==GHCR_OWNER, "CPU_GHCR_PULL_TOKEN_OWNER_INVALID")
    granted={x.strip() for x in scopes.split(",") if x.strip()}
    require("read:packages" in granted, "CPU_GHCR_READ_PACKAGES_SCOPE_MISSING")
    require(granted=={"read:packages"}, "CPU_GHCR_PULL_TOKEN_EXTRA_SCOPES")
    verify_private_package(token,missing=True)
    return token


def docker_login(config,username,token,*,runner=None):
    runner=subprocess.run if runner is None else runner
    require(re.fullmatch(r"[A-Za-z0-9-]{1,39}",username or "") is not None and bool(token)
            and "\r" not in token and "\n" not in token,"CPU_GHCR_LOGIN_INVALID")
    result=runner(["docker","--config",str(config),"login",REGISTRY,"--username",username,"--password-stdin"],
                  input=token+"\n",capture_output=True,text=True,timeout=120,check=False)
    require(result.returncode==0,"CPU_GHCR_LOGIN_FAILED")


def publish(env,pull_token):
    require(env.get("GITHUB_REPOSITORY")=="saifsiddiqui59/RetailGrowthAI"
            and re.fullmatch(r"[a-f0-9]{40}",env.get("GITHUB_SHA",""))
            and re.fullmatch(r"[1-9][0-9]{0,19}",env.get("GITHUB_RUN_ID","")),
            "CPU_GHCR_PUBLISH_CONTEXT_INVALID")
    publisher=env.get("RGAI_GHCR_PUBLISH_TOKEN","")
    require(bool(publisher) and publisher!=pull_token,"CPU_GHCR_EPHEMERAL_PUBLISH_TOKEN_REQUIRED")
    archive,expected=image_archive(env["RGAI_P0249_CPU_IMAGE_DIR"],env["GITHUB_SHA"])
    local="rgai-p0249-cpu-smoke:local"
    command(["docker","load","--input",str(archive)],timeout=300)
    def image_id(name):
        return command(["docker","image","inspect",name,"--format","{{.Id}}"]).strip()
    require(image_id(local)==expected,"CPU_LOCAL_IMAGE_ID_MISMATCH")
    label=command(["docker","image","inspect",local,"--format",
                   '{{index .Config.Labels "org.opencontainers.image.source"}}']).strip()
    require(label=="https://github.com/saifsiddiqui59/RetailGrowthAI","CPU_GHCR_IMAGE_SOURCE_LABEL_INVALID")
    tag=REGISTRY+"/"+REPOSITORY+":"+env["GITHUB_SHA"]+"-"+env["GITHUB_RUN_ID"]
    with tempfile.TemporaryDirectory(prefix="rgai-ghcr-") as folder:
        writer=Path(folder)/"publish"
        reader=Path(folder)/"pull"
        writer.mkdir(mode=0o700)
        reader.mkdir(mode=0o700)
        docker_login(writer,env.get("GITHUB_ACTOR",""),publisher)
        command(["docker","tag",local,tag])
        result=command(["docker","--config",str(writer),"push",tag],timeout=600)
        digests=re.findall(r"(?m)^.*digest: (sha256:[a-f0-9]{64}) size: [0-9]+\s*$",result)
        require(len(set(digests))==1,"CPU_GHCR_PUBLISHED_DIGEST_UNVERIFIED")
        immutable=REGISTRY+"/"+REPOSITORY+"@"+digests[0]
        verify_private_package(pull_token)
        docker_login(reader,GHCR_OWNER,pull_token)
        command(["docker","--config",str(reader),"pull",immutable],timeout=300)
        require(image_id(immutable)==expected,"CPU_PUBLISHED_IMAGE_ID_MISMATCH")
    print("P0249_CPU_REGISTRY_IMAGE="+immutable,flush=True)
    print("P0249_CPU_GHCR_PRIVATE_READONLY_PULL=VERIFIED",flush=True)
    return immutable


def job_body(env_id, pull_token, image, storage, service, sha, run, *, active):
    require(re.fullmatch(r"ghcr\.io/saifsiddiqui59/retailgrowthai-p0249-cpu-render@sha256:[a-f0-9]{64}",image) is not None,
            "CPU_GHCR_JOB_IMAGE_INVALID")
    config = {"triggerType": "Event" if active else "Manual", "replicaTimeout": 1380,
              "replicaRetryLimit": 0,
              "registries": [{"server": REGISTRY, "username": GHCR_OWNER, "passwordSecretRef": GHCR_SECRET}],
              "secrets": [{"name": "retail-storage", "value": storage},
                          {"name": "retail-supabase-service", "value": service},
                          {"name": GHCR_SECRET, "value": pull_token}]}
    parallel = {"parallelism": 1, "replicaCompletionCount": 1}
    if active:
        config["eventTriggerConfig"] = {**parallel, "scale": {
            "minExecutions": 0, "maxExecutions": 1, "pollingInterval": 60,
            "rules": [{"name": "retail-reel-render", "type": "azure-queue",
                       "metadata": {"accountName": runtime.STORAGE, "queueName": "retail-reel-render",
                                    "queueLength": "1"},
                       "auth": [{"triggerParameter": "connection", "secretRef": "retail-storage"}]}]}}
    else:
        config["manualTriggerConfig"] = parallel
    env = [{"name": k, **v} for k,v in {
        "RETAIL_STORAGE": {"secretRef": "retail-storage"},
        "RETAIL_SUPABASE_SERVICE_ROLE_KEY": {"secretRef": "retail-supabase-service"},
        "RETAIL_SUPABASE_URL": {"value": SUPABASE},
        "RGAI_CPU_RENDER_HOSTING": {"value": "azure-container-apps-job"},
        "RGAI_CPU_RENDER_RG": {"value": RG},
        "RGAI_CPU_RENDER_QUEUE_NAME": {"value": "retail-reel-render"},
        "RGAI_CPU_RENDER_REPLICA_TIMEOUT_SECONDS": {"value": "1380"},
    }.items()]
    if active:
        env.append({"name": "RGAI_CPU_RENDER_SINGLE_OWNER_ACTIVATED",
                    "value": "VERIFIED_FLEX_RENDER_CONSUMER_DISABLED"})
    return {"location": "centralindia",
            "tags": {"app": "RetailGrowthAI", "environment": "dev", "issue": "249",
                     "activation": "protected-event-cutover" if active else "disabled-manual-only",
                     "sourceSha": sha, "handoffRun": run},
            "properties": {"environmentId": env_id, "workloadProfileName": "Consumption",
                           "configuration": config, "template": {"containers": [{
                               "name": "retailgrowth-cpu-render", "image": image,
                               "resources": {"cpu": 1, "memory": "2Gi"}, "env": env}]}}}


def verify_job(resource, expected, subscription):
    require(resource.get("id", "").lower() == runtime.job_id(subscription).lower()
            and resource.get("name") == runtime.JOB
            and resource.get("type", "").lower() == "microsoft.app/jobs"
            and resource.get("location", "").lower().replace(" ", "") == "centralindia"
            and resource.get("tags") == expected["tags"], "CPU_JOB_IDENTITY_OR_PROVENANCE_MISMATCH")
    props = resource["properties"]
    exp = expected["properties"]
    require(props.get("provisioningState") == "Succeeded"
            and props.get("environmentId", "").lower() == exp["environmentId"].lower()
            and props.get("workloadProfileName") == "Consumption", "CPU_JOB_ENVIRONMENT_DRIFT")
    identity = resource.get("identity") or {}
    require(identity.get("type") in (None,"None") and not identity.get("userAssignedIdentities"),
            "CPU_JOB_UNEXPECTED_IDENTITY")
    cfg, desired = arm_clean(props["configuration"]), exp["configuration"]
    drift = [key for key in ("triggerType", "replicaTimeout", "replicaRetryLimit", "registries",
                             "eventTriggerConfig", "manualTriggerConfig")
             if cfg.get(key) != desired.get(key)]
    if drift:
        # Field names only; registries/trigger values hold no secret values.
        print("P0249_CPU_JOB_DRIFT_FIELDS=" + ",".join(drift), flush=True)
        for key in drift:
            if key in ("triggerType", "replicaTimeout", "replicaRetryLimit", "registries"):
                print("P0249_CPU_JOB_DRIFT_OBSERVED_" + key + "=" + json.dumps(cfg.get(key), sort_keys=True), flush=True)
    for key in ("triggerType", "replicaTimeout", "replicaRetryLimit", "registries"):
        require(cfg.get(key) == desired[key], "CPU_JOB_CONFIGURATION_DRIFT")
    for key in ("eventTriggerConfig", "manualTriggerConfig"):
        require(cfg.get(key) == desired.get(key), "CPU_JOB_TRIGGER_DRIFT")
    require(set(runtime.unique_named(cfg.get("secrets"))) == {s["name"] for s in desired["secrets"]},
            "CPU_JOB_SECRET_NAMES_DRIFT")
    template = arm_clean(props["template"])
    require(not template.get("initContainers") and not template.get("volumes"),
            "CPU_JOB_UNEXPECTED_CONTAINER_OR_VOLUME")
    containers = runtime.unique_named(template.get("containers"))
    target = exp["template"]["containers"][0]
    require(set(containers) == {target["name"]}, "CPU_JOB_CONTAINER_DRIFT")
    actual = containers[target["name"]]
    resources = dict(actual.get("resources") or {})
    resources.pop("ephemeralStorage", None)  # platform default added on readback
    if not (actual.get("image") == target["image"] and resources == target["resources"]
            and runtime.unique_named(actual.get("env")) == runtime.unique_named(target["env"])):
        print("P0249_CPU_JOB_RUNTIME_DRIFT_FIELDS=" + ",".join(name for name, ok in (
            ("image", actual.get("image") == target["image"]),
            ("resources", resources == target["resources"]),
            ("env", runtime.unique_named(actual.get("env")) == runtime.unique_named(target["env"])))
            if not ok), flush=True)
    require(actual.get("image") == target["image"] and resources == target["resources"]
            and runtime.unique_named(actual.get("env")) == runtime.unique_named(target["env"])
            and not any(actual.get(k) for k in ("command", "args", "volumeMounts")),
            "CPU_JOB_RUNTIME_DRIFT")
    if desired["triggerType"] == "Event":
        runtime.validate_cpu_job(resource, subscription)


def verify_secrets(subscription, expected):
    data = arm(runtime.job_id(subscription) + "/listSecrets", "post")
    rows = runtime.unique_named(data.get("value"))
    desired = expected["properties"]["configuration"]["secrets"]
    require(set(rows) == {s["name"] for s in desired}
            and all(rows[s["name"]].get("value") == s["value"] for s in desired),
            "CPU_JOB_SECRET_VALUES_UNVERIFIED")


def no_executions(subscription):
    data = arm(runtime.job_id(subscription) + "/executions")
    require(isinstance(data.get("value"), list) and not data["value"]
            and not data.get("nextLink"), "CPU_JOB_EXECUTION_PRESENT_OR_UNKNOWN")


def await_job(subscription, expected, *, sleep=time.sleep):
    deadline = time.monotonic() + 300
    while True:
        observed = arm(runtime.job_id(subscription))
        state = observed.get("properties", {}).get("provisioningState")
        if state == "Succeeded":
            verify_job(observed, expected, subscription)
            verify_secrets(subscription, expected)
            return
        require(state in ("InProgress", "Updating", "Creating", "Waiting") and time.monotonic() < deadline,
                "CPU_JOB_PROVISIONING_UNVERIFIED")
        sleep(10)


def verify_receipt(env):
    short.verify_receipts(env)
    row = short.github_read(env, "/actions/runs/" + SHORT_RUN)
    short.successful_run(row, SHORT_RUN, h.HANDOFF_PATH)
    require(row.get("head_sha") == SHORT_SHA, "CPU_SHORT_RECEIPT_SHA_MISMATCH")
    short.successful_step(row, short.github_read(env, "/actions/runs/" + SHORT_RUN + "/attempts/1/jobs?per_page=30"),
                          "config", "Transfer remaining six short listeners after protected Task5 and drain")


def long_settings(values, remove=()):
    require(set(values) | set(remove) <= {FLAG, OWNER, BACKUP}
            and not set(values) & set(remove), "CPU_UNAPPROVED_FLEX_SETTING")
    h._write_settings(FLEX, values, remove, subprocess.run)


def transfer(env, old, new, manual, active):
    sub, run = env["AZURE_SUBSCRIPTION_ID"], env["GITHUB_RUN_ID"]
    paused = {**old, FLAG: "true", OWNER: run, BACKUP: h.save_baseline(old, (FLAG,))}
    h.prove_exact(FLEX, old)
    h.prove_exact(Y1, new)
    await_job(sub, manual)
    no_executions(sub)
    check_jobs(sub, expect_target=True)
    short.idle(env)
    activation_attempted = False
    try:
        long_settings({k: paused[k] for k in (FLAG, OWNER, BACKUP)})
        h.prove_exact(FLEX, paused)
        short.drain(env, h.DRAIN_SECONDS, paused, new)
        print("P0249_CPU_FLEX_LONG_DRAIN=COMPLETE", flush=True)
        runtime.validate_ownership(inventory())
        await_job(sub, manual)
        no_executions(sub)
        check_jobs(sub, expect_target=True)
        short.idle(env)
        h.prove_exact(FLEX, paused)
        h.prove_exact(Y1, new)
        activation_attempted = True
        arm(runtime.job_id(sub), "put", active)
        await_job(sub, active)
        runtime.validate_ownership(inventory())
        check_jobs(sub, expect_target=True)
        short.idle(env)
        h.prove_exact(FLEX, paused)
        h.prove_exact(Y1, new)
        h.guard.probe()
    except Exception:
        # Never restore Flex if the target may have received activation.
        # Unknown post-PUT state requires independent readback and recovery;
        # do not guess, repeat the PUT, or introduce two consumers.
        if activation_attempted:
            print("P0249_CPU_RECONCILE=KEEP_FLEX_DISABLED_NO_REPLAY", flush=True)
            raise RuntimeError("CPU_EVENT_ACTIVATION_UNCERTAIN") from None
        current = h.read_checkpoint(lambda: h.settings(FLEX))
        if current == paused:
            await_job(sub, manual)
            no_executions(sub)
            short.idle(env, fixture_scope=False)
            h.prove_exact(Y1, new)
            long_settings({FLAG: old[FLAG]} if FLAG in old else {},
                          tuple(k for k in (FLAG, OWNER, BACKUP) if k not in old))
            h.prove_exact(FLEX, old)
            print("P0249_CPU_ROLLBACK=EXACT_FLEX_BASELINE", flush=True)
        elif current != old:
            raise RuntimeError("CPU_FLEX_STATE_UNCERTAIN_KEEP_MARKER") from None
        raise
    print("P0249_CPU_LONG_HANDOFF=EXCLUSIVE_CONFIG_VERIFIED", flush=True)
    print("P0249_FULL_TASK4_ACCEPTANCE=false", flush=True)


PROFILE_REASONS = frozenset((
    "POSTER_PRIVATE_DB_SCOPE_INVALID", "POSTER_PRIVATE_DB_READONLY_FAILED",
    "POSTER_PRIVATE_DB_HOST_INVALID", "POSTER_PRIVATE_DB_USER_INVALID",
    "POSTER_PRIVATE_DB_PORT_INVALID", "POSTER_PRIVATE_DB_URI_OPTIONS_INVALID",
    "POSTER_PRIVATE_DB_PASSWORD_FORMAT_INVALID",
    "POSTER_PRIVATE_READONLY_TOKEN_REQUIRED", "POSTER_PRIVATE_READONLY_UNAVAILABLE",
    "POSTER_PRIVATE_QUERY_NOT_ALLOWLISTED", "POSTER_PRIVATE_QUERY_PARAM_INVALID",
    "POSTER_PRIVATE_READONLY_RESPONSE_INVALID", "POSTER_BILLING_PROFILE_REQUIRED",
    "POSTER_PRIVATE_OUTBOX_SCOPE_UNVERIFIED",
))


def safe_reason(exc):
    reason = str(exc)
    if re.fullmatch(r"CPU_[A-Z0-9_]{1,90}", reason) or reason in PROFILE_REASONS:
        return reason
    return "FAILED_OR_BLOCKED"


def release_prerequisites(env, *, output_module=None, report=print):
    """Independent read-only checks; report both failures before any mutation."""
    failures = []
    token = None
    private_profile = None
    try:
        token = pull_credentials(env)
        report("P0249_CPU_GHCR_PREFLIGHT=PASS", flush=True)
    except Exception as exc:
        failures.append(safe_reason(exc))
        report("P0249_CPU_GHCR_PREFLIGHT=" + failures[-1], flush=True)
    if env.get("RGAI_P0249_CPU_OUTPUT_CONFIRM") == "YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE":
        try:
            require(bool(env.get("RETAIL_SUPABASE_DB_URL") or env.get("RGAI_DEV_READONLY_MANAGEMENT_TOKEN")),
                    "CPU_PRIVATE_BILLING_CONNECTION_REQUIRED")
            if output_module is None:
                sys.path[:0] = [str(h.ROOT / "tests/e2e"), str(h.ROOT / "ai-agents/src")]
                import p0249_retained_output_acceptance as output_module
            private_profile = output_module.billing_profile(
                lambda sql, params=(): output_module.private_query(sql, params, env=env))
            require(type(private_profile) is bool, "CPU_PRIVATE_BILLING_PROFILE_INVALID")
            report("P0249_CPU_PRIVATE_BILLING_PREFLIGHT=PASS", flush=True)
        except Exception as exc:
            failures.append(safe_reason(exc))
            report("P0249_CPU_PRIVATE_BILLING_PREFLIGHT=" + failures[-1], flush=True)
    require(not failures, "CPU_RELEASE_PREREQUISITES_BLOCKED")
    return token, private_profile


WORKFLOW_PATH = ".github/workflows/p0249-task3-task4-completion.yml"


def accept_completed_handoff(env, prior, old, new, pull_token, private_profile):
    """Acceptance-only continuation after an earlier run made the CPU job the
    exclusive long-render owner but its same-run acceptance did not finish.

    Never repeats the drain or the activation PUT, never changes Flex or Y1
    settings, and re-verifies the exact live owner, job and image first.
    """
    sub = env["AZURE_SUBSCRIPTION_ID"]
    require(re.fullmatch(r"[1-9][0-9]{0,19}", str(prior)) is not None
            and prior != env.get("GITHUB_RUN_ID")
            and old.get(FLAG) == "true" and bool(old.get(BACKUP))
            and old.get(short.OWNER) == new.get(short.OWNER) == SHORT_RUN
            and not any(k.casefold() in {OWNER.casefold(), BACKUP.casefold()} for k in new),
            "CPU_PRIOR_HANDOFF_STATE_UNVERIFIED")
    meta = short.github_read(env, "/actions/runs/" + prior)
    require(isinstance(meta, dict) and str(meta.get("id")) == prior
            and meta.get("path") == WORKFLOW_PATH and meta.get("head_branch") == "main"
            and meta.get("event") == "workflow_dispatch" and meta.get("status") == "completed"
            and (meta.get("repository") or {}).get("full_name") == short.REPO
            and re.fullmatch(r"[a-f0-9]{40}", meta.get("head_sha", "")) is not None,
            "CPU_PRIOR_HANDOFF_RUN_UNVERIFIED")
    storage, service = old.get("RETAIL_STORAGE"), old.get("RETAIL_SUPABASE_SERVICE_ROLE_KEY")
    require(exact_storage_connection(storage) and storage == new.get("RETAIL_STORAGE")
            and isinstance(service, str) and len(service) >= 40
            and service == new.get("RETAIL_SUPABASE_SERVICE_ROLE_KEY") == env.get("RGAI_DEV_SERVICE_KEY")
            and old.get("RETAIL_SUPABASE_URL") == new.get("RETAIL_SUPABASE_URL") == SUPABASE,
            "CPU_EXACT_DEV_CREDENTIALS_UNVERIFIED")
    env_id = discover(sub)
    live = arm(runtime.job_id(sub))
    tags = live.get("tags") or {}
    containers = ((live.get("properties") or {}).get("template") or {}).get("containers") or [{}]
    image = containers[0].get("image", "")
    require(tags.get("handoffRun") == prior and tags.get("activation") == "protected-event-cutover"
            and tags.get("sourceSha") == meta["head_sha"], "CPU_PRIOR_HANDOFF_JOB_UNVERIFIED")
    active = job_body(env_id, pull_token, image, storage, service, meta["head_sha"], prior, active=True)
    verify_job(live, active, sub)
    verify_secrets(sub, active)
    runtime.validate_ownership(inventory())
    check_jobs(sub, expect_target=True)
    print("P0249_CPU_LONG_HANDOFF=EXCLUSIVE_FROM_PRIOR_RUN_VERIFIED_NO_REPLAY", flush=True)
    if env.get("RGAI_P0249_CPU_OUTPUT_CONFIRM") == "YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE":
        accept_outputs(env, new, active, private_profile=private_profile, handoff_run=prior)
        if private_profile is not None and env.get("GITHUB_OUTPUT"):
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as receipt:
                receipt.write("full_acceptance=true\nhandoff_run=" + prior + "\n")


def run(env):
    require(env.get("RGAI_P0249_CPU_CONFIRM") == CONFIRM, "CPU_EXPLICIT_CONFIRM_REQUIRED")
    owner, _ = h.trusted({**env, "RGAI_P0249_HANDOFF_CONFIRM": h.CONFIRM})
    require(owner == env.get("GITHUB_RUN_ID"), "CPU_RUN_SCOPE_INVALID")
    verify_receipt(env)
    h.guard.verify()
    pull_token, private_profile = release_prerequisites(env)
    sub = env["AZURE_SUBSCRIPTION_ID"]
    old, new = h.settings(FLEX), h.settings(Y1)
    if old.get(OWNER) is not None:
        accept_completed_handoff(env, old.get(OWNER), old, new, pull_token, private_profile)
        return
    evidence = inventory()
    require(old.get(short.OWNER) == new.get(short.OWNER) == SHORT_RUN
            and old.get(short.BACKUP) and new.get(short.BACKUP)
            and not any(k.casefold() in {OWNER.casefold(), BACKUP.casefold()} for host in (old,new) for k in host)
            and old.get(FLAG, "false") in ("false", "0"), "CPU_SHORT_OWNER_OR_PRIOR_HANDOFF_UNVERIFIED")
    short.validate_configuration(old, new, evidence, migrated=True)
    storage, service = old.get("RETAIL_STORAGE"), old.get("RETAIL_SUPABASE_SERVICE_ROLE_KEY")
    require(exact_storage_connection(storage) and storage == new.get("RETAIL_STORAGE")
            and isinstance(service, str) and len(service) >= 40
            and service == new.get("RETAIL_SUPABASE_SERVICE_ROLE_KEY") == env.get("RGAI_DEV_SERVICE_KEY")
            and old.get("RETAIL_SUPABASE_URL") == new.get("RETAIL_SUPABASE_URL") == SUPABASE,
            "CPU_EXACT_DEV_CREDENTIALS_UNVERIFIED")
    short.idle(env)
    check_jobs(sub, expect_target=False, allow_inert=True)
    image_archive(env["RGAI_P0249_CPU_IMAGE_DIR"], env["GITHUB_SHA"])
    rows=read_infra_inventory(sub)
    infrastructure_plan(env,rows)
    image=publish(env,pull_token)
    provision_if_missing(env,rows)
    env_id=discover(sub)
    manual, active = (job_body(env_id, pull_token, image, storage, service,
                              env["GITHUB_SHA"], owner, active=enabled) for enabled in (False, True))
    h.prove_exact(FLEX, old)
    h.prove_exact(Y1, new)
    check_jobs(sub, expect_target=False, allow_inert=True)
    short.idle(env)
    arm(runtime.job_id(sub), "put", manual)
    await_job(sub, manual)
    no_executions(sub)
    print("P0249_CPU_MANUAL_STAGE=VERIFIED_INERT", flush=True)
    transfer(env, old, new, manual, active)
    if env.get("RGAI_P0249_CPU_OUTPUT_CONFIRM") == "YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE":
        accept_outputs(env, new, active, private_profile=private_profile)
        # Only a full private billing/outbox proof permits the same-run frontend gate.
        if private_profile is not None and env.get("GITHUB_OUTPUT"):
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as receipt:
                receipt.write("full_acceptance=true\n")



def execution_snapshot(subscription, expected_image):
    from datetime import datetime
    data = arm(runtime.job_id(subscription) + "/executions")
    require(isinstance(data.get("value"), list) and not data.get("nextLink"),
            "CPU_EXECUTION_INVENTORY_INCOMPLETE")
    seen = {}
    prefix = runtime.job_id(subscription).lower() + "/executions/"
    for row in data["value"]:
        rid = row.get("id", "")
        name = row.get("name", "")
        props = row.get("properties", {})
        containers = (props.get("template") or {}).get("containers")
        require(rid.lower() == prefix + name.lower() and bool(name) and name not in seen
                and isinstance(containers, list) and len(containers) == 1
                and containers[0].get("image") == expected_image, "CPU_EXECUTION_PROVENANCE_UNVERIFIED")
        state = props.get("status")
        started = datetime.fromisoformat(props.get("startTime", "").replace("Z", "+00:00"))
        require(started.tzinfo is not None and state in ("Running","Processing","Succeeded","Failed",
                "Stopped","Degraded","Unknown"), "CPU_EXECUTION_STATE_UNVERIFIED")
        if state == "Succeeded":
            ended = datetime.fromisoformat(props.get("endTime", "").replace("Z", "+00:00"))
            require(ended.tzinfo is not None and 0 <= (ended-started).total_seconds() <= 1500,
                    "CPU_EXECUTION_BOUND_UNVERIFIED")
        seen[name] = (state, started)
    return seen


def accept_outputs(env, y1_settings, active, *, private_profile=None, handoff_run=None):
    """Same protected runner and live-canary lock; never replay handoff on failure."""
    handoff_run = env["GITHUB_RUN_ID"] if handoff_run is None else handoff_run
    from datetime import datetime, timezone
    sys.path[:0] = [str(h.ROOT / "tests/e2e"), str(h.ROOT / "ai-agents/src")]
    import p0249_task3_consolidated_readback as task3
    import p0249_retained_output_acceptance as output
    sub = env["AZURE_SUBSCRIPTION_ID"]
    image = active["properties"]["template"]["containers"][0]["image"]

    def prove():
        require(h.settings(FLEX).get(OWNER) == handoff_run
                and h.settings(FLEX).get(FLAG) == "true", "CPU_LIVE_OWNER_CHANGED")
        h.prove_exact(Y1, y1_settings)
        runtime.validate_ownership(inventory())
        verify_job(arm(runtime.job_id(sub)), active, sub)
        check_jobs(sub, expect_target=True)

    try:
        prove()
        before = execution_snapshot(sub, image)
        # The one-shot submission already produced CPU executions. Never
        # resubmit renders: reconcile them read-only and retry only a cleanly
        # FAILED poster (Functions-side, no CPU execution).
        reconcile = bool(before)
        if reconcile:
            require(len(before) >= 2 and all(state == "Succeeded" for state, _ in before.values()),
                    "CPU_PREEXISTING_EXECUTIONS_RECONCILE_ONLY")
            print("P0249_CPU_PRIOR_EXECUTIONS=SUCCEEDED_RECONCILE_NO_RESUBMIT", flush=True)
        start = datetime.now(timezone.utc)
        # This callback runs only after both signed auth, media, saved PATCH
        # and revoke checks pass. No submission on a failed security check.
        task3.run({**env, "RGAI_P0249_TASK3_TASK4_CONFIRM": task3.CONFIRM,
            "RGAI_REVIEWED_MAIN_SHA": env["GITHUB_SHA"],
            "RGAI_P0249_SAVED_WRITE_CONFIRM": "YES-P0249-DEV-VERIFY-SAVED-WRITES",
            "RGAI_P0249_REVOKED_VIEWER_CONFIRM": task3.revoked_viewer.CONFIRM},
            report=lambda line: print(line, flush=True),
            submit_outputs=lambda subjects, key: (output.reconcile if reconcile else output.submit)(
                subjects, key,
                consent=output.CONFIRM, prove=prove, private_profile=private_profile,
                private_read=lambda sql, params=(): output.private_query(sql, params, env=env)))
        deadline=time.monotonic()+180
        while not reconcile:
            prove()
            observed=execution_snapshot(sub,image)
            require(all(state in ("Running","Processing","Succeeded") and started>=start
                        for state,started in observed.values()),"CPU_EXECUTION_FAILURE_OR_DRIFT")
            if len(observed)>=2 and all(state=="Succeeded" for state,_ in observed.values()):
                break
            require(time.monotonic()<deadline,"CPU_EXECUTION_RECEIPT_MISSING")
            time.sleep(15)
        short.idle(env)
        await_job(sub, active)
        prove()
        if reconcile:
            require(execution_snapshot(sub, image) == before, "CPU_EXECUTION_FAILURE_OR_DRIFT")
            print("P0249_CPU_RECONCILED_EXECUTIONS_AND_PRIVATE_MP4=PASS", flush=True)
        else:
            print("P0249_CPU_SAME_RUN_EXECUTIONS_AND_PRIVATE_MP4=PASS", flush=True)
        # Do not claim full Task4 from only a successful queue: poison and
        # rollback are covered offline, and private poster outbox/credit
        # acceptance must still be separately evidenced before issue closure.
        print("P0249_FULL_TASK3_TASK4_ACCEPTANCE=" + ("REVIEW_HOSTED_RECEIPTS" if private_profile is not None else "INDEPENDENT_POSTER_READBACK_REQUIRED"), flush=True)
    except Exception:
        print("P0249_CPU_ACCEPTANCE_RECONCILE_ONLY_KEEP_EXCLUSIVE_OWNER", flush=True)
        raise RuntimeError("CPU_HOSTED_ACCEPTANCE_INCOMPLETE_NO_REPLAY") from None


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--inventory-only"]:
            inspect_cpu_infra(os.environ)
        elif not sys.argv[1:]:
            run(os.environ)
        else:
            raise RuntimeError("CPU_UNKNOWN_MODE")
    except Exception as exc:
        # Never expose arbitrary CLI output, raw ARM data, or secrets.
        print("P0249_CPU_RELEASE_BLOCK_REASON=" + safe_reason(exc),
              file=sys.stderr, flush=True)
        raise SystemExit(2) from None
