#!/usr/bin/env bash
# CPU runner, actual CUDA-target candidate image; no publish, model, GPU or secrets.
set -euo pipefail
root="$(git rev-parse --show-toplevel)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
rev=79cf64c21a1dba50749945ba9fe2e3a692f45438
base_tag=pytorch/pytorch:2.8.0-cuda12.8-cudnn9-runtime
git init -q "$work/source"
git -C "$work/source" remote add origin https://github.com/Comfy-Org/ComfyUI.git
git -C "$work/source" fetch --depth=1 origin "$rev"
test "$(git -C "$work/source" rev-parse FETCH_HEAD)" = "$rev"
mkdir "$work/reviewed" "$work/reviewed/wheels"
git -C "$work/source" archive --prefix=ComfyUI/ --format=tar "$rev" > "$work/reviewed/comfy.tar"
test "$(git get-tar-commit-id < "$work/reviewed/comfy.tar")" = "$rev"
git -C "$work/source" show "$rev:requirements.txt" > "$work/reviewed/upstream.txt"
sha="$(sha256sum "$work/reviewed/comfy.tar" | cut -d' ' -f1)"
docker pull --platform linux/amd64 "$base_tag"
base="$(docker image inspect --format '{{index .RepoDigests 0}}' "$base_tag")"
[[ "$base" =~ ^[^[:space:]@]+@sha256:[0-9a-f]{64}$ ]]
# Resolve candidate dependencies inside the same CUDA base, without upgrading
# its preinstalled torch stack. Only public PyPI wheel hashes, never sdist.
docker run --rm --platform linux/amd64 --entrypoint /bin/bash \
  -v "$work/reviewed:/work" "$base" -ec '
  python -c "import torch; assert torch.version.cuda and not torch.cuda.is_available()"
  python -m pip freeze | grep -Ei "^(torch|torchvision|torchaudio|triton)==" > /work/constraints.txt
  test -s /work/constraints.txt
  python -m pip install --dry-run --report /work/resolved.json --only-binary=:all: --no-cache-dir --index-url https://pypi.org/simple -c /work/constraints.txt -r /work/upstream.txt
  python - <<'"'"'PY'"'"'
import json,re
from pathlib import Path
from urllib.parse import urlsplit
rows=json.loads(Path("/work/resolved.json").read_text())["install"]
lock=[]
for row in rows:
    meta=row["metadata"]
    info=row["download_info"]
    url=urlsplit(info["url"])
    digest=info.get("archive_info",{}).get("hashes",{}).get("sha256","")
    name,version=meta["name"],meta["version"]
    if (url.scheme!="https" or url.hostname!="files.pythonhosted.org"
            or not url.path.endswith(".whl") or not re.fullmatch("[a-f0-9]{64}",digest)
            or not re.fullmatch("[A-Za-z0-9_.-]+",name)
            or not re.fullmatch("[A-Za-z0-9_.+!-]+",version)):
        raise SystemExit("Unreviewable dependency candidate")
    lock.append(name+"=="+version+" --hash=sha256:"+digest)
Path("/work/requirements.lock").write_text("\n".join(sorted(lock))+"\n")
PY
  python -m pip download --no-deps --require-hashes --only-binary=:all: --no-cache-dir --index-url https://pypi.org/simple --dest /work/wheels -r /work/requirements.lock
'
tag=retailgrowth-feature3-comfyui:ci-candidate
docker buildx build --platform linux/amd64 --load --network none \
  --build-context reviewed_comfy="$work/reviewed" \
  --build-arg COMFY_BASE_IMAGE="$base" --build-arg COMFY_SOURCE_SHA256="$sha" \
  -f "$root/infra/azure/feature3-comfyui/Dockerfile" -t "$tag" "$root"
# Actual image: import the target stack, validate native graph node schemas via
# pinned ComfyUI on CPU, no checkpoint or inference. Network namespace private.
docker run --rm --network none --entrypoint python "$tag" -c '
import torch,sys,subprocess,tempfile,time,json,urllib.request,os
from pathlib import Path
assert torch.version.cuda and not torch.cuda.is_available()
sys.path.insert(0,"/opt/retailgrowthai/poster-engine")
from gpu_worker_v2 import build_comfy_flux_graph, build_comfy_garment_preview_graph
from ai_providers_v2 import InferenceJob
from uuid import uuid4
shop,job,asset=[str(uuid4()) for _ in range(3)]
graphs=[build_comfy_flux_graph(InferenceJob(shop,job,"text_to_image",prompt="Synthetic product")),
        build_comfy_flux_graph(InferenceJob(shop,job,"image_edit",(asset,),prompt="Synthetic edit"),edit=True),
        build_comfy_garment_preview_graph(InferenceJob(shop,job,"virtual_try_on",(asset,str(uuid4())),category="tops"))]
