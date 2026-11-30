"""GPU-off release evidence binding for actual reviewed Wan build inputs.

This validates independent attestations, NOT a container build or GPU start.
An operator-supplied verifier must authenticate the protected evidence.
No downloads, cloud mutations, runtime launch or paid inference.
"""
from copy import deepcopy
from hashlib import sha256
import json
import re
from .wan22_native_preflight import validate_runtime_lock, validate_native_graph_against_object_info
from ..shared_model_mount import EXPECTED
from ..wan22_motion_adapter import WanCompatibilityError, WanShotPackage

_SHA=re.compile(r"^[a-f0-9]{64}$")
def _digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def validate_release_evidence(*, package, runtime_lock, approved_image_digest, approved_base_image,
        reviewed_wheel_sha256, mounted_hashes, object_info, evidence, verify_protected_evidence):
    if type(package) is not WanShotPackage or not callable(verify_protected_evidence):
        raise WanCompatibilityError("Protected runtime evidence required")
    if type(runtime_lock) is not dict or runtime_lock.get("base_image")!=approved_base_image:
        raise WanCompatibilityError("Independent base image review required")
    validate_runtime_lock(runtime_lock,approved_image_digest=approved_image_digest,
                          reviewed_wheel_sha256=reviewed_wheel_sha256)
    if type(mounted_hashes) is not dict or mounted_hashes!={k:v[1] for k,v in EXPECTED.items()}:
        raise WanCompatibilityError("All six original model hashes required")
    try:
        graph_digest=_digest(package.graph)
        lineage_digest=_digest(package.lineage)
        negative=package.graph["prompt"]["5"]["inputs"]["text"]
        filename=package.graph["prompt"]["6"]["inputs"]["image"]
        if (_digest({"positive":package.graph["prompt"]["4"]["inputs"]["text"],
                     "negative":negative})!=package.prompt_sha256
                or lineage_digest!=package.lineage_sha256
                or package.graph["prompt"]["4"]["inputs"]["text"]!=package.prompt):
            raise WanCompatibilityError("Unapproved creative graph digest")
    except (KeyError,TypeError,ValueError) as exc:
        raise WanCompatibilityError("Invalid approved native graph") from exc
    validate_native_graph_against_object_info(package.graph,object_info,
        expected_input_filename=filename,expected_negative_prompt=negative)
    expected={"schema":"retailgrowth.f5-runtime-evidence.v1","image":approved_image_digest,
        "base_image":approved_base_image,"runtime_lock_sha256":_digest(runtime_lock),
        "model_hashes_sha256":_digest(mounted_hashes),"object_info_sha256":_digest(object_info),
        "sbom_sha256":None,"build_receipt_sha256":None,"mount_receipt_sha256":None,
        "runtime_receipt_sha256":None}
    if type(evidence) is not dict or set(evidence)!=set(expected):
        raise WanCompatibilityError("Incomplete protected runtime evidence")
    for key in ("sbom_sha256","build_receipt_sha256","mount_receipt_sha256","runtime_receipt_sha256"):
        val=evidence[key]
        if type(val) is not str or not _SHA.fullmatch(val):
            raise WanCompatibilityError("Immutable runtime artifact receipt missing")
        expected[key]=val
    if evidence!=expected or verify_protected_evidence(deepcopy(expected)) is not True:
        raise WanCompatibilityError("Protected runtime attestation denied")
    try:
        unchanged = (evidence == expected
            and _digest(runtime_lock) == expected["runtime_lock_sha256"]
            and _digest(mounted_hashes) == expected["model_hashes_sha256"]
            and _digest(object_info) == expected["object_info_sha256"]
            and _digest(package.graph) == graph_digest
            and _digest(package.lineage) == lineage_digest
            and package.lineage_sha256 == lineage_digest)
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise WanCompatibilityError("Runtime evidence changed during attestation") from exc
    if not unchanged:
        raise WanCompatibilityError("Runtime evidence changed during attestation")
    return {"schema":"retailgrowth.f5-runtime-source-preflight.v1",
        "evidence_sha256":_digest(expected),"image":approved_image_digest,
        "gpu_started":False,"gpu_authorized":False,"can_generate":False}
