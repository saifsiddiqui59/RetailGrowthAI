"""Feature2 creative plan -> Feature7 advisory constraints, with real producers.

The plan comes from the ACTUAL Feature2 builder and `to_feature7_review_inputs`;
gap and cutaway advisories come from the ACTUAL Feature7 `suggestGapCuts` and
`suggestOwnedCutaways`. Word timings are synthetic (no ASR, model, network or
GPU); this checks editing-rule enforcement, not speech recognition.
"""
import copy
from datetime import date
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "ai-agents/src") not in sys.path:
    sys.path.insert(0, str(ROOT / "ai-agents/src"))

from ai_agents.feature2_creative_plan import (  # noqa: E402
    build_creative_plan, to_feature7_review_inputs)
from ai_agents.planner import generate_campaign  # noqa: E402
from ai_agents.schemas import CampaignBrief  # noqa: E402

RETAILER = {"business_name": "Festive Boutique", "category": "clothing", "city": "Nagpur"}


def campaign_fixture():
    """Same deterministic planner input as tests/ai/test_feature2_creative_plan.py."""
    request = {
        "shop_id": str(uuid4()), "brief": "Festive kurti boutique collection for Diwali",
        "duration_days": 7, "start_date": date(2026, 12, 5).isoformat(),
        "timezone": "Asia/Kolkata", "language": "en-IN",
        "platforms": ["linkedin", "instagram"],
        "media_asset_ids": [str(uuid4()) for _ in range(3)],
    }
    return generate_campaign(CampaignBrief.from_dict(request), campaign_id=str(uuid4())), None

JS = r"""
import fs from 'node:fs';
import {suggestGapCuts} from './video-engine/feature7/gap_cut_advisory.mjs';
import {suggestOwnedCutaways} from './video-engine/feature7/semantic_suggestions.mjs';
import {constrainAdvisoriesToFeature2Plan} from './video-engine/feature7/feature2_plan_constraints.mjs';
const p=JSON.parse(fs.readFileSync(0,'utf8'));
try{
  const gap_preview=p.gap_preview??suggestGapCuts(p.gap_request);
  const cutaway_cues=p.cutaway_cues??suggestOwnedCutaways(p.cutaway_request);
  const out=constrainAdvisoriesToFeature2Plan({review_inputs:p.review_inputs,
    shop_id:p.shop_id,campaign_id:p.campaign_id,source_duration_ms:p.source_duration_ms,
    gap_preview,cutaway_cues});
  process.stdout.write(JSON.stringify({ok:true,out,raw_gaps:gap_preview.removable_gap_candidates.length,
    raw_cues:cutaway_cues.length}));
}catch(e){process.stdout.write(JSON.stringify({ok:false,name:e.constructor.name,message:e.message}));}
"""