from feature5_motion.infra.feature35_comfy_api_graphs import wan22_ti2v_5b_t4_preview
graphs.append(wan22_ti2v_5b_t4_preview(prompt="Synthetic motion",seed=1,approved_input_file="start.png")["prompt"])
with tempfile.TemporaryDirectory() as td:
    paths=[Path(td)/name for name in ("input","output","temp","user")]
    for p in paths:p.mkdir()
    cmd=[sys.executable,"/opt/ComfyUI/main.py","--cpu","--listen","127.0.0.1","--port","8188",
         "--offline","--disable-all-custom-nodes","--disable-auto-launch",
         "--input-directory",str(paths[0]),"--output-directory",str(paths[1]),
         "--temp-directory",str(paths[2]),"--user-directory",str(paths[3])]
    proc=subprocess.Popen(cmd,cwd="/opt/ComfyUI",env={**os.environ,"HOME":td})
    try:
        end=time.monotonic()+120
        while True:
            if proc.poll() is not None or time.monotonic()>end:raise RuntimeError("CPU ComfyUI startup failed")
            try:
                with urllib.request.urlopen("http://127.0.0.1:8188/system_stats",timeout=3) as r:json.load(r)
                break
            except OSError:time.sleep(1)
        for graph in graphs:
            for node in graph.values():
                kind=node["class_type"]
                with urllib.request.urlopen("http://127.0.0.1:8188/object_info/"+kind,timeout=5) as r:
                    obj=json.load(r)[kind]["input"]
                names=set(obj.get("required",{}))|set(obj.get("optional",{}))
                assert set(node["inputs"])<=names,(kind,node["inputs"],names)
                assert set(obj.get("required",{}))<=set(node["inputs"]),(kind,obj["required"],node["inputs"])
    finally:
        proc.terminate()
        try:proc.wait(timeout=10)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=10)
print("CUDA-target image built; real CPU ComfyUI native node contracts (FLUX + Wan T4 preview) passed; no GPU inference")
'
receipt="${RUNNER_TEMP:-$work}/feature3-comfyui-build-receipt"
mkdir -p "$receipt"
cp "$work/reviewed/requirements.lock" "$receipt/requirements.lock"
cp "$work/reviewed/constraints.txt" "$receipt/constraints.txt"
base="$base" source_rev="$rev" source_sha="$sha" image_id="$(docker image inspect --format '{{.Id}}' "$tag")" \
  python3 - "$receipt" <<'PY'
import hashlib,json,os,sys
from pathlib import Path
p=Path(sys.argv[1])
def digest(name):return hashlib.sha256((p/name).read_bytes()).hexdigest()
(p/"receipt.json").write_text(json.dumps({
 "schema":"retailgrowth.feature3.comfyui-build-candidate.v1",
 "source_commit":os.environ.get("GITHUB_SHA","local"),
 "base_image":os.environ["base"],"comfy_revision":os.environ["source_rev"],
 "comfy_archive_sha256":os.environ["source_sha"],"local_image_id":os.environ["image_id"],
 "requirements_lock_sha256":digest("requirements.lock"),
 "constraints_sha256":digest("constraints.txt"),
 "cpu_node_contracts_passed":True,"gpu_executed":False,"registry_published":False
},sort_keys=True,indent=2)+"\n")
PY
out="${GITHUB_STEP_SUMMARY:-/dev/stdout}"
{
 echo '## Feature3 actual CUDA-target candidate build'
 echo "Base: $base"
 echo "ComfyUI source: $rev / $sha"
 echo "Dependency candidate lock SHA256: $(sha256sum "$work/reviewed/requirements.lock" | cut -d' ' -f1)"
 echo "Local image ID: $(docker image inspect --format '{{.Id}}' "$tag")"
 echo 'Candidate only: no registry push, independent dependency review, GPU activation or hosted deployment.'
} >> "$out"
