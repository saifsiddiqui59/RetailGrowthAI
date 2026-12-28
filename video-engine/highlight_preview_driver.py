"""Internal Node -> pinned CPU adapter bridge; not a public CLI or worker.
The caller has checked a separately persisted review. Source digest rechecked.
"""
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from free_cpu_policy import require_free_route
from kajiyama_runner import run_local_edit,fingerprint

def face_preview(root,source,d):
    """Reviewed FACE_TRACK mode; NoReliableFace propagates (no centre fallback)."""
    from face_framing import frame_reviewed_clip
    clip=d["clip"];ffprobe=Path(d["ffprobe"]).resolve(strict=True)
    ffmpeg=ffprobe.parent/"ffmpeg"
    out=root/"out"/"final.mp4"
    start,end=round(clip["start"]*1000),round(clip["end"]*1000)
    r=frame_reviewed_clip(source=source,start_ms=start,end_ms=end,model_path=d["face_model"],out=out,
        ffmpeg=str(ffmpeg),ffprobe=str(ffprobe))
    p=json.loads(subprocess.run([str(ffprobe),"-v","error","-show_streams","-show_format","-of","json",str(out)],
        capture_output=True,timeout=30,check=True).stdout)
    v=[s for s in p["streams"] if s["codec_type"]=="video"][0];a=[s for s in p["streams"] if s["codec_type"]=="audio"][0]
    fps=Fraction(v["avg_frame_rate"])
    return {"file_path":str(out),"backend":"yunet_ffmpeg_face_track","plan":r["plan"],
        "output_probe":{"sha256":r["sha256"],"bytes":r["bytes"],"duration_seconds":float(p["format"]["duration"]),
        "width":v["width"],"height":v["height"],"fps":round(float(fps)),"video_codec":v["codec_name"],"audio_codec":a["codec_name"]}}

def main():
    raw=sys.stdin.buffer.read(32769)
    if len(raw)>32768:
        raise ValueError("Oversized preview request")
    d=json.loads(raw)
    if set(d)!={"workspace","asset_id","source_sha256","clip","crop_mode","face_model","job_id","cli","engine_root","ffprobe","execution"}:
        raise ValueError("Unexpected trusted bridge fields")
    face=d["crop_mode"]=="FACE_TRACK_9_16_ACCEPTED"
    if not face and d["crop_mode"]!="CENTER_CROP_9_16_ACCEPTED":
        raise ValueError("Unreviewed crop mode")
    if face:
        require_free_route(operation="face_framing",engine="yunet_ffmpeg",execution=d["execution"],enabled=True)
    else:
        require_free_route(operation="source_preview",engine="kajiyama",execution=d["execution"],enabled=True)
    asset=d["asset_id"]
    import re
    if not isinstance(asset,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",asset):
        raise ValueError("Invalid staged ID")
    root=Path(d["workspace"]).resolve(strict=True)
    source=root/"in"/(asset+".mp4")
    if fingerprint(source)[1]!=d["source_sha256"]:
        raise ValueError("Source digest mismatch")
    if face:
        result=face_preview(root,source,d)
    else:
        result=run_local_edit(workspace=root,authorized_sources={asset:source},
            clips=[d["clip"]],job_id=d["job_id"],cli=d["cli"],engine_root=d["engine_root"],
            ffprobe=d["ffprobe"],enabled=True,timeout_seconds=300)
    if fingerprint(source)[1]!=d["source_sha256"]:
        raise ValueError("Source changed")
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":
    main()
