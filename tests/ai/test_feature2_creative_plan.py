"""Feature #2 creative plan v1 -> real F3, F4, F5 and F7 consumer contracts.

Offline only: deterministic planner fixtures, no network, model, GPU or billing.
Each projection is fed to the ACTUAL downstream validator, not a local mock.
"""
import copy
import sys
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
for extra in ("ai-agents/src", "poster-engine", "azure-functions/campaign-api", ""):
    path = str(ROOT / extra)
    if path not in sys.path:
        sys.path.insert(0, path)

from ai_agents.feature2_creative_plan import (  # noqa: E402
    SCHEMA, CreativePlanError, build_creative_plan, to_feature3_poster_brief,
    to_feature4_render_source, to_feature5_motion_directions,
    to_feature7_review_inputs, validate_creative_plan,
)
from ai_agents.planner import generate_campaign  # noqa: E402
from ai_agents.feature2_music_recommender import recommend_audio  # noqa: E402
from ai_agents.schemas import CampaignBrief  # noqa: E402

SHA = "a" * 64


def campaign_fixture(brief="Festive kurti boutique collection for Diwali", offer=None):
    shop = str(uuid4())
    assets = [str(uuid4()) for _ in range(3)]
    request = {
        "shop_id": shop, "brief": brief, "duration_days": 7,
        "start_date": date(2026, 12, 5).isoformat(), "timezone": "Asia/Kolkata",
        "language": "en-IN", "platforms": ["linkedin", "instagram"],
        "media_asset_ids": assets,
    }
    if offer:
        request["offer"] = offer
    return generate_campaign(CampaignBrief.from_dict(request), campaign_id=str(uuid4())), assets


RETAILER = {"business_name": "Festive Boutique", "category": "clothing", "city": "Nagpur"}


