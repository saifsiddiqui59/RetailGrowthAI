"""Protected candidate-only upload, no account creation, no overwrite or approval claims."""
import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path
from character_batch import HUMAN, ANIMAL, ID, png, sha

ACCOUNT="rgaid4e5ddbdf0d21d96"
RG="rg-retailgrowth-dev"
CONTAINER="retailgrowth-assets"

def az(*args):
    return json.loads(subprocess.check_output(["az",*args,"--only-show-errors","-o","json"],text=True))

def privacy():
    info=az("storage","account","show","--name",ACCOUNT,"--resource-group",RG)
    rid=info.get("id","")
    if info.get("name")!=ACCOUNT or not re.fullmatch(r"/subscriptions/[0-9a-f-]+/resourceGroups/"+RG+r"/providers/Microsoft.Storage/storageAccounts/"+ACCOUNT,rid,re.I):
        raise ValueError("wrong DEV account")
    if az("account","show").get("id","").lower()!=rid.split("/")[2].lower():
        raise ValueError("subscription mismatch")
    if info.get("allowBlobPublicAccess") is not False or info.get("enableHttpsTrafficOnly") is not True or info.get("minimumTlsVersion") not in ("TLS1_2","TLS1_3"):
        raise ValueError("privacy/TLS check failed")
    if info.get("primaryEndpoints",{}).get("blob","").rstrip("/")!="https://"+ACCOUNT+".blob.core.windows.net":
        raise ValueError("endpoint mismatch")
    resource=rid+"/blobServices/default/containers/"+CONTAINER
    proof=az("rest","--method","get","--url","https://management.azure.com"+resource+"?api-version=2023-05-01")
    if proof.get("id","").lower()!=resource.lower() or not isinstance(proof.get("properties"),dict) or proof["properties"].get("publicAccess") not in (None,"None"):
        raise ValueError("container privacy check failed")

def validate(package,character,kind,source):
    if not ID.fullmatch(character) or kind not in ("human","cat","animal"):
        raise ValueError("invalid character")
    parts=HUMAN if kind=="human" else ANIMAL
    expected={part+".png" for part in parts}|{"manifest.json"}
    if package.is_symlink() or {p.name for p in package.iterdir()}!=expected or any(p.is_symlink() or not p.is_file() for p in package.iterdir()):
        raise ValueError("unexpected package entries")
    manifest=package/"manifest.json"
    if manifest.stat().st_size>65536: raise ValueError("oversized manifest")
    m=json.loads(manifest.read_text())
    if any(m.get(k)!=v for k,v in {"id":character,"kind":kind,"source_sha":source,"status":"TECHNICAL_CANDIDATE","render_ready":False,"visual_review":"PENDING","rights_review":"PENDING"}.items()):
        raise ValueError("candidate manifest mismatch")
    if set(m["files"])!=expected-{"manifest.json"}:
        raise ValueError("file set mismatch")
    for name,proof in m["files"].items():
        if png(package/name)!=proof: raise ValueError("local checksum mismatch")
    return [package/(part+".png") for part in parts]+[manifest]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",required=True,type=Path)
    p.add_argument("--source",required=True)
    p.add_argument("--matrix",required=True)
    a=p.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}",a.source): raise ValueError("invalid source")
    jobs=json.loads(a.matrix)["include"]
    if not 1<=len(jobs)<=5 or len({j["id"] for j in jobs})!=len(jobs): raise ValueError("invalid matrix")
    candidates=[]
    for j in jobs:
        cid,kind=j["id"],j["kind"]
        if not ID.fullmatch(cid): raise ValueError("invalid ID")
        root=a.root/("character-"+cid)
        if root.is_symlink() or not root.is_dir(): raise ValueError("missing worker report")
        report_path=root/"report.json"
        if report_path.is_symlink() or report_path.stat().st_size>65536: raise ValueError("invalid report")
        report=json.loads(report_path.read_text())
        if report.get("id")!=cid or report.get("kind")!=kind or report.get("source_sha")!=a.source or report.get("render_ready") is not False:
            raise ValueError("report identity mismatch")
        if report.get("status")=="INCOMPLETE":
            print("SKIP_INCOMPLETE",cid)
            continue
        if report.get("status")!="TECHNICAL_CANDIDATE": raise ValueError("noncandidate report")
        package=root/"candidate"
        files=validate(package,cid,kind,a.source)
        candidates.append((cid,files,sha(package/"manifest.json")))
    if not candidates:
        print("NO_COMPLETE_CANDIDATES_NO_UPLOAD")
        return
    privacy()
    with tempfile.TemporaryDirectory() as d:
        for cid,files,digest in candidates:
            prefix=f"character-library/{cid}/candidates/{digest}/"
            for path in files: # manifest is always last
                args=["--container-name",CONTAINER,"--name",prefix+path.name,"--account-name",ACCOUNT,"--auth-mode","login"]
                present=az("storage","blob","exists",*args).get("exists")
                if present is False:
                    az("storage","blob","upload",*args,"--file",str(path),"--overwrite","false","--content-type","application/json" if path.suffix==".json" else "image/png")
                elif present is not True: raise ValueError("unknown blob existence")
                target=Path(d)/"readback"
                target.unlink(missing_ok=True)
                az("storage","blob","download",*args,"--file",str(target))
                if target.stat().st_size!=path.stat().st_size or sha(target)!=sha(path): raise ValueError("readback mismatch")
                print("VERIFIED",prefix+path.name,flush=True)
    privacy()
    print("CANDIDATE_UPLOAD_VERIFIED",len(candidates),"NOT_RENDER_READY")
if __name__=="__main__": main()
