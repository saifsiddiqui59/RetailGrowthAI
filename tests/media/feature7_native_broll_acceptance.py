"""Native F4 fullscreen B-roll test, with synthetic original-audio provenance.

Actual source trim, image cutaway, audio extraction, approved fixture captions
and native MP4 decode. The NEW draft, narration and captions are separately
reviewed fixture rows, NOT hosted approval or a production F7 render endpoint.
"""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import shutil

from feature7_native_render_acceptance import (ROOT,checked,generate_source,
    decoded_tone,decoded_color)
from test_feature7_feature4_native_review_bridge import video_pair
from test_feature7_semantic import sample
from test_feature4_intent_compiler import OTHER
from fullscreen_broll_review import build_fullscreen_broll_review
from feature4_review_bridge import build_feature7_review_view
from feature4_intent_compiler import compile_approved_storyboard
from creative_contract import CreativeContractError,compile_creative_reel
from render_adapter import run_compiled_reel,verify_mp4

JS="""import fs from 'node:fs';
import {proposeUploadedFootageEdits} from './video-engine/feature7/autobroll_semantics.mjs';
process.stdout.write(JSON.stringify(proposeUploadedFootageEdits(JSON.parse(fs.readFileSync(0,'utf8')))));"""


def fixture(video_cutaway=False,cutaway_mode="fullscreen"):
    draft,snapshot=video_pair()
    draft["music_asset_id"]=None
    snapshot["brand"]["logo_asset_id"]=None
    snapshot["assets"]["photokurti"]["source_feature"]="retailer"
    if video_cutaway:
        snapshot["assets"]["photokurti"].update(kind="video",mime_type="video/mp4",
            object_path=snapshot["shop_id"]+"/feature4/cutaway-video.mp4")
    view=build_feature7_review_view(draft,snapshot)
    p=sample()
    p.update(shop_id=snapshot["shop_id"],campaign_id=snapshot["campaign_id"],
             draft=view["draft"])
    p["grants"][0].update(shop_id=p["shop_id"],asset_id="motionwalk")
    p["grants"][1].update(shop_id=p["shop_id"],asset_id="photokurti",
                           media_type="video" if video_cutaway else "image",has_audio=video_cutaway)
    p["footage"][0].update(asset_id="motionwalk",words=[
        {"word":"Welcome","startMs":5100,"endMs":5400},
        {"word":"store.","startMs":5500,"endMs":5900},
        {"word":"Blue","startMs":10000,"endMs":11000},
        {"word":"detail.","startMs":12000,"endMs":13000},
        {"word":"Sale","startMs":19300,"endMs":19600},
        {"word":"today.","startMs":19650,"endMs":20000}],
        broll_candidates=[{"startIdx":2,"endIdx":3,"mode":cutaway_mode,
                           "assetId":"photokurti"}])
    run=subprocess.run(["node","--input-type=module","-e",JS],cwd=ROOT,
        input=json.dumps(p),capture_output=True,text=True,check=True,timeout=20)
    proposal=json.loads(run.stdout)
    return draft,snapshot,proposal


def prepared(draft,snapshot,proposal):
    review=build_fullscreen_broll_review(draft,snapshot,proposal)
    checked(review["approved"] is False and review["renderable"] is False,
            "Proposal self-approved")
    next_draft=copy.deepcopy(review["proposed_draft"])
    current=copy.deepcopy(snapshot)
    checked([(s["start"],s["duration"],s["asset_id"]) for s in next_draft["scenes"]]==
            [(0.,5.,"motionwalk"),(5.,3.,"photokurti"),(8.,7.,"motionwalk")],
            "Unexpected B-roll timeline")
    checked(review["original_audio_extraction"]["start_ms"]==5000,"Wrong original audio trim")
    # This next step models a NEW separately reviewed server snapshot. In
    # production it MUST come from durable authorization, not this function.
    current["assets"]["originaldialogue"]={**current["assets"]["musicowned"],
        "mime_type":"audio/wav","object_path":current["shop_id"]+"/feature4/original-dialogue.wav",
        "rights_evidence":"Synthetic original decoded source audio; fixture only"}
    next_draft["voiceover_asset_id"]="originaldialogue"
    current["script"]["transcript"]=[{"start":5.0,"duration":3.0,"text":"Blue detail."}]
    return compile_approved_storyboard(next_draft,current),review,current


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frame(path,second,crop):
    return subprocess.check_output(["ffmpeg","-nostdin","-v","error","-ss",str(second),
        "-i",str(path),"-frames:v","1","-vf",crop,"-pix_fmt","rgb24",
        "-f","rawvideo","-"],timeout=30)


