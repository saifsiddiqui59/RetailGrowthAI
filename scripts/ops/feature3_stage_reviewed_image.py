"""Protected DEV-only private registry publication, no job start or new registry.

Default target is the free GitHub Container Registry (GHCR) package owned by the
repository owner, authenticated only with the job's short-lived GITHUB_TOKEN.
The legacy Azure Container Registry path remains an explicit opt-in and still
never creates a registry. Neither path starts a GPU job or deploys a service.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from uuid import UUID

GROUP="rg-retailgrowth-dev"
REPOSITORY="retailgrowthai/feature3-comfyui"
LOCAL="retailgrowth-feature3-comfyui:ci-candidate"
GHCR="ghcr.io"
GHCR_OWNER="saifsiddiqui59"
GHCR_PACKAGE="retailgrowthai-feature3-comfyui"
GHCR_IMAGE=f"{GHCR}/{GHCR_OWNER}/{GHCR_PACKAGE}"
STAGE_MODES=("YES-F3-DEV-APPLY-AND-STAGE-IMAGE","YES-F3-DEV-STAGE-IMAGE")
TARGETS=("ghcr","acr")
SHA=re.compile(r"[a-f0-9]{40}")
DIGEST=re.compile(r"sha256:[a-f0-9]{64}")

def require(value,message):
    if not value:
        raise RuntimeError(message)

def cmd(args,timeout=120,stdin=None):
    p=subprocess.run(args,capture_output=True,text=True,timeout=timeout,input=stdin)
    require(p.returncode==0,"Protected image staging command failed; inspect redacted operator status")
    return p.stdout.strip()

def az(*args):
    return json.loads(cmd(["az",*args,"--only-show-errors","-o","json"]))

def identity(environ):
    sha=environ.get("GITHUB_SHA","")
    target=environ.get("F3_REGISTRY_TARGET","ghcr")
    require(target in TARGETS,"Unknown registry target; no publication")
    sub=environ.get("F3_DEV_SUBSCRIPTION","") if target=="acr" else ""
    run=environ.get("GITHUB_RUN_ID","")
    attempt=environ.get("GITHUB_RUN_ATTEMPT","")
    require(environ.get("GITHUB_REPOSITORY")=="saifsiddiqui59/RetailGrowthAI"
            and environ.get("GITHUB_REF")=="refs/heads/main"
            and environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
            and environ.get("F3_CONFIRM") in STAGE_MODES
            and SHA.fullmatch(sha) and sha==environ.get("F3_MAIN_SHA")
            and re.fullmatch(r"[1-9][0-9]{0,19}",run)
            and re.fullmatch(r"[1-9][0-9]{0,3}",attempt),"Protected exact-main staging authorization required")
    if target=="acr":
        try:
            ok=str(UUID(sub))==sub
        except ValueError:
            ok=False
        require(ok,"Exact DEV subscription required")
    return sha,target,sub,run,attempt

def _privacy_status(stage,status):
    # Fixed stage and numeric HTTP status only; no response body, token or URL.
    print(f"FEATURE3_GHCR_PRIVACY stage={stage} status={status}",flush=True)

def anonymous_pull_denied(image_path,digest,opener=None):
    """True only when an anonymous client cannot read the exact manifest.

    Public or inconclusive responses remain a hard failure. HEAD unsupported
    (405/501) falls back to a GET of the same manifest, not an authenticated
    request. No response body or bearer token is logged.
    """
    opener=opener or urllib.request.build_opener(_NoRedirect)
    scope=urllib.parse.quote(f"repository:{image_path}:pull",safe=":/")
    try:
        with opener.open(f"https://{GHCR}/token?scope={scope}&service={GHCR}",timeout=30) as r:
            body=r.read(65536)
        token=json.loads(body).get("token","")
    except urllib.error.HTTPError as e:
        _privacy_status("anonymous-token",e.code)
        return e.code in (401,403)
    except (OSError,ValueError,AttributeError):
        _privacy_status("anonymous-token","unverified-response")
        return False
    require(type(token) is str and token,"Anonymous registry probe unverified")
    headers={"Authorization":"Bearer "+token,
             "Accept":"application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, "
                      "application/vnd.docker.distribution.manifest.v2+json, "
                      "application/vnd.docker.distribution.manifest.list.v2+json"}
    for method in ("HEAD","GET"):
        req=urllib.request.Request(f"https://{GHCR}/v2/{image_path}/manifests/{digest}",method=method,
                                  headers=headers)
        try:
            with opener.open(req,timeout=30):
                _privacy_status("anonymous-manifest-"+method,"readable")
                return False
        except urllib.error.HTTPError as e:
            _privacy_status("anonymous-manifest-"+method,e.code)
            if method=="HEAD" and e.code in (405,501):
                continue
            return e.code in (401,403,404)
        except OSError:
            _privacy_status("anonymous-manifest-"+method,"transport-unverified")
            return False
    return False

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def repo_digest(inspect_json,image):
    """Return the single registry digest Docker recorded for the exact pushed repository."""
    rows=json.loads(inspect_json) if type(inspect_json) is str else inspect_json
    require(type(rows) is list and len(rows)==1 and type(rows[0]) is dict,"Pushed image inspection unavailable")
    found=[d.split("@",1)[1] for d in (rows[0].get("RepoDigests") or [])
           if type(d) is str and d.split("@",1)[0]==image]
    require(len(found)==1 and DIGEST.fullmatch(found[0]) is not None,"Registry digest unverified")
    return found[0]

def ghcr_token(environ):
    token=environ.get("F3_GHCR_TOKEN","")
    require(type(token) is str and 20<=len(token)<=4096 and not re.search(r"\s",token),
            "Short-lived workflow package token required")
    return token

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
    mismatched=[k for k in keys if not reviewed.get(k) or reviewed[k]!=rebuilt.get(k)]
    require(not mismatched,"Rebuilt image source/dependency drift; no publication; fields="+",".join(mismatched))

def verify_readback(immutable,local_id):
    cmd(["docker","pull",immutable],timeout=900)
    require(cmd(["docker","image","inspect","--format","{{.Id}}",immutable])==local_id,
            "Published image readback mismatch")

def stage_ghcr(label,receipt,environ):
    # Free GHCR package, short-lived GITHUB_TOKEN only; no PAT, no Azure, no public publish.
    token=ghcr_token(environ)
    tag=f"{GHCR_IMAGE}:{label}"
    cmd(["docker","login",GHCR,"--username",GHCR_OWNER,"--password-stdin"],stdin=token)
    try:
        cmd(["docker","tag",LOCAL,tag])
        cmd(["docker","push",tag],timeout=1800)
        digest=repo_digest(cmd(["docker","image","inspect",tag]),GHCR_IMAGE)
        immutable=f"{GHCR_IMAGE}@{digest}"
        require(anonymous_pull_denied(f"{GHCR_OWNER}/{GHCR_PACKAGE}",digest),
                "GHCR package is anonymously readable or privacy unverified; set package visibility private")
        cmd(["docker","image","rm",tag])
        verify_readback(immutable,receipt["local_image_id"])
    finally:
        cmd(["docker","logout",GHCR])
    return immutable,GHCR

def stage_acr(label,receipt,sub):
    account=az("account","show","--subscription",sub)
    require(account.get("id","").lower()==sub,"Azure identity target mismatch")
    name,server=select_registry(az("acr","list","--resource-group",GROUP,"--subscription",sub),sub,
                                os.environ.get("F3_REVIEWED_REGISTRY",""))
    # Fresh exact live target verification before authentication.
    require(select_registry([az("acr","show","--resource-group",GROUP,"--name",name,"--subscription",sub)],sub,name)==(name,server),
            "Registry target changed")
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
        verify_readback(immutable,receipt["local_image_id"])
    finally:
        cmd(["docker","logout",server])
    return immutable,server

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--reviewed",required=True)
    p.add_argument("--rebuilt",required=True)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    sha,target,sub,run,attempt=identity(os.environ)
    first=load_receipt(a.reviewed,sha)
    second=load_receipt(a.rebuilt,sha)
    match_build(first,second)
    require(cmd(["docker","image","inspect","--format","{{.Id}}",LOCAL])==second["local_image_id"],
            "Local candidate image mismatch")
    label=f"{sha}-{run}-{attempt}"
    if target=="ghcr":
        immutable,server=stage_ghcr(label,second,os.environ)
    else:
        immutable,server=stage_acr(label,second,sub)
    out=Path(a.output)
    out.mkdir(parents=True,exist_ok=True)
    receipt={"schema":"retailgrowth.feature3.private-staged-image.v1",
             "source_commit":sha,"image":immutable,"registry":server,"registry_target":target,"local_image_id":second["local_image_id"],
             "requirements_lock_sha256":second["requirements_lock_sha256"],
             "cpu_smoke_passed":True,"registry_readback_verified":True,
             "gpu_started":False,"job_deployed":False}
    (out/"image-receipt.json").write_text(json.dumps(receipt,sort_keys=True,indent=2)+"\n")
    print("FEATURE3_PRIVATE_IMAGE_STAGED="+immutable,flush=True)

if __name__=="__main__":
    main()
