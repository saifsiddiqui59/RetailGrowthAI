"""Feature7 "Auto-edit this video" producer: job orchestration and review engine.

Real FFmpeg media and the real F4 bridge / F7 review engine. The speech model
is replaced ONLY here by a test transcriber (real decoding is covered by
retailgrowthai-f7-real-asr.yml); every other step is the production code.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "video-engine", ROOT / "video-engine/feature7"):
    sys.path.insert(0, str(p))
import review_producer_job as job  # noqa: E402

HARNESS = r"""
import fs from 'node:fs';
import {produceReview} from './video-engine/feature7/review_producer.mjs';
import {normalizeWhisperx} from './video-engine/feature7/transcript_adapter.mjs';
import {sealTranscriptEvidence} from './video-engine/feature7/transcript_evidence.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8'));
// TEST transcriber: words with a 2.5 s pause, sealed exactly like the real one.
const fake=(a)=>{
  const segments=[{words:[['Welcome',0.4,0.9],['to',0.95,1.1],['our',1.15,1.4],['store',1.45,2.0],
    ['Big',4.6,4.9],['sale',4.95,5.4],['today',5.45,6.0],['everything',6.1,6.8],['twenty',6.9,7.3],
    ['percent',7.35,7.9],['off',7.95,8.3]].map(([word,start,end])=>({word,start,end}))}];
  const n=normalizeWhisperx({shop_id:a.shop_id,asset_id:a.asset_id,source_sha256:a.expected_sha256,
    source_duration_seconds:16,transcript:{segments}});
  const evidence=sealTranscriptEvidence({key:a.evidence_key,now_ms:a.now_ms,data:{shop_id:a.shop_id,
    asset_id:a.asset_id,job_id:a.job_id,source_sha256:a.expected_sha256,transcript_sha256:n.transcript_sha256,
    model_id:'faster_whisper_small_cpu_int8',issued_at_ms:a.now_ms,expires_at_ms:a.now_ms+60000}});
  return {...n,evidence,model_id:'faster_whisper_small_cpu_int8',transcription_status:'real_local_cpu_decoder_output',
    language:'en',actual_decode_wall_seconds:1,actual_decode_realtime_factor:0.1,model_revision:'test'};
};
try{process.stdout.write(JSON.stringify(produceReview(p,{transcribe:fake})));}
catch(e){process.stdout.write(JSON.stringify({error:String(e.stack||e.message)}));}
"""


def _ids():
    return {k: str(uuid4()) for k in ("shop", "campaign", "actor", "request", "asset", "approval", "token", "review")}


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe") and shutil.which("node"),
                     "Requires real FFmpeg and Node")
class Feature7ReviewProducerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="f7-producer-")
        cls.video = Path(cls.tmp.name) / "upload.mp4"
        run = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                              "color=c=navy:s=360x640:r=24:d=16", "-f", "lavfi", "-i",
                              "sine=f=300:d=16", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
                              "-pix_fmt", "yuv420p", "-c:a", "aac", str(cls.video)],
                             capture_output=True, text=True, timeout=60)
        if run.returncode:
            raise RuntimeError(run.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.i = _ids()
        self.path = f"{self.i['shop']}/uploads/{uuid4()}.mp4"
        self.calls = []
        self.failed = None
        self.rights_ok = True
        outer = self

        class Deps:
            def claim(self, shop, req):
                outer.calls.append("claim")
                return {"attempt_token": outer.i["token"], "actor_id": outer.i["actor"], "shop_id": shop,
                        "campaign_id": outer.i["campaign"], "object_path": outer.path}

            def rpc(self, name, body):
                outer.calls.append(name)
                if name == "feature7_read_upload_generation":
                    return {"object_path": outer.path, "source_bytes": outer.video.stat().st_size,
                            "object_id": str(uuid4()), "object_updated_at": "2026-12-02T00:00:00Z"}
                if name == "feature7_auto_edit_provision_rights":
                    outer.provisioned = body
                    return outer.rights_ok
                if name == "feature7_register_verified_video":
                    outer.registered = body
                    return outer.i["asset"]
                if name == "feature7_stage_verified_review":
                    outer.staged = body
                    return {"review_id": outer.i["review"], "state": "PENDING"}
                if name == "feature7_attach_review_draft":
                    outer.attached = body
                    return True
                raise AssertionError(name)

            def download(self, shop, key, dest):
                outer.calls.append("download")
                shutil.copyfile(outer.video, dest)

            def snapshot(self, shop, campaign, req, asset, key):
                return {"shop_id": shop, "campaign_id": campaign, "video_job_id": req,
                        "approval_id": outer.i["approval"], "idempotency_key": "feature7-auto-" + req,
                        "script": {"source_feature": "feature2", "approved": True, "approval_id": outer.i["approval"],
                                   "approved_text": ["Diwali sale", "20% off", "Visit today"], "cta": "Visit today"},
                        "brand": {"shop_name": "Test", "primary_color": "#202020", "logo_asset_id": None},
                        "assets": {asset: {"shop_id": shop, "kind": "video", "source_feature": "retailer",
                                           "approved": True, "storage_bucket": "retailgrowth-media",
                                           "object_path": key, "mime_type": "video/mp4",
                                           "license_name": "owned", "rights_evidence": "Retailer-declared",
                                           "rights_source": "Retailer upload"}}}

            def fail(self, shop, req, token, reason):
                outer.failed = reason
                return True

            def finish(self, shop, req, token, review):
                outer.calls.append("finish")
                return review == outer.i["review"]

        self.deps = Deps()

    def producer(self, payload):
        out = subprocess.run(["node", "--input-type=module", "-e", HARNESS], cwd=ROOT,
                             input=json.dumps(payload), capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        if "error" in data:
            raise job.Feature7ProducerError("review_engine_failed: " + data["error"][:200])
        return data

    def run_job(self, **kw):
        return job.process_feature7_auto_edit(self.i["shop"], self.i["request"], deps=self.deps,
                                              asr={"python_bin": "/x", "model_dir": "/x", "model_manifest": "/x"},
                                              producer=kw.get("producer", self.producer),
                                              shorts=kw.get("shorts"))

    def test_preview_shorts_are_saved_inside_the_attempt_and_never_block_the_review(self):
        cfg = {"python": "/x", "face_model": "/x", "fontsdir": "/x", "ffmpeg": "/x", "ffprobe": "/x"}
        uploads, saves = [], []

        def producer(payload):
            # The real review engine; the rendered Shorts are covered by
            # test_feature7_shorts_producer.mjs, so only their files are faked here.
            out = Path(payload["shorts"]["out_dir"])
            self.assertEqual(oct(out.stat().st_mode & 0o777), "0o700")
            data = self.producer({k: v for k, v in payload.items() if k != "shorts"})
            items = []
            for n, crop in ((1, "FACE_TRACK"), (2, "CENTER"), (3, "FIT")):
                media = out / (f"short-0{n}.captioned.mp4")
                media.write_bytes(b"mp4-%d" % n)
                (out / f"short-0{n}.srt").write_text(f"1\n00:00:00,000 --> 00:00:01,000\nSale {n}\n")
                items.append({"index": n, "start_ms": 1000 * n, "end_ms": 1000 * n + 9000, "crop_mode": crop,
                              "media": media.name, "media_sha256": hashlib.sha256(media.read_bytes()).hexdigest(),
                              "subtitles": f"short-0{n}.srt", "captions_burned": True})
            items[2]["media_sha256"] = "0" * 64  # changed bytes are never uploaded
            data["shorts"] = {"version": "feature7_shorts_v1", "shorts": items}
            return data

        rpc = self.deps.rpc

        def deps_rpc(name, body):
            if name == "feature7_shorts_save":
                self.calls.append(name)
                saves.append(body)
                return body["p_short"]
            return rpc(name, body)

        def upload_short(shop, short_id, media, token):
            uploads.append(Path(media).name)
            return f"{shop}/renders/{short_id}/{token}.mp4"

        self.deps.rpc, self.deps.upload_short = deps_rpc, upload_short
        result = self.run_job(producer=producer, shorts=cfg)
        self.assertEqual(result["status"], "STAGED", (result, self.failed))
        self.assertEqual(result["shorts_saved"], 2)
        self.assertEqual(uploads, ["short-01.captioned.mp4", "short-02.captioned.mp4"])
        self.assertEqual([b["p_crop"] for b in saves], ["FACE_TRACK", "CENTER"])
        self.assertTrue(all(b["p_token"] == self.i["token"] and b["p_request"] == self.i["request"] for b in saves))
        self.assertIn("Sale 1", saves[0]["p_subtitles"])
        # Saved after the review is attached and while the attempt still holds the request.
        self.assertLess(self.calls.index("feature7_attach_review_draft"), self.calls.index("feature7_shorts_save"))
        self.assertEqual(self.calls[-1], "finish")

        # A storage failure on the previews still settles the review.
        self.calls.clear()
        saves.clear()
        self.i["request"] = str(uuid4())

        def broken_upload(*a):
            raise OSError("storage down")
        self.deps.upload_short = broken_upload
        result = self.run_job(producer=producer, shorts=cfg)
        self.assertEqual((result["status"], result["shorts_saved"]), ("STAGED", 0))
        self.assertEqual(self.calls[-1], "finish")

    def test_upload_becomes_pending_review_with_pause_trim(self):
        result = self.run_job()
        self.assertEqual(result["status"], "STAGED", (result, self.failed))
        self.assertEqual(self.calls[:3], ["claim", "feature7_read_upload_generation", "download"])
        self.assertEqual(self.calls[-3:], ["feature7_stage_verified_review", "feature7_attach_review_draft", "finish"])
        sha = hashlib.sha256(self.video.read_bytes()).hexdigest()
        self.assertEqual(self.registered["p_sha"], sha)
        # Owner rights are recorded for the exact verified bytes, before registration.
        self.assertLess(self.calls.index("feature7_auto_edit_provision_rights"),
                        self.calls.index("feature7_register_verified_video"))
        self.assertEqual(self.provisioned["p_sha"], sha)
        self.assertEqual(self.provisioned["p_token"], self.i["token"])
        self.assertEqual(self.provisioned["p_rights_sha"], self.registered["p_rights_sha"])
        self.assertEqual(self.staged["p_ids"], [self.i["asset"]])
        proposal = self.staged["p_proposal"]
        self.assertIs(proposal["approved"], False)
        self.assertIs(proposal["renderable"], False)
        self.assertEqual(proposal["review_draft"]["scenes"][0]["asset_id"], self.i["asset"])
        gaps = [g for a in proposal["silence_jump_cut_advisory"] for g in a["removable_gap_candidates"]]
        self.assertTrue(any(g["proposed_remove_ms"] >= 2000 for g in gaps), gaps)
        draft = json.loads(self.attached["p_draft"])
        self.assertEqual(hashlib.sha256(self.attached["p_draft"].encode()).hexdigest(),
                         self.staged["p_draft"])
        self.assertEqual(draft["scenes"][0]["headline"], "Diwali sale")
        self.assertEqual(draft["duration_seconds"], 15)

    def test_definitive_problems_settle_failed_with_a_bounded_reason(self):
        def broken(payload):
            raise job.Feature7ProducerError("no_speech_found")
        self.assertEqual(self.run_job(producer=broken)["status"], "FAILED")
        self.assertEqual(self.failed, "no_speech_found")
        self.assertNotIn("feature7_stage_verified_review", self.calls)

    def test_changed_upload_size_is_refused_before_registration(self):
        original = self.deps.download
        self.deps.download = lambda shop, key, dest: (original(shop, key, dest), Path(dest).open("ab").write(b"x"))
        self.assertEqual(self.run_job()["status"], "FAILED")
        self.assertEqual(self.failed, "video_changed_during_upload")
        self.assertNotIn("feature7_register_verified_video", self.calls)

    def test_without_the_owner_declaration_nothing_is_registered(self):
        self.rights_ok = False
        self.assertEqual(self.run_job()["status"], "FAILED")
        self.assertEqual(self.failed, "confirm_video_ownership")
        self.assertNotIn("feature7_register_verified_video", self.calls)

    def test_queue_message_is_two_canonical_uuids_only(self):
        good = self.i["shop"] + ":" + self.i["request"]
        self.assertEqual(job.parse_queue_message(good), (self.i["shop"], self.i["request"]))
        for bad in (good.upper(), good + " ", "x" * 73, self.i["shop"] + "/" + self.i["request"]):
            with self.assertRaises(ValueError):
                job.parse_queue_message(bad)

    def test_short_or_silent_videos_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            short = Path(tmp) / "s.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "color=c=black:s=160x288:r=10:d=5", "-c:v", "libx264", "-preset",
                            "ultrafast", str(short)], check=True, timeout=60)
            with self.assertRaises(job.Feature7ProducerError) as err:
                job.probe(short)
            self.assertEqual(err.exception.code, "no_speech_audio")




class ShortsRuntimeFlagTests(unittest.TestCase):
    def test_shorts_stay_off_unless_exactly_true_and_provisioned(self):
        self.assertIsNone(job.shorts_runtime_from_env({}))
        self.assertIsNone(job.shorts_runtime_from_env({"FEATURE7_SHORTS_ENABLED": "false"}))
        with self.assertRaises(ValueError):
            job.shorts_runtime_from_env({"FEATURE7_SHORTS_ENABLED": "1"})
        with self.assertRaises(RuntimeError):
            job.shorts_runtime_from_env({"FEATURE7_SHORTS_ENABLED": "true", "FEATURE7_SHORTS_PYTHON": "/nope"})
        env = {"FEATURE7_SHORTS_ENABLED": "true"}
        for k in ("PYTHON", "FACE_MODEL", "FONTS", "FFMPEG", "FFPROBE"):
            env["FEATURE7_SHORTS_" + k] = sys.executable
        self.assertEqual(set(job.shorts_runtime_from_env(env)), {"python", "face_model", "fontsdir", "ffmpeg", "ffprobe"})

if __name__ == "__main__":
    unittest.main()