def audio_at(path,second):
    import array,math
    raw=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-ss",str(second),
        "-i",str(path),"-t","0.6","-map","0:a:0","-ac","1","-ar","16000",
        "-f","s16le","-"],timeout=30)
    pcm=array.array("h");pcm.frombytes(raw)
    if sys.byteorder!="little": pcm.byteswap()
    checked(len(pcm)>=9000,"Missing audio during cutaway")
    def energy(freq):
        s=sum(x*math.sin(2*math.pi*freq*i/16000) for i,x in enumerate(pcm))
        c=sum(x*math.cos(2*math.pi*freq*i/16000) for i,x in enumerate(pcm))
        return s*s+c*c
    rms=math.sqrt(sum(x*x for x in pcm)/len(pcm))
    checked(rms>50 and energy(880)>100*max(energy(220),1),"Original audio lost during B-roll")
    return round(rms,2)


def native(output,video_cutaway=False):
    output=Path(output).resolve(strict=True)
    checked(output.is_dir() and not any(output.iterdir()),"Empty private evidence directory required")
    d,s,p=fixture(video_cutaway)
    bound,review,current=prepared(d,s,p)
    with tempfile.TemporaryDirectory(prefix="f7-broll-native-") as tmp:
        root=Path(tmp);media=root/"media";media.mkdir(mode=0o700)
        encoded=root/"encoded";encoded.mkdir(mode=0o700)
        assets=bound["manifest"]["assets"]
        source=media/assets["motionwalk"]["path"]
        image=media/assets["photokurti"]["path"]
        wav=media/assets["originaldialogue"]["path"]
        generate_source(source)
        original=digest(source)
        # FFmpeg creates the test-only owned cutaway. No stock/customer assets.
        if video_cutaway:
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                "color=c=blue:s=320x568:r=24:d=2","-f","lavfi","-i",
                "color=c=cyan:s=320x568:r=24:d=2","-f","lavfi","-i",
                "sine=frequency=220:sample_rate=48000:duration=4",
                "-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0[v]","-map","[v]","-map","2:a:0",
                "-c:v","libx264","-preset","ultrafast","-threads","2","-pix_fmt","yuv420p",
                "-c:a","aac","-t","4",str(image)],check=True,capture_output=True,timeout=30)
        else:
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
                "color=c=blue:s=320x568","-frames:v","1","-threads","1",str(image)],
                check=True,capture_output=True,timeout=30)
        if video_cutaway:
            # Exact same production-side local helper tested in #1210.
            # The isolated callback represents a current authorized registry,
            # not real hosted membership or durable registration.
            js="""import fs from 'node:fs';
import {derivePrivateBrollAudio} from './video-engine/feature7/broll_audio_derivation.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8'));
const result=derivePrivateBrollAudio({...p,read_current_source:scope=>({...scope,
    rights_revision:p.rights_revision,active_membership:true,role:'OWNER',
    job_lease_current:true,revoked_at:null,private_root:p.root,relative_path:p.relative_path,
    sha256:p.source_sha256,start_ms:p.review.original_audio_extraction.start_ms,
    duration_ms:p.review.original_audio_extraction.duration_ms,issued_by:'trusted_server',
    source:'retailer_upload',active:true,rights_status:'APPROVED',media_type:'video',mime_type:'video/mp4'})});
fs.writeFileSync(p.wav,result.bytes,{flag:'wx',mode:0o600});
process.stdout.write(JSON.stringify(result.receipt));"""
            result=subprocess.run(["node","--input-type=module","-e",js],cwd=ROOT,
                input=json.dumps({"root":str(media),"relative_path":source.name,
                  "review":review,"source_sha256":original,"job_id":current["video_job_id"],
                  "rights_revision":"fixture-v1","wav":str(wav)}),
                capture_output=True,text=True,check=True,timeout=65)
            audio_receipt=json.loads(result.stdout)
            checked(audio_receipt["derived_audio_sha256"]==digest(wav) and
                    audio_receipt["source_sha256"]==original and
                    audio_receipt["approved"] is False,"Unbound original audio derivation")
        else:
            subprocess.run(["ffmpeg","-nostdin","-v","error","-ss","5","-i",str(source),
                "-t","15","-map","0:a:0","-ac","1","-ar","48000","-c:a","pcm_s16le",str(wav)],
                check=True,capture_output=True,timeout=30)
        before={key:digest(media/row["path"]) for key,row in assets.items()}
        project=compile_creative_reel(bound["request"],bound["manifest"],media,root/"composition")
        html=(project/"index.html").read_text()
        checked(html.count('id="approved-voiceover"')==1 and
                html.count('class="clip spoken-caption"')==1 and "Blue detail." in html,
                "Original audio or approved caption missing in native composition")
        result=run_compiled_reel(bound["request"],bound["manifest"],media,encoded,
                                timeout_seconds=720)
        movie=Path(result["file_path"])
        proof=verify_mp4(movie,duration=15,width=1080,height=1920,fps=24)
        sha=digest(movie)
        checked(result["output_probe"]["sha256"]==sha and
                result["render_job_id"]==current["video_job_id"] and
                not result["fallback_events"],"Unbound native output")
        colors=[]
        for sec,channel in [(2,1),(6.5,2),(10,1)]:
            rgb=frame(movie,sec,"crop=64:64:(iw-64)/2:(ih-64)*0.30,scale=1:1")
            checked(len(rgb)==3 and rgb[channel]>max(rgb[i] for i in range(3) if i!=channel)+15,
                    "Decoded original/cutaway sequence incorrect")
            colors.append(list(rgb))
        if video_cutaway:
            rgb=frame(movie,7.5,"crop=64:64:(iw-64)/2:(ih-64)*0.30,scale=1:1")
            checked(len(rgb)==3 and rgb[1]>rgb[0]+50 and rgb[2]>rgb[0]+50,
                    "Moving cutaway did not show its later cyan frame")
            colors.append(list(rgb))
        audio=[audio_at(movie,t) for t in (2,6,10)]
        # Caption is visible on a blue background. Count near-white pixels in
        # the caption area vs. an adjacent non-caption source-frame region.
        crop="crop=900:300:(iw-900)/2:950"
        raw=frame(movie,6.5,crop)
        checked(len(raw)==900*300*3,"Incomplete decoded caption region")
        white=sum(1 for i in range(0,len(raw),3) if min(raw[i:i+3])>220)
        checked(white>100,"No visible caption glyphs in decoded cutaway")
        checked(digest(source)==original and before=={
            key:digest(media/row["path"]) for key,row in assets.items()},"Source bytes mutated")
        receipt={"version":"f7_native_fullscreen_broll_fixture_v1",
            "proof":proof,"output_sha256":sha,"source_sha256":original,
            "derived_audio_sha256":before["originaldialogue"],"decoded_rgb":colors,
            "decoded_audio_rms_before_during_after":audio,"caption_white_pixel_count":white,
            "render_wall_seconds":result["render_wall_seconds"],
            "native_fullscreen_broll_executed":True,"cutaway_kind":"video" if video_cutaway else "image",
            "caption_pixels_verified":True,
            "synthetic_original_audio_preserved":True,"test_only":True,
            "actual_speech_or_model_quality_verified":False,"hosted_acceptance":False,
            "customer_approved":False,"gpu_used":False}
        target=output/"synthetic-feature7-broll.mp4"
        with movie.open("rb") as src,target.open("xb") as dst:
            shutil.copyfileobj(src,dst,1024*1024)
        checked(digest(target)==sha,"Evidence output changed")
        (output/"receipt.json").write_text(json.dumps(receipt,sort_keys=True)+"\n")
        return receipt


if __name__=="__main__":
    print(json.dumps(native(sys.argv[1],video_cutaway="--video" in sys.argv[2:]),sort_keys=True))
