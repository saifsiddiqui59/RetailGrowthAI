#!/usr/bin/env python3
"""Protected live Task 4 configuration acceptance, not execution/drain proof.

Only exact DEV ARM GETs. No deployment, queue consumption, secret retrieval,
paid resources, customer data or permission change. Report fixed categories.
A configured consumer is not proof of execution or an exclusive drained lease.
"""
import json
import os
import re
import subprocess
import sys

from inspect_worker_ownership import inventory, STORAGE, WORKERS, UUID
from retirement_gate import RG, SUPABASE, QUEUE_FUNCTIONS, TIMER_FUNCTIONS

JOB = "rgai-dev-y1-cpu-render-disabled"
SHORT = QUEUE_FUNCTIONS | TIMER_FUNCTIONS
LONG = "render_campaign_reel"
ACTIVE = "INDEXED_POTENTIAL_CONSUMER"
DISABLED = "INDEXED_DISABLED_SETTING"
ABSENT = "NOT_INDEXED"
API_VERSION = "2026-01-01"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def validate_ownership(observed):
    require(observed.get("y1_exact_short_worker_index") is True
            and observed.get("y1_long_render_indexed") is False
            and observed.get("unknown_y1_index") is False
            and observed.get("shared_exact_planning_storage") is True
            and observed.get("duplicate_potential_consumers") == [],
            "Y1_INDEX_OR_QUEUE_OWNERSHIP_INCOMPLETE")
    old, new = observed.get("flex_worker_flags"), observed.get("y1_worker_flags")
    require(isinstance(old, dict) and isinstance(new, dict)
            and set(old) == set(new) == WORKERS, "WORKER_INVENTORY_INCOMPLETE")
    require(all(old[w] == DISABLED and new[w] == ACTIVE for w in SHORT),
            "EIGHT_SHORT_WORKERS_NOT_EXCLUSIVE")
    require(old[LONG] == DISABLED and new[LONG] == ABSENT,
            "LEGACY_LONG_RENDER_NOT_DISABLED")


def job_id(subscription):
    require(isinstance(subscription, str) and UUID.fullmatch(subscription) is not None,
            "CPU_JOB_SUBSCRIPTION_INVALID")
    return ("/subscriptions/" + subscription + "/resourceGroups/" + RG
            + "/providers/Microsoft.App/jobs/" + JOB)


def arm_get(resource_id, runner=subprocess.run):
    # The only caller constructs this from the exact scoped job_id.
    response = runner(["az", "rest", "--method", "get",
                       "--url", "https://management.azure.com" + resource_id + "?api-version=" + API_VERSION,
                       "--output", "json", "--only-show-errors"],
                      capture_output=True, text=True, timeout=45, check=False)
    require(response.returncode == 0 and len(response.stdout) <= 500000,
            "CPU_JOB_ARM_READ_UNAVAILABLE")
    return json.loads(response.stdout)


def unique_named(items):
    require(isinstance(items, list) and all(isinstance(x, dict) and
            isinstance(x.get("name"), str) for x in items), "NAMED_LIST_INVALID")
    out = {item["name"]: item for item in items}
    require(len(out) == len(items), "DUPLICATE_NAMED_ITEM")
    return out


def _drop_empty(value):
    # ARM readback adds empty optional fields (None/""); real values stay exact.
    if isinstance(value, dict):
        return {k: _drop_empty(v) for k, v in value.items() if v is not None and v != ""}
    if isinstance(value, list):
        return [_drop_empty(v) for v in value]
    return value


