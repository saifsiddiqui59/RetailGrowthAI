#!/usr/bin/env python3
"""Protected DEV SWA pre-upload and exact served artifact verification.
Never creates sites, changes credentials or mutates Functions. Upload is a
separate guarded pinned SWA action; rollback is a same-source Flex build.
"""
import json
import os
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"ops/p0249-y1-cutover"),str(ROOT/"scripts/deploy")]
import release_long_cpu as cpu
import verify_p0249_swa_origin as live
import verify_p0249_local_swa_build as local
from retirement_gate import RG,FLEX,Y1

SITE="retailgrowthai-dev-preview"
HOST="purple-dune-06b5da200.2.azurestaticapps.net"
require=cpu.require


def artifact(root, sha):
    root=Path(root)
    require(re.fullmatch(r"[a-f0-9]{40}",sha) and not root.is_symlink()
            and (root/"source.sha").read_text().strip()==sha,
            "SWA_ARTIFACT_SOURCE_UNVERIFIED")
    manifests=json.loads((root/"manifests.json").read_text())
    require(manifests=={"y1":local.inspect(root/"y1",live.Y1),
                        "flex":local.inspect(root/"flex",live.FLEX)},
            "SWA_ARTIFACT_MANIFEST_UNVERIFIED")


def exact_site(subscription,row):
    expected=cpu.resource_id(subscription,"Microsoft.Web/staticSites",SITE)
    require(row.get("name")==SITE and str(row.get("id","")).casefold()==expected.casefold()
            and (row.get("sku") or {}).get("name","").casefold()=="free"
            and row.get("defaultHostname")==HOST,
            "SWA_EXISTING_DEV_SITE_UNVERIFIED")


def prepare(env, root):
    require(env.get("GITHUB_ACTIONS")=="true" and
            env.get("GITHUB_REPOSITORY")=="saifsiddiqui59/RetailGrowthAI" and
            env.get("GITHUB_REF")=="refs/heads/main" and
            env.get("GITHUB_EVENT_NAME")=="workflow_dispatch" and
            env.get("GITHUB_ENVIRONMENT")=="dev" and env.get("GITHUB_RUN_ATTEMPT")=="1" and
            env.get("GITHUB_SHA")==env.get("REVIEWED_MAIN_SHA") and
            env.get("RGAI_P0249_SWA_ACCEPTANCE")=="true",
            "SWA_SAME_RUN_HOSTED_ACCEPTANCE_REQUIRED")
    sub=env["AZURE_SUBSCRIPTION_ID"]
    artifact(root,env["GITHUB_SHA"])
    require(cpu.h.guard.group_scoped()==sub,"SWA_DEV_SCOPE_UNVERIFIED")
    exact_site(sub,cpu.az_json("staticwebapp","show","-g",RG,"-n",SITE))
    # Recheck exact current ownership and idle queues before frontend changes.
    cpu.runtime.validate_ownership(cpu.inventory())
    cpu.runtime.validate_cpu_job(cpu.arm(cpu.runtime.job_id(sub)),sub)
    cpu.check_jobs(sub,expect_target=True)
    old,new=cpu.h.settings(FLEX),cpu.h.settings(Y1)
    # The exclusive long-render owner is this run, or the earlier handoff run
    # that this run re-verified before its own acceptance (handoff_run output).
    owners={env.get("GITHUB_RUN_ID")}
    if re.fullmatch(r"[1-9][0-9]{0,19}",env.get("RGAI_P0249_LONG_HANDOFF_RUN","")):
        owners.add(env["RGAI_P0249_LONG_HANDOFF_RUN"])
    require(old.get(cpu.OWNER) in owners and old.get(cpu.FLAG)=="true"
            and old.get("RETAIL_STORAGE")==new.get("RETAIL_STORAGE")
            and cpu.exact_storage_connection(new.get("RETAIL_STORAGE"))
            and old.get("RETAIL_SUPABASE_URL")==new.get("RETAIL_SUPABASE_URL")==cpu.SUPABASE,
            "SWA_CPU_CONNECTION_OR_OWNER_DRIFT")
    # Do not activate feature flags as part of a frontend origin change.
    # If the native F4 API/worker activation has diverged across hosts, stop.
    for key in ("RETAIL_FEATURE4_CPU_RENDER_ENABLED","RETAIL_FEATURE4_RENDER_ENABLED",
                "RETAIL_FEATURE4_API_ENABLED","RETAIL_FEATURE4_PLAN_API_ENABLED"):
        require(old.get(key,"false").casefold()==new.get(key,"false").casefold(),
                "SWA_FEATURE4_API_FLAG_PARITY_REQUIRED")
    cpu.short.idle(env)
    cpu.h.guard.probe()
    require(live.verify(live.FLEX)>0,"SWA_FLEX_BASELINE_UNVERIFIED")
    print("P0249_SWA_PREUPLOAD=EXACT_DEV_ACCEPTANCE_AND_ROLLBACK_CANDIDATE",flush=True)


def served(root, variant):
    expected={"y1":live.Y1,"flex":live.FLEX}[variant]
    root=Path(root)/variant
    def compare(path):
        rel="index.html" if path in live.ROUTES else path.lstrip("/")
        data=live.fetch(path)
        file=root/rel
        require(file.is_file() and not file.is_symlink() and
                file.resolve().is_relative_to(root.resolve()) and
                data==file.read_text(encoding="utf-8"),"SWA_SERVED_ARTIFACT_BYTES_MISMATCH")
        return data
    count=live.verify(expected,compare)
    require(count>0,"SWA_SERVED_ASSET_GRAPH_EMPTY")
    print("P0249_SWA_EXACT_SERVED_"+variant.upper()+"=PASS",flush=True)


if __name__=="__main__":
    try:
        mode,root=sys.argv[1:]
        if mode=="prepare":
            prepare(os.environ,root)
        elif mode in ("y1","flex"):
            artifact(root,os.environ["GITHUB_SHA"])
            served(root,mode)
        else:
            raise RuntimeError("SWA_UNKNOWN_MODE")
    except Exception:
        print("P0249_SWA_RELEASE_GATE=FAILED_OR_BLOCKED",file=sys.stderr)
        raise SystemExit(2) from None
