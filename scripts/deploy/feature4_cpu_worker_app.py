#!/usr/bin/env python3
"""DEV scale-to-zero Container App for the F4 CPU worker image (stdlib only).

The F4 OCI image is an Azure Functions host with queue triggers. It runs as one
Container App in the existing CPU environment ``rgai-dev-p0249-cpu-env``:

* Consumption workload profile, no ingress, at most ONE replica;
* KEDA azure-queue rules wake it from zero for the F4 render queue, its poison
  queue and the F7 edit queue (the always-ready Y1 app owns dispatch);
* ``cooldownPeriod`` 1500 s > the 20 minute Functions timeout, because the
  KEDA queue scaler can count an in-flight (invisible) message as zero;
* secrets only by reference, never printed; CPU only, no GPU profile.

Subcommands:
  body   --env-json E --image I --run R --sha S [--min 0|1] [--app-insights]
         prints the ARM PUT body; secret VALUES are read from the environment
         (RETAIL_STORAGE, RETAIL_SUPABASE_SERVICE_ROLE_KEY, RGAI_GHCR_TOKEN,
         APPLICATIONINSIGHTS_CONNECTION_STRING).
  verify --app-json A --image I [--min 0|1]   checks a GET of the live app.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

APP = "rgai-dev-f4-cpu-worker"
ENV_NAME = "rgai-dev-p0249-cpu-env"
RG = "rg-retailgrowth-dev"
SUPABASE = "https://jeearzffnjbvghwjjjrf.supabase.co"
IMAGE = re.compile(r"ghcr\.io/saifsiddiqui59/retailgrowthai-f4-cpu-worker@sha256:[a-f0-9]{64}")
REGISTRY = "ghcr.io"
GHCR_USER = "saifsiddiqui59"
QUEUES = ("retail-feature4-cpu-render", "retail-feature4-cpu-render-poison",
          "retail-feature7-edit-render",
          # F7 speech-to-text producer (its trigger stays OFF until that PR
          # sets RETAIL_FEATURE7_REVIEW_PRODUCER_ENABLED); empty queue = no wake.
          "retail-feature7-review-produce")
COOLDOWN = 1500
CPU, MEMORY = 2.0, "4Gi"
WORKER_FLAGS = {
    "RETAIL_FEATURE4_CPU_WORKER_ENABLED": "true",
    "RETAIL_FEATURE7_EDIT_WORKER_ENABLED": "true",
    "RETAIL_FEATURE7_REVIEW_PRODUCER_ENABLED": "true",
    # Scale to zero: the Y1 recover_stale_jobs timer owns dispatch.
    "RETAIL_FEATURE4_CPU_WORKER_DISPATCH_TIMER": "false",
}
# Y1 settings that switch the F3 poster v2, F4 video studio and F7 editing
# paths on (the website release follows these automatically).
Y1_ON = {
    "RETAIL_FEATURE3_V2_ENABLED": "true",
    "RETAIL_FEATURE4_PLAN_REVIEW_ENABLED": "true",
    "RETAIL_FEATURE4_PLAN_ISSUE_ENABLED": "true",
    "RETAIL_FEATURE4_CPU_WORKER_ENABLED": "true",
    "RETAIL_FEATURE4_CPU_RENDER_ENABLED": "true",
    "RETAIL_FEATURE4_CPU_DISPATCH_ENABLED": "true",
    "RETAIL_FEATURE7_EDIT_DISPATCH_ENABLED": "true",
    "RETAIL_FEATURE7_REVIEW_DISPATCH_ENABLED": "true",
}
# Disable switches off what queues work for the worker; F3 v2 has no worker.
Y1_OFF = {k: "false" for k in Y1_ON if k != "RETAIL_FEATURE3_V2_ENABLED"}
SECRET_ENV = {
    "retail-storage": "RETAIL_STORAGE",
    "retail-supabase-service": "RETAIL_SUPABASE_SERVICE_ROLE_KEY",
    "retail-ghcr-pull": "RGAI_GHCR_TOKEN",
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
    """Exact existing DEV CPU environment; returns (id, location)."""
    rid = str(cae.get("id", ""))
    require(cae.get("name") == ENV_NAME
            and re.fullmatch(r"/subscriptions/[0-9a-f-]{36}/resourceGroups/" + RG
                             + r"/providers/Microsoft\.App/managedEnvironments/" + ENV_NAME,
                             rid, re.I) is not None, "CPU_ENV_IDENTITY")
    profiles = (cae.get("properties") or {}).get("workloadProfiles") or []
    require(any(p.get("name") == "Consumption" for p in profiles), "CPU_ENV_NO_CONSUMPTION")
    return rid, cae.get("location")


def body(cae, image, run, sha, env, *, min_replicas=0, app_insights=False):
    require(IMAGE.fullmatch(image) is not None, "IMAGE_NOT_PINNED")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", run or "") is not None, "RUN_ID")
    require(re.fullmatch(r"[0-9a-f]{40}", sha or "") is not None, "SOURCE_SHA")
    require(min_replicas in (0, 1), "MIN_REPLICAS")
    env_id, location = environment_identity(cae)
    secrets = [{"name": n, "value": _secret(env, v)} for n, v in SECRET_ENV.items()]
    container_env = [
        {"name": "AzureWebJobsStorage", "secretRef": "retail-storage"},
        {"name": "RETAIL_STORAGE", "secretRef": "retail-storage"},
        {"name": "RETAIL_SUPABASE_SERVICE_ROLE_KEY", "secretRef": "retail-supabase-service"},
        {"name": "RETAIL_SUPABASE_URL", "value": SUPABASE},
        {"name": "AzureWebJobsSecretStorageType", "value": "files"},
        # The Functions base image turns console logging OFF; the release
        # proves the indexed triggers from the host log, and the Container
        # Apps log stream is the only view of a scale-to-zero replica.
        {"name": "AzureFunctionsJobHost__Logging__Console__IsEnabled", "value": "true"},
        {"name": "RGAI_F4_WORKER_RELEASE_RUN_ID", "value": run},
        *({"name": k, "value": v} for k, v in WORKER_FLAGS.items()),
    ]
    if app_insights:
        secrets.append({"name": "app-insights",
                        "value": _secret(env, "APPLICATIONINSIGHTS_CONNECTION_STRING")})
        container_env.append({"name": "APPLICATIONINSIGHTS_CONNECTION_STRING",
                              "secretRef": "app-insights"})
    rules = [{"name": q, "azureQueue": {
        "queueName": q, "queueLength": 1,
        "auth": [{"secretRef": "retail-storage", "triggerParameter": "connection"}]}}
        for q in QUEUES]
    return {
        "location": location,
        "tags": {"app": "RetailGrowthAI", "environment": "dev", "feature": "f4-cpu-worker",
                 "sourceSha": sha, "releaseRun": run},
        "properties": {
            "environmentId": env_id,
            "workloadProfileName": "Consumption",
            "configuration": {
                "activeRevisionsMode": "Single",
                "secrets": secrets,
                "registries": [{"server": REGISTRY, "username": GHCR_USER,
                                "passwordSecretRef": "retail-ghcr-pull"}],
            },
            "template": {
                "containers": [{"name": "f4-cpu-worker", "image": image,
                                "resources": {"cpu": CPU, "memory": MEMORY},
                                "env": container_env}],
                "scale": {"minReplicas": min_replicas, "maxReplicas": 1,
                          "cooldownPeriod": COOLDOWN, "pollingInterval": 30,
                          "rules": rules},
            },
        },
    }


def verify(app, image, *, min_replicas=0):
    """Return a short list of problems with the live app (empty = verified)."""
    problems = []
    props = app.get("properties") or {}
    cfg = props.get("configuration") or {}
    tpl = props.get("template") or {}
    scale = tpl.get("scale") or {}
    containers = tpl.get("containers") or []
    if app.get("name") != APP:
        problems.append("name")
    if props.get("provisioningState") != "Succeeded":
        problems.append("provisioning")
    if not str(props.get("environmentId", "")).lower().endswith("/managedenvironments/" + ENV_NAME):
        problems.append("environment")
    if props.get("workloadProfileName") != "Consumption":
        problems.append("workload_profile")
    if cfg.get("ingress"):
        problems.append("ingress_must_be_absent")
    if len(containers) != 1 or containers[0].get("image") != image:
        problems.append("image")
    else:
        names = {e.get("name"): e for e in containers[0].get("env") or []}
        for k, v in WORKER_FLAGS.items():
            if (names.get(k) or {}).get("value") != v:
                problems.append("flag " + k)
        for k in ("RETAIL_STORAGE", "RETAIL_SUPABASE_SERVICE_ROLE_KEY", "AzureWebJobsStorage"):
            if "value" in (names.get(k) or {"value": None}):
                problems.append("secret_not_by_reference " + k)
    if (scale.get("minReplicas"), scale.get("maxReplicas")) != (min_replicas, 1):
        problems.append("replicas")
    if scale.get("cooldownPeriod") != COOLDOWN:
        problems.append("cooldown")
    queues = sorted(((r.get("azureQueue") or {}).get("queueName") for r in scale.get("rules") or []),
                    key=str)
    if queues != sorted(QUEUES):
        problems.append("scale_rules")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("body")
    b.add_argument("--env-json", required=True)
    b.add_argument("--image", required=True)
    b.add_argument("--run", required=True)
    b.add_argument("--sha", required=True)
    b.add_argument("--min", type=int, default=0)
    b.add_argument("--app-insights", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--app-json", required=True)
    v.add_argument("--image", required=True)
    v.add_argument("--min", type=int, default=0)
    a = parser.parse_args(argv)
    if a.cmd == "body":
        with open(a.env_json, encoding="utf-8") as f:
            cae = json.load(f)
        json.dump(body(cae, a.image, a.run, a.sha, os.environ, min_replicas=a.min,
                       app_insights=a.app_insights), sys.stdout)
        return 0
    with open(a.app_json, encoding="utf-8") as f:
        problems = verify(json.load(f), a.image, min_replicas=a.min)
    if problems:
        print("F4_CPU_WORKER_APP=UNVERIFIED " + ",".join(problems))
        return 1
    print("F4_CPU_WORKER_APP=VERIFIED min=%d max=1" % a.min)
    return 0


if __name__ == "__main__":
    sys.exit(main())
