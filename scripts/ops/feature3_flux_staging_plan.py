"""GPU-OFF staging plan for the exact pinned FLUX Diffusers layout.

Offline only: read a separately reviewed official-revision inventory (not an
inventory generated from the local destination), validate all exact files and
size/hash, calculate remaining transfer and quota, optionally verify a staged
local directory. No Azure/HF calls, uploads, downloads, or approval minting.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "poster-engine"))
from flux_t4_snapshot import (MODEL, OFFICIAL_REVISION, REQUIRED_FILES,
    verify_exact_snapshot_layout, _load_strict_json)
from flux_t4_review_candidate import build_review_candidate
from ai_providers_v2 import ProviderBlocked

PREFIX = "FLUX.2-klein-4B"
SCHEMA = "retailgrowth.flux2-klein-4b.upstream-inventory.v1"
SHA = re.compile(r"^[0-9a-f]{64}$")
MAX_INVENTORY_BYTES = 32768
MAX_SNAPSHOT_BYTES = 32 * 1024**3
SHARE_QUOTA_BYTES = 64 * 1024**3
RESERVE_BYTES = 1024**3

def _hash(path):
    h=sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()

def validate_inventory(document):
    if (type(document) is not dict or set(document)!={"schema","repository","revision_sha","files"}
            or document["schema"]!=SCHEMA or document["repository"]!=MODEL
            or document["revision_sha"]!=OFFICIAL_REVISION or type(document["files"]) is not list
            or len(document["files"])!=len(REQUIRED_FILES)):
        raise ProviderBlocked("Exact independently reviewed upstream FLUX inventory required")
    result={}
    for row in document["files"]:
        if (type(row) is not dict or set(row)!={"path","bytes","sha256"}
                or type(row["path"]) is not str or row["path"] not in REQUIRED_FILES
                or row["path"] in result or type(row["bytes"]) is not int
                or not 0<row["bytes"]<=MAX_SNAPSHOT_BYTES or type(row["sha256"]) is not str
                or not SHA.fullmatch(row["sha256"])):
            raise ProviderBlocked("Unknown, duplicate or invalid upstream file")
        result[row["path"]]=dict(row)
    if set(result)!=REQUIRED_FILES or sum(r["bytes"] for r in result.values())>MAX_SNAPSHOT_BYTES:
        raise ProviderBlocked("Incomplete or oversized FLUX inventory")
    return result

def plan_staging(document, *, occupied_bytes, already_staged=None):
    """Occupied is observed TOTAL share use, including any partial staging.

    Already-staged records must come from a trusted verification of exact
    existing bytes; metadata-only Azure checks do not qualify. Never propose
    deletion of shared Feature3/5 files or automatic share-quota increase.
    """
    entries=validate_inventory(document)
    if type(occupied_bytes) is not int or not 0<=occupied_bytes<=SHARE_QUOTA_BYTES:
        raise ProviderBlocked("Current observed share occupancy required")
    staged={} if already_staged is None else already_staged
    if type(staged) is not dict or any(name not in entries or proof!=entries[name]
                                      for name,proof in staged.items()):
        raise ProviderBlocked("Existing staged file does not match upstream inventory")
    if sum(r["bytes"] for r in staged.values())>occupied_bytes:
        raise ProviderBlocked("Staged evidence exceeds reported share occupancy")
    pending=[{**entries[name],"destination":PREFIX+"/"+name,
              "source_url":"https://huggingface.co/"+MODEL+"/resolve/"+OFFICIAL_REVISION+"/"+name}
             for name in sorted(entries) if name not in staged]
    remaining=sum(row["bytes"] for row in pending)
    fits=occupied_bytes+remaining+RESERVE_BYTES<=SHARE_QUOTA_BYTES
    return {"schema":"retailgrowth.flux-staging-plan.v1","repository":MODEL,
            "revision_sha":OFFICIAL_REVISION,"share_quota_bytes":SHARE_QUOTA_BYTES,
            "observed_occupied_bytes":occupied_bytes,"reserve_bytes":RESERVE_BYTES,
            "remaining_transfer_bytes":remaining,"fits_existing_quota":fits,
            "pending":pending,"verified_staged_count":len(staged),
            "gpu_started":False,"download_permitted":False,"cloud_write_permitted":False,
            "dependencies_operator_approved":False}

def verify_staged_directory(document, directory):
    """Compare actual staged file bytes to the independently supplied inventory."""
    entries=validate_inventory(document)
    root=Path(directory)
    verify_exact_snapshot_layout(root)
    for name,expected in entries.items():
        path=root/name
        if path.stat().st_size!=expected["bytes"] or _hash(path)!=expected["sha256"]:
            raise ProviderBlocked("Staged bytes differ from pinned upstream inventory")
    # Keep approval separate from byte identity. Never mint commercial approval.
    candidate=build_review_candidate(root)
    if candidate["dependencies_operator_approved"] is not False:
        raise ProviderBlocked("Unexpected automatic dependency approval")
    return {"upstream_bytes_verified":True,"file_count":len(entries),
            "review_candidate":candidate,"gpu_started":False,
            "provider_call_permitted":False}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory",required=True,type=Path)
    parser.add_argument("--occupied-bytes",required=True,type=int)
    parser.add_argument("--verify-directory",type=Path)
    args=parser.parse_args(argv)
    if (not args.inventory.is_file() or args.inventory.is_symlink()
            or args.inventory.stat().st_size>MAX_INVENTORY_BYTES):
        raise ProviderBlocked("Bounded private reviewed upstream inventory file required")
    document=_load_strict_json(args.inventory.read_text("utf-8"))
    report=plan_staging(document,occupied_bytes=args.occupied_bytes)
    if args.verify_directory is not None:
        report["local_verification"]=verify_staged_directory(document,args.verify_directory)
    print(json.dumps(report,sort_keys=True))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
