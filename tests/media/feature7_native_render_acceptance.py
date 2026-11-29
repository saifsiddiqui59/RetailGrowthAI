"""Explicit real native Feature7 -> Feature4 CPU render acceptance.

Synthetic original footage with two distinct colors/tones and fixture-only
review/word timings. This checks actual native trim and preserved audio; it
does not claim real ASR, multi-cut/B-roll, hosted approval or customer rights.
Run with the existing lock-verified HyperFrames producer and Chromium.
"""
from __future__ import annotations
import argparse
from array import array
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"video-engine"))
sys.path.insert(0,str(ROOT/"video-engine"/"feature7"))
from test_feature7_feature4_native_review_bridge import JS,video_pair
from test_feature7_semantic import sample
from feature4_review_bridge import build_feature7_review_view
from feature4_edit_execution import execute_approved_edit,edit_decision_fingerprint
from render_adapter import run_compiled_reel,verify_mp4


def checked(ok,reason):
    if not ok:
        raise ValueError(reason)


def approved_fixture():
    draft,trusted=video_pair()
    draft["music_asset_id"]=None
    draft["scenes"][0]["transition"]="cut"
    trusted["brand"]["logo_asset_id"]=None
    view=build_feature7_review_view(draft,trusted)
    payload=sample()
    payload.update(shop_id=trusted["shop_id"],campaign_id=trusted["campaign_id"],
                   draft=view["draft"])
    payload["grants"]=payload["grants"][:1]
    payload["grants"][0].update(shop_id=payload["shop_id"],asset_id="motionwalk")
    payload["footage"][0].update(asset_id="motionwalk",broll_candidates=[],
        words=[{"word":"Welcome","startMs":5100,"endMs":5400},
               {"word":"store.","startMs":5500,"endMs":5900},
               {"word":"Sale","startMs":19300,"endMs":19600},
               {"word":"today.","startMs":19650,"endMs":20000}])
    response=subprocess.run(["node","--input-type=module","-e",JS],cwd=ROOT,
        input=json.dumps({"input":payload,"canonical":view["canonical_draft_sha256"]}),
        capture_output=True,text=True,check=True,timeout=20)
    out=json.loads(response.stdout)
    checked(out["proposal"]["approved"] is False,"Proposal self-approved")
    handoff=out["handoff"]
    edits=handoff["approved_edits"]
    checked(edits["scenes"][0]["trim_start"]==5 and
            edits["scenes"][0]["mute_source"] is False,"Expected actual 5s source trim")
    trusted["edit_plan"]=handoff["snapshot_edit_plan"]
    trusted["edit_decision_sha256"]=edit_decision_fingerprint(edits)
    result=execute_approved_edit(draft,trusted,edits)
    return result, trusted, edits


def generate_source(path):
    subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error",
        "-f","lavfi","-i","color=c=red:s=160x288:r=24:d=5",
        "-f","lavfi","-i","color=c=lime:s=160x288:r=24:d=15",
        "-f","lavfi","-i","sine=frequency=220:sample_rate=48000:duration=5",
        "-f","lavfi","-i","sine=frequency=880:sample_rate=48000:duration=15",
        "-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0[v];[2:a][3:a]concat=n=2:v=0:a=1[a]",
        "-map","[v]","-map","[a]","-c:v","libx264","-preset","ultrafast",
        "-threads","2","-pix_fmt","yuv420p","-c:a","aac","-t","20",str(path)],
        capture_output=True,check=True,timeout=45)


def decoded_tone(path):
    raw=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-ss","1",
        "-i",str(path),"-t","1","-map","0:a:0","-ac","1","-ar","16000",
        "-f","s16le","-"],timeout=30)
    pcm=array("h");pcm.frombytes(raw)
    if sys.byteorder!="little":
        pcm.byteswap()
    checked(len(pcm)>=15000,"Missing decoded source audio")
    rms=math.sqrt(sum(x*x for x in pcm)/len(pcm))
    def energy(freq):
        sin=sum(x*math.sin(2*math.pi*freq*i/16000) for i,x in enumerate(pcm))
        cos=sum(x*math.cos(2*math.pi*freq*i/16000) for i,x in enumerate(pcm))
        return sin*sin+cos*cos
    a,b=energy(220),energy(880)
    checked(rms>50 and b>4*max(a,1),"Original audio missing or source trim incorrect")
    return {"rms_pcm16":round(rms,2),"trimmed_880hz_dominates_220hz":True}


def decoded_color(path):
    raw=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-ss","2",
        "-i",str(path),"-frames:v","1","-vf",
        "crop=64:64:(iw-64)/2:(ih-64)*0.30,scale=1:1",
        "-pix_fmt","rgb24","-f","rawvideo","-"],timeout=30)
    checked(len(raw)==3 and raw[1]>raw[0]+15 and raw[1]>raw[2]+15,
            "Decoded frame does not show selected green source footage")
    return list(raw)


def run(output):
    output=Path(output).resolve(strict=True)
    checked(output.is_dir() and not any(output.iterdir()),"Empty private output directory required")
    bound,trusted,edits=approved_fixture()
    with tempfile.TemporaryDirectory(prefix="f7-f4-native-") as tmp:
        base=Path(tmp)
        media=base/"source";media.mkdir(mode=0o700)
        encoded=base/"encoded";encoded.mkdir(mode=0o700)
        source=media/bound["manifest"]["assets"]["motionwalk"]["path"]
        generate_source(source)
        original=hashlib.sha256(source.read_bytes()).hexdigest()
        result=run_compiled_reel(bound["request"],bound["manifest"],media,encoded,
                                 timeout_seconds=720)
        movie=Path(result["file_path"])
        proof=verify_mp4(movie,duration=15,width=1080,height=1920,fps=24)
        digest=hashlib.sha256(movie.read_bytes()).hexdigest()
        checked(result["output_probe"]["sha256"]==digest and
                result["render_job_id"]==trusted["video_job_id"] and
                not result["fallback_events"],"Unbound or fallback output")
        checked(hashlib.sha256(source.read_bytes()).hexdigest()==original,
                "Original private fixture mutated")
        receipt={"version":"f7_f4_native_trim_cpu_fixture_v1",
                 "source_sha256":original,"output_sha256":digest,
                 "approved_fixture_trim_seconds":edits["scenes"][0]["trim_start"],
                 "actual_decoded_frame_rgb":decoded_color(movie),
                 "actual_decoded_audio":decoded_tone(movie),
                 "proof":proof,"render_wall_seconds":result["render_wall_seconds"],
                 "test_only":True,"actual_native_render_executed":True,
                 "actual_asr_executed":False,"multi_cut_or_broll_render_verified":False,
                 "hosted_acceptance":False,"retailer_publish_approved":False,
                 "gpu_used":False}
        destination=output/"synthetic-feature7-native.mp4"
        with movie.open("rb") as src,destination.open("xb") as dst:
            shutil.copyfileobj(src,dst,1024*1024)
        checked(hashlib.sha256(destination.read_bytes()).hexdigest()==digest,
                "Exported fixture differs from verified encoded bytes")
        (output/"receipt.json").write_text(json.dumps(receipt,indent=2,sort_keys=True)+"\n",
                                           encoding="utf-8")
        return receipt


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    args=parser.parse_args()
    print(json.dumps(run(args.output),sort_keys=True))