def words_for(inputs):
    """Synthetic word timings spread through each planned voiceover segment."""
    out = []
    for seg in inputs["voiceover_segments"]:
        tokens = seg["text"].split()
        # Speak the first half early, pause, then the second half late in the scene.
        half = max(1, len(tokens) // 2)
        cursor = seg["start_ms"] + 300
        for i, tok in enumerate(tokens):
            if i == half:
                cursor = seg["start_ms"] + (seg["end_ms"] - seg["start_ms"]) // 2 + 1500
            out.append({"word": tok, "startMs": cursor, "endMs": cursor + 250})
            cursor += 300
    return out


@unittest.skipUnless(shutil.which("node"), "Node required")
class Feature7Feature2PlanConstraintTests(unittest.TestCase):
    def setUp(self):
        campaign, self.assets = campaign_fixture()
        plan = build_creative_plan(campaign=campaign, day_id=campaign["days"][0]["id"],
                                   retailer=RETAILER)
        self.inputs = to_feature7_review_inputs(plan)
        self.shop = self.inputs["shop_id"]
        self.campaign = self.inputs["campaign_id"]
        self.duration_ms = max(s["end_ms"] for s in self.inputs["voiceover_segments"])
        self.words = words_for(self.inputs)
        keyword = self.words[len(self.words) // 2]["word"].strip(".,").lower()
        self.request = {
            "review_inputs": self.inputs, "shop_id": self.shop, "campaign_id": self.campaign,
            "source_duration_ms": self.duration_ms,
            "gap_request": {"asset_id": "f4-render-of-plan", "source_scene_index": 0,
                            "words": self.words,
                            "source_duration_seconds": self.duration_ms / 1000,
                            "target_duration_seconds": 15, "max_removals": 16},
            "cutaway_request": {"shop_id": self.shop, "words": self.words, "max_cues": 12,
                                "approved_assets": [
                                    {"shop_id": self.shop, "asset_id": "owned-cutaway-1",
                                     "source": "retailer_upload", "issued_by": "trusted_server",
                                     "rights_status": "APPROVED", "active": True,
                                     "media_type": "image",
                                     "keywords": [w["word"].strip(".,").lower()
                                                  for w in self.words][:12]}]},
        }
        self.keyword = keyword

    def run_js(self, data):
        r = subprocess.run(["node", "--input-type=module", "-e", JS], input=json.dumps(data),
                           cwd=ROOT, text=True, capture_output=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_real_plan_caps_trims_keeps_windows_and_retimes_captions(self):
        res = self.run_js(self.request)
        self.assertTrue(res["ok"], res)
        out = res["out"]
        self.assertGreater(res["raw_gaps"], 0)
        self.assertEqual(out["creative_plan_sha256"], self.inputs["creative_plan_sha256"])
        limit = self.inputs["max_silence_trim_ms"]
        self.assertTrue(out["gap_cut_advisory"])
        for g in out["gap_cut_advisory"]:
            self.assertLessEqual(g["proposed_remove_ms"], limit)
            self.assertGreaterEqual(g["source_start_ms"], g["pause_start_ms"])
            self.assertLessEqual(g["source_end_ms"], g["pause_end_ms"])
            self.assertFalse(g["feature4_executable"])
            for w in self.words:  # never removes a spoken word
                self.assertFalse(w["startMs"] < g["source_end_ms"] and g["source_start_ms"] < w["endMs"])
        boundaries = {s["start_ms"] for s in self.inputs["voiceover_segments"][1:]}
        for g in out["gap_cut_advisory"]:
            self.assertFalse(any(g["source_start_ms"] < b < g["source_end_ms"] for b in boundaries))
        windows = self.inputs["broll_windows"]
        for c in out["cutaway_advisory"]:
            w = windows[c["broll_window_index"]]
            self.assertTrue(w["at_ms"] <= c["source_start_ms"] < w["at_ms"] + w["max_duration_ms"])
            self.assertLessEqual(c["source_end_ms"], w["at_ms"] + w["max_duration_ms"])
            self.assertEqual(c["mode"], "inset")
            self.assertTrue(c["preserve_original_audio"])
        self.assertTrue(out["cutaway_advisory"])
        self.assertEqual(len(out["cutaway_advisory"]) + len(out["dropped_cutaway_cues"]),
                         res["raw_cues"])
        self.assertEqual(len(out["retimed_caption_cues"]), len(self.inputs["caption_cues"]))
        removed = out["total_proposed_remove_ms"]
        self.assertEqual(out["trimmed_duration_ms"], self.duration_ms - removed)
        self.assertEqual(out["retimed_caption_cues"][-1]["end_ms"], self.duration_ms - removed)
        prev = 0
        for cue in out["retimed_caption_cues"]:
            self.assertGreaterEqual(cue["start_ms"], prev)
            self.assertGreaterEqual(cue["end_ms"], cue["start_ms"])
            prev = cue["end_ms"]
        self.assertFalse(out["approved"])
        self.assertFalse(out["feature4_executable"])
        self.assertEqual((out["network_calls"], out["model_calls"]), (0, 0))

    def test_zero_trim_plan_drops_every_removal(self):
        req = copy.deepcopy(self.request)
        req["review_inputs"]["max_silence_trim_ms"] = 0
        out = self.run_js(req)["out"]
        self.assertEqual(out["gap_cut_advisory"], [])
        self.assertEqual(out["total_proposed_remove_ms"], 0)
        self.assertEqual(out["retimed_caption_cues"][-1]["end_ms"],
                         self.inputs["caption_cues"][-1]["end_ms"])

    def test_cue_outside_window_or_second_in_window_dropped(self):
        req = copy.deepcopy(self.request)
        w = self.inputs["broll_windows"][0]
        base = {"asset_id": "owned-cutaway-1", "mode": "inset",
                "output_executable_by_feature4": False}
        req["cutaway_cues"] = [
            base | {"source_start_ms": 1000, "source_end_ms": 2000},
            base | {"source_start_ms": w["at_ms"] + 100, "source_end_ms": w["at_ms"] + 5000},
            base | {"source_start_ms": w["at_ms"] + 900, "source_end_ms": w["at_ms"] + 1500},
        ]
        out = self.run_js(req)["out"]
        self.assertEqual(len(out["cutaway_advisory"]), 1)
        self.assertEqual(out["cutaway_advisory"][0]["source_end_ms"],
                         w["at_ms"] + w["max_duration_ms"])
        self.assertEqual(sorted(d["reason"] for d in out["dropped_cutaway_cues"]),
                         ["outside_planned_broll_window", "planned_window_already_used"])

    def test_denials(self):
        cases = {
            "foreign shop": lambda r: r.update(shop_id="other-shop"),
            "foreign campaign": lambda r: r.update(campaign_id="other-campaign"),
            "extra field": lambda r: r["review_inputs"].update(approved=True),
            "missing field": lambda r: r["review_inputs"].pop("expected_script"),
            "bad plan hash": lambda r: r["review_inputs"].update(creative_plan_sha256="x" * 64),
            "voiceover not preserved": lambda r: r["review_inputs"].update(preserve_voiceover=False),
            "captions not preserved": lambda r: r["review_inputs"].update(preserve_captions=0),
            "huge trim": lambda r: r["review_inputs"].update(max_silence_trim_ms=60000),
            "overlapping windows": lambda r: r["review_inputs"]["broll_windows"].append(
                dict(r["review_inputs"]["broll_windows"][-1])),
            "footage shorter than plan": lambda r: r.update(source_duration_ms=5000),
            "executable cue": lambda r: r.update(cutaway_cues=[{
                "asset_id": "a", "source_start_ms": 10100, "source_end_ms": 10500,
                "output_executable_by_feature4": True}]),
            "gap preview of other footage": lambda r: r.update(gap_preview={
                "version": "feature7_silence_preview_v1", "source_duration_ms": 1,
                "removable_gap_candidates": []}),
        }
        for name, mutate in cases.items():
            with self.subTest(name):
                req = copy.deepcopy(self.request)
                mutate(req)
                res = self.run_js(req)
                self.assertFalse(res["ok"], res)
                self.assertEqual(res["name"], "EditValidationError")


if __name__ == "__main__":
    unittest.main()
