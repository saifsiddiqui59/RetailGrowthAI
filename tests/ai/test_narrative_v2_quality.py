"""Narrative V2: offline story fidelity, repair and budget regressions."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts/ops"))
import creative_director_story as cds
import creative_director_v2 as v2
import ad_reel_make as arm

PREMISE = ("A boy repeatedly lies and mocks his classmates. His teacher witnesses it and tells the "
           "story of someone who repeatedly lies, then speaks the truth but is not believed and suffers "
           "a specific major loss. Several students explain the moral. The boy confesses, apologises, "
           "and demonstrates honesty. Happy ending.")
EVENTS = [
    {"id":"e1","event":"The boy repeatedly lies and mocks classmates; teacher witnesses it."},
    {"id":"e2","event":"Teacher narrates a flashback showing the other person's own repeated lies."},
    {"id":"e3","event":"His truthful warning is ignored because of his own lies; his harvest is lost."},
    {"id":"e4","event":"Several students explain what they learned."},
    {"id":"e5","event":"The boy confesses, apologises and acts honestly; happy ending."},
]
CAST = {"sheru":{"name":"आरव","role":"schoolboy","appearance":{"species":"human","age":"child","voice":"male"}},
        "mishti":{"name":"नीता","role":"teacher","appearance":{"species":"human","age":"adult","voice":"female"}}}
LINES = [
    ("sheru","मैम, मुझे आपसे एक बात कहनी है।"),
    ("mishti","हाँ आरव, बताओ। मैं तुम्हारी बात ध्यान से सुन रही हूँ।"),
    ("sheru","आज मैंने अपने दोस्त का मज़ाक उड़ाया था।"),
    ("mishti","जब सब हँस रहे थे, तुम्हारे दोस्त को कैसा लगा होगा?"),
    ("sheru","उसने कुछ नहीं कहा, लेकिन उसकी आँखों में आँसू थे।"),
    ("mishti","तुम्हें क्या लगता है, उसका भरोसा कैसे वापस आएगा?"),
    ("sheru","पहले मैं उससे माफ़ी माँगूँगा, फिर अपना वादा निभाऊँगा।"),
    ("mishti","सही बात है, केवल कहने से भरोसा वापस नहीं आता।"),
    ("sheru","अगर मुझसे फिर गलती हुई, तो मैं सच बताऊँगा।"),
    ("mishti","और जब कोई उदास हो, तो उसका साथ देना।"),
    ("sheru","जी मैम, अब मैं किसी को नीचा दिखाने की कोशिश नहीं करूँगा।"),
    ("mishti","मुझे खुशी है कि तुमने अपनी गलती समझी।"),
]
BEATS = [{"speaker":k,"line":line,"emotion":"serious","camera":"wide","move":"point"} for k,line in LINES]


def receipt(events, scenes, *, good=True, invalid_quote=False):
    return {"scores": {k:90 if good else 65 for k in v2.STORY_DIMENSIONS},
            "events":[{"id":e["id"],"scene":e["scenes"][0],
                       "quote":"not in the screenplay" if invalid_quote else scenes[e["scenes"][0]-1]["beats"][0]["line"],
                       "pass":good} for e in events],
            "issues":[] if good else [{"scene":1,"reason":"missing consequence","fix":"Show the actual consequence."}],
            "pass":good}


class NarrativeQualityTests(unittest.TestCase):
    def test_six_minute_school_story_requires_every_event_and_exact_length(self):
        raw = {"scenes":[{"set":"classroom" if i in (0,3,4) else "village",
                          "cast":["sheru","mishti"],"event_ids":[e["id"]],"target_seconds":72}
                         for i,e in enumerate(EVENTS)]}
        outline = {"scenes":[{"set":x["set"],"cast":x["cast"]} for x in raw["scenes"]]}
        contract = cds.plot_contract({"events":EVENTS,"story_bible":"Maintain two timelines and clear causality."},{})
        events = cds.bind_plot(contract,raw,outline,360)
        self.assertEqual([x["scenes"] for x in events],[[1],[2],[3],[4],[5]])
        raw["scenes"][2]["event_ids"]=[]
        with self.assertRaises(cds.StoryError):
            cds.bind_plot(contract,raw,outline,360)
        raw["scenes"][2]["event_ids"]=["e3"]
        raw["scenes"][2]["target_seconds"]=71
        with self.assertRaises(cds.StoryError):
            cds.bind_plot(contract,raw,outline,360)

    def test_review_requires_real_dialogue_and_causal_fidelity(self):
        events=[{**EVENTS[2],"scenes":[1]}]
        scenes=[{"beats":[{"line":"मेरे बार बार झूठ बोलने से किसी ने मेरा सच नहीं माना।","move":"point","action":"He looks at his lost harvest."}]}]
        def check(good,invalid_quote=False):
            return v2.review_story_quality(lambda *_:receipt(events,scenes,good=good,invalid_quote=invalid_quote),
                                           {"premise":PREMISE},events,CAST,scenes)
        self.assertTrue(check(True)["passed"])
        self.assertFalse(check(False)["passed"])
        self.assertFalse(check(True,True)["passed"])
        self.assertIn("own lies",v2.STORY_REVIEW)
        # Model cannot pass a story by omitting the required event verdict.
        with self.assertRaises(ValueError):
            v2.review_story_quality(lambda *_:{"scores":{k:100 for k in v2.STORY_DIMENSIONS},"events":[],"issues":[],"pass":True},
                                    PREMISE,events,CAST,scenes)

    def test_repeated_substantive_dialogue_is_rejected_even_with_high_model_score(self):
        sc={"cast":["sheru","mishti"],"target_seconds":60,"beats":cds.build_beats({"beats":BEATS}, {"cast":["sheru","mishti"]})}
        good, estimate = cds.narrative_issues([sc],CAST,60)
        self.assertFalse(good)
        sc["beats"].append(dict(sc["beats"][0]))
        issues, _ = cds.narrative_issues([sc],CAST,60)
        self.assertTrue(any("repeated" in x["fix"] for x in issues))

    def test_full_pipeline_repairs_once_and_refuses_failed_second_review(self):
        brief=cds.validate_brief({"minutes":1,"premise":PREMISE,"auto_cast":True,
                                  "cast":CAST,"audience":"families","tone":"warm"})
        def run(reject_forever):
            seen=[]
            reports=[]
            def fake(system,user,max_tokens):
                payload=json.loads(user)
                seen.append(system)
                if "professional story architect" in system:
                    return {"events":[EVENTS[4]],"story_bible":"The boy acknowledges the harm."}
                if "Write the outline" in system:
                    return {"title":"सच्चाई","logline":"Honesty","characters":CAST,
                            "scenes":[{"title":"कक्षा","set":"classroom","music":"piano","summary":"He confesses.",
                                       "cast":["sheru","mishti"],"event_ids":["e5"],"target_seconds":60}]}
                if "senior narrative editor" in system:
                    reports.append(payload)
                    return receipt(payload["mandatory_events"],payload["scenes"],good=len(reports)>1 and not reject_forever)
                return {"beats":BEATS}
            out=cds.write_narrative_v2(dict(brief),fake,lambda *args:None,lambda *_:None)
            self.assertEqual(out["quality"]["engine"],"creative_director_v2_narrative")
            return out, reports, seen
        out, reports, seen = run(False)
        self.assertEqual(len(reports),2)
        self.assertEqual(sum("Repair the identified defects" in s for s in seen),1)
        self.assertTrue(out["quality"]["passed"])
        self.assertEqual(out["quality"]["repair_rounds"],1)
        # OWNER 2026-12-14: a finished story that never passes is kept with notes, not thrown away.
        out, reports, _ = run(True)
        self.assertEqual(len(reports),cds.REVIEW_ROUNDS)
        self.assertFalse(out["quality"]["passed"])
        self.assertTrue(out["quality"]["needs_check"])
        self.assertTrue(out["quality"]["review_failed"].startswith("STORY_QUALITY_REJECTED"))
        self.assertTrue(out["quality"]["notes"])

    def test_native_hindi_and_scoped_revision_preserves_structure(self):
        import copy
        import sys
        sys.path.insert(0,str(ROOT/"scripts/ops/story_video"))
        import story_render
        self.assertIn("directly in colloquial Hindi",cds.NATIVE_HINDI)
        self.assertIn("literal English-to-Hindi calques",v2.STORY_REVIEW)
        self.assertEqual(arm.story_revision_mode("SCENE_ONLY:2: Fix the conversation"),2)
        self.assertEqual(arm.story_revision_mode("HINDI_ONLY: Improve natural Hindi dialogue; preserve the original story and all scene actions."),"hindi")
        self.assertIsNone(arm.story_revision_mode("Rewrite the entire story"))
        b=cds.validate_brief({"minutes":1,"premise":"A student apologises to his teacher.","auto_cast":True,
                              "cast":CAST,"audience":"families","tone":"warm"})
        original=cds.build_beats({"beats":BEATS},{"cast":["sheru","mishti"]})
        story={"title":"सच्चाई","logline":"Honesty","brief":{"cast":cds.design_cast({"characters":CAST},b)},
               "scenes":[{"title":"कक्षा","set":"classroom","music":"piano","summary":"He apologises.",
                          "cast":["sheru","mishti"],"beats":original,"target_seconds":60}]}
        previous=story_render.to_review(story)
        def fake(system,user,max_tokens):
            payload=json.loads(user)
            if "professional story architect" in system:
                return {"events":[EVENTS[4]],"story_bible":"An apology."}
            if "Map each mandatory event" in system:
                return {"events":[{"id":"e5","scenes":[1]}]}
            if "senior narrative editor" in system:
                return receipt(payload["mandatory_events"],payload["scenes"])
            if "Rewrite spoken Hindi lines only" in system:
                return {"lines":[{"index":i,"line":bt["line"] if i else "मैम, क्या मैं आपसे कुछ कह सकता हूँ?"}
                                 for i,bt in enumerate(original) if bt["line"]]}
            self.fail("Unexpected model pass")
        result=cds.revise_existing_story(dict(b),copy.deepcopy(previous),"hindi",fake,lambda *args:None)
        revised=result["scenes"][0]["beats"]
        self.assertNotEqual(original[0]["line"],revised[0]["line"])
        self.assertEqual([{k:v for k,v in x.items() if k!="line"} for x in revised],
                         [{k:v for k,v in x.items() if k!="line"} for x in original])
        self.assertTrue(result["quality"]["passed"])
        def fail(system,user,max_tokens):
            if "Rewrite spoken Hindi lines only" in system: return {"lines":[]}
            return fake(system,user,max_tokens)
        with self.assertRaisesRegex(cds.StoryError,"STORY_QUALITY_DIALOGUE_INVALID"):
            cds.revise_existing_story(dict(b),copy.deepcopy(previous),"hindi",fail,lambda *args:None)

    def test_failure_category_uses_verified_evidence_and_structural_issues(self):
        review={"scores":{k:90 for k in v2.STORY_DIMENSIONS},"events":[{"verified":True}],"issues":[]}
        self.assertEqual(cds.quality_failure(review,[{"category":"pacing"}]),"STORY_QUALITY_REJECTED_PACING")
        review["scores"]["dialogue"]=70
        self.assertEqual(cds.quality_failure(review),"STORY_QUALITY_REJECTED_DIALOGUE")
        review["events"][0]["verified"]=False
        self.assertEqual(cds.quality_failure(review),"STORY_QUALITY_REJECTED_PLOT")
        self.assertEqual(arm.story_failure_exit("STORY_COST_BUDGET_EXCEEDED"),28)
        self.assertEqual(arm.story_failure_exit("STORY_QUALITY_REVIEW_INVALID"),21)
        self.assertEqual(arm.story_failure_exit("STORY_PLOT_TIMING_INVALID"),20)
        self.assertEqual(arm.story_failure_exit("untrusted model text"),4)
        for number,code in arm.STORY_DRAFT_FAILURES.items():
            self.assertEqual(arm.story_failure_exit(code),number)
            self.assertRegex(code,r"^[A-Z0-9_]{3,64}$")

    def test_global_repair_covers_five_scene_story_without_early_abort(self):
        review={"issues":[{"scene":0},{"scene":5}],"events":[]}
        targets=cds.repair_targets(review,5)
        self.assertEqual(set(targets),set(range(5)))
        self.assertEqual(targets[0],4)
        self.assertEqual(len(cds.repair_targets(review,16)),6)

    def test_transport_budget_blocks_before_sending_and_counts_retries(self):
        sent=[]
        def fake(*args):
            sent.append(1)
            return {"usage":{"prompt_tokens":100,"completion_tokens":200}}
        t=cds.StoryBudgetTransport(arm,fake,1)
        body=json.dumps({"model":"gpt-4.1-mini","max_tokens":1000,"messages":[]}).encode()
        t("https://test.invalid",{},body)
        self.assertEqual(t.attempts,1)
        self.assertGreater(t.reserved,0)
        t.reserved=t.limit
        with self.assertRaises(arm.MakeError):
            t("https://test.invalid",{},body)
        self.assertEqual(len(sent),1)


if __name__=="__main__":
    unittest.main()


class FairReviewGateTests(unittest.TestCase):
    """2026-12-12: a single style nit used to reject a whole story."""

    events=[{**EVENTS[2],"scenes":[1]}]
    scenes=[{"beats":[{"line":"मेरे बार बार झूठ बोलने से, किसी ने मेरा सच नहीं माना।","move":"point","action":""},
                      {"line":"अब पूरी फसल बर्बाद हो गई।","move":"none","action":""}]}]

    def review(self, **over):
        raw=receipt(self.events,self.scenes)
        raw.update(over)
        return v2.review_story_quality(lambda *_:raw,{"premise":PREMISE},self.events,CAST,self.scenes)

    def test_minor_notes_do_not_fail_but_blockers_and_unlabelled_notes_do(self):
        minor=[{"scene":1,"severity":"minor","reason":"polish","fix":"A warmer word."}]
        r=self.review(issues=minor)
        self.assertTrue(r["passed"]); self.assertEqual(r["blockers"],0)
        self.assertFalse(self.review(issues=[{**minor[0],"severity":"blocker"}])["passed"])
        self.assertFalse(self.review(issues=[{"scene":1,"reason":"x","fix":"Fix it."}])["passed"])
        self.assertIn("minor",v2.STORY_REVIEW)

    def test_score_threshold_is_80(self):
        self.assertTrue(self.review(scores={k:80 for k in v2.STORY_DIMENSIONS})["passed"])
        self.assertFalse(self.review(scores={**{k:90 for k in v2.STORY_DIMENSIONS},"dialogue":79})["passed"])

    def test_quotes_match_without_punctuation_or_across_two_lines(self):
        ev=lambda q:[{"id":"e3","scene":1,"quote":q,"pass":True}]
        self.assertTrue(self.review(events=ev("मेरे बार बार झूठ बोलने से किसी ने मेरा सच नहीं माना"))["passed"])
        self.assertTrue(self.review(events=ev("किसी ने मेरा सच नहीं माना। अब पूरी फसल"))["passed"])
        self.assertFalse(self.review(events=ev("कोई और ही बात"))["passed"])
        self.assertFalse(self.review(events=ev("मेरे"))["passed"])  # too short to be evidence

    def test_tidy_splits_long_lines_and_drops_comic_sounds_from_serious_beats(self):
        long_line="मैंने सोचा था कि सब मेरी बात पर हँसेंगे, लेकिन किसी ने भी मेरी बात पर भरोसा नहीं किया और सब चले गए"
        beat=lambda line,**k:{"speaker":"sheru","line":line,"emotion":k.get("emotion","neutral"),"camera":"wide",
                              "action":"","move":k.get("move","point"),"subject":"sheru","seconds":0,"fx":[],
                              "sfx":k.get("sfx",[])}
        sc={"beats":[beat(long_line,emotion="sad",sfx=["giggle","cheer"]),beat("ठीक है मैम, समझ गया।"),
                     beat("",move="none"),beat("अब मैं सच बोलूँगा।")]}
        cds.tidy_scenes([sc])
        lines=[b["line"] for b in sc["beats"] if b["line"]]
        self.assertTrue(all(len(l.split())<=15 for l in lines))
        self.assertGreater(len(lines),3)
        self.assertEqual(sc["beats"][0]["sfx"],["cheer"])
        self.assertFalse(any(not b["line"] and b["move"]=="none" for b in sc["beats"]))
        issues,_=cds.narrative_issues([{**sc,"target_seconds":10}],CAST,10)
        self.assertFalse(any(i["category"]=="dialogue" for i in issues))

    def test_three_review_rounds_then_near_pass_is_saved_with_notes(self):
        brief=cds.validate_brief({"minutes":1,"premise":PREMISE,"auto_cast":True,
                                  "cast":CAST,"audience":"families","tone":"warm"})
        def run(score):
            reviews,plan_systems=[],[]
            def plan(system,user,max_tokens):
                plan_systems.append(system)
                return fake(system,user,max_tokens)
            def fake(system,user,max_tokens):
                payload=json.loads(user)
                if "professional story architect" in system:
                    return {"events":[EVENTS[4]],"story_bible":"The boy acknowledges the harm."}
                if "Write the outline" in system:
                    return {"title":"सच्चाई","logline":"Honesty","characters":CAST,
                            "scenes":[{"title":"कक्षा","set":"classroom","music":"piano","summary":"He confesses.",
                                       "cast":["sheru","mishti"],"event_ids":["e5"],"target_seconds":60}]}
                if "senior narrative editor" in system:
                    reviews.append(1)
                    r=receipt(payload["mandatory_events"],payload["scenes"])
                    r["scores"]={**r["scores"],"dialogue":score}
                    r["issues"]=[{"scene":1,"severity":"minor","reason":"x","fix":"Tighten line 3."}]
                    return r
                return {"beats":BEATS}
            out=cds.write_narrative_v2(dict(brief),fake,lambda *a:None,lambda *_:None,plan)
            self.assertEqual(len(reviews),cds.REVIEW_ROUNDS)
            self.assertTrue(any("professional story architect" in s for s in plan_systems))
            self.assertTrue(any("Write the outline" in s for s in plan_systems))
            self.assertTrue(any("senior narrative editor" in s for s in plan_systems))
            self.assertFalse(any("Repair the identified" in s for s in plan_systems))
            return out
        out=run(75)
        self.assertFalse(out["quality"]["passed"])
        self.assertTrue(out["quality"]["needs_check"])
        self.assertEqual(out["quality"]["notes"][0]["fix"],"Tighten line 3.")
        kept = run(60)  # editor still unhappy: the story is kept with its failure category and notes
        self.assertTrue(kept["quality"]["needs_check"])
        self.assertEqual(kept["quality"]["review_failed"],"STORY_QUALITY_REJECTED_DIALOGUE")
        self.assertNotIn("review_failed", out["quality"])

    def test_budget_prices_dashed_deployment_names_at_their_model_price(self):
        sent=[]
        def transport(url,headers,body):
            sent.append(body)
            return {"choices":[{"message":{"content":"{}"}}],"usage":{"prompt_tokens":1000,"completion_tokens":1000}}
        t=cds.StoryBudgetTransport(arm,transport,6)
        t("u",{},json.dumps({"model":"rgai-cd-gpt-5-4-mini","max_completion_tokens":1000}).encode())
        mini=t.reserved
        t2=cds.StoryBudgetTransport(arm,transport,6)
        t2("u",{},json.dumps({"model":"rgai-cd-gpt-5-2","max_completion_tokens":1000}).encode())
        self.assertAlmostEqual(mini,(0.75*1000+4.5*1000)/1e6,places=9)
        self.assertAlmostEqual(t2.reserved,(1.75*1000+14*1000)/1e6,places=9)




class CharacterSheetVoiceAndManualPlanTests(unittest.TestCase):
    """2026-12-12: character sheets, child/older voices, plot check, Manual mode."""

    def brief(self):
        return cds.validate_brief({"minutes":1,"premise":PREMISE,"auto_cast":True,
                                   "cast":CAST,"audience":"families","tone":"warm"})

    def fake(self, log=None):
        sheet={"personality":"cheeky, quick","want":"to be the funniest","flaw":"lies for laughs",
               "speech":"fast school slang, tu","arc":"learns honesty matters"}
        chars={"sheru":{"name":"आरव","role":"schoolboy","appearance":{"species":"human","age":"child","voice":"male"},"sheet":sheet},
               "mishti":{"name":"नीता","role":"teacher","appearance":{"species":"human","age":"older","voice":"female","voice_type":"old_woman"},
                         "sheet":{**sheet,"speech":"calm, aap"}}}
        def fake(system,user,max_tokens):
            if log is not None:
                log.append(system)
            payload=json.loads(user)
            if "professional story architect" in system:
                return {"events":[EVENTS[4]],"story_bible":"The boy acknowledges the harm."}
            if "Write the outline" in system:
                return {"title":"सच्चाई","logline":"Honesty","characters":chars,
                        "scenes":[{"title":"कक्षा","set":"classroom","music":"piano","summary":"He confesses.",
                                   "cast":["sheru","mishti"],"event_ids":["e5"],"target_seconds":60}]}
            if "checking a plot BEFORE" in system:
                return {"notes":["Made the confession follow the story."],"scenes":[{"summary":"After the story, he confesses."}],
                        "characters":{"sheru":{"sheet":{"arc":"admits he lied and apologises"}}}}
            if "senior narrative editor" in system:
                return receipt(payload["mandatory_events"],payload["scenes"])
            return {"beats":BEATS}
        return fake

    def test_voice_types_default_from_age_and_must_match_gender(self):
        a=cds.character_appearance({"species":"human","age":"child","voice":"female"},"mishti")
        self.assertEqual(a["voice_type"],"girl")
        a=cds.character_appearance({"species":"human","age":"older","voice":"male","voice_type":"girl"},"sheru")
        self.assertEqual(a["voice_type"],"old_man")
        a=cds.character_appearance({"species":"human","age":"teen","voice":"male","voice_type":"man_deep"},"sheru")
        self.assertEqual(a["voice_type"],"man_deep")

    def test_voice_plan_gives_children_and_elders_their_own_pitch_and_keeps_twins_apart(self):
        sys.path.insert(0,str(ROOT/"scripts/ops/story_video"))
        import story_render
        plan=story_render.voice_plan({"a":{"species":"human","voice_type":"boy"},"b":{"species":"human","voice_type":"boy"},
                                      "c":{"species":"human","voice_type":"old_woman"},"d":{"species":"cat"}})
        self.assertGreater(plan["a"][1],2)
        self.assertNotEqual(plan["a"][1],plan["b"][1])
        self.assertLess(plan["c"][1],0); self.assertLess(plan["c"][2],1.0)
        self.assertNotIn("d",plan)

    def test_sheets_reach_writers_and_plot_check_edits_the_plan(self):
        b=self.brief(); seen=[]
        out=cds.write_narrative_v2(b,self.fake(seen),lambda *a:None,lambda *_:None)
        self.assertEqual(out["scenes"][0]["summary"],"After the story, he confesses.")
        self.assertEqual(b["cast"]["sheru"]["sheet"]["arc"],"admits he lied and apologises")
        self.assertEqual(b["cast"]["sheru"]["sheet"]["speech"],"fast school slang, tu")
        self.assertEqual(b["cast"]["mishti"]["appearance"]["voice_type"],"old_woman")
        self.assertEqual(out["quality"]["plot_check"],["Made the confession follow the story."])
        writer=[s for s in seen if "Write scene" in s or "beats" in s and "dialogue editor" not in s]
        self.assertTrue(any("fast school slang" in s and "speech:" in s for s in seen))
        self.assertTrue(any("every line and action must fit it" in s for s in seen))
        self.assertIn("sheet: {personality, want, flaw, speech, arc}",cds.story_outline_prompt(self.brief()))

    def test_manual_plan_round_trip_applies_only_bounded_edits(self):
        b=self.brief()
        plan=cds.plan_narrative(b,self.fake(),lambda *a:None,lambda *_:None)
        doc=json.loads(json.dumps(cds.plan_to_doc(b,plan),ensure_ascii=False))
        self.assertEqual(doc["stage"],"plan"); self.assertEqual(doc["parts"][0]["lines"],[])
        doc["plan_edits"]={"characters":{"sheru":{"name":"कबीर","voice_type":"teen_boy","sheet":{"flaw":"shows off"},
                                                  "appearance":{"species":"cat"}},"ghost":{"name":"x"}},
                           "scenes":[{"summary":"Kabir mocks a classmate; the teacher sees."}]}
        b2=self.brief()
        again=cds.plan_from_doc(b2,doc)
        self.assertEqual(b2["cast"]["sheru"]["name"],"कबीर")
        self.assertEqual(b2["cast"]["sheru"]["appearance"]["voice_type"],"teen_boy")
        self.assertEqual(b2["cast"]["sheru"]["appearance"]["species"],"human")
        self.assertEqual(b2["cast"]["sheru"]["sheet"]["flaw"],"shows off")
        self.assertEqual(b2["cast"]["sheru"]["sheet"]["speech"],"fast school slang, tu")
        self.assertNotIn("ghost",b2["cast"])
        self.assertEqual(again["outline"]["scenes"][0]["summary"],"Kabir mocks a classmate; the teacher sees.")
        out=cds.write_dialogue(b2,again,self.fake(),self.fake(),lambda *a:None,lambda *_:None)
        self.assertTrue(out["quality"]["passed"])
        bad=dict(doc,stage=None)
        with self.assertRaisesRegex(cds.StoryError,"STORY_PLAN_INVALID"):
            cds.plan_from_doc(self.brief(),bad)

    def test_draft_stage_selection(self):
        manual={"options":{"control":"manual"},"feedback":None}
        self.assertEqual(arm.story_stage(manual,None),"plan")
        self.assertIsNone(arm.story_stage({"options":{}},None))
        self.assertIsNone(arm.story_stage(manual,"hindi"))
        self.assertEqual(arm.story_stage({"options":{"control":"manual"},"feedback":"DIALOGUE_FROM_PLAN",
                                          "previous_script":{"stage":"plan"}},None),"dialogue")
        with self.assertRaises(arm.MakeError):
            arm.story_stage({"options":{},"feedback":"DIALOGUE_FROM_PLAN","previous_script":{"kind":"story"}},None)
        brief=arm.story_brief({"line":"A story","length_seconds":60,"feedback":"DIALOGUE_FROM_PLAN",
                               "options":{"cast":["sheru","mishti"]}})
        self.assertNotIn("DIALOGUE_FROM_PLAN",brief["premise"])


if __name__ == "__main__":
    unittest.main()


class QuoteEvidenceTests(unittest.TestCase):
    """DEV draft c95db279 (2026-12-14) failed STORY_QUALITY_REJECTED_PLOT after
    three review rounds; quote matching must not be stricter than a person."""
    SCENES = [{"beats":[{"line":LINES[i][1],"move":"none","action":""} for i in range(j, j + 4)]} for j in (0, 4, 8)]

    def review(self, quote, scene, planned, ok=True):
        events = [{"id":"e1","event":"The boy apologises.","scenes":planned}]
        raw = {"scores":{k:90 for k in v2.STORY_DIMENSIONS},
               "events":[{"id":"e1","scene":scene,"quote":quote,"pass":ok}], "issues":[], "pass":ok}
        return v2.review_story_quality(lambda *a: raw, "premise", events, CAST, self.SCENES)

    def test_reviewer_quirks_still_count_as_evidence(self):
        for quote in ("आरव: पहले मैं उससे माफ़ी माँगूँगा, फिर अपना वादा निभाऊँगा।",           # speaker label
                      "पहले मैं उससे माफ़ी माँगूँगा ... सही बात है, केवल कहने से",               # joined lines
                      "पहले मैं उससे माफ़ी माँगूँगा फिर अपना वादा पूरा निभाऊँगा"):           # one word added
            self.assertTrue(self.review(quote, 2, [2])["events"][0]["verified"], quote)

    def test_event_one_scene_away_from_the_plan_is_found(self):
        r = self.review("पहले मैं उससे माफ़ी माँगूँगा", 3, [3])
        self.assertTrue(r["events"][0]["verified"])
        self.assertEqual(r["events"][0]["scene"], 2)

    def test_made_up_or_refused_evidence_is_not_verified(self):
        self.assertFalse(self.review("The boy says sorry to everyone in class", 2, [2])["events"][0]["verified"])
        self.assertFalse(self.review("पहले मैं उससे माफ़ी माँगूँगा", 2, [2], ok=False)["events"][0]["verified"])

    def test_reviewer_confirmed_event_saves_story_with_a_note_instead_of_failing(self):
        r = self.review("The boy says sorry to everyone in class", 2, [2])
        self.assertTrue(r["events"][0]["claimed"])
        self.assertFalse(r["passed"])
        self.assertTrue(cds.near_pass(r))
        self.assertTrue(any(i["fix"].startswith("Check this part is clearly shown") for i in r["issues"]))
        refused = self.review("पहले मैं उससे माफ़ी माँगूँगा", 2, [2], ok=False)
        self.assertFalse(cds.near_pass(refused))
        self.assertEqual(cds.quality_failure(refused), "STORY_QUALITY_REJECTED_PLOT")
