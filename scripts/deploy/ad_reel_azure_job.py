#!/usr/bin/env python3
"""DEV event-driven Azure Container Apps job for the ad reel worker (stdlib only).

Owner decision 2026-12-05: a pressed "Make my ad reel" must start within about
two minutes (GitHub's scheduled worker fired once in 11 hours). The job runs in
the EXISTING CPU environment ``rgai-dev-p0249-cpu-env``:

* Event trigger, KEDA ``postgresql`` scaler: every 30 s KEDA counts QUEUED ad
  reels; nothing runs (and nothing is billed) while the count is 0;
* one reel per execution, at most 2 executions at once, no retries, hard
  50 minute replica timeout; Consumption profile, 4 vCPU / 8 GiB, no GPU;
* no ingress; secrets only by reference, never printed.

Subcommands:
  body   --env-json E --image I --run R --sha S   prints the ARM PUT body. Secret
         VALUES come from the environment: RETAIL_SUPABASE_SERVICE_ROLE_KEY,
         RETAIL_SUPABASE_DB_URL, RGAI_GHCR_TOKEN, RGAI_FOUNDRY_API_KEY; plus the
         non-secret RGAI_FOUNDRY_ENDPOINT and RGAI_FOUNDRY_DEPLOYMENT.
  verify --job-json J --image I                    checks a GET of the live job.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

JOB = "rgai-dev-ad-reel-worker"
ENV_NAME = "rgai-dev-p0249-cpu-env"
RG = "rg-retailgrowth-dev"
SUPABASE = "https://jeearzffnjbvghwjjjrf.supabase.co"
IMAGE = re.compile(r"ghcr\.io/saifsiddiqui59/retailgrowthai-ad-reel-worker@sha256:[a-f0-9]{64}")
FOUNDRY = re.compile(r"https://[a-z0-9-]+\.(openai\.azure\.com|services\.ai\.azure\.com|cognitiveservices\.azure\.com)/?")
REGISTRY, GHCR_USER = "ghcr.io", "saifsiddiqui59"
CPU, MEMORY = 4.0, "8Gi"
REPLICA_TIMEOUT = 3000
MAX_EXECUTIONS = 2
POLLING = 30
QUERY = "SELECT count(*) FROM retail_private.ad_reels WHERE status = 'QUEUED'"
SECRET_ENV = {
    "supabase-service": "RETAIL_SUPABASE_SERVICE_ROLE_KEY",
    "reel-queue-db": "RETAIL_SUPABASE_DB_URL",
    "ghcr-pull": "RGAI_GHCR_TOKEN",
    "foundry-key": "RGAI_FOUNDRY_API_KEY",
}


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


def keda_connection(url):
    """libpq key=value string for the KEDA postgresql scaler.

    The stored DB URL may hold an un-escaped password (':' or '@' inside it),
    which URL parsers split wrongly. Take the host part after the LAST '@'
    and the user before the FIRST ':' so any password survives, then quote
    every value for libpq. Never printed.
    """
    from urllib.parse import unquote
    m = re.fullmatch(r"postgres(?:ql)?://([^:@/]+):(.*)@([A-Za-z0-9.-]+)(?::([0-9]{2,5}))?/([A-Za-z0-9_]+)(?:\?.*)?",
                     url or "", re.S)
    require(m is not None, "DB_URL_FORM")
    user, password, host, port, db = m.groups()
    if re.search(r"%[0-9A-Fa-f]{2}", password):
        password = unquote(password)
    user = unquote(user)
    require(host.endswith(".supabase.com") or host.endswith(".supabase.co"), "DB_HOST")

    def q(v):
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return " ".join([f"host={q(host)}", f"port={q(port or '5432')}", f"user={q(user)}",
                     f"password={q(password)}", f"dbname={q(db)}", "sslmode=require"])


def body(cae, image, run, sha, env):
    require(IMAGE.fullmatch(image) is not None, "IMAGE_NOT_PINNED")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", run or "") is not None, "RUN_ID")
    require(re.fullmatch(r"[0-9a-f]{40}", sha or "") is not None, "SOURCE_SHA")
    endpoint = env.get("RGAI_FOUNDRY_ENDPOINT", "")
    deployment = env.get("RGAI_FOUNDRY_DEPLOYMENT", "")
    require(FOUNDRY.fullmatch(endpoint) is not None, "FOUNDRY_ENDPOINT")
    require(re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", deployment) is not None, "FOUNDRY_DEPLOYMENT")
    require(re.match(r"postgres(ql)?://", env.get("RETAIL_SUPABASE_DB_URL", "")) is not None, "DB_URL_FORM")
    env_id, location = environment_identity(cae)
    secrets = [{"name": n, "value": _secret(env, v)} for n, v in SECRET_ENV.items()]
    for s_ in secrets:
        if s_["name"] == "reel-queue-db":
            s_["value"] = keda_connection(s_["value"])
    container_env = [
        {"name": "RGAI_SUPABASE_URL", "value": SUPABASE},
        {"name": "RGAI_SUPABASE_SERVICE_KEY", "secretRef": "supabase-service"},
        {"name": "RGAI_FOUNDRY_ENDPOINT", "value": endpoint},
        {"name": "RGAI_FOUNDRY_DEPLOYMENT", "value": deployment},
        {"name": "RGAI_FOUNDRY_API_KEY", "secretRef": "foundry-key"},
        {"name": "RGAI_AD_REEL_RELEASE_RUN_ID", "value": run},
    ]
    return {
        "location": location,
        "tags": {"app": "RetailGrowthAI", "environment": "dev", "feature": "ad-reel-worker",
                 "sourceSha": sha, "releaseRun": run},
        "properties": {
            "environmentId": env_id,
            "workloadProfileName": "Consumption",
            "configuration": {
                "triggerType": "Event",
                "replicaTimeout": REPLICA_TIMEOUT,
                "replicaRetryLimit": 0,
                "eventTriggerConfig": {
                    "parallelism": 1,
                    "replicaCompletionCount": 1,
                    "scale": {
                        "minExecutions": 0, "maxExecutions": MAX_EXECUTIONS, "pollingInterval": POLLING,
                        "rules": [{
                            "name": "queued-ad-reels", "type": "postgresql",
                            "metadata": {"query": QUERY, "targetQueryValue": "1",
                                         "activationTargetQueryValue": "0"},
                            "auth": [{"secretRef": "reel-queue-db", "triggerParameter": "connection"}],
                        }],
                    },
                },
                "secrets": secrets,
                "registries": [{"server": REGISTRY, "username": GHCR_USER, "passwordSecretRef": "ghcr-pull"}],
            },
            "template": {
                "containers": [{"name": "ad-reel-worker", "image": image,
                                "resources": {"cpu": CPU, "memory": MEMORY}, "env": container_env}],
            },
        },
    }


def verify(job, image):
    problems = []
    props = job.get("properties") or {}
    cfg = props.get("configuration") or {}
    ev = cfg.get("eventTriggerConfig") or {}
    scale = ev.get("scale") or {}
    containers = (props.get("template") or {}).get("containers") or []
    if job.get("name") != JOB:
        problems.append("name")
    if props.get("provisioningState") != "Succeeded":
        problems.append("provisioning")
    if not str(props.get("environmentId", "")).lower().endswith("/managedenvironments/" + ENV_NAME):
        problems.append("environment")
    if props.get("workloadProfileName") != "Consumption":
        problems.append("workload_profile")
    if cfg.get("triggerType") != "Event":
        problems.append("trigger")
    if cfg.get("replicaRetryLimit") != 0 or not 0 < int(cfg.get("replicaTimeout") or 0) <= REPLICA_TIMEOUT:
        problems.append("limits")
    if scale.get("maxExecutions") != MAX_EXECUTIONS or scale.get("minExecutions") != 0:
        problems.append("executions")
    rules = scale.get("rules") or []
    if len(rules) != 1 or rules[0].get("type") != "postgresql" or (rules[0].get("metadata") or {}).get("query") != QUERY:
        problems.append("scale_rule")
    if len(containers) != 1 or containers[0].get("image") != image:
        problems.append("image")
    else:
        res = containers[0].get("resources") or {}
        if float(res.get("cpu") or 0) != CPU:
            problems.append("cpu")
        names = {e.get("name"): e for e in containers[0].get("env") or []}
        for k in ("RGAI_SUPABASE_SERVICE_KEY", "RGAI_FOUNDRY_API_KEY"):
            if "value" in (names.get(k) or {"value": None}):
                problems.append("secret_not_by_reference " + k)
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("body")
    b.add_argument("--env-json", required=True)
    b.add_argument("--image", required=True)
    b.add_argument("--run", required=True)
    b.add_argument("--sha", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--job-json", required=True)
    v.add_argument("--image", required=True)
    a = parser.parse_args(argv)
    if a.cmd == "body":
        with open(a.env_json, encoding="utf-8") as f:
            cae = json.load(f)
        json.dump(body(cae, a.image, a.run, a.sha, os.environ), sys.stdout)
        return 0
    with open(a.job_json, encoding="utf-8") as f:
        problems = verify(json.load(f), a.image)
    if problems:
        print("AD_REEL_AZURE_JOB=UNVERIFIED " + ",".join(problems))
        return 1
    print("AD_REEL_AZURE_JOB=VERIFIED event-driven, max %d executions, %s vCPU" % (MAX_EXECUTIONS, CPU))
    return 0


if __name__ == "__main__":
    sys.exit(main())