class CreativePlanTests(unittest.TestCase):
    def setUp(self):
        self.campaign, self.assets = campaign_fixture()
        self.day = self.campaign["days"][2]
        self.plan = build_creative_plan(campaign=self.campaign, day_id=self.day["id"],
                                        retailer=RETAILER)

    def test_plan_is_complete_deterministic_draft(self):
        plan = self.plan
        self.assertEqual(plan["schema"], SCHEMA)
        again = build_creative_plan(campaign=self.campaign, day_id=self.day["id"],
                                    retailer=RETAILER)
        self.assertEqual(plan, again)
        self.assertEqual(plan["review"]["state"], "DRAFT")
        self.assertFalse(plan["review"]["can_publish"])
        self.assertFalse(plan["review"]["gpu_enabled"])
        self.assertEqual(plan["review"]["paid_calls_performed"], 0)
        for section in ("strategy", "script", "voiceover", "captions", "storyboard",
                        "music", "poster", "motion", "editing"):
            self.assertTrue(plan[section], section)
        scenes = plan["storyboard"]["scenes"]
        saved = self.day["instagram"]["reel"]["storyboard"]
        self.assertEqual([(s["start_seconds"], s["duration_seconds"], s["asset_id"],
                           s["overlay_text"]) for s in scenes],
                         [(s["start_seconds"], s["duration_seconds"], s["asset_id"],
                           s["overlay_text"]) for s in saved])
        self.assertEqual(plan["captions"]["cues"][-1]["end_ms"], 30_000)
        self.assertEqual(len(plan["motion"]["shots"]), 6)
        self.assertIn("Nagpur", plan["strategy"]["audience"])

    def test_no_invented_prices_discounts_or_claims(self):
        text = " ".join([self.plan["voiceover"]["full_text"],
                         self.plan["poster"]["headline"], self.plan["poster"]["visual_brief"]])
        for banned in ("%", "₹", "Rs", "guaranteed", "best in", "free delivery"):
            self.assertNotIn(banned, text)
        self.assertIsNone(self.plan["poster"]["offer_text"])
        with_offer = build_creative_plan(
            campaign=self.campaign, day_id=self.day["id"],
            retailer={**RETAILER, "verified_offer": "10% off selected kurtis"})
        self.assertEqual(with_offer["poster"]["offer_text"], "10% off selected kurtis")
        self.assertNotEqual(with_offer["plan_sha256"], self.plan["plan_sha256"])

    def test_tamper_unknown_fields_and_self_approval_denied(self):
        edited = copy.deepcopy(self.plan)
        edited["voiceover"]["full_text"] = "Buy now, 90% off"
        with self.assertRaises(CreativePlanError):
            validate_creative_plan(edited)
        approved = copy.deepcopy(self.plan)
        approved["review"]["can_publish"] = True
        with self.assertRaises(CreativePlanError):
            validate_creative_plan(approved)
        extra = copy.deepcopy(self.plan)
        extra["browser_approval"] = True
        with self.assertRaises(CreativePlanError):
            validate_creative_plan(extra)
        for bad in ({**RETAILER, "price": "999"}, {**RETAILER, "category": "liquor"},
                    {**RETAILER, "business_name": "<script>"},
                    {**RETAILER, "city": "https://evil.example"}):
            with self.assertRaises(CreativePlanError):
                build_creative_plan(campaign=self.campaign, day_id=self.day["id"], retailer=bad)

    def test_foreign_day_and_nondraft_campaign_denied(self):
        other, _ = campaign_fixture()
        with self.assertRaises(CreativePlanError):
            build_creative_plan(campaign=self.campaign, day_id=other["days"][0]["id"],
                                retailer=RETAILER)
        failed = copy.deepcopy(self.campaign)
        failed["status"] = "FAILED"
        with self.assertRaises(CreativePlanError):
            build_creative_plan(campaign=failed, day_id=self.day["id"], retailer=RETAILER)

    def test_music_discovery_is_review_only(self):
        candidates = [{
            "audio_id": "stock-1", "source": "pixabay_music",
            "evidence_url": "https://pixabay.com/music/", "title": "Elegant boutique instrumental",
            "description": "elegant festive kurti", "observed_at": "2026-12-01T08:00:00+00:00",
            "tags": ["elegant", "festive"], "popularity_score": 40,
            "rights_status": "COMMERCIAL_LICENSE_REVIEW_REQUIRED",
        }]
        recs = recommend_audio(shop_id=self.campaign["shop_id"],
                               creative_brief="festive kurti boutique", duration_seconds=30,
                               candidates=candidates,
                               observed_now=datetime(2026, 12, 1, 9, tzinfo=timezone.utc))
        plan = build_creative_plan(campaign=self.campaign, day_id=self.day["id"],
                                   retailer=RETAILER, music_recommendations=recs)
        self.assertEqual(plan["music"]["recommendations"][0]["audio_id"], "stock-1")
        self.assertIsNone(plan["music"]["selected_audio_id"])
        foreign = {**recs, "shop_id": str(uuid4())}
        with self.assertRaises(CreativePlanError):
            build_creative_plan(campaign=self.campaign, day_id=self.day["id"],
                                retailer=RETAILER, music_recommendations=foreign)
        attached = copy.deepcopy(recs)
        attached["recommendations"][0]["can_attach_to_export"] = True
        with self.assertRaises(CreativePlanError):
            build_creative_plan(campaign=self.campaign, day_id=self.day["id"],
                                retailer=RETAILER, music_recommendations=attached)

    def test_every_category_produces_valid_plan(self):
        for category, brief in (("restaurant", "Cafe food menu"),
                                ("technology", "Agentic AI software learning"),
                                ("general", "Neighbourhood hardware store")):
            camp, _ = campaign_fixture(brief)
            plan = build_creative_plan(campaign=camp, day_id=camp["days"][6]["id"],
                                       retailer={"business_name": "Local Shop",
                                                 "category": category})
            validate_creative_plan(plan)


