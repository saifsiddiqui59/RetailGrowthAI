"""Batch acceptance of REAL offline CPU speech, with independent references.

This operator-only runner does not provision weights, determine rights, download
media or open a network connection. A manifest is a trusted input, not a legal
or customer acceptance receipt. No fabricated model output is accepted as evidence.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

from faster_whisper_benchmark import benchmark, _checked_bytes
from faster_whisper_cpu import validate_local_model, LocalFasterWhisperError, _unique_json_pairs

SHA=re.compile(r"^[a-f0-9]{64}$")
ID=re.compile(r"^[A-Za-z0-9_-]{1,100}$")
LANGUAGES=("en","hi","mr")
FIELDS={"sample_id","speaker_id","language","audio_path","audio_sha256",
        "reference_path","reference_sha256","audio_duration_seconds",
        "rights_receipt_id","reference_author_id"}


def require(ok,message):
    if not ok:
        raise LocalFasterWhisperError(message)


def private_path(root,relative,suffix):
    require(isinstance(relative,str) and len(relative)<=240 and
            bool(re.fullmatch(r"[A-Za-z0-9_.\-/]+",relative)) and
            relative.endswith(suffix),"Invalid benchmark path")
    parts=relative.split("/")
    require(all(x not in ("",".","..") for x in parts),"Unsafe benchmark path")
    current=root
    for part in parts:
        current=current/part
        require(not current.is_symlink(),"Linked benchmark input")
    require(current.is_file() and current.resolve().is_relative_to(root),
            "Missing private benchmark file")
    return current


def prepare_cohort(root,manifest):
    root=Path(root)
    require(root.is_absolute() and root.is_dir() and not root.is_symlink(),
            "Absolute private cohort root required")
    root=root.resolve()
    raw=_checked_bytes(Path(manifest),64*1024)
    data=json.loads(raw.decode("utf-8"),object_pairs_hook=_unique_json_pairs)
    require(type(data) is dict and set(data)=={"version","samples"} and
            data["version"]=="feature7_cpu_speech_cohort_v1" and
            type(data["samples"]) is list and 6<=len(data["samples"])<=24,
            "Six to twenty-four declared real speech samples required")
    speakers={lang:set() for lang in LANGUAGES}
    ids=set()
    audio_hashes=set()
    references=set()
    rows=[]
    for row in data["samples"]:
        require(type(row) is dict and set(row)==FIELDS,"Invalid cohort sample fields")
        for key in ("sample_id","speaker_id","rights_receipt_id","reference_author_id"):
            require(isinstance(row[key],str) and bool(ID.fullmatch(row[key])),
                    "Missing sample identity or independent reference/rights receipt")
        lang=row["language"]
        require(lang in LANGUAGES and row["sample_id"] not in ids and
                row["speaker_id"]!=row["reference_author_id"],
                "Duplicate sample, unsupported language or non-independent reference")
        duration=row["audio_duration_seconds"]
        require(type(duration) in (int,float) and math.isfinite(duration) and
                .5<=duration<=600,"Invalid cohort audio duration")
        audio=private_path(root,row["audio_path"],".wav")
        reference=private_path(root,row["reference_path"],".txt")
        for key,seen,file,limit in (
            ("audio_sha256",audio_hashes,audio,32*1024*1024),
            ("reference_sha256",references,reference,64*1024)):
            digest=row[key]
            require(isinstance(digest,str) and bool(SHA.fullmatch(digest)) and
                    digest not in seen and
                    hashlib.sha256(_checked_bytes(file,limit)).hexdigest()==digest,
                    "Duplicate or changed cohort input digest")
            seen.add(digest)
        speakers[lang].add(row["speaker_id"])
        ids.add(row["sample_id"])
        rows.append((row,audio,reference))
    require(all(len(s)>=2 for s in speakers.values()),
            "At least two distinct speakers in each of en, hi, mr required")
    return rows,hashlib.sha256(raw).hexdigest()


def run_cohort(*,root,manifest,model_dir,model_manifest):
    rows,cohort_sha=prepare_cohort(root,manifest)
    model=validate_local_model(model_dir,model_manifest)
    evidence=[]
    for row,audio,reference in rows:
        receipt=benchmark(wav_path=str(audio),expected_sha256=row["audio_sha256"],
            model_dir=model_dir,manifest_path=model_manifest,
            reference_path=str(reference),reference_sha256=row["reference_sha256"],
            audio_duration=row["audio_duration_seconds"],language=row["language"])
        require(receipt["actual_cpu_model_inference_executed"] is True and
                receipt["approved"] is False and
                receipt["audio_sha256"]==row["audio_sha256"] and
                receipt["human_reference_sha256"]==row["reference_sha256"] and
                receipt["language"]==row["language"] and
                receipt["model_inventory_sha256"]==model["model_inventory_sha256"] and
                receipt["model_manifest_sha256"]==model["model_manifest_sha256"] and
                receipt["model_bin_sha256"]==model["model_bin_sha256"],
                "Mismatched benchmark evidence")
        require(receipt["reference_word_count"]>=10 and
                receipt["source_audio_duration_seconds"]==row["audio_duration_seconds"],
                "Insufficient real reference or mismatched duration")
        for key in ("actual_decode_wall_seconds","actual_decode_realtime_factor",
                    "process_peak_rss_bytes"):
            value=receipt[key]
            require(type(value) in (int,float) and math.isfinite(value) and value>0,
                    "Missing measured CPU wall time, realtime factor or RSS")
        evidence.append({"sample_id":row["sample_id"],"speaker_id":row["speaker_id"],
                         **receipt})
    require(validate_local_model(model_dir,model_manifest)==model and
            hashlib.sha256(_checked_bytes(Path(manifest),64*1024)).hexdigest()==cohort_sha,
            "Cohort or model changed during batch")
    summary={}
    for lang in LANGUAGES:
        group=[r for r in evidence if r["language"]==lang]
        summary[lang]={"samples":len(group),
                       "speakers":len({r["speaker_id"] for r in group}),
                       "weighted_wer":round(sum(r["word_edit_distance"] for r in group)/
                                            sum(r["reference_word_count"] for r in group),5),
                       "all_samples_meet_engineering_wer_target":
                           all(r["engineering_target_wer_at_most_0_20_met"] for r in group)}
    wall=sorted(r["actual_decode_wall_seconds"] for r in evidence)
    return {"version":"feature7_cpu_cohort_acceptance_v1","cohort_sha256":cohort_sha,
            "model":model,"sample_count":len(evidence),"languages":summary,
            "median_decode_seconds":round(median(wall),3),
            "p95_decode_seconds_nearest_rank":wall[math.ceil(.95*len(wall))-1],
            "largest_process_peak_rss_bytes":max(r["process_peak_rss_bytes"] for r in evidence),
            "all_samples_meet_engineering_wer_target":
                all(x["all_samples_meet_engineering_wer_target"] for x in summary.values()),
            "actual_cpu_cohort_executed":True,"customer_quality_accepted":False,
            "commercial_rights_independently_verified":False,
            "independent_word_alignment_accepted":False,"concurrency_measured":False,
            "approved":False,"samples":evidence}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("root","manifest","model-dir","model-manifest"):
        parser.add_argument("--"+key,required=True)
    args=parser.parse_args()
    try:
        result=run_cohort(root=args.root,manifest=args.manifest,
                          model_dir=args.model_dir,model_manifest=args.model_manifest)
        print(json.dumps(result,sort_keys=True))
        return 0 if result["all_samples_meet_engineering_wer_target"] else 3
    except (OSError,ValueError,KeyError,TypeError) as exc:
        print("Feature7 real CPU cohort rejected: "+str(exc),file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
