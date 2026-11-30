#!/usr/bin/env python3
"""Protected DEV read-only worker ownership inventory; never a handoff approval."""
import json
import os
import re
import subprocess
import sys
from inspect_azure_connections_readonly import (
    read_azure, safe_setting_map, function_names, site_read_args, exact_site_state,
)
from retirement_gate import RG, FLEX, Y1, ALL_HTTP_FUNCTIONS, QUEUE_FUNCTIONS, TIMER_FUNCTIONS

WORKERS = QUEUE_FUNCTIONS | TIMER_FUNCTIONS | {"render_campaign_reel"}

STORAGE = "rgaid4e5ddbdf0d21d96"
PLANNING_QUEUES = ("retail-campaign-planning", "retail-campaign-planning-poison")
MIGRATION_QUEUES = ("retail-reel-render", "retail-reel-render-poison", "retail-poster-render")
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

def exact_storage_connection(value):
    # Examine only in the protected runner. Never print a connection string.
    # Do not fall back to another storage account or infer an identity setup.
    if not isinstance(value, str) or not value or len(value) > 8192:
        return False
    fields = {}
    for part in value.rstrip(";").split(";"):
        key, sep, val = part.partition("=")
        key = key.lower()
        if not sep or not val or key in fields:
            return False
        fields[key] = val
    return (
        fields.get("accountname") == STORAGE
        and fields.get("defaultendpointsprotocol") == "https"
        and fields.get("endpointsuffix") == "core.windows.net"
        and bool(fields.get("accountkey"))
        and fields.get("queueendpoint", "https://" + STORAGE + ".queue.core.windows.net")
            in ("https://" + STORAGE + ".queue.core.windows.net",
                "https://" + STORAGE + ".queue.core.windows.net/")
        and "usedevelopmentstorage" not in fields
        and "sharedaccesssignature" not in fields
    )

def planner_flag(settings, name):
    values = [v for k, v in settings.items() if k.lower() == name.lower()]
    return values == ["true"]

def queue_resource_id(subscription, queue):
    if not isinstance(subscription, str) or not UUID.fullmatch(subscription) or queue not in (*PLANNING_QUEUES, *MIGRATION_QUEUES):
        raise RuntimeError("PLANNER_QUEUE_SCOPE_INVALID")
    return ("/subscriptions/" + subscription + "/resourceGroups/" + RG
            + "/providers/Microsoft.Storage/storageAccounts/" + STORAGE
            + "/queueServices/default/queues/" + queue)

def exact_queue_count(response, subscription, queue):
    expected = queue_resource_id(subscription, queue)
    if (not isinstance(response, dict) or not isinstance(response.get("id"), str)
            or response["id"].lower() != expected.lower()
            or response.get("name") != queue
            or not isinstance(response.get("properties"), dict)):
        raise RuntimeError("PLANNER_QUEUE_IDENTITY_UNVERIFIED")
    count = response["properties"].get("approximateMessageCount")
    if type(count) is not int or not 0 <= count <= 2147483647:
        raise RuntimeError("PLANNER_QUEUE_COUNT_UNVERIFIED")
    return count

def read_queue_metadata(subscription, queue, runner=subprocess.run):
    # Documented ARM GET only. No account keys, token/SAS arguments, message
    # peeks, visibility changes, deletion or fallback to a data-plane write.
    resource = queue_resource_id(subscription, queue)
    url = "https://management.azure.com" + resource + "?api-version=2025-08-01"
    try:
        result = runner(("az", "rest", "--method", "get", "--url", url, "--output", "json"),
                        text=True, capture_output=True, check=False, timeout=35)
        if result.returncode or len(result.stdout) > 100_000:
            raise RuntimeError("PLANNER_QUEUE_METADATA_UNAVAILABLE")
        return exact_queue_count(json.loads(result.stdout), subscription, queue)
    except Exception:
        raise RuntimeError("PLANNER_QUEUE_METADATA_UNAVAILABLE") from None

