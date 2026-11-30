"""Feature7 source-only cutaway projection and F4 compiler regression."""
import copy
import shutil
import unittest
from feature7_native_broll_acceptance import fixture,prepared,build_fullscreen_broll_review
from creative_contract import CreativeContractError,render_inputs
from test_feature4_intent_compiler import OTHER


@unittest.skipUnless(shutil.which("node"),"Node required")
class FullscreenBrollReviewTests(unittest.TestCase):
    def test_existing_compiler_preserves_reviewed_timeline_and_audio(self):
        d,s,p=fixture()
        before=copy.deepcopy((d,s,p))
        bound,review,current=prepared(d,s,p)
        lowered=render_inputs(bound["request"],bound["manifest"])
        self.assertEqual([x["asset_id"] for x in lowered.plan["scenes"]],
                         ["motionwalk","photokurti","motionwalk"])
        self.assertEqual(lowered.plan["voiceover_asset_id"],"originaldialogue")
        self.assertEqual(lowered.plan["caption_cues"],
                         [{"start":5.0,"duration":3.0,"text":"Blue detail."}])
        self.assertTrue(lowered.plan["scenes"][0]["mute_source"])
        self.assertTrue(lowered.plan["scenes"][2]["mute_source"])
        self.assertFalse(review["approved"])
        self.assertNotIn("voiceover_asset_id",review["proposed_draft"])
        self.assertEqual((d,s,p),before)

    def test_video_cutaway_uses_muted_native_video_and_original_audio(self):
        d,s,p=fixture(video_cutaway=True)
        bound,review,current=prepared(d,s,p)
        plan=render_inputs(bound["request"],bound["manifest"]).plan
        self.assertEqual(bound["request"]["scenes"][1]["asset_type"],"video")
        self.assertEqual(plan["scenes"][1]["trim_start"],0)
        self.assertTrue(all(x["mute_source"] for x in plan["scenes"]))
        self.assertEqual(plan["voiceover_asset_id"],"originaldialogue")
        self.assertFalse(review["renderable"])
        s["assets"]["photokurti"]["approved"]=False
        with self.assertRaises(CreativeContractError):
            build_fullscreen_broll_review(d,s,p)

    def test_wrong_rights_stale_view_and_bad_clocks_are_denied(self):
        original=fixture()
        for mutate in (
            lambda d,s,p:s["assets"]["photokurti"].update(shop_id=OTHER),
            lambda d,s,p:s["assets"]["photokurti"].update(approved=False),
            lambda d,s,p:p.update(draft_sha256_hint="0"*64),
            lambda d,s,p:p.update(approved=True),
            lambda d,s,p:p["broll_advisory"][0].update(mode="inset"),
            lambda d,s,p:p["broll_advisory"][0].update(timeline_start_ms=100),
            lambda d,s,p:p["broll_advisory"][0].update(source_end_ms=20000),
            lambda d,s,p:p["broll_advisory"].append(copy.deepcopy(p["broll_advisory"][0])),
            lambda d,s,p:d["scenes"][0].update(offer="20% OFF"),
            lambda d,s,p:p["scenes"][0].update(mute_source=True),
        ):
            with self.subTest(mutate=mutate):
                d,s,p=copy.deepcopy(original)
                mutate(d,s,p)
                with self.assertRaises(CreativeContractError):
                    build_fullscreen_broll_review(d,s,p)

if __name__=="__main__":
    unittest.main()