class DownstreamConsumerTests(unittest.TestCase):
    def setUp(self):
        self.campaign, self.assets = campaign_fixture()
        self.day = self.campaign["days"][0]
        self.plan = build_creative_plan(campaign=self.campaign, day_id=self.day["id"],
                                        retailer={**RETAILER,
                                                  "verified_offer": "Festive styles now in store"})

    def test_feature3_real_poster_bridge_accepts_only_approved_revision(self):
        from content_bridge_v2 import compose_approved_content
        brief = to_feature3_poster_brief(self.plan, approved_plan_sha256=self.plan["plan_sha256"],
                                         approved_version=1)
        context = {"shop_id": self.campaign["shop_id"], "campaign_id": self.campaign["id"],
                   "day_id": self.day["id"], "business_name": "Festive Boutique",
                   "accent_color": "#993344", "background_color": "#FFEEE3",
                   "authorized_asset_ids": self.assets}
        design = compose_approved_content(context, brief, mode="image", asset_id=self.assets[0])
        texts = [layer.get("text") for layer in design["layers"]]
        self.assertIn(self.plan["poster"]["headline"], texts)
        with self.assertRaises(CreativePlanError):
            to_feature3_poster_brief(self.plan, approved_plan_sha256="b" * 64, approved_version=1)
        with self.assertRaises(CreativePlanError):
            to_feature3_poster_brief(self.plan, approved_plan_sha256=self.plan["plan_sha256"],
                                     approved_version=0)

    def test_feature4_real_proposal_issuer_matches_plan_and_rejects_stale_day(self):
        from feature2_saved_campaign_proposal import saved_campaign_creative_proposal
        source = to_feature4_render_source(self.plan, campaign=self.campaign)
        shop = self.campaign["shop_id"]
        media = [{"id": a, "shop_id": shop, "storage_bucket": "retailgrowth-media",
                  "source": "UPLOAD", "license_name": "owned", "mime_type": "image/png",
                  "object_path": f"{shop}/uploads/{uuid4()}.png"}
                 for a in {s["asset_id"] for s in self.plan["storyboard"]["scenes"]}]
        proposal = saved_campaign_creative_proposal(source["campaign"], source["day_id"], media)
        scenes = proposal["proposal"]["scenes"]
        self.assertEqual([(s["duration"], s["headline"], s["asset_id"], s["transition"])
                          for s in scenes],
                         [(s["duration_seconds"], s["overlay_text"], s["asset_id"],
                           s["direction"]["transition_in"])
                          for s in self.plan["storyboard"]["scenes"]])
        self.assertEqual(source["narration"][-1]["end_ms"], 30_000)
        edited = copy.deepcopy(self.campaign)
        edited["days"][0]["topic"] = "Edited after planning"
        with self.assertRaises(CreativePlanError):
            to_feature4_render_source(self.plan, campaign=edited)
        foreign = copy.deepcopy(self.campaign)
        foreign["shop_id"] = str(uuid4())
        with self.assertRaises(CreativePlanError):
            to_feature4_render_source(self.plan, campaign=foreign)

    def test_feature5_real_wan_adapter_compiles_every_shot_without_gpu(self):
        sys.path.insert(0, str(ROOT / "tests" / "ai"))
        from test_feature5_wan22_motion_adapter import fixture
        from feature5_motion.wan22_motion_adapter import compile_motion_direction
        dispatch, reference, profile, revisions = fixture()
        shop = self.campaign["shop_id"]
        reference = {**reference, "shop_id": shop, "asset_id": self.assets[0]}
        shots = to_feature5_motion_directions(self.plan, approved_reference={
            "reference_media_id": self.assets[0], "product_sku": "KURTI-001",
            "garment_lock": {"color": "deep indigo", "neckline": "round",
                             "sleeves": "three-quarter", "hem": "straight",
                             "embroidery": "fine gold floral motifs"},
            "reference_facts_sha256": SHA,
            "subject": "One adult fashion model with consistent face and hands",
            "wardrobe": "Deep indigo kurti with fine gold floral embroidery",
            "character_continuity": "Same model and garment as the approved first frame"})
        self.assertEqual(len(shots), 6)
        for shot in shots:
            package = compile_motion_direction(
                dispatch={**dispatch, "shop_id": shop, "campaign_id": self.campaign["id"],
                          "shot": shot},
                approved_reference=reference, profile=profile, gpu_vram_gib=80,
                installed_revisions=revisions)
            self.assertEqual(package.lineage["shot_id"], shot["shot_id"])
            self.assertFalse(shot["requested_profile"]["inference_approved"])
        with self.assertRaises(CreativePlanError):
            to_feature5_motion_directions(self.plan, approved_reference={"subject": "x"})

    def test_feature7_review_inputs_bind_plan_hash_and_script(self):
        inputs = to_feature7_review_inputs(self.plan)
        self.assertEqual(inputs["creative_plan_sha256"], self.plan["plan_sha256"])
        self.assertEqual(inputs["expected_script"], self.plan["voiceover"]["full_text"])
        self.assertTrue(inputs["preserve_voiceover"])
        self.assertEqual(len(inputs["broll_windows"]), 2)
        tampered = copy.deepcopy(self.plan)
        tampered["voiceover"]["full_text"] += " extra"
        with self.assertRaises(CreativePlanError):
            to_feature7_review_inputs(tampered)



class BrowserFixtureSyncTests(unittest.TestCase):
    def test_e2e_plan_fixture_is_current_builder_output(self):
        import json
        fixture = json.loads((ROOT / "frontend/e2e/fixtures/feature2-creative-plan.json").read_text("utf-8"))
        validate_creative_plan(fixture)
        sample = json.loads((ROOT / "frontend/src/features/campaigns/fixtures/sample-campaign.json").read_text("utf-8"))
        shop, camp = fixture["source"]["shop_id"], fixture["source"]["campaign_id"]
        sample.update(id=camp, shop_id=shop)
        for day in sample["days"]:
            day.update(shop_id=shop, campaign_id=camp)
        rebuilt = build_creative_plan(campaign=sample, day_id=fixture["source"]["day_id"],
                                      retailer={"business_name": "Boutique A",
                                                "category": "clothing", "city": "Nagpur"})
        self.assertEqual(rebuilt, fixture)


if __name__ == "__main__":
    unittest.main()
