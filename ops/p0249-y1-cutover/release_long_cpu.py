#!/usr/bin/env python3
"""Protected DEV-only publication, inert stage and single-owner long render handoff.

New dedicated CPU infrastructure only with explicit cost approval. No GPU.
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
REPOSITORY = "retailgrowthai/p0249-cpu-render"
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
require = h.require


def command(args, *, timeout=60, runner=subprocess.run):
    # Do not print subprocess output: Azure responses can contain secrets.
    result = runner(args, capture_output=True, text=True, timeout=timeout, check=False)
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
    # Gather all three resource types before selecting one: missing env must
    # not hide missing registry/identity. No fallback to foreign/GPU resources.
    rows=read_infra_inventory(subscription) if rows is None else rows
    def select(kind, label):
        return selected_resource(rows[kind],subscription,kind,label)
    env = select("Microsoft.App/managedEnvironments", "ENVIRONMENT")
    acr = select("Microsoft.ContainerRegistry/registries", "REGISTRY")
    identity = select("Microsoft.ManagedIdentity/userAssignedIdentities", "PULL_IDENTITY")
    live = az_json("resource", "show", "--ids", env["id"], "--api-version", runtime.API_VERSION)
    props = live.get("properties", {})
    profiles = props.get("workloadProfiles")
    require(live.get("id", "").lower() == env["id"].lower()
            and props.get("provisioningState") == "Succeeded"
            and isinstance(profiles, list) and len(profiles) == 1
            and profiles[0].get("workloadProfileType") == "Consumption"
            and (props.get("appLogsConfiguration") or {}).get("destination") == "none",
            "CPU_ENVIRONMENT_NOT_CONSUMPTION_ONLY")
    reg = az_json("acr", "show", "-g", RG, "-n", acr["name"])
    server = reg.get("loginServer")
    require(reg.get("id", "").lower() == acr["id"].lower()
            and reg.get("provisioningState") == "Succeeded"
            and reg.get("adminUserEnabled") is False
            and reg.get("publicNetworkAccess") == "Enabled"
            and re.fullmatch(r"[a-z0-9]{5,50}\.azurecr\.io", server or "") is not None,
            "CPU_REGISTRY_CONFIGURATION_UNVERIFIED")
    mi = az_json("identity", "show", "-g", RG, "-n", identity["name"])
    principal = mi.get("principalId", "")
    require(mi.get("id", "").lower() == identity["id"].lower()
            and runtime.UUID.fullmatch(principal) is not None, "CPU_PULL_IDENTITY_UNVERIFIED")
    roles = az_json("role", "assignment", "list", "--scope", acr["id"],
                    "--assignee-object-id", principal)
    # Existing registry-scoped AcrPull only. No role creation or admin key.
    require(isinstance(roles, list) and any(
        row.get("principalId", "").lower() == principal.lower()
        and row.get("scope", "").lower() == acr["id"].lower()
        and row.get("roleDefinitionId", "").lower().endswith("/7f951dda-4ed3-4680-a7ca-43fe172d538d")
        and not row.get("condition") for row in roles), "CPU_EXISTING_ACRPULL_NOT_PROVEN")
    print("P0249_CPU_EXISTING_INFRA=VERIFIED", flush=True)
    return env["id"], acr["name"], server, identity["id"]



# New provisioning remains separately cost-authorized inside the same
# protected release. No automatic adoption or partial-creation retry.
INFRA_CONFIRM = "YES-P0249-DEV-BASIC-ACR-AND-CONSUMPTION-CPU"
INVENTORY_RUN = "46501659830"
INVENTORY_SHA = "133a03ce7604fdaa6f4a4f51a0ffea088aae4be4"
INFRA_PATH = ".github/workflows/p0249-y1-worker-ownership-readonly.yml"
ENV_NAME = "rgai-dev-p0249-cpu-env"
IDENTITY_NAME = "rgai-dev-p0249-cpu-pull"
PULL_ROLE = "7f951dda-4ed3-4680-a7ca-43fe172d538d"
PUSH_ROLE = "8311e382-0749-4cb8-b61a-304f252e45ec"


def verify_inventory_receipt(env):
    row = short.github_read(env, "/actions/runs/" + INVENTORY_RUN)
    short.successful_run(row, INVENTORY_RUN, INFRA_PATH)
    require(row.get("head_sha") == INVENTORY_SHA, "CPU_INVENTORY_RECEIPT_SHA_MISMATCH")
    short.successful_step(row, short.github_read(env, "/actions/runs/" + INVENTORY_RUN +
        "/attempts/1/jobs?per_page=30"), "inventory",
        "Inspect CPU environment, registry and identity (read only)")


def publisher_principal(env):
    # ARM bearer is never printed or passed to another service. Bind oid to the
    # exact configured OIDC application/tenant in the existing Azure session.
    import base64
    token = az_json("account","get-access-token","--resource","https://management.azure.com/").get("accessToken","")
    parts = token.split(".")
    require(len(parts)==3, "CPU_PUBLISHER_TOKEN_SHAPE_INVALID")
    payload = json.loads(base64.urlsafe_b64decode(parts[1]+"="*(-len(parts[1])%4)))
    expected=env.get("RGAI_CPU_AZURE_CLIENT_ID","")
    tenant=env.get("RGAI_CPU_AZURE_TENANT_ID","")
    oid=payload.get("oid","")
    require(all(isinstance(v,str) and runtime.UUID.fullmatch(v) for v in (expected,tenant,oid))
            and str(payload.get("appid",payload.get("azp",""))).casefold()==expected.casefold()
            and str(payload.get("tid","")).casefold()==tenant.casefold()
            and payload.get("aud") in ("https://management.azure.com","https://management.azure.com/",
                                       "https://management.core.windows.net/"),
            "CPU_PUBLISHER_IDENTITY_UNVERIFIED")
    return oid


def creation_names(subscription):
    # Fixed per-subscription name, not random retries on global-name conflict.
    registry="rgaip0249cpu"+hashlib.sha256(subscription.lower().encode()).hexdigest()[:12]
    return registry, {
        resource_id(subscription,"Microsoft.App/managedEnvironments",ENV_NAME).lower(),
        resource_id(subscription,"Microsoft.ContainerRegistry/registries",registry).lower(),
        resource_id(subscription,"Microsoft.ManagedIdentity/userAssignedIdentities",IDENTITY_NAME).lower(),
    }


def verify_preview(preview, expected, registry_id, subscription):
    changes = preview.get("changes") if isinstance(preview,dict) else None
    if changes is None and isinstance(preview,dict):
        changes=(preview.get("properties") or {}).get("changes")
    require(isinstance(changes,list), "CPU_INFRA_PREVIEW_INVALID")
    seen=set()
    roles=set()
    role_prefix=registry_id.lower()+"/providers/microsoft.authorization/roleassignments/"
    for change in changes:
        require(isinstance(change,dict), "CPU_INFRA_PREVIEW_INVALID")
        rid=str(change.get("resourceId","")).lower()
        typ=change.get("changeType")
        if typ in ("Ignore","NoChange") and rid not in expected and not rid.startswith(role_prefix):
            continue
        require(typ=="Create" and rid not in seen, "CPU_INFRA_PREVIEW_UNSAFE_CHANGE")
        seen.add(rid)
        if rid in expected:
            continue
        require(rid.startswith(role_prefix) and runtime.UUID.fullmatch(rid[len(role_prefix):]),
                "CPU_INFRA_PREVIEW_FOREIGN_RESOURCE")
        props=(change.get("after") or {}).get("properties") or {}
        role=str(props.get("roleDefinitionId","")).lower()
        prefix="/subscriptions/"+subscription.lower()+"/providers/microsoft.authorization/roledefinitions/"
        require(role in (prefix+PULL_ROLE,prefix+PUSH_ROLE), "CPU_INFRA_PREVIEW_ROLE_UNVERIFIED")
        roles.add(role)
    require(expected.issubset(seen) and len(seen)==5 and len(roles)==2,
            "CPU_INFRA_PREVIEW_NOT_EXACT_FIVE_CREATES")


def provision_if_missing(env, rows):
    sub=env["AZURE_SUBSCRIPTION_ID"]
    kinds=[kind for kind,_ in INFRA_TYPES]
    profiles={kind:classified_rows(rows[kind],sub,kind) for kind in kinds}
    counts=[sum(row["eligible"] for row in profiles[kind]) for kind in kinds]
    if counts==[1,1,1]:
        return
    require(counts==[0,0,0] and not rows[kinds[1]] and not rows[kinds[2]]
            and all(row["name"]=="rgai-f5-gpu-canary-eastus" and not row["central_india"]
                    and not row["cpu_purpose"] for row in profiles[kinds[0]]),
            "CPU_INFRA_PARTIAL_OR_FOREIGN_RECONCILE_ONLY")
    require(env.get("RGAI_P0249_NEW_INFRA_CONFIRM")==INFRA_CONFIRM,
            "CPU_NEW_BASIC_ACR_COST_APPROVAL_REQUIRED")
    verify_inventory_receipt(env)
    registry, expected=creation_names(sub)
    registry_id=resource_id(sub,"Microsoft.ContainerRegistry/registries",registry)
    # Do not touch an existing global name or modify another feature's env.
    available=az_json("acr","check-name","--name",registry)
    require(available.get("nameAvailable") is True, "CPU_REGISTRY_GLOBAL_NAME_UNAVAILABLE")
    principal=publisher_principal(env)
    template=str(h.ROOT/"infra/azure/p0249-cpu-infrastructure.bicep")
    args=("-g",RG,"--name","p0249-cpu-infra-"+env["GITHUB_RUN_ID"],
          "--template-file",template,"--parameters","registryName="+registry,
          "publisherPrincipalId="+principal,"--mode","Incremental")
    validation=json.loads(command(["az","deployment","group","validate",*args,"--output","json","--only-show-errors"],timeout=240))
    require(isinstance(validation,dict) and not validation.get("error"),
            "CPU_INFRA_ARM_VALIDATION_FAILED")
    preview=json.loads(command(["az","deployment","group","what-if",*args,"--result-format","FullResourcePayloads",
                                "--no-pretty-print","--output","json","--only-show-errors"],timeout=300))
    verify_preview(preview,expected,registry_id,sub)
    # Reconfirm absence immediately before the only infrastructure mutation.
    fresh=read_infra_inventory(sub)
    require(all(sorted(fresh[k],key=lambda x:x["id"])==sorted(rows[k],key=lambda x:x["id"])
                for k in rows), "CPU_INFRA_INVENTORY_CHANGED")
    print("P0249_CPU_INFRA_PREVIEW=EXACT_FIVE_CREATES_APPROVED",flush=True)
    try:
        result=json.loads(command(["az","deployment","group","create",*args,
                                  "--output","json","--only-show-errors"],timeout=1800))
        require((result.get("properties") or {}).get("provisioningState")=="Succeeded",
                "CPU_INFRA_DEPLOYMENT_UNVERIFIED")
    except Exception:
        print("P0249_CPU_INFRA_RECONCILE=NO_BLIND_REPLAY",flush=True)
        raise RuntimeError("CPU_INFRA_CREATE_UNCERTAIN") from None
    print("P0249_CPU_INFRA_CREATED=VERIFY_EXISTING_DISCOVERY_NEXT",flush=True)
    reg=az_json("acr","show","-g",RG,"-n",registry)
    require(reg.get("id","").casefold()==registry_id.casefold()
            and (reg.get("sku") or {}).get("name")=="Basic"
            and reg.get("roleAssignmentMode")=="LegacyRegistryPermissions"
            and reg.get("adminUserEnabled") is False,
            "CPU_NEW_REGISTRY_SHAPE_UNVERIFIED")
    roles=az_json("role","assignment","list","--scope",registry_id,"--assignee-object-id",principal)
    require(isinstance(roles,list) and any(row.get("principalId","").casefold()==principal.casefold()
                and row.get("scope","").casefold()==registry_id.casefold()
                and row.get("roleDefinitionId","").casefold().endswith("/"+PUSH_ROLE)
                and not row.get("condition") for row in roles),"CPU_NEW_PUBLISHER_ROLE_UNVERIFIED")


def release_infrastructure(env):
    sub=env["AZURE_SUBSCRIPTION_ID"]
    rows=read_infra_inventory(sub)
    provision_if_missing(env,rows)
    return discover(sub)


def job_list(subscription):
    data = arm(root(subscription) + "/providers/Microsoft.App/jobs")
    require(isinstance(data.get("value"), list) and not data.get("nextLink"),
            "CPU_JOB_INVENTORY_INCOMPLETE")
    return data["value"]


def check_jobs(subscription, *, expect_target):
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


def publish(env, registry, server):
    archive, expected = image_archive(env["RGAI_P0249_CPU_IMAGE_DIR"], env["GITHUB_SHA"])
    local = "rgai-p0249-cpu-smoke:local"
    command(["docker", "load", "--input", str(archive)], timeout=300)
    def image_id(name):
        return command(["docker", "image", "inspect", name, "--format", "{{.Id}}"]).strip()
    require(image_id(local) == expected, "CPU_LOCAL_IMAGE_ID_MISMATCH")
    tag = server + "/" + REPOSITORY + ":" + env["GITHUB_SHA"] + "-" + env["GITHUB_RUN_ID"]
    command(["az", "acr", "login", "--name", registry, "--only-show-errors"], timeout=120)
    try:
        command(["docker", "tag", local, tag])
        command(["docker", "push", tag], timeout=600)
        meta = az_json("acr", "manifest", "show-metadata", "--registry", registry,
                       "--name", REPOSITORY + ":" + env["GITHUB_SHA"] + "-" + env["GITHUB_RUN_ID"])
        digest = meta.get("digest", "")
        require(DIGEST.fullmatch(digest) is not None, "CPU_REGISTRY_DIGEST_UNVERIFIED")
        immutable = server + "/" + REPOSITORY + "@" + digest
        command(["docker", "pull", immutable], timeout=300)
        require(image_id(immutable) == expected, "CPU_PUBLISHED_IMAGE_ID_MISMATCH")
    finally:
        command(["docker", "logout", server])
    print("P0249_CPU_REGISTRY_IMAGE=" + immutable, flush=True)
    return immutable


def job_body(env_id, server, identity, image, storage, service, sha, run, *, active):
    config = {"triggerType": "Event" if active else "Manual", "replicaTimeout": 1380,
              "replicaRetryLimit": 0,
              "registries": [{"server": server, "identity": identity}],
              "secrets": [{"name": "retail-storage", "value": storage},
                          {"name": "retail-supabase-service", "value": service}]}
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
            "identity": {"type": "UserAssigned", "userAssignedIdentities": {identity: {}}},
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
    require(identity.get("type") == "UserAssigned"
            and {k.lower() for k in (identity.get("userAssignedIdentities") or {})}
            == {k.lower() for k in expected["identity"]["userAssignedIdentities"]},
            "CPU_JOB_PULL_IDENTITY_DRIFT")
    cfg, desired = props["configuration"], exp["configuration"]
    for key in ("triggerType", "replicaTimeout", "replicaRetryLimit", "registries"):
        require(cfg.get(key) == desired[key], "CPU_JOB_CONFIGURATION_DRIFT")
    for key in ("eventTriggerConfig", "manualTriggerConfig"):
        require(cfg.get(key) == desired.get(key), "CPU_JOB_TRIGGER_DRIFT")
    require(set(runtime.unique_named(cfg.get("secrets"))) == {s["name"] for s in desired["secrets"]},
            "CPU_JOB_SECRET_NAMES_DRIFT")
    template = props["template"]
    require(not template.get("initContainers") and not template.get("volumes"),
            "CPU_JOB_UNEXPECTED_CONTAINER_OR_VOLUME")
    containers = runtime.unique_named(template.get("containers"))
    target = exp["template"]["containers"][0]
    require(set(containers) == {target["name"]}, "CPU_JOB_CONTAINER_DRIFT")
    actual = containers[target["name"]]
    require(actual.get("image") == target["image"] and actual.get("resources") == target["resources"]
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


def run(env):
    require(env.get("RGAI_P0249_CPU_CONFIRM") == CONFIRM, "CPU_EXPLICIT_CONFIRM_REQUIRED")
    owner, _ = h.trusted({**env, "RGAI_P0249_HANDOFF_CONFIRM": h.CONFIRM})
    require(owner == env.get("GITHUB_RUN_ID"), "CPU_RUN_SCOPE_INVALID")
    verify_receipt(env)
    h.guard.verify()
    private_profile = None
    if env.get("RGAI_P0249_CPU_OUTPUT_CONFIRM") == "YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE":
        sys.path[:0] = [str(h.ROOT / "tests/e2e"), str(h.ROOT / "ai-agents/src")]
        import p0249_retained_output_acceptance as output
        if env.get("RETAIL_SUPABASE_DB_URL") or env.get("RGAI_DEV_READONLY_MANAGEMENT_TOKEN"):
            private_profile = output.billing_profile(lambda sql, params=(): output.private_query(sql, params, env=env))
        else:
            print("P0249_POSTER_PRIVATE_OUTBOX=INDEPENDENT_READBACK_REQUIRED", flush=True)
    sub = env["AZURE_SUBSCRIPTION_ID"]
    evidence = inventory()
    old, new = h.settings(FLEX), h.settings(Y1)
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
    check_jobs(sub, expect_target=False)
    image_archive(env["RGAI_P0249_CPU_IMAGE_DIR"], env["GITHUB_SHA"])
    env_id, registry, server, identity = release_infrastructure(env)
    image = publish(env, registry, server)
    manual, active = (job_body(env_id, server, identity, image, storage, service,
                              env["GITHUB_SHA"], owner, active=enabled) for enabled in (False, True))
    h.prove_exact(FLEX, old)
    h.prove_exact(Y1, new)
    check_jobs(sub, expect_target=False)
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


def accept_outputs(env, y1_settings, active, *, private_profile=None):
    """Same protected runner and live-canary lock; never replay handoff on failure."""
    from datetime import datetime, timezone
    sys.path[:0] = [str(h.ROOT / "tests/e2e"), str(h.ROOT / "ai-agents/src")]
    import p0249_task3_consolidated_readback as task3
    import p0249_retained_output_acceptance as output
    sub = env["AZURE_SUBSCRIPTION_ID"]
    image = active["properties"]["template"]["containers"][0]["image"]

    def prove():
        require(h.settings(FLEX).get(OWNER) == env["GITHUB_RUN_ID"]
                and h.settings(FLEX).get(FLAG) == "true", "CPU_LIVE_OWNER_CHANGED")
        h.prove_exact(Y1, y1_settings)
        runtime.validate_ownership(inventory())
        verify_job(arm(runtime.job_id(sub)), active, sub)
        check_jobs(sub, expect_target=True)

    try:
        prove()
        before = execution_snapshot(sub, image)
        require(not before, "CPU_PREEXISTING_EXECUTIONS_RECONCILE_ONLY")
        start = datetime.now(timezone.utc)
        # This callback runs only after both signed auth, media, saved PATCH
        # and revoke checks pass. No submission on a failed security check.
        task3.run({**env, "RGAI_P0249_TASK3_TASK4_CONFIRM": task3.CONFIRM,
            "RGAI_REVIEWED_MAIN_SHA": env["GITHUB_SHA"],
            "RGAI_P0249_SAVED_WRITE_CONFIRM": "YES-P0249-DEV-VERIFY-SAVED-WRITES",
            "RGAI_P0249_REVOKED_VIEWER_CONFIRM": task3.revoked_viewer.CONFIRM},
            report=lambda line: print(line, flush=True),
            submit_outputs=lambda subjects, key: output.submit(subjects, key,
                consent=output.CONFIRM, prove=prove, private_profile=private_profile,
                private_read=lambda sql, params=(): output.private_query(sql, params, env=env)))
        deadline=time.monotonic()+180
        while True:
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
        reason = str(exc)
        # Never expose arbitrary CLI output, raw ARM data, or secrets.
        safe = re.fullmatch(r"CPU_[A-Z0-9_]{1,90}", reason)
        print("P0249_CPU_RELEASE_BLOCK_REASON=" + (reason if safe else "FAILED_OR_BLOCKED"),
              file=sys.stderr, flush=True)
        raise SystemExit(2) from None
