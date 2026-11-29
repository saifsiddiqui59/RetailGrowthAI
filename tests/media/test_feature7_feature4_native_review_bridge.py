"""Exercise actual F7 producer -> F4 compiler, with synthetic trust only."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "video-engine"))
sys.path.insert(0, str(ROOT / "video-engine" / "feature7"))
from creative_contract import CreativeContractError, render_inputs, compile_creative_reel
from professional import VideoPlanError
from feature4_edit_execution import execute_approved_edit, edit_decision_fingerprint
from feature4_review_bridge import build_feature7_review_view
from test_feature4_intent_compiler import pair, OTHER
from test_feature7_semantic import sample

JS = r"""
import fs from 'node:fs';
import {proposeUploadedFootageEdits} from './video-engine/feature7/autobroll_semantics.mjs';
import {sealHumanEditApproval,buildFeature4EditHandoff} from './video-engine/feature7/review_fence.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8'));
const proposal=proposeUploadedFootageEdits(p.input);
const key=Buffer.alloc(32,12); // isolated fixture, never an actual credential
const context={shop_id:p.input.shop_id,campaign_id:p.input.campaign_id,
 reviewer_id:'fixture-owner',role:'OWNER',active_membership:true,
 video_rights_current:true,revision:1,source_snapshot_sha256:'a'.repeat(64)};
const args={proposal,draft:p.input.draft,context,key,
 canonical_draft_sha256:p.canonical,now_ms:1000000};
