#!/usr/bin/env python3
"""Protected DEV isolated F4 refresh: read-only release fences and receipt.

All Azure reads use the existing protected Entra identity. The deployment
itself is the existing pinned Azure Functions action, never this module.
No settings, queues, tenant rows, roles or other apps are mutated here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, build_opener

from feature4_cpu_rest_schema_guard import ROOT as DB, _headers, NoRedirects, verify as schema_verify
from verify_feature4_cpu_release import verify_release
from verify_feature4_cpu_candidate import verify_reviewed_native_package

RG = "rg-retailgrowth-dev"
WORKER = "rgai-dev-f4cpu-d4e5ddbd"
Y1 = "rgai-dev-y1-p0249-d4e5ddbd"
FLEX = "rgai-dev-functions-d4e5ddbd"
STORAGE = "rgaid4e5ddbdf0d21d96"
CONTAINER = "retailgrowth-f4cpu-packages"
BLOB = "released-package.zip"
TRIGGERS = {"feature4_cpu_render_message", "feature4_cpu_poison_message",
            "feature4_cpu_dispatch_timer"}
QUEUES = ("retail-feature4-cpu-render", "retail-feature4-cpu-render-poison")
DIGEST = re.compile(r"[0-9a-f]{64}")
ETAG = re.compile(r'"?0x[0-9A-Fa-f]+"?')
MAX_BYTES = 1024 * 1024 * 1024
CONFIRM = "YES-RETAILGROWTHAI-DEV-F4-NATIVE-REFRESH"
REPO = "saifsiddiqui59/RetailGrowthAI"


SAFE_CODES = frozenset((
    "F4_ACCOUNT_READ",
    "F4_ACTIVE_PACKAGE_MISMATCH",
    "F4_ACTIVE_STATE_DRIFT",
    "F4_AZURE_READ",
    "F4_BACKEND_SCOPE",
    "F4_BLOB_IDENTITY",
    "F4_BLOB_METADATA_READ",
    "F4_BLOB_READBACK",
    "F4_CANDIDATE_SOURCE_VERIFICATION",
    "F4_CONTAINER_READ",
    "F4_DEPLOYMENT_SCOPE",
    "F4_DUPLICATE_WORKER",
    "F4_FUNCTION_INDEX_READ",
    "F4_GROUP",
    "F4_GROUP_READ",
    "F4_HOST_SCOPE",
    "F4_INDEX_DUPLICATE",
    "F4_INDEX_SHAPE",
    "F4_JOBS_NOT_EMPTY",
    "F4_JOB_INVENTORY_READ",
    "F4_LOCAL_BACKUP_EXISTS",
    "F4_NATIVE_RELEASE_SCOPE",
    "F4_PREFLIGHT_CHANGED",
    "F4_PREVIOUS_PACKAGE_MISMATCH",
    "F4_PREVIOUS_PACKAGE_READ",
    "F4_PREVIOUS_PACKAGE_VERIFICATION",
    "F4_PRIVATE_CONTAINER",
    "F4_PRIVATE_INDEX",
    "F4_PRIVATE_RUNNER_DIR",
    "F4_QUEUE_CONNECTION_DRIFT",
    "F4_QUEUE_METADATA_READ",
    "F4_QUEUE_NOT_EMPTY",
    "F4_QUEUE_SCOPE",
    "F4_RELEASE_BLOB_NOT_REPLACED",
    "F4_RENDER_INGRESS_MUST_STAY_OFF",
    "F4_ROLLBACK_BACKUP",
    "F4_ROLLBACK_CURRENT_UNKNOWN",
    "F4_ROLLBACK_DRIFT",
    "F4_ROLLBACK_SCOPE_CHANGED",
    "F4_ROLLBACK_UNVERIFIED",
    "F4_RUNTIME_CHANGED",
    "F4_SCHEMA",
    "F4_SCHEMA_READ",
    "F4_SERVICE_IDENTITY",
    "F4_SETTINGS_DUPLICATE",
    "F4_SETTINGS_READ",
    "F4_SETTINGS_SHAPE",
    "F4_SITE_READ",
    "F4_SUBSCRIPTION",
    "F4_WORKER_PURPOSE",
    "F4_WORKER_RUNTIME",
))


class ReleaseDenied(ValueError):
    """Internal constant diagnostic code; never include external error data."""


def require(ok, category):
    if not ok:
        raise ReleaseDenied(category)


def checked_read(category, fn, *args):
    """Classify a failed read without revealing arguments or exception text."""
    try:
        return fn(*args)
    except ReleaseDenied:
        raise
    except Exception:
        raise ReleaseDenied(category) from None


def diagnostic(exc):
    # Only constant categories authored in this module may reach CI logs.
    if type(exc) is ReleaseDenied and len(exc.args) == 1 and exc.args[0] in SAFE_CODES:
        return exc.args[0]
    return "F4_UNCLASSIFIED_FAILURE"


def guard(env):
    require(env.get("GITHUB_ACTIONS") == "true" and
            env.get("GITHUB_REPOSITORY") == REPO and
            env.get("GITHUB_REF") == "refs/heads/main" and
            env.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and
            env.get("GITHUB_RUN_ATTEMPT") == "1" and
            env.get("RGAI_F4_RELEASE_CONFIRM") == CONFIRM and
            re.fullmatch(r"[0-9a-f]{40}", env.get("GITHUB_SHA", "")) and
            env["GITHUB_SHA"] == env.get("RGAI_REVIEWED_MAIN_SHA") and
            re.fullmatch(r"[1-9][0-9]{0,19}", env.get("GITHUB_RUN_ID", "")) and
            DIGEST.fullmatch(env.get("RGAI_F4_PREVIOUS_SHA", "")),
            "F4_NATIVE_RELEASE_SCOPE")


def cli(*args, category="F4_AZURE_READ"):
    try:
        p = subprocess.run(("az", *args, "--output", "json", "--only-show-errors"),
                           capture_output=True, text=True, timeout=45, check=False)
        require(p.returncode == 0 and len(p.stdout) <= 2_000_000, "F4_AZURE_READ")
        return json.loads(p.stdout)
    except Exception:
        raise ReleaseDenied(category) from None


def canon(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True,
                          separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def settings(rows):
    require(isinstance(rows, list) and len(rows) <= 500, "F4_SETTINGS_SHAPE")
    out = {}
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get("name"), str) and
                isinstance(row.get("value"), str), "F4_SETTINGS_SHAPE")
        name = row["name"].lower()
        require(name not in out, "F4_SETTINGS_DUPLICATE")
        out[name] = row["value"]
    return out


def site_id(sub, name):
    return f"/subscriptions/{sub}/resourceGroups/{RG}/providers/Microsoft.Web/sites/{name}"


def storage_id(sub):
    return f"/subscriptions/{sub}/resourceGroups/{RG}/providers/Microsoft.Storage/storageAccounts/{STORAGE}"


def scope(snapshot, subscription, key):
    """Verify exact 3 existing hosts, no render ingress, exclusive idle worker."""
    require(isinstance(snapshot, dict) and set(snapshot) == {Y1,FLEX,WORKER},
            "F4_HOST_SCOPE")
    require(isinstance(key,str) and len(key) >= 32 and
            (key.startswith("sb_secret_") or (key.startswith("eyJ") and key.count(".")==2)),
            "F4_SERVICE_IDENTITY")
    for name, (site, flags, functions) in snapshot.items():
        tags = {str(k).lower():str(v).lower() for k,v in (site.get("tags") or {}).items()}
        require(site.get("name") == name and str(site.get("id","")).lower() ==
                site_id(subscription,name).lower() and tags.get("app") == "retailgrowthai" and
                tags.get("environment") == "dev", "F4_HOST_SCOPE")
        require(flags.get("retail_feature4_cpu_render_enabled","false").lower() == "false",
                "F4_RENDER_INGRESS_MUST_STAY_OFF")
        require(isinstance(functions,set), "F4_INDEX_SHAPE")
        if name != WORKER:
            require(not functions.intersection(TRIGGERS), "F4_DUPLICATE_WORKER")
    app, flags, functions = snapshot[WORKER]
    tags = {str(k).lower():str(v).lower() for k,v in app["tags"].items()}
    require(tags.get("purpose") == "feature4-cpu-private-worker", "F4_WORKER_PURPOSE")
    props = app.get("properties") or {}
    states = [x for x in (app.get("state"),props.get("state")) if x is not None]
    cfg = props.get("functionAppConfig") or {}
    scale, runtime = cfg.get("scaleAndConcurrency") or {}, cfg.get("runtime") or {}
    require(states and set(states)=={"Running"} and
            scale.get("maximumInstanceCount")==1 and scale.get("instanceMemoryMB")==2048 and
            runtime.get("name")=="python" and runtime.get("version")=="3.11",
            "F4_WORKER_RUNTIME")
    require(functions==TRIGGERS and flags.get("retail_feature4_cpu_worker_enabled")=="true" and
            "website_run_from_package" not in flags and
            all(flags.get(("AzureWebJobs."+name+".Disabled").lower(),"false").lower()
                in ("false","0") for name in TRIGGERS), "F4_PRIVATE_INDEX")
    target = snapshot[Y1][1]
    for config in (target, flags):
        require(config.get("retail_supabase_url")==DB and
                config.get("retail_supabase_service_role_key")==key and
                bool(config.get("retail_storage")), "F4_BACKEND_SCOPE")
    require(flags["retail_storage"]==target["retail_storage"], "F4_QUEUE_CONNECTION_DRIFT")
    from inspect_worker_ownership import exact_storage_connection
    require(exact_storage_connection(flags["retail_storage"]), "F4_QUEUE_SCOPE")
    deploy = (cfg.get("deployment") or {}).get("storage")
    require(isinstance(deploy,dict) and deploy.get("type","").lower()=="blobcontainer" and
            deploy.get("value")==f"https://{STORAGE}.blob.core.windows.net/{CONTAINER}",
            "F4_DEPLOYMENT_SCOPE")
    return {"deployment_storage_sha256":canon(deploy),
            # Only local private runner state, never a public receipt or logs.
            "settings_sha256":canon({n:snapshot[n][1] for n in sorted(snapshot)})}


def snapshot(env):
    guard(env)
    sub=env.get("AZURE_SUBSCRIPTION_ID","")
    key=env.get("RETAIL_SUPABASE_SERVICE_ROLE_KEY","")
    require(re.fullmatch(r"[0-9a-fA-F-]{36}",sub) and
            str(cli("account","show",category="F4_ACCOUNT_READ").get("id","")).lower()==sub.lower(), "F4_SUBSCRIPTION")
    group=cli("group","show","-g",RG,category="F4_GROUP_READ")
    tags={str(k).lower():str(v).lower() for k,v in (group.get("tags") or {}).items()}
    require(group.get("name")==RG and tags.get("app")=="retailgrowthai" and
            tags.get("environment")=="dev" and
            str(group.get("location","")).lower().replace(" ","")=="centralindia", "F4_GROUP")
    apps={}
    for name in (Y1,FLEX,WORKER):
        site=cli("resource","show","-g",RG,"-n",name,"--resource-type","Microsoft.Web/sites",
                 "--api-version","2024-11-01",category="F4_SITE_READ")
        flags=settings(cli("functionapp","config","appsettings","list","-g",RG,"-n",name,category="F4_SETTINGS_READ"))
        rows=cli("functionapp","function","list","-g",RG,"-n",name,category="F4_FUNCTION_INDEX_READ")
        require(isinstance(rows,list) and all(isinstance(x.get("name"),str) and
                x["name"].startswith(name+"/") for x in rows),"F4_INDEX_SHAPE")
        functions={x["name"].split("/",1)[1] for x in rows}
        require(len(functions)==len(rows),"F4_INDEX_DUPLICATE")
        apps[name]=(site,flags,functions)
    result=scope(apps,sub,key)
    account=storage_id(sub)
    container=account+"/blobServices/default/containers/"+CONTAINER
    props=cli("rest","--method","get","--url",
              "https://management.azure.com"+container+"?api-version=2023-05-01",category="F4_CONTAINER_READ")
    require(str(props.get("id","")).lower()==container.lower() and
            (props.get("properties") or {}).get("publicAccess") in ("None",None),
            "F4_PRIVATE_CONTAINER")
    for queue in QUEUES:
        rid=account+"/queueServices/default/queues/"+queue
        row=cli("rest","--method","get","--url",
                "https://management.azure.com"+rid+"?api-version=2025-08-01",category="F4_QUEUE_METADATA_READ")
        count=(row.get("properties") or {}).get("approximateMessageCount")
        require(str(row.get("id","")).lower()==rid.lower() and row.get("name")==queue and
                type(count) is int and count==0,"F4_QUEUE_NOT_EMPTY")
    # Existing reviewed nonmutating schema/claim-null check; no actual claim.
    require(checked_read("F4_SCHEMA_READ",schema_verify,key) is True,"F4_SCHEMA")
    url=DB+"/rest/v1/feature4_cpu_render_jobs?select=id&limit=1"
    req=Request(url,headers=_headers(key),method="GET")
    def read_jobs():
        with build_opener(NoRedirects()).open(req,timeout=25) as response:
            require(response.status==200 and response.geturl()==url and response.read(256)==b"[]",
                    "F4_JOBS_NOT_EMPTY")
    checked_read("F4_JOB_INVENTORY_READ",read_jobs)
    return result


def blob():
    args=("storage","blob","show","--account-name",STORAGE,"--container-name",CONTAINER,
          "--name",BLOB,"--auth-mode","login")
    data=cli(*args,category="F4_BLOB_METADATA_READ")
    props=data.get("properties") or {}
    etag,size=props.get("etag"),props.get("contentLength")
    require(data.get("name")==BLOB and isinstance(etag,str) and ETAG.fullmatch(etag) and
            type(size) is int and 0<size<=MAX_BYTES,"F4_BLOB_IDENTITY")
    return {"blob_etag":etag,"blob_size":size}


def download(path, identity):
    path=Path(path)
    require(not path.exists() and not path.is_symlink(),"F4_LOCAL_BACKUP_EXISTS")
    result=subprocess.run(("az","storage","blob","download","--account-name",STORAGE,
            "--container-name",CONTAINER,"--name",BLOB,"--auth-mode","login",
            "--if-match",identity["blob_etag"],"--file",str(path),"--no-progress",
            "--only-show-errors","-o","none"),capture_output=True,timeout=180,check=False)
    require(result.returncode==0 and path.is_file() and not path.is_symlink() and
            path.stat().st_size==identity["blob_size"] and blob()==identity,"F4_BLOB_READBACK")
    return checked_read("F4_PREVIOUS_PACKAGE_VERIFICATION",verify_release,path)


def prepare(env, root, package):
    candidate=checked_read("F4_CANDIDATE_SOURCE_VERIFICATION",verify_reviewed_native_package,package)
    before=snapshot(env)
    previous=blob()
    backup=checked_read("F4_PREVIOUS_PACKAGE_READ",download,root/"previous.zip",previous)
    require(backup["verified_sha256"]==env["RGAI_F4_PREVIOUS_SHA"] and
            backup["bytes"]==previous["blob_size"] and
            candidate["verified_sha256"]!=backup["verified_sha256"],"F4_PREVIOUS_PACKAGE_MISMATCH")
    require(snapshot(env)==before and blob()==previous,"F4_PREFLIGHT_CHANGED")
    return {"before":before,"previous":previous,
            "previous_sha256":backup["verified_sha256"],"new_sha256":candidate["verified_sha256"],
            "new_bytes":candidate["bytes"]}


def verify_after(env,root,package,prior):
    # Called only after successful same-run pinned platform OneDeploy action.
    require(snapshot(env)==prior["before"],"F4_RUNTIME_CHANGED")
    identity=blob()
    require(identity["blob_etag"]!=prior["previous"]["blob_etag"] and
            identity["blob_size"]==prior["new_bytes"],"F4_RELEASE_BLOB_NOT_REPLACED")
    actual=download(root/"active.zip",identity)
    reviewed=verify_reviewed_native_package(root/"active.zip")
    require(actual["verified_sha256"]==reviewed["verified_sha256"]==prior["new_sha256"] and
            reviewed["bytes"]==identity["blob_size"] and
            verify_reviewed_native_package(package)["verified_sha256"]==prior["new_sha256"],
            "F4_ACTIVE_PACKAGE_MISMATCH")
    require(snapshot(env)==prior["before"] and blob()==identity,"F4_ACTIVE_STATE_DRIFT")
    return {"schema_version":1,"run_id":env["GITHUB_RUN_ID"],"source_sha":env["GITHUB_SHA"],
            "worker_app":WORKER,"package_sha256":reviewed["verified_sha256"],
            "deployment_storage_sha256":prior["before"]["deployment_storage_sha256"],
            **identity,"active_package_verified":True,"cpu_only_verified":True}


def rollback_check(env,root,prior):
    # Only a known successful publish + failed readback can reach the workflow
    # rollback branch. Never retry an uncertain publish. Fail if ingress/work
    # or any config changed; no automatic rollback across unknown ownership.
    require(snapshot(env)==prior["before"],"F4_ROLLBACK_SCOPE_CHANGED")
    identity=blob()
    proof=download(root/"rollback-current.zip",identity)
    require(proof["verified_sha256"]==prior["new_sha256"],"F4_ROLLBACK_CURRENT_UNKNOWN")
    require(verify_release(root/"previous.zip")["verified_sha256"]==
            prior["previous_sha256"]==env["RGAI_F4_PREVIOUS_SHA"],"F4_ROLLBACK_BACKUP")
    require(snapshot(env)==prior["before"] and blob()==identity,"F4_ROLLBACK_DRIFT")


def verify_rollback(env,root,prior):
    require(snapshot(env)==prior["before"],"F4_ROLLBACK_SCOPE_CHANGED")
    identity=blob()
    proof=download(root/"rollback-restored.zip",identity)
    require(proof["verified_sha256"]==prior["previous_sha256"] and
            snapshot(env)==prior["before"] and blob()==identity,"F4_ROLLBACK_UNVERIFIED")


def write(path,value):
    with path.open("x",encoding="utf-8") as out:
        json.dump(value,out,sort_keys=True,separators=(",",":"))
        out.write("\n")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("prepare","verify","rollback-check","verify-rollback"))
    p.add_argument("--directory",type=Path,required=True)
    p.add_argument("--zip",type=Path,required=True)
    a=p.parse_args()
    try:
        env=os.environ
        guard(env)
        root=a.directory
        require(root.is_dir() and not root.is_symlink(),"F4_PRIVATE_RUNNER_DIR")
        if a.mode=="prepare":
            write(root/"preflight.json",prepare(env,root,a.zip))
        else:
            prior=json.loads((root/"preflight.json").read_text())
            if a.mode=="verify":
                write(root/"active-cpu-release.json",verify_after(env,root,a.zip,prior))
            elif a.mode=="rollback-check":
                rollback_check(env,root,prior)
            else:
                verify_rollback(env,root,prior)
        print("F4_NATIVE_RELEASE_"+a.mode.upper().replace("-","_")+"=PASS")
    except Exception as exc:
        # Only a static diagnostic code; no tracebacks, raw responses or data.
        print("F4_NATIVE_RELEASE_"+a.mode.upper().replace("-","_")+"=BLOCKED",file=sys.stderr)
        print("F4_NATIVE_RELEASE_REASON="+diagnostic(exc),file=sys.stderr)
        raise SystemExit(3) from None


if __name__=="__main__":
    main()
