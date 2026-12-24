"""Actual Earshot -> existing F4 composition -> native HyperFrames render.
All media and approval rows in this script are synthetic test fixtures.
"""
import array,json,math,shutil,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"video-engine"),str(ROOT/"tests/media")]
from oss_media_cpu_qualification import fetch,run
from production_extensions import render_earshot_cue,digest
from free_cpu_policy import require_free_route
from oss_sfx_handoff import compile_reviewed_sfx
from test_oss_sfx_handoff import fixture,reviewed
from feature4_intent_compiler import compile_approved_storyboard
from render_adapter import verify_mp4

def rms(path,start,seconds):
    raw=run(["ffmpeg","-v","error","-nostdin","-ss",str(start),"-i",str(path),"-t",str(seconds),
             "-vn","-ac","1","-ar","48000","-f","s16le","-"],timeout=25)
    s=array.array("h",raw)
    if sys.byteorder!="little":s.byteswap()
    if len(s)<int(seconds*47000):raise RuntimeError("Missing AAC samples")
    return math.sqrt(sum(x*x for x in s)/len(s))

def main(root):
    for op,e in (("sound_effect","earshot"),("compose","hyperframes")):
        require_free_route(operation=op,engine=e,execution="github_standard_public_cpu",enabled=True)
    source=fetch("earshot",root);venv=root/"venv"
    run([sys.executable,"-m","venv",str(venv)])
    run([str(venv/"bin/python"),"-m","pip","install","--no-input",str(source)],timeout=360)
    cue=render_earshot_cue(cue="transition",duration_seconds=.8,seed=42,output_dir=root,
                            executable=venv/"bin/earshot",enabled=True)
    d,s=fixture();b=compile_approved_storyboard(d,s)
    staged=root/"staged";staged.mkdir()
    shutil.copyfile(cue["path"],staged/b["manifest"]["assets"]["transition"]["path"])
    review=reviewed(d,s,cue)
    result=compile_reviewed_sfx(draft=d,snapshot=s,review=review,trusted_review_sha256=digest(review),
                                 asset_root=staged,composition_dir=root/"composition",
                                 execution="github_standard_public_cpu",enabled=True)
    print(json.dumps({"status":"COMPILED","sha256":result["wav_sha256"],"synthetic":True}),flush=True)
    output=root/"final.mp4"
    run(["node",str(ROOT/"video-engine/hyperframes/render.mjs"),result["project"],str(output)],timeout=420)
    verified=verify_mp4(output,duration=15,width=540,height=960,fps=24)
    before=rms(output,2,.6);effect=rms(output,5,.8);after=rms(output,11,.6)
    if not (effect>100 and effect>10*max(before,after,1)):
        raise RuntimeError(f"Effect missing or wrongly timed: {before}, {effect}, {after}")
    print(json.dumps({"status":"PASS","engine":"earshot_hyperframes","synthetic":True,"proof":verified,
                      "rms_pcm16":{"before":before,"effect":effect,"after":after}},sort_keys=True))
if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="oss-sfx-compose-") as tmp:main(Path(tmp))
