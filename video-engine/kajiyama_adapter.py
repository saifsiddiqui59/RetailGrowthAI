"""Opt-in typed Kajiyama request builder for already authorized staged clips.
Evaluation only; this is not the tenant authorization or final-render boundary.
"""
from __future__ import annotations
import math
import re
from pathlib import Path

class EditingContractError(ValueError):
    pass

def require(condition, reason):
    if not condition:
        raise EditingContractError(reason)

def identity(value):
    require(isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}",value), "Invalid identifier")
    return value

def seconds(value):
    require(type(value) in (int,float) and math.isfinite(value) and 0<=value<=600, "Invalid trim time")
    return float(value)

def compile_edit_request(*,workspace,authorized_sources,clips,job_id,enabled=False):
    require(enabled is True,"Experimental source preview disabled")
    identity(job_id)
    require(type(clips) is list and 1<=len(clips)<=10,"Invalid clip count")
    raw=Path(workspace)
    require(not raw.is_symlink(),"Unsafe workspace")
    root=raw.resolve(strict=True)
    ins,outs=root/"in",root/"out"
    require(root.is_dir() and ins.is_dir() and outs.is_dir() and not ins.is_symlink() and not outs.is_symlink(),"Unsafe staging directories")
    require(not any(outs.iterdir()) and not (root/".video-editing").exists() and not (root/".video-editing").is_symlink(),"Fresh workspace required")
    sources,ops,refs,seen=[],[],[],{}
    total=0
    for i,clip in enumerate(clips):
        require(type(clip) is dict and set(clip)=={"asset_id","start","end"},"Only approved IDs and trim times")
        asset=identity(clip["asset_id"])
        require(asset in authorized_sources,"Asset not authorized")
        p=Path(authorized_sources[asset])
        require(p.is_absolute() and p.parent==ins and not p.is_symlink() and p.is_file()
                and p.resolve(strict=True).parent==ins and p.stem==asset
                and p.suffix.lower() in {".mp4",".mov",".mkv",".webm"}
                and p.stat().st_nlink==1 and 0<p.stat().st_size<=50*1024*1024,"Unsafe source")
        start,end=seconds(clip["start"]),seconds(clip["end"])
        total+=end-start
        require(end>start and total<=600,"Invalid output duration")
        if asset not in seen:
            seen[asset]="source"+str(len(seen))
            sources.append({"id":seen[asset],"path":p.relative_to(root).as_posix()})
        trim,fill="trim"+str(i),"fill"+str(i)
        ops.extend([{"id":trim,"type":"TRIM","input":seen[asset],"params":{"start":start,"end":end}},
                    {"id":fill,"type":"FILL","input":trim,"params":{"aspect":"9:16","width":1080}}])
        refs.append(fill)
    final=refs[0]
    if len(refs)>1:
        final="joined"
        ops.append({"id":final,"type":"CONCAT","inputs":refs,"params":{"width":1080,"height":1920,"fps":24}})
    return {"schema":"video-editing/request@1","project":{"id":job_id,"sources":sources,"operations":ops,
            "outputs":[{"id":"final","operation":final,"path":"out/final.mp4"}]},
            "options":{"timeout_seconds":120,"overwrite":False,"reuse":False}}