def planner_queue_inventory(subscription, flex_settings, y1_settings, reader=read_queue_metadata):
    old = flex_settings.get("RETAIL_STORAGE")
    new = y1_settings.get("RETAIL_STORAGE")
    exact = exact_storage_connection(old) and old == new
    counts = {}
    for queue in PLANNING_QUEUES:
        if not exact:
            counts[queue] = "UNVERIFIED_STORAGE_SCOPE"
            continue
        try:
            count = reader(subscription, queue)
            if type(count) is not int or not 0 <= count <= 2147483647:
                raise RuntimeError("INVALID_COUNT")
            counts[queue] = count
        except Exception:
            counts[queue] = "UNVERIFIED_METADATA"
    return {
        "shared_exact_planning_storage": exact,
        "planning_queue_approximate_counts": counts,
        "planning_queues_zero_snapshot": all(type(v) is int and v == 0 for v in counts.values()),
        "flex_retained_planner_flags_set": all(planner_flag(flex_settings, k) for k in (
            "RETAIL_ENABLE_MOCK_CAMPAIGNS", "RETAIL_ENABLE_DEV_RETAINED_FIXTURE_PLANNER")),
        "y1_retained_planner_flags_set": all(planner_flag(y1_settings, k) for k in (
            "RETAIL_ENABLE_MOCK_CAMPAIGNS", "RETAIL_ENABLE_DEV_RETAINED_FIXTURE_PLANNER")),
        "y1_fixture_only_planner_flags_set": (
            y1_settings.get("RETAIL_ENABLE_MOCK_CAMPAIGNS", "false") == "false"
            and planner_flag(y1_settings, "RETAIL_ENABLE_DEV_RETAINED_FIXTURE_PLANNER")),
        # A zero queue snapshot does NOT prove producer pause, old listener
        # drain, current package identity, or exclusive ownership.
        "planner_activation_authorized": False,
    }


def classify(names, settings, worker):
    # Registration metadata and disable flags are separate evidence. A flag
    # alone never proves a running listener has drained or stopped.
    key = "AzureWebJobs." + worker + ".Disabled"
    matching = [v for k, v in settings.items() if k.lower() == key.lower()]
    if len(matching) > 1:
        return "AMBIGUOUS"
    if matching and matching[0].lower() not in ("true", "false", "1", "0"):
        return "INVALID_FLAG"
    if worker not in names:
        return "NOT_INDEXED"
    if matching and matching[0].lower() in ("true", "1"):
        return "INDEXED_DISABLED_SETTING"
    return "INDEXED_POTENTIAL_CONSUMER"

def inventory(env=None, reader=read_azure, queue_reader=read_queue_metadata):
    env = os.environ if env is None else env
    subscription = env.get("AZURE_SUBSCRIPTION_ID")
    if (env.get("GITHUB_ACTIONS") != "true" or env.get("GITHUB_REPOSITORY") !=
            "saifsiddiqui59/RetailGrowthAI" or env.get("GITHUB_REF") != "refs/heads/main"
            or not subscription):
        raise RuntimeError("UNVERIFIED_DEV_SCOPE")
    account = reader("account", "show")
    if not isinstance(account, dict) or str(account.get("id", "")).lower() != subscription.lower():
        raise RuntimeError("UNVERIFIED_DEV_SCOPE")
    group = reader("group", "show", "-g", RG)
    tags = group.get("tags", {}) if isinstance(group, dict) else {}
    if (not isinstance(group, dict) or group.get("name") != RG
            or str(group.get("location", "")).lower().replace(" ", "") != "centralindia"
            or not isinstance(tags, dict)
            or {str(k).lower(): str(v).lower() for k,v in tags.items()}.get("app") != "retailgrowthai"
            or {str(k).lower(): str(v).lower() for k,v in tags.items()}.get("environment") != "dev"):
        raise RuntimeError("UNVERIFIED_DEV_SCOPE")
    result = {}
    for app in (FLEX, Y1):
        if exact_site_state(reader(*site_read_args(app)), app, subscription) != "Running":
            raise RuntimeError("UNVERIFIED_RUNNING_SITE")
        names = set(function_names(reader("functionapp", "function", "list", "-g", RG, "-n", app), app))
        settings = safe_setting_map(reader("functionapp", "config", "appsettings", "list", "-g", RG, "-n", app))
        result[app] = (names, {w: classify(names, settings, w) for w in sorted(WORKERS)}, settings)
    old, target = result[FLEX], result[Y1]
    return {**planner_queue_inventory(subscription, old[2], target[2], queue_reader),
            "flex_worker_flags": old[1], "y1_worker_flags": target[1],
            "y1_exact_http_only": target[0] == ALL_HTTP_FUNCTIONS,
            "y1_exact_short_worker_index": target[0] == ALL_HTTP_FUNCTIONS | (WORKERS - {"render_campaign_reel"}),
            "y1_long_render_indexed": "render_campaign_reel" in target[0],
            "unknown_y1_index": bool(target[0] - ALL_HTTP_FUNCTIONS - WORKERS),
            "duplicate_potential_consumers": [w for w in sorted(WORKERS)
                 if old[1][w] == target[1][w] == "INDEXED_POTENTIAL_CONSUMER"],
            "drain_proven": False, "handoff_authorized": False}

if __name__ == "__main__":
    import json
    try:
        print("P0249_WORKER_OWNERSHIP_READONLY=" + json.dumps(inventory(), sort_keys=True))
    except Exception:
        print("P0249_WORKER_OWNERSHIP_READONLY=BLOCKED", file=sys.stderr)
        raise SystemExit(2)
