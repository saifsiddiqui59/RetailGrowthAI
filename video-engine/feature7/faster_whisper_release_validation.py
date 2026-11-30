"""One offline operator run: verify real CPU runtime then measure speech cohort.
No downloading, paid service, GPU, release approval or fabricated data.
"""
import argparse
import json
import sys
from faster_whisper_preflight import preflight_real_cpu_model
from faster_whisper_cohort import run_cohort
from faster_whisper_cpu import LocalFasterWhisperError

MODEL_IDENTITY = ("model_project", "model_revision", "model_bin_sha256",
                  "model_manifest_sha256", "model_inventory_sha256")

def execute(*,root,manifest,model_dir,model_manifest):
    before=preflight_real_cpu_model(model_dir,model_manifest)
    result=run_cohort(root=root,manifest=manifest,model_dir=model_dir,model_manifest=model_manifest)
    after=preflight_real_cpu_model(model_dir,model_manifest)
    model = result.get("model")
    if (before != after or result.get("actual_cpu_cohort_executed") is not True
            or not isinstance(model, dict)
            or any(not isinstance(before.get(key), str) or not before[key]
                   or model.get(key) != before[key] for key in MODEL_IDENTITY)):
        raise LocalFasterWhisperError("CPU runtime or checkpoint evidence changed")
    return {"schema":"feature7_cpu_release_validation_v1","preflight":before,
            "cohort":result,"hosted_release_approved":False,
            "actual_cpu_validation_passed":result.get("all_samples_meet_engineering_wer_target") is True}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","manifest","model-dir","model-manifest"):
        p.add_argument("--"+name,required=True)
    a=p.parse_args(argv)
    try:
        result=execute(**vars(a))
    except (LocalFasterWhisperError,OSError,ValueError,RuntimeError):
        print("F7_CPU_VALIDATION_BLOCKED: approved runtime, local weights or speech cohort unavailable/invalid",file=sys.stderr)
        return 2
    print(json.dumps(result,sort_keys=True))
    return 0 if result["actual_cpu_validation_passed"] else 3

if __name__=="__main__": sys.exit(main())
