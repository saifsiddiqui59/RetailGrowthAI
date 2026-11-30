"""Protected DEV-only private registry publication, no job start or new registry."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import UUID

GROUP="rg-retailgrowth-dev"
REPOSITORY="retailgrowthai/feature3-comfyui"
LOCAL="retailgrowth-feature3-comfyui:ci-candidate"
SHA=re.compile(r"[a-f0-9]{40}")
DIGEST=re.compile(r"sha256:[a-f0-9]{64}")

def require(value,message):
    if not value:
        raise RuntimeError(message)

def cmd(args,timeout=120):
    p=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    require(p.returncode==0,"Protected image staging command failed; inspect redacted operator status")
    return p.stdout.strip()

def az(*args):
    return json.loads(cmd(["az",*args,"--only-show-errors","-o","json"]))

def identity(environ):
    sha=environ.get("GITHUB_SHA","")
    sub=environ.get("F3_DEV_SUBSCRIPTION","")
    run=environ.get("GITHUB_RUN_ID","")
    attempt=environ.get("GITHUB_RUN_ATTEMPT","")
    require(environ.get("GITHUB_REPOSITORY")=="saifsiddiqui59/RetailGrowthAI"
            and environ.get("GITHUB_REF")=="refs/heads/main"
            and environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
            and environ.get("F3_CONFIRM")=="YES-F3-DEV-APPLY-AND-STAGE-IMAGE"
            and SHA.fullmatch(sha) and sha==environ.get("F3_MAIN_SHA")
            and re.fullmatch(r"[1-9][0-9]{0,19}",run)
            and re.fullmatch(r"[1-9][0-9]{0,3}",attempt),"Protected exact-main staging authorization required")
    require(str(UUID(sub))==sub,"Exact DEV subscription required")
    return sha,sub,run,attempt

def select_registry(rows,sub,reviewed_name=""):
    require(type(rows) is list,"Registry inventory unavailable")
    prefix=f"/subscriptions/{sub}/resourceGroups/{GROUP}/providers/Microsoft.ContainerRegistry/registries/"
    candidates=[]
    for row in rows:
        if type(row) is not dict:
            raise RuntimeError("Registry inventory malformed")
        name=row.get("name","")
        tags=row.get("tags") or {}
        if (type(name) is str and re.fullmatch(r"[a-z0-9]{5,50}",name)
                and str(row.get("id","")).lower()==(prefix+name).lower()
                and tags.get("project")=="retailgrowthai" and tags.get("environment")=="dev"
                and (not reviewed_name or name==reviewed_name)):
            candidates.append(row)
    require(len(candidates)==1,"Exactly one existing tagged DEV registry required; no creation")
    row=candidates[0]
    require(row.get("adminUserEnabled") is False
            and row.get("provisioningState")=="Succeeded"
            and row.get("loginServer")==row["name"]+".azurecr.io"
            and row.get("anonymousPullEnabled") is not True,
            "Existing registry private authentication/configuration unverified")
    return row["name"],row["loginServer"]

def load_receipt(folder,sha):
    folder=Path(folder)
    path=folder/"receipt.json"
    require(path.is_file() and not path.is_symlink() and 0<path.stat().st_size<=16384,"Candidate receipt missing")
    r=json.loads(path.read_text())
    require(r.get("schema")=="retailgrowth.feature3.comfyui-build-candidate.v1"
            and r.get("source_commit")==sha and r.get("cpu_node_contracts_passed") is True
            and r.get("gpu_executed") is False and r.get("registry_published") is False
            and DIGEST.fullmatch(r.get("local_image_id","")) is not None
            and re.fullmatch(r"[^\s@]+@sha256:[a-f0-9]{64}",r.get("base_image","")) is not None,
            "Candidate image source or local build evidence unverified")
    for name,key in (("requirements.lock","requirements_lock_sha256"),("constraints.txt","constraints_sha256")):
        file=folder/name
        require(file.is_file() and not file.is_symlink() and 0<file.stat().st_size<=1024*1024,
                "Bounded build dependency evidence required")
        require(hashlib.sha256(file.read_bytes()).hexdigest()==r.get(key),"Build dependency receipt mismatch")
    return r

def match_build(reviewed,rebuilt):
    keys=("source_commit","base_image","comfy_revision","comfy_archive_sha256",
          "requirements_lock_sha256","constraints_sha256")
    require(all(reviewed.get(k) and reviewed[k]==rebuilt.get(k) for k in keys),
            "Rebuilt image source/dependency drift; no publication")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--reviewed",required=True)
    p.add_argument("--rebuilt",required=True)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    sha,sub,run,attempt=identity(os.environ)
    first=load_receipt(a.reviewed,sha)
    second=load_receipt(a.rebuilt,sha)
    match_build(first,second)
    require(cmd(["docker","image","inspect","--format","{{.Id}}",LOCAL])==second["local_image_id"],
            "Local candidate image mismatch")
    account=az("account","show","--subscription",sub)
    require(account.get("id","").lower()==sub,"Azure identity target mismatch")
    name,server=select_registry(az("acr","list","--resource-group",GROUP,"--subscription",sub),sub,
                                os.environ.get("F3_REVIEWED_REGISTRY",""))
    # Fresh exact live target verification before authentication.
    require(select_registry([az("acr","show","--resource-group",GROUP,"--name",name,"--subscription",sub)],sub,name)==(name,server),
            "Registry target changed")
    label=f"{sha}-{run}-{attempt}"
    tag=f"{server}/{REPOSITORY}:{label}"
    # No paid GPU run, no job update, no registry admin credentials or public publish.
    cmd(["az","acr","login","--name",name,"--subscription",sub,"--only-show-errors"])
    try:
        cmd(["docker","tag",LOCAL,tag])
        cmd(["docker","push",tag],timeout=900)
        meta=az("acr","manifest","show-metadata","--registry",name,"--name",REPOSITORY+":"+label,
                "--subscription",sub)
        digest=meta.get("digest","")
        require(DIGEST.fullmatch(digest) is not None,"Registry digest unverified")
        immutable=f"{server}/{REPOSITORY}@{digest}"
        cmd(["docker","pull",immutable],timeout=600)
        require(cmd(["docker","image","inspect","--format","{{.Id}}",immutable])==second["local_image_id"],
                "Published image readback mismatch")
    finally:
        cmd(["docker","logout",server])
    out=Path(a.output)
    out.mkdir(parents=True,exist_ok=True)
    receipt={"schema":"retailgrowth.feature3.private-staged-image.v1",
             "source_commit":sha,"image":immutable,"local_image_id":second["local_image_id"],
             "requirements_lock_sha256":second["requirements_lock_sha256"],
             "cpu_smoke_passed":True,"registry_readback_verified":True,
             "gpu_started":False,"job_deployed":False}
    (out/"image-receipt.json").write_text(json.dumps(receipt,sort_keys=True,indent=2)+"\n")
    print("FEATURE3_PRIVATE_IMAGE_STAGED="+immutable,flush=True)

if __name__=="__main__":
    main()