const receipt=sealHumanEditApproval({...args,approval_id:'fixture-approval'});
const handoff=buildFeature4EditHandoff({...args,receipt});
process.stdout.write(JSON.stringify({proposal,handoff}));
"""


def video_pair():
    draft, trusted = pair()
    draft["duration_seconds"] = 15
    draft["scenes"] = [{"start":0,"duration":15,"headline":"Diwali Fashion",
                        "asset_id":"motionwalk","trim_start":0,"mute_source":False}]
    trusted["assets"]["motionwalk"]["source_feature"] = "retailer"
    return draft, trusted


@unittest.skipUnless(shutil.which("node"), "Node required")
class Feature7NativeF4BridgeTests(unittest.TestCase):
    def test_real_producer_and_consumer_share_exact_canonical_draft(self):
        draft, trusted = video_pair()
        original = copy.deepcopy(draft)
        view = build_feature7_review_view(draft, trusted)
        self.assertFalse(view["approved"])
        self.assertFalse(view["renderable"])
        p = sample()
        p.update(shop_id=trusted["shop_id"], campaign_id=trusted["campaign_id"],
                 draft=view["draft"])
        p["grants"] = [p["grants"][0]]
        p["grants"][0].update(shop_id=p["shop_id"], asset_id="motionwalk")
        p["footage"][0].update(asset_id="motionwalk", broll_candidates=[])
        run = subprocess.run(["node","--input-type=module","-e",JS],
            input=json.dumps({"input":p,"canonical":view["canonical_draft_sha256"]}),
            cwd=ROOT,text=True,capture_output=True,timeout=15)
        self.assertEqual(run.returncode,0,run.stderr)
        out=json.loads(run.stdout)
        self.assertFalse(out["proposal"]["approved"])
        edits=out["handoff"]["approved_edits"]
        # Simulate persistence of the exact signed decision in an isolated test.
        # Actual human approval, transaction and current rights are not proven.
        trusted["edit_plan"]=out["handoff"]["snapshot_edit_plan"]
        trusted["edit_decision_sha256"]=edit_decision_fingerprint(edits)
        result=execute_approved_edit(draft,trusted,edits)
        lowered=render_inputs(result["request"],result["manifest"])
        scene=lowered.plan["scenes"][0]
        self.assertEqual(scene["asset_id"],"motionwalk")
        self.assertEqual(scene["duration"],15)
        self.assertEqual(scene["trim_start"],edits["scenes"][0]["trim_start"])
        self.assertFalse(scene["mute_source"])
        self.assertEqual(draft,original)
        self.assertEqual(result["lineage"]["source_edit_approval"],"fixture-approval")
        for mutate in (
            lambda d,s,e:e["scenes"][0].update(trim_start=2.5),
            lambda d,s,e:s["assets"]["motionwalk"].update(approved=False),
            lambda d,s,e:s["assets"]["motionwalk"].update(shop_id=OTHER),
            lambda d,s,e:d["scenes"][0].update(headline="Visit Our Store"),
            lambda d,s,e:s.pop("edit_decision_sha256"),
        ):
            d,s,e=copy.deepcopy((draft,trusted,edits))
            mutate(d,s,e)
            with self.assertRaises(CreativeContractError):
                execute_approved_edit(d,s,e)

    @unittest.skipUnless(all(shutil.which(x) for x in ("ffmpeg","ffprobe")),
                         "Requires actual CPU video codecs")
    def test_real_local_composition_preserves_audio_and_rejects_short_source(self):
        draft, trusted = video_pair()
        draft["music_asset_id"]=None
        trusted["brand"]["logo_asset_id"]=None
        view=build_feature7_review_view(draft,trusted)
        p=sample()
        p.update(shop_id=trusted["shop_id"],campaign_id=trusted["campaign_id"],
                 draft=view["draft"])
        p["grants"]=[p["grants"][0]]
        p["grants"][0].update(shop_id=p["shop_id"],asset_id="motionwalk")
        p["footage"][0].update(asset_id="motionwalk",broll_candidates=[])
        run=subprocess.run(["node","--input-type=module","-e",JS],
            input=json.dumps({"input":p,"canonical":view["canonical_draft_sha256"]}),
            cwd=ROOT,text=True,capture_output=True,timeout=15)
        self.assertEqual(run.returncode,0,run.stderr)
        handoff=json.loads(run.stdout)["handoff"]
        edits=handoff["approved_edits"]
        trusted["edit_plan"]=handoff["snapshot_edit_plan"]
        trusted["edit_decision_sha256"]=edit_decision_fingerprint(edits)
        result=execute_approved_edit(draft,trusted,edits)
        with tempfile.TemporaryDirectory(prefix="f7-f4-real-composition-") as folder:
            base=Path(folder)
            source_root=base/"private"
            source_root.mkdir()
            media_path=source_root/result["manifest"]["assets"]["motionwalk"]["path"]
            def generate(seconds):
                subprocess.run(["ffmpeg","-nostdin","-v","error","-y",
                    "-f","lavfi","-i","color=c=purple:s=160x288:r=10",
                    "-f","lavfi","-i","sine=frequency=440:sample_rate=16000",
                    "-t",str(seconds),"-c:v","libx264","-preset","ultrafast",
                    "-threads","1","-c:a","aac","-pix_fmt","yuv420p",str(media_path)],
                    check=True,capture_output=True,timeout=30)
            generate(20)
            digest=hashlib.sha256(media_path.read_bytes()).hexdigest()
            package=compile_creative_reel(result["request"],result["manifest"],
                                          source_root,base/"composition")
            html=(package/"index.html").read_text(encoding="utf-8")
            self.assertIn('data-has-audio="true"',html)
            trim=edits["scenes"][0]["trim_start"]
            lowered=render_inputs(result["request"],result["manifest"])
            self.assertEqual(lowered.plan["scenes"][0]["trim_start"],trim)
            self.assertIn('data-media-start="'+str(trim)+'"',html)
            staged=list((package/"assets").glob("*.mp4"))
            self.assertEqual(len(staged),1)
            self.assertEqual(hashlib.sha256(staged[0].read_bytes()).hexdigest(),digest)
            self.assertEqual(hashlib.sha256(media_path.read_bytes()).hexdigest(),digest)
            generate(2)
            with self.assertRaisesRegex(VideoPlanError,"trim exceeds source duration"):
                compile_creative_reel(result["request"],result["manifest"],
                                      source_root,base/"too-short")

    def test_bridge_denies_non_retailer_and_foreign_sources(self):
        for mutate in (
            lambda d,s:s["assets"]["motionwalk"].update(source_feature="feature5"),
            lambda d,s:s["assets"]["motionwalk"].update(approved=False),
            lambda d,s:s["assets"]["motionwalk"].update(shop_id=OTHER),
            lambda d,s:d["scenes"][0].update(asset_id="photokurti",trim_start=None),
        ):
            d,s=video_pair()
            mutate(d,s)
            with self.assertRaises(CreativeContractError):
                build_feature7_review_view(d,s)


if __name__=="__main__":
    unittest.main()
