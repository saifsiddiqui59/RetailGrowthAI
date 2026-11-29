"""Accuracy benchmark correctness and fail-closed reference provenance, no model fake."""
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"video-engine"/"feature7"))
from faster_whisper_benchmark import word_error_rate,tokens,benchmark
from faster_whisper_cpu import LocalFasterWhisperError


class Feature7HumanReferenceWERTests(unittest.TestCase):
    def test_exact_words_and_normalized_punctuation(self):
        good=word_error_rate("Our Diwali clothes are here!",
                            "Our Diwali clothes are here.")
        self.assertEqual(good["word_error_rate"],0)
        self.assertEqual(good["reference_word_count"],5)

    def test_insertion_deletion_substitution_penalized(self):
        a=word_error_rate("Our red Diwali clothes have arrived",
                          "Our blue Diwali clothes arrived today")
        self.assertEqual(a["reference_word_count"],6)
        self.assertEqual(a["word_edit_distance"],3)
        self.assertEqual(a["word_error_rate"],.5)

    def test_hindi_unicode_reference_not_silently_dropped(self):
        sample=tokens("दीवाली पर नई साड़ी आई है")
        self.assertGreater(len(sample),0)
        self.assertEqual(word_error_rate("नमस्ते भारत", "नमस्ते भारत")[
            "word_error_rate"],0)

    def test_silence_is_counted_as_full_deletion(self):
        for hypothesis in ("", "   ", "..."):
            with self.subTest(hypothesis=hypothesis):
                result=word_error_rate("नमस्ते भारत",hypothesis)
                self.assertEqual(result["recognized_word_count"],0)
                self.assertEqual(result["word_edit_distance"],2)
                self.assertEqual(result["word_error_rate"],1.0)

    def test_benchmark_rejects_unbounded_token_matrix(self):
        with self.assertRaises(LocalFasterWhisperError):
            word_error_rate("word "*3001,"word")
        with self.assertRaises(LocalFasterWhisperError):
            word_error_rate("word","word "*3001)
        with self.assertRaises(LocalFasterWhisperError):
            word_error_rate("word",None)

    def test_missing_reference_and_wrong_file_hash_denied(self):
        with self.assertRaises(LocalFasterWhisperError):
            word_error_rate("","a guessed sentence")
        with tempfile.TemporaryDirectory(prefix="f7-asr-reference-") as base:
            p=Path(base)
            wav=p/"private.wav";wav.write_bytes(b"RIFF"*30)
            ref=p/"independent.txt"
            ref.write_text("Our new clothing collection arrived",
                           encoding="utf-8")
            with self.assertRaises(LocalFasterWhisperError):
                benchmark(wav_path=str(wav),expected_sha256="0"*64,
                  model_dir=str(p),manifest_path=str(p/"manifest.json"),
                  reference_path=str(ref),
                  reference_sha256=hashlib.sha256(ref.read_bytes()).hexdigest(),
                  audio_duration=1.0)

    def test_inference_cannot_swap_reference_or_original_audio(self):
        # Test the benchmark trust boundary only: mock output is never real ASR evidence.
        for mutation in ("reference","audio","decoder_digest"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as base:
                p=Path(base)
                wav=p/"private.wav"; wav.write_bytes(b"RIFF"*30)
                ref=p/"independent.txt"; ref.write_text("Independent original words")
                audio_sha=hashlib.sha256(wav.read_bytes()).hexdigest()
                reference_sha=hashlib.sha256(ref.read_bytes()).hexdigest()
                def fake_inference(**kwargs):
                    if mutation=="reference":
                        ref.write_text("Changed reference words")
                    if mutation=="audio":
                        wav.write_bytes(b"RIFF"*31)
                    return {"verified_input_sha256": "0"*64 if mutation=="decoder_digest" else audio_sha,
                            "model_revision":"TEST_ONLY", "model_bin_sha256":"a"*64,
                            "segments":[{"words":[{"word":"Independent"}]}]}
                with patch("faster_whisper_benchmark.infer_audio",side_effect=fake_inference):
                    with self.assertRaisesRegex(LocalFasterWhisperError,"changed during inference"):
                        benchmark(wav_path=str(wav),expected_sha256=audio_sha,
                          model_dir=str(p),manifest_path=str(p/"manifest.json"),
                          reference_path=str(ref),reference_sha256=reference_sha,
                          audio_duration=2.0)

    def test_reference_hash_tampering_denied_before_inference(self):
        with tempfile.TemporaryDirectory(prefix="f7-asr-reference-") as base:
            p=Path(base)
            wav=p/"private.wav";wav.write_bytes(b"RIFF"*30)
            ref=p/"independent.txt";ref.write_text("Reference")
            with self.assertRaises(LocalFasterWhisperError):
                benchmark(wav_path=str(wav),
                  expected_sha256=hashlib.sha256(wav.read_bytes()).hexdigest(),
                  model_dir=str(p),manifest_path=str(p/"manifest.json"),
                  reference_path=str(ref),reference_sha256="f"*64,
                  audio_duration=2.0)


if __name__=="__main__":
    unittest.main()