def validate_cpu_job(resource, subscription):
    resource = _drop_empty(resource)
    require(isinstance(resource, dict) and resource.get("name") == JOB
            and isinstance(resource.get("id"), str)
            and resource["id"].lower() == job_id(subscription).lower()
            and resource.get("type", "").lower() == "microsoft.app/jobs"
            and resource.get("location", "").lower().replace(" ", "") == "centralindia",
            "CPU_JOB_IDENTITY_MISMATCH")
    tags = resource.get("tags")
    require(isinstance(tags, dict) and tags.get("app") == "RetailGrowthAI"
            and tags.get("environment") == "dev" and tags.get("issue") == "249"
            and tags.get("activation") == "protected-event-cutover", "CPU_JOB_TAGS_MISMATCH")
    props = resource["properties"]
    require(props.get("provisioningState") == "Succeeded", "CPU_JOB_NOT_PROVISIONED")
    environment = props.get("environmentId")
    prefix = ("/subscriptions/" + subscription + "/resourceGroups/" + RG
              + "/providers/Microsoft.App/managedEnvironments/").lower()
    require(isinstance(environment, str) and environment.lower().startswith(prefix)
            and re.fullmatch(r"[a-zA-Z0-9-]{1,80}", environment[len(prefix):]),
            "CPU_JOB_ENVIRONMENT_OUTSIDE_DEV")
    config = props["configuration"]
    require(config.get("triggerType") == "Event"
            and config.get("replicaTimeout") == 1380 and config.get("replicaRetryLimit") == 0,
            "CPU_JOB_TIMEOUT_OR_TRIGGER_MISMATCH")
    event = config["eventTriggerConfig"]
    scale = event["scale"]
    require(event.get("parallelism") == 1 and event.get("replicaCompletionCount") == 1
            and scale.get("minExecutions") == 0 and scale.get("maxExecutions") == 1
            and scale.get("pollingInterval") == 60, "CPU_JOB_SCALE_MISMATCH")
    rules = scale.get("rules")
    require(isinstance(rules, list) and len(rules) == 1, "CPU_JOB_EXTRA_QUEUE_RULE")
    rule = rules[0]
    require(rule.get("name") == "retail-reel-render" and rule.get("type") == "azure-queue"
            and rule.get("metadata") == {"accountName": STORAGE,
                "queueName": "retail-reel-render", "queueLength": "1"}
            and rule.get("auth") == [{"triggerParameter": "connection",
                                    "secretRef": "retail-storage"}],
            "CPU_JOB_QUEUE_RULE_MISMATCH")
    secrets = unique_named(config.get("secrets"))
    require(set(secrets) == {"retail-storage", "retail-supabase-service", "retail-ghcr-pull"},
            "CPU_JOB_SECRET_REFERENCES_MISMATCH")
    registries=[{k:v for k,v in r.items() if v not in (None,"")} if isinstance(r,dict) else r
                for r in (config.get("registries") or [])]
    require(registries==[{"server":"ghcr.io","username":"saifsiddiqui59",
            "passwordSecretRef":"retail-ghcr-pull"}], "CPU_JOB_PRIVATE_GHCR_REGISTRY_REQUIRED")
    identity=resource.get("identity") or {}
    require(identity.get("type") in (None,"None") and not identity.get("userAssignedIdentities"),
            "CPU_JOB_UNEXPECTED_IDENTITY")
    template = props["template"]
    require(not template.get("initContainers"), "CPU_JOB_UNEXPECTED_INIT_CONTAINER")
    containers = unique_named(template.get("containers"))
    require(set(containers) == {"retailgrowth-cpu-render"}, "CPU_JOB_CONTAINER_MISMATCH")
    c = containers["retailgrowth-cpu-render"]
    require(isinstance(c.get("image"), str) and
            re.fullmatch(r"ghcr\.io/saifsiddiqui59/retailgrowthai-p0249-cpu-render@sha256:[a-f0-9]{64}", c["image"]),
            "CPU_JOB_IMAGE_NOT_IMMUTABLE")
    require({k: v for k, v in (c.get("resources") or {}).items() if k != "ephemeralStorage"}
            == {"cpu": 1, "memory": "2Gi"},
            "CPU_JOB_RESOURCE_BUDGET_MISMATCH")
    require(not c.get("command") and not c.get("args") and not c.get("volumeMounts"),
            "CPU_JOB_ENTRYPOINT_OR_MOUNT_OVERRIDE")
    env = unique_named(c.get("env"))
    expected = {
        "RETAIL_STORAGE": {"secretRef": "retail-storage"},
        "RETAIL_SUPABASE_SERVICE_ROLE_KEY": {"secretRef": "retail-supabase-service"},
        "RETAIL_SUPABASE_URL": {"value": SUPABASE},
        "RGAI_CPU_RENDER_HOSTING": {"value": "azure-container-apps-job"},
        "RGAI_CPU_RENDER_RG": {"value": RG},
        "RGAI_CPU_RENDER_QUEUE_NAME": {"value": "retail-reel-render"},
        "RGAI_CPU_RENDER_REPLICA_TIMEOUT_SECONDS": {"value": "1380"},
        "RGAI_CPU_RENDER_SINGLE_OWNER_ACTIVATED": {"value": "VERIFIED_FLEX_RENDER_CONSUMER_DISABLED"},
    }
    require(env == {k: {"name": k, **v} for k, v in expected.items()},
            "CPU_JOB_RUNTIME_ENV_MISMATCH")


def run(env, report=print):
    require(env.get("GITHUB_ACTIONS") == "true"
            and env.get("GITHUB_REPOSITORY") == "saifsiddiqui59/RetailGrowthAI"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and env.get("GITHUB_ENVIRONMENT") == "dev"
            and bool(re.fullmatch(r"[0-9a-f]{40}", env.get("GITHUB_SHA", "")))
            and env.get("GITHUB_SHA") == env.get("REVIEWED_MAIN_SHA"), "TASK4_PROTECTED_SCOPE")
    observed = inventory(env)
    # Report independent failures instead of masking the CPU state behind the
    # first missing short worker. No arbitrary raw ARM data is logged.
    failed = False
    for label, check in (
        ("SHORT_AND_LEGACY_FLAGS", lambda: validate_ownership(observed)),
        ("CPU_JOB_CONFIG", lambda: validate_cpu_job(
            arm_get(job_id(env["AZURE_SUBSCRIPTION_ID"])), env["AZURE_SUBSCRIPTION_ID"])),
    ):
        try:
            check()
        except Exception:
            failed = True
            report("P0249_TASK4_" + label + "=FAILED_OR_BLOCKED")
        else:
            report("P0249_TASK4_" + label + "=PASS_CONFIG_ONLY")
    require(not failed, "TASK4_CONFIGURATION_INCOMPLETE")
    # No configuration receipt alone certifies the active image's provenance,
    # credentials equality, in-flight lease drain or actual private MP4.
    report("P0249_TASK4_FULL_ACCEPTANCE=false")


if __name__ == "__main__":
    try:
        run(os.environ, report=lambda line: print(line, flush=True))
    except Exception:
        print("P0249_TASK4_CONFIGURATION=FAILED_OR_BLOCKED", file=sys.stderr)
        raise SystemExit(2) from None
