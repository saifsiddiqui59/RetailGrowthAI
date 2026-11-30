"""Real CTranslate2 CPU ABI/INT8 and bounded execution check, no model weights.
Run in the CI virtual machine or isolated CPU worker; this is not ASR accuracy.
Only emits non-identifying capability/resource measurements.
"""
import json
import os
import platform
import resource
import sys
import time
from importlib import metadata
from pathlib import Path

def read_limit(path):
    try:
        return Path(path).read_text(encoding="ascii").strip()
    except OSError:
        return None

def main():
    if sys.version_info[:2] != (3,12) or platform.system()!="Linux" or platform.machine()!="x86_64":
        raise RuntimeError("F7 compatibility target is Linux x86-64 CPython 3.12")
    if any(os.environ.get(k)!="1" for k in ("HF_HUB_OFFLINE","TRANSFORMERS_OFFLINE","PIP_NO_INDEX")) or os.environ.get("CUDA_VISIBLE_DEVICES")!="":
        raise RuntimeError("F7 offline CPU-only policy required")
    if any(os.environ.get(k,"0")!="0" for k in ("FEATURE7_GPU_ENABLED","FEATURE7_ALLOW_PAID_INFERENCE","FEATURE7_NETWORK_MODELS","FEATURE7_ENABLE_REMOTE_PROVIDER")):
        raise RuntimeError("F7 disallows GPU/remote inference")
    if Path(sys.executable).is_symlink() or sys.prefix==sys.base_prefix:
        raise RuntimeError("Copied isolated Python virtual environment required")
    affinity=sorted(os.sched_getaffinity(0))
    if not affinity:
        raise RuntimeError("No usable CPU")
    # Constrain the probe to two or fewer actual available virtual CPUs.
    os.sched_setaffinity(0,set(affinity[:2]))
    started=time.monotonic()
    import ctranslate2 as ct
    import numpy as np
    if metadata.version("ctranslate2")!="4.6.2":
        raise RuntimeError("Unreviewed CTranslate2 runtime")
    modes=ct.get_supported_compute_types("cpu")
    if "int8" not in modes:
        raise RuntimeError("CPU INT8 unsupported")
    # Exercise native extension and native StorageView on a real allocated
    # tensor. No invented speech, model checkpoint or accuracy assertion.
    matrix=np.arange(4096,dtype=np.int32).reshape(64,64)
    storage=ct.StorageView.from_array(matrix)
    if tuple(storage.shape)!=(64,64) or storage.device!="cpu":
        raise RuntimeError("Native CPU tensor allocation mismatch")
    if int(np.asarray(storage).sum())!=8386560:
        raise RuntimeError("Native CPU tensor round trip failed")
    print(json.dumps({"schema":"feature7_cpu_runtime_compatibility_v1",
      "python_version":platform.python_version(),"ctranslate2":metadata.version("ctranslate2"),
      "architecture":platform.machine(),"available_logical_cpus":len(affinity),
      "probe_affinity_cpus":len(os.sched_getaffinity(0)),
      "cpu_quota":read_limit("/sys/fs/cgroup/cpu.max"),
      "memory_limit_bytes":read_limit("/sys/fs/cgroup/memory.max"),
      "cpu_int8_supported":True,"native_tensor_roundtrip_passed":True,
      "process_peak_rss_bytes":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,
      "wall_seconds":round(time.monotonic()-started,4),
      "model_inference_executed":False,"speech_accuracy_verified":False,
      "hosted_worker_verified":False,"gpu_used":False},sort_keys=True))
if __name__=="__main__":
    main()
