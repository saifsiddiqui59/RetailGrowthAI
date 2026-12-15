#!/usr/bin/env python3
"""Guarded one-off transfer of PR1445's exact candidate assets to DEV ADLS."""
import argparse, hashlib, json, pathlib, subprocess, tempfile, re
ROOT=pathlib.Path(__file__).resolve().parent
ACCOUNT="rgaid4e5ddbdf0d21d96"
RG="rg-retailgrowth-dev"
CONTAINER="retailgrowth-assets"
PREFIX="story-art/pr1445/v1/"
EXPECTED={
"candidates/characters/raju_sheet.png":(1303337,"27ad0a1ea662e9254fa5d3d17087e7ebf32bf3620d998ffe0ddd11c779ee544c"),
"candidates/characters/raju_face.png":(746844,"91e460c6ec6dc16014c4bb8dc3e81208c2e60b93e975efa4b3fa7384cf2375bb"),
"preview-only/backgrounds/village_lane_day.png":(1031808,"465ad3ea413c98d45a9a854f3e5dd4099165607fb3e10741fa632b7c7bc14c7c"),
"preview-only/backgrounds/jungle_clearing_day.png":(1270010,"da1621dae7ed01a1ec23542738e2ce56cb4c1d86e30d22e0c8c209d89cc9df36"),
"manifest.json":(1286,"d6d056e9fb030f677a7a5e7eec10f1ca366fbb142d03258ea9345d1bd3377a82")}
def az(*args):
    return json.loads(subprocess.check_output(["az",*args,"--only-show-errors","-o","json"],text=True))
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--apply",action="store_true")
    p.add_argument("--create-container",action="store_true")
    a=p.parse_args()
    for rel,(size,h) in EXPECTED.items():
        f=ROOT/rel
        if f.stat().st_size!=size or sha(f)!=h: raise SystemExit("Local integrity mismatch: "+rel)
    print("LOCAL_OK: exact four PNGs and manifest")
    if not a.apply: return
    info=az("storage","account","show","--name",ACCOUNT,"--resource-group",RG)
    rid=info.get("id","")
    if info.get("name")!=ACCOUNT or not re.fullmatch(r"/subscriptions/[0-9a-f-]+/resourceGroups/"+RG+r"/providers/Microsoft.Storage/storageAccounts/"+ACCOUNT,rid,re.I): raise SystemExit("DEV identity mismatch")
    if info.get("isHnsEnabled") is not True: raise SystemExit("ADLS HNS disabled; no account upgrade attempted")
    if info.get("primaryEndpoints",{}).get("blob","").rstrip("/")!="https://"+ACCOUNT+".blob.core.windows.net": raise SystemExit("Unexpected endpoint")
    common=["--account-name",ACCOUNT,"--auth-mode","login"]
    exists=az("storage","container","exists","--name",CONTAINER,*common).get("exists")
    if exists is False and a.create_container:
        az("storage","container","create","--name",CONTAINER,"--public-access","off",*common)
    elif exists is not True: raise SystemExit("Private container not found")
    resource=rid+"/blobServices/default/containers/"+CONTAINER
    proof=az("rest","--method","get","--url","https://management.azure.com"+resource+"?api-version=2023-05-01")
    if proof.get("id","").lower()!=resource.lower() or not isinstance(proof.get("properties"),dict) or proof["properties"].get("publicAccess") not in (None,"None"): raise SystemExit("Private container not verified")
    with tempfile.TemporaryDirectory() as d:
        for rel,(size,h) in EXPECTED.items():
            name=PREFIX+rel
            args=["--container-name",CONTAINER,"--name",name,*common]
            present=az("storage","blob","exists",*args).get("exists")
            if present is False:
                az("storage","blob","upload",*args,"--file",str(ROOT/rel),"--content-type","application/json" if rel=="manifest.json" else "image/png","--overwrite","false")
            elif present is not True: raise SystemExit("Blob existence unconfirmed")
            target=pathlib.Path(d)/"readback"
            target.unlink(missing_ok=True)
            az("storage","blob","download",*args,"--file",str(target))
            if target.stat().st_size!=size or sha(target)!=h: raise SystemExit("Remote checksum mismatch: "+rel)
            print("VERIFIED "+name)
    print("ADLS_UPLOAD_VERIFIED")
if __name__=="__main__": main()
