"""Evaluation-only pinned Kajiyama runtime, never a hosted worker.
External no-egress/container limits, tenant authorization and credit/lease
fences must be supplied by future reviewed worker integration.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time
from fractions import Fraction
from kajiyama_adapter import compile_edit_request

EDIT_VERSION="0.10.5"
ENGINE_VERSION="4.40.44"
MAX_BYTES=50*1024*1024
MAX_REPORT=1024*1024

class EditingExecutionError(RuntimeError):
    pass

def require(condition,reason):
    if not condition:
        raise EditingExecutionError(reason)

def canonical_sha(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def fingerprint(p):
    require(p.is_file() and not p.is_symlink(),"Unsafe file")
    a=p.stat()
    require(a.st_nlink==1 and 0<a.st_size<=MAX_BYTES,"Unsafe size or link")
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):
            h.update(b)
    z=p.stat()
    require(not p.is_symlink() and (a.st_ino,a.st_size,a.st_mtime_ns)==(z.st_ino,z.st_size,z.st_mtime_ns),"File changed during hash")
    return (a.st_size,h.hexdigest())

def json_process(argv,payload,*,cwd,env,timeout):
    require(os.name=="posix" and timeout>0,"Bounded Linux execution required")
    deadline=time.monotonic()+timeout
    p=subprocess.Popen(argv,cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
    buffers={"stdout":bytearray(),"stderr":bytearray()}
    try:
        with selectors.DefaultSelector() as selector:
            for name in buffers:
                stream=getattr(p,name)
                os.set_blocking(stream.fileno(),False)
                selector.register(stream,selectors.EVENT_READ,name)
            pending=memoryview(payload)
            if pending:
                os.set_blocking(p.stdin.fileno(),False)
                selector.register(p.stdin,selectors.EVENT_WRITE,"stdin")
            else:
                p.stdin.close()
            while selector.get_map():
                remaining=deadline-time.monotonic()
                require(remaining>0,"Execution deadline exceeded")
                for key,_ in selector.select(remaining):
                    if key.data=="stdin":
                        try: pending=pending[os.write(key.fd,pending[:65536]):]
                        except BlockingIOError: continue
                        except BrokenPipeError: pending=pending[len(pending):]
                        if not pending:
                            selector.unregister(key.fileobj);key.fileobj.close()
                    else:
                        try: chunk=os.read(key.fd,65536)
                        except BlockingIOError: continue
                        if not chunk:
                            selector.unregister(key.fileobj);key.fileobj.close();continue
                        buf=buffers[key.data]
                        require(len(buf)+len(chunk)<=MAX_REPORT,"CLI report exceeds limit")
                        buf.extend(chunk)
            remaining=deadline-time.monotonic()
            require(remaining>0,"Execution deadline exceeded")
            require(p.wait(timeout=remaining)==0,"CLI rejected request")
        doc=json.loads(buffers["stdout"])
        require(isinstance(doc,dict),"Invalid JSON report")
        return doc
    finally:
        # Upstream children may create separate sessions; production also needs
        # whole-container cancellation and no-egress, not just process groups.
        try: os.killpg(p.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        for stream in (p.stdin,p.stdout,p.stderr): stream.close()
        p.wait()

def probe(p,ffprobe,env,deadline):
    return json_process([str(ffprobe),"-v","error","-protocol_whitelist","file","-show_streams","-show_format","-of","json",str(p)],b"",cwd=p.parent,env=env,timeout=min(20,deadline-time.monotonic()))

def run_local_edit(*,workspace,authorized_sources,clips,job_id,cli,engine_root,ffprobe,enabled=False,timeout_seconds=180):
    require(type(timeout_seconds) is int and 1<=timeout_seconds<=600,"Invalid timeout")
    request=compile_edit_request(workspace=workspace,authorized_sources=authorized_sources,clips=clips,job_id=job_id,enabled=enabled)
    root=Path(workspace).resolve(strict=True)
    paths=[Path(p) for p in (cli,engine_root,ffprobe)]
    require(all(p.is_absolute() for p in paths),"Trusted absolute runtime paths required")
    cli,engine,ffprobe=[p.resolve(strict=True) for p in paths]
    require(cli.is_file() and ffprobe.is_file() and engine.is_dir(),"Missing runtime")
    env={"PATH":os.pathsep.join(dict.fromkeys([str(cli.parent),str(ffprobe.parent),"/usr/bin","/bin"])),
         "HOME":str(root),"TMPDIR":str(root),"LANG":"C.UTF-8","LC_ALL":"C.UTF-8",
         "PYTHONNOUSERSITE":"1","VIDEO_EDITING_FFMPEG_SKILL_DIR":str(engine)}
    start=time.monotonic();deadline=start+timeout_seconds
    source_proofs={};durations={};has_audio=False;total=0
    for source in request["project"]["sources"]:
        p=root/source["path"];proof=fingerprint(p);total+=proof[0]
        require(total<=300*1024*1024,"Staging budget exceeded")
        record=probe(p,ffprobe,env,deadline)
        streams=record["streams"];v=[s for s in streams if s["codec_type"]=="video"];a=[s for s in streams if s["codec_type"]=="audio"]
        require(len(v)==1 and len(a)<=1 and len(streams)==len(v)+len(a) and not v[0].get("disposition",{}).get("attached_pic"),"Unsupported source stream layout")
        w,h=int(v[0]["width"]),int(v[0]["height"])
        require(2<=w<=4096 and 2<=h<=4096 and w%2==h%2==0,"Unsupported dimensions")
        d=float(record["format"]["duration"])
        if v[0].get("duration") not in (None,"N/A"):
            vd=float(v[0]["duration"]);require(math.isfinite(vd) and vd>0,"Invalid video duration");d=min(d,vd)
        fps=float(Fraction(v[0]["avg_frame_rate"]))
        require(math.isfinite(d) and d>0 and 1<=fps<=60,"Invalid source timing")
        if len(clips)==1:require(a and abs(fps-24)<=.1,"Single preview requires 24fps and audio")
        has_audio=has_audio or bool(a);source_proofs[source["id"]]=proof;durations[source["id"]]=d
        require(fingerprint(p)==proof,"Source changed during probe")
    require(has_audio,"At least one audio source required")
    for op in request["project"]["operations"]:
        if op["type"]=="TRIM":require(op["params"]["end"]<=durations[op["input"]]+.001,"Trim exceeds verified source")
    payload=json.dumps(request,sort_keys=True,allow_nan=False).encode()
    r=json_process([str(cli),"run","-","--json","--workspace",str(root),"--allowed-input",str(root/"in"),"--ffmpeg-skill-dir",str(engine)],payload,cwd=root,env=env,timeout=deadline-time.monotonic())
    execution=r["execution"];rq=canonical_sha(request)
    require(r.get("ok") is True and r.get("schema")=="video-editing/response@1" and r.get("command")=="run" and r.get("status")=="completed"
            and r.get("skill")=={"id":"video-editing","version":EDIT_VERSION}
            and r.get("engine",{}).get("ffmpeg-skill")==ENGINE_VERSION
            and r.get("request_sha256")==rq and execution.get("request_sha256")==rq
            and execution.get("engine",{}).get("id")=="ffmpeg-skill" and execution.get("engine",{}).get("version")==ENGINE_VERSION
            and execution.get("engine",{}).get("version_supported") is True
            and execution.get("status")=="completed" and execution.get("reused") is False and r["project"]["id"]==job_id,"Invalid upstream identity or receipt")
    records=execution["sources"]
    require(len(records)==len(source_proofs) and {s["id"]:(s["size"],s["sha256"]) for s in records}==source_proofs,"Source provenance mismatch")
    operations=execution["operations"];expected={o["id"]:o["type"] for o in request["project"]["operations"]}
    require(len(operations)==len(expected) and {o["operation"]:o["type"] for o in operations}==expected and all(o["status"]=="completed" for o in operations),"Operation receipt mismatch")
    outputs=execution["outputs"];out=root/"out/final.mp4"
    require(len(outputs)==1 and not out.parent.is_symlink() and out.parent.resolve()==root/"out","Unsafe output")
    receipt=outputs[0]
    require(receipt["id"]=="final" and receipt["operation"]==request["project"]["outputs"][0]["operation"]
            and receipt.get("delivered") is True and receipt.get("reused") is False and Path(receipt["path"])==out,"Unexpected output receipt")
    proof=fingerprint(out);record=probe(out,ffprobe,env,deadline)
    streams=record["streams"];v=[s for s in streams if s["codec_type"]=="video"];a=[s for s in streams if s["codec_type"]=="audio"]
    require(len(streams)==2 and len(v)==len(a)==1,"Unexpected export streams")
    require((v[0]["width"],v[0]["height"],v[0]["codec_name"],v[0]["pix_fmt"],a[0]["codec_name"])==(1080,1920,"h264","yuv420p","aac")
            and abs(float(Fraction(v[0]["avg_frame_rate"]))-24)<=.1 and "mp4" in record["format"]["format_name"].split(","),"Incorrect export profile")
    duration=float(record["format"]["duration"])
    require(math.isfinite(duration) and abs(duration-sum(c["end"]-c["start"] for c in clips))<=.25,"Incorrect export duration")
    require(fingerprint(out)==proof and receipt["size"]==proof[0] and receipt["sha256"]==proof[1],"Output digest mismatch")
    for s in request["project"]["sources"]:require(fingerprint(root/s["path"])==source_proofs[s["id"]],"Source changed")
    return {"file_path":str(out),"output_probe":{"sha256":proof[1],"bytes":proof[0],"duration_seconds":duration,"width":1080,"height":1920,"fps":24,
            "video_codec":"h264","audio_codec":"aac"},"request_sha256":rq,"elapsed_seconds":round(time.monotonic()-start,3),"backend":"kajiyama_local_evaluation"}
