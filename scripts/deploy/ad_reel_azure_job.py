#!/usr/bin/env python3
"""DEV Azure Container Apps jobs for the ad reel worker (stdlib only).

Owner decisions: 2026-12-05 a pressed "Make my ad reel" must start within
about two minutes; 2026-12-06 use a 2-minute timer (the KEDA postgresql
trigger never fired). Both jobs run in the EXISTING CPU environment
``rgai-dev-p0249-cpu-env`` (Consumption profile, no GPU, no ingress):

* ``rgai-dev-ad-reel-tick``: Schedule trigger every 2 minutes, 0.25 vCPU /
  0.5 GiB, same image, runs ``ad_reel_wake.py tick``: counts QUEUED reels and
  puts one wake message per reel on the storage queue ``retail-ad-reel``;
* ``rgai-dev-ad-reel-worker``: Event trigger, KEDA ``azure-queue`` scaler on
  that queue (the same trigger type the CPU render worker uses), 4 vCPU /
  8 GiB, one reel per execution, at most 2 at once, no retries, 50 min cap.

Subcommands:
  body   --kind worker|tick --env-json E --image I --run R --sha S
         prints the ARM PUT body. Secret VALUES come from the environment:
         RETAIL_SUPABASE_SERVICE_ROLE_KEY, RGAI_GHCR_TOKEN, RGAI_FOUNDRY_API_KEY
         (worker), RETAIL_STORAGE (worker, KEDA only), RGAI_AD_REEL_QUEUE_SAS;
         plus non-secret RGAI_FOUNDRY_ENDPOINT, RGAI_FOUNDRY_DEPLOYMENT,
         RGAI_AD_REEL_QUEUE_URL.
  verify --kind worker|tick --job-json J --image I   checks a GET of the live job.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

JOB = "rgai-dev-ad-reel-worker"
TICK_JOB = "rgai-dev-ad-reel-tick"
QUEUE_NAME = "retail-ad-reel"
QUEUE_URL = re.compile(r"https://([a-z0-9]{3,24})\.queue\.core\.windows\.net/" + QUEUE_NAME)
CRON = "*/2 * * * *"
TICK_CPU, TICK_MEMORY, TICK_TIMEOUT = 0.25, "0.5Gi", 120
ENV_NAME = "rgai-dev-p0249-cpu-env"
RG = "rg-retailgrowth-dev"
SUPABASE = "https://jeearzffnjbvghwjjjrf.supabase.co"
IMAGE = re.compile(r"ghcr\.io/saifsiddiqui59/retailgrowthai-ad-reel-worker@sha256:[a-f0-9]{64}")
FOUNDRY = re.compile(r"https://[a-z0-9-]+\.(openai\.azure\.com|services\.ai\.azure\.com|cognitiveservices\.azure\.com)/?")
REGISTRY, GHCR_USER = "ghcr.io", "saifsiddiqui59"
CPU, MEMORY = 4.0, "8Gi"
# A 15-minute reel takes ~2-2.5 h on 4 vCPU (30 parts: voice + render); the
# hard stop is 4 h (worst case ~INR 160 at INR 41/hour).
REPLICA_TIMEOUT = 14400
MAX_EXECUTIONS = 2
POLLING = 30
SECRET_ENV = {
    "supabase-service": "RETAIL_SUPABASE_SERVICE_ROLE_KEY",
    "ghcr-pull": "RGAI_GHCR_TOKEN",
    "queue-sas": "RGAI_AD_REEL_QUEUE_SAS",
    "foundry-key": "RGAI_FOUNDRY_API_KEY",
    "retail-storage": "RETAIL_STORAGE",
}
TICK_SECRETS = ("supabase-service", "ghcr-pull", "queue-sas")
# Optional: lets the timer start the guarded GPU workflow for AI motion shots.
DISPATCH_SECRET, DISPATCH_ENV = "actions-dispatch", "RGAI_ACTIONS_DISPATCH_TOKEN"
# Optional: create/write-only SAS of the private reels container in Azure Blob
# (reels over 1 minute). Without it a long reel fails and is refunded.
REELS_SECRET, REELS_ENV = "reels-sas-url", "RGAI_REELS_SAS_URL"
REELS_URL = re.compile(r"https://[a-z0-9]{3,24}\.blob\.core\.windows\.net/[a-z0-9-]{3,63}\?.+")
INSIGHTS_SECRET, INSIGHTS_ENV = "appinsights", "APPLICATIONINSIGHTS_CONNECTION_STRING"
INSIGHTS = re.compile(r"InstrumentationKey=[0-9a-f-]{36};.*IngestionEndpoint=https://[a-z0-9.-]+\.applicationinsights\.azure\.com/?(;.*)?",
                      re.IGNORECASE)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _secret(env, name):
    value = env.get(name, "")
    require(isinstance(value, str) and 8 <= len(value) <= 8192
            and "\n" not in value and "\r" not in value, "SECRET_MISSING " + name)
    return value


def environment_identity(cae):
    rid = str(cae.get("id", ""))
    require(cae.get("name") == ENV_NAME
            and re.fullmatch(r"/subscriptions/[0-9a-f-]{36}/resourceGroups/" + RG
                             + r"/providers/Microsoft\.App/managedEnvironments/" + ENV_NAME,
                             rid, re.I) is not None, "CPU_ENV_IDENTITY")
    profiles = (cae.get("properties") or {}).get("workloadProfiles") or []
    require(any(p.get("name") == "Consumption" for p in profiles), "CPU_ENV_NO_CONSUMPTION")
    return rid, cae.get("location")


def queue_account(env):
    m = QUEUE_URL.fullmatch((env.get("RGAI_AD_REEL_QUEUE_URL") or "").rstrip("/"))
    require(m is not None, "QUEUE_URL")
    return m.group(1)


def _common(cae, image, run, sha, env):
    require(IMAGE.fullmatch(image) is not None, "IMAGE_NOT_PINNED")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", run or "") is not None, "RUN_ID")
    require(re.fullmatch(r"[0-9a-f]{40}", sha or "") is not None, "SOURCE_SHA")
    require("sig=" in env.get("RGAI_AD_REEL_QUEUE_SAS", ""), "QUEUE_SAS_FORM")
    queue_account(env)
    return environment_identity(cae)


def _shell(location, env_id, sha, run, feature, configuration, container):
    return {
        "location": location,
        "tags": {"app": "RetailGrowthAI", "environment": "dev", "feature": feature,
                 "sourceSha": sha, "releaseRun": run},
        "properties": {"environmentId": env_id, "workloadProfileName": "Consumption",
                       "configuration": configuration, "template": {"containers": [container]}},
    }


def body(cae, image, run, sha, env):
    """The 4 vCPU worker, started by KEDA when a wake message waits."""
    env_id, location = _common(cae, image, run, sha, env)
    endpoint = env.get("RGAI_FOUNDRY_ENDPOINT", "")
    deployment = env.get("RGAI_FOUNDRY_DEPLOYMENT", "")
    require(FOUNDRY.fullmatch(endpoint) is not None, "FOUNDRY_ENDPOINT")
    require(re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", deployment) is not None, "FOUNDRY_DEPLOYMENT")
    require(re.search(r"AccountName=" + queue_account(env) + r"(;|$)", env.get("RETAIL_STORAGE", "")) is not None,
            "STORAGE_ACCOUNT_MISMATCH")
    secrets = [{"name": n, "value": _secret(env, v)} for n, v in SECRET_ENV.items()]
    container_env = [
        {"name": "RGAI_SUPABASE_URL", "value": SUPABASE},
        {"name": "RGAI_SUPABASE_SERVICE_KEY", "secretRef": "supabase-service"},
        {"name": "RGAI_FOUNDRY_ENDPOINT", "value": endpoint},
        {"name": "RGAI_FOUNDRY_DEPLOYMENT", "value": deployment},
        {"name": "RGAI_FOUNDRY_API_KEY", "secretRef": "foundry-key"},
        {"name": "RGAI_AD_REEL_QUEUE_URL", "value": env["RGAI_AD_REEL_QUEUE_URL"].rstrip("/")},
        {"name": "RGAI_AD_REEL_QUEUE_SAS", "secretRef": "queue-sas"},
        {"name": "RGAI_AD_REEL_RELEASE_RUN_ID", "value": run},
    ]
    director = env.get("RGAI_DIRECTOR_DEPLOYMENT", "")
    if director:  # stronger reel director on the same account; base deployment stays the fallback
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", director) is not None, "DIRECTOR_DEPLOYMENT")
        container_env.append({"name": "RGAI_DIRECTOR_DEPLOYMENT", "value": director})
        per_call = env.get("RGAI_LLM_INR_PER_CALL", "")
        if per_call:
            require(re.fullmatch(r"\d{1,2}(\.\d{1,3})?", per_call) is not None, "LLM_INR_PER_CALL")
            container_env.append({"name": "RGAI_LLM_INR_PER_CALL", "value": per_call})
    story_plan = env.get("RGAI_STORY_PLAN_DEPLOYMENT", "")
    if story_plan:  # stronger model for Long video story plots and review; the writer model is the fallback
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", story_plan) is not None, "STORY_PLAN_DEPLOYMENT")
        container_env.append({"name": "RGAI_STORY_PLAN_DEPLOYMENT", "value": story_plan})
    if env.get(INSIGHTS_ENV):  # worker status lines to the capped App Insights (no story text)
        require(INSIGHTS.fullmatch(env[INSIGHTS_ENV]) is not None, "APPINSIGHTS_CONNECTION")
        secrets.append({"name": INSIGHTS_SECRET, "value": _secret(env, INSIGHTS_ENV)})
        container_env.append({"name": INSIGHTS_ENV, "secretRef": INSIGHTS_SECRET})
    if env.get(REELS_ENV):
        require(REELS_URL.fullmatch(env[REELS_ENV]) is not None, "REELS_SAS_URL")
        secrets.append({"name": REELS_SECRET, "value": _secret(env, REELS_ENV)})
        container_env.append({"name": REELS_ENV, "secretRef": REELS_SECRET})
    configuration = {
        "triggerType": "Event",
        "replicaTimeout": REPLICA_TIMEOUT,
        "replicaRetryLimit": 0,
        "eventTriggerConfig": {
            "parallelism": 1,
            "replicaCompletionCount": 1,
            "scale": {
                "minExecutions": 0, "maxExecutions": MAX_EXECUTIONS, "pollingInterval": POLLING,
                "rules": [{
                    "name": "ad-reel-wake", "type": "azure-queue",
                    "metadata": {"accountName": queue_account(env), "queueName": QUEUE_NAME, "queueLength": "1"},
                    "auth": [{"secretRef": "retail-storage", "triggerParameter": "connection"}],
                }],
            },
        },
        "secrets": secrets,
        "registries": [{"server": REGISTRY, "username": GHCR_USER, "passwordSecretRef": "ghcr-pull"}],
    }
    container = {"name": "ad-reel-worker", "image": image,
                 "resources": {"cpu": CPU, "memory": MEMORY}, "env": container_env}
    return _shell(location, env_id, sha, run, "ad-reel-worker", configuration, container)


def tick_body(cae, image, run, sha, env):
    """The 0.25 vCPU timer: every 2 minutes, wake the worker if a reel waits."""
    env_id, location = _common(cae, image, run, sha, env)
    secrets = [{"name": n, "value": _secret(env, SECRET_ENV[n])} for n in TICK_SECRETS]
    tick_env = [{"name": "RGAI_SUPABASE_URL", "value": SUPABASE},
                {"name": "RGAI_SUPABASE_SERVICE_KEY", "secretRef": "supabase-service"},
                {"name": "RGAI_AD_REEL_QUEUE_URL", "value": env["RGAI_AD_REEL_QUEUE_URL"].rstrip("/")},
                {"name": "RGAI_AD_REEL_QUEUE_SAS", "secretRef": "queue-sas"}]
    if env.get(DISPATCH_ENV):
        secrets.append({"name": DISPATCH_SECRET, "value": _secret(env, DISPATCH_ENV)})
        tick_env.append({"name": DISPATCH_ENV, "secretRef": DISPATCH_SECRET})
    configuration = {
        "triggerType": "Schedule",
        "replicaTimeout": TICK_TIMEOUT,
        "replicaRetryLimit": 0,
        "scheduleTriggerConfig": {"cronExpression": CRON, "parallelism": 1, "replicaCompletionCount": 1},
        "secrets": secrets,
        "registries": [{"server": REGISTRY, "username": GHCR_USER, "passwordSecretRef": "ghcr-pull"}],
    }
    container = {
        "name": "ad-reel-tick", "image": image,
        "command": ["python", "/opt/rgai/scripts/ops/ad_reel_wake.py"], "args": ["tick"],
        "resources": {"cpu": TICK_CPU, "memory": TICK_MEMORY},
        "env": tick_env,
    }
    return _shell(location, env_id, sha, run, "ad-reel-tick", configuration, container)


def _secrets_by_reference(container, problems):
    for e in container.get("env") or []:
        if e.get("name", "").endswith(("_KEY", "_SAS", "_TOKEN", "_CONNECTION_STRING")) and "value" in e:
            problems.append("secret_not_by_reference " + e["name"])


def verify(job, image, kind="worker"):
    problems = []
    props = job.get("properties") or {}
    cfg = props.get("configuration") or {}
    containers = (props.get("template") or {}).get("containers") or []
    if job.get("name") != (JOB if kind == "worker" else TICK_JOB):
        problems.append("name")
    if props.get("provisioningState") != "Succeeded":
        problems.append("provisioning")
    if not str(props.get("environmentId", "")).lower().endswith("/managedenvironments/" + ENV_NAME):
        problems.append("environment")
    if props.get("workloadProfileName") != "Consumption":
        problems.append("workload_profile")
    timeout = REPLICA_TIMEOUT if kind == "worker" else TICK_TIMEOUT
    if cfg.get("replicaRetryLimit") != 0 or not 0 < int(cfg.get("replicaTimeout") or 0) <= timeout:
        problems.append("limits")
    if len(containers) != 1 or containers[0].get("image") != image:
        problems.append("image")
        return problems
    res = containers[0].get("resources") or {}
    _secrets_by_reference(containers[0], problems)
    if kind == "worker":
        scale = (cfg.get("eventTriggerConfig") or {}).get("scale") or {}
        rules = scale.get("rules") or []
        if cfg.get("triggerType") != "Event":
            problems.append("trigger")
        if scale.get("maxExecutions") != MAX_EXECUTIONS or scale.get("minExecutions") != 0:
            problems.append("executions")
        if (len(rules) != 1 or rules[0].get("type") != "azure-queue"
                or (rules[0].get("metadata") or {}).get("queueName") != QUEUE_NAME):
            problems.append("scale_rule")
        if float(res.get("cpu") or 0) != CPU:
            problems.append("cpu")
    else:
        if cfg.get("triggerType") != "Schedule":
            problems.append("trigger")
        if (cfg.get("scheduleTriggerConfig") or {}).get("cronExpression") != CRON:
            problems.append("schedule")
        if float(res.get("cpu") or 0) != TICK_CPU:
            problems.append("cpu")
        if containers[0].get("args") != ["tick"]:
            problems.append("command")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("body")
    b.add_argument("--kind", choices=("worker", "tick"), required=True)
    b.add_argument("--env-json", required=True)
    b.add_argument("--image", required=True)
    b.add_argument("--run", required=True)
    b.add_argument("--sha", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--kind", choices=("worker", "tick"), required=True)
    v.add_argument("--job-json", required=True)
    v.add_argument("--image", required=True)
    a = parser.parse_args(argv)
    if a.cmd == "body":
        with open(a.env_json, encoding="utf-8") as f:
            cae = json.load(f)
        make = body if a.kind == "worker" else tick_body
        json.dump(make(cae, a.image, a.run, a.sha, os.environ), sys.stdout)
        return 0
    with open(a.job_json, encoding="utf-8") as f:
        problems = verify(json.load(f), a.image, a.kind)
    if problems:
        print("AD_REEL_AZURE_JOB=UNVERIFIED %s %s" % (a.kind, ",".join(problems)))
        return 1
    if a.kind == "worker":
        print("AD_REEL_AZURE_JOB=VERIFIED worker: queue-woken, max %d executions, %s vCPU" % (MAX_EXECUTIONS, CPU))
    else:
        print("AD_REEL_AZURE_JOB=VERIFIED tick: every 2 minutes, %s vCPU" % TICK_CPU)
    return 0


if __name__ == "__main__":
    sys.exit(main())
