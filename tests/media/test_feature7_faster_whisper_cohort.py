"""Tests for the multilingual CPU cohort runner.

All bytes and model receipts below are deliberately test-only. These tests do
not run a model, certify a speaker's rights, or produce ASR quality evidence.
"""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"video-engine"/"feature7"))
from faster_whisper_cohort import prepare_cohort,run_cohort
from faster_whisper_cpu import LocalFasterWhisperError


class Feature7CpuSpeechCohortTests(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory(prefix="f7-cohort-test-")
        self.addCleanup(work.cleanup)
        self.root=Path(work.name)
        self.manifest=self.root/"cohort.json"
        self.rows=[]
        for lang in ("en","hi","mr"):
            for i in range(2):
                key=f"{lang}-{i}"
                audio=self.root/(key+".wav")
                reference=self.root/(key+".txt")
                audio.write_bytes(("TEST_ONLY_PCM_"+key).encode())
                reference.write_text("TEST_ONLY_REFERENCE "+key,encoding="utf-8")
                self.rows.append({"sample_id":key,"speaker_id":key,
                    "language":lang,"audio_path":audio.name,
                    "audio_sha256":hashlib.sha256(audio.read_bytes()).hexdigest(),
                    "reference_path":reference.name,
                    "reference_sha256":hashlib.sha256(reference.read_bytes()).hexdigest(),
                    "audio_duration_seconds":12.0,"rights_receipt_id":"test-rights-"+key,
                    "reference_author_id":"test-reviewer-"+key})
        self.write()
        self.model={"model_project":"TEST_ONLY","model_revision":"TEST_ONLY",
                    "model_bin_sha256":"a"*64,"model_manifest_sha256":"b"*64,
                    "model_inventory_sha256":"c"*64}

    def write(self):
        self.manifest.write_text(json.dumps({"version":"feature7_cpu_speech_cohort_v1",
                                             "samples":self.rows}),encoding="utf-8")

    def args(self):
        return dict(root=str(self.root),manifest=str(self.manifest),
                    model_dir="/test-only/model",model_manifest="/test-only/model.json")

    def fake_receipt(self,**kw):
        # This unit test stands in for the private model process only.
        # Never retain these invented timings/digests as real acceptance data.
        return {"version":"feature7_faster_whisper_cpu_human_reference_wer_v1",
                "actual_cpu_model_inference_executed":True,"approved":False,
                "audio_sha256":kw["expected_sha256"],
                "human_reference_sha256":kw["reference_sha256"],"language":kw["language"],
                "model_inventory_sha256":self.model["model_inventory_sha256"],
                "model_manifest_sha256":self.model["model_manifest_sha256"],
                "model_bin_sha256":self.model["model_bin_sha256"],
                "source_audio_duration_seconds":kw["audio_duration"],
                "reference_word_count":10,"word_edit_distance":1,
                "engineering_target_wer_at_most_0_20_met":True,
                "actual_decode_wall_seconds":4.0,"actual_decode_realtime_factor":.3333,
                "process_peak_rss_bytes":200000000,"customer_quality_accepted":False}

    def test_all_languages_have_two_independent_speakers_and_distinct_inputs(self):
        rows,digest=prepare_cohort(str(self.root),str(self.manifest))
        self.assertEqual(len(rows),6)
        self.assertEqual(digest,hashlib.sha256(self.manifest.read_bytes()).hexdigest())
        for lang in ("en","hi","mr"):
            self.assertEqual(len({row["speaker_id"] for row,_,_ in rows
                                  if row["language"]==lang}),2)

    def test_bad_cohorts_fail_before_any_inference(self):
        baseline=copy.deepcopy(self.rows)
        for change in (
            lambda r:r[0].update(audio_path="../escape.wav"),
            lambda r:r[0].update(reference_author_id=r[0]["speaker_id"]),
            lambda r:r[0].update(audio_sha256=r[1]["audio_sha256"]),
            lambda r:r[0].update(speaker_id=r[1]["speaker_id"]),
            lambda r:r[0].update(reference_sha256="0"*64),
            lambda r:r[0].update(language="fr"),
            lambda r:r[0].update(audio_duration_seconds=True),
            lambda r:r.pop()):
            with self.subTest(change=change):
                self.rows=copy.deepcopy(baseline)
                change(self.rows);self.write()
                with patch("faster_whisper_cohort.benchmark") as decode:
                    with self.assertRaises(LocalFasterWhisperError):
                        run_cohort(**self.args())
                    decode.assert_not_called()

    def test_linked_source_and_duplicate_manifest_keys_rejected(self):
        path=self.root/self.rows[0]["audio_path"]
        linked=self.root/"link.wav"
        linked.symlink_to(path)
        self.rows[0]["audio_path"]=linked.name
        self.write()
        with self.assertRaisesRegex(LocalFasterWhisperError,"Linked"):
            prepare_cohort(str(self.root),str(self.manifest))
        self.rows[0]["audio_path"]=path.name
        self.write()
        self.manifest.write_text(self.manifest.read_text().replace(
            '"samples":','"samples": [], "samples":',1))
        with self.assertRaisesRegex(LocalFasterWhisperError,"Duplicate"):
            prepare_cohort(str(self.root),str(self.manifest))

    def test_metrics_are_grouped_without_claiming_customer_acceptance(self):
        with patch("faster_whisper_cohort.validate_local_model",return_value=self.model), \
             patch("faster_whisper_cohort.benchmark",side_effect=self.fake_receipt) as decode:
            report=run_cohort(**self.args())
        self.assertEqual(decode.call_count,6)
        self.assertEqual(report["sample_count"],6)
        self.assertEqual(report["languages"]["hi"]["weighted_wer"],.1)
        self.assertEqual(report["p95_decode_seconds_nearest_rank"],4.0)
        self.assertTrue(report["all_samples_meet_engineering_wer_target"])
        self.assertFalse(report["approved"])
        self.assertFalse(report["customer_quality_accepted"])
        self.assertFalse(report["commercial_rights_independently_verified"])
        self.assertFalse(report["concurrency_measured"])

    def test_wrong_model_or_missing_metrics_cannot_complete_cohort(self):
        for field,value in (("model_inventory_sha256","0"*64),
                            ("human_reference_sha256","0"*64),
                            ("process_peak_rss_bytes",None),
                            ("actual_cpu_model_inference_executed",False)):
            with self.subTest(field=field):
                def altered(**kw):
                    return {**self.fake_receipt(**kw),field:value}
                with patch("faster_whisper_cohort.validate_local_model",return_value=self.model), \
                     patch("faster_whisper_cohort.benchmark",side_effect=altered):
                    with self.assertRaises(LocalFasterWhisperError):
                        run_cohort(**self.args())

    def test_mutated_cohort_and_failed_wer_are_not_accepted(self):
        def change_manifest(**kw):
            self.manifest.write_text("{}")
            return self.fake_receipt(**kw)
        with patch("faster_whisper_cohort.validate_local_model",return_value=self.model), \
             patch("faster_whisper_cohort.benchmark",side_effect=change_manifest):
            with self.assertRaisesRegex(LocalFasterWhisperError,"Cohort or model changed"):
                run_cohort(**self.args())
        self.write()
        def failed(**kw):
            return {**self.fake_receipt(**kw),"word_edit_distance":5,
                    "engineering_target_wer_at_most_0_20_met":False}
        with patch("faster_whisper_cohort.validate_local_model",return_value=self.model), \
             patch("faster_whisper_cohort.benchmark",side_effect=failed):
            report=run_cohort(**self.args())
        self.assertFalse(report["all_samples_meet_engineering_wer_target"])
        self.assertEqual(report["languages"]["mr"]["weighted_wer"],.5)


if __name__=="__main__":
    unittest.main()
