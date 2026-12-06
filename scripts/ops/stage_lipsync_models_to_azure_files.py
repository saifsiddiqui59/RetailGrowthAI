"""Stage LatentSync 1.5 lip-sync weights into the shared model share (no GPU).

Same checks as stage_feature35_models_to_azure_files.stage(): official
Hugging Face revision, LFS SHA-256, byte count, Azure read-back. Plus the
MediaPipe Face Landmarker model (Apache 2.0) at a pinned SHA-256.
Files land under lipsync/ of share retailgrowth-models (mounted read-only at
/mnt/retailgrowth-models/lipsync in the GPU job).
Licences: LatentSync weights Apache 2.0 (ByteDance), sd-vae-ft-mse MIT
(Stability AI), Whisper tiny MIT (OpenAI), MediaPipe model Apache 2.0.
"""
import hashlib
import io
import json
import os
import sys
from pathlib import Path

import requests
from huggingface_hub import HfApi
from azure.core.exceptions import ResourceNotFoundError
from azure.storage.fileshare import ShareServiceClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage_feature35_models_to_azure_files import ACCOUNT, SHARE, ensure_directories, stage  # noqa: E402

HF_ITEMS = [
    ("lipsync", "ByteDance/LatentSync-1.5", "latentsync_unet.pt"),
    ("lipsync/whisper", "ByteDance/LatentSync-1.5", "whisper/tiny.pt"),
    ("lipsync/sd-vae-ft-mse", "stabilityai/sd-vae-ft-mse", "diffusion_pytorch_model.safetensors"),
]
FACE_URL = ("https://storage.googleapis.com/mediapipe-models/face_landmarker/"
            "face_landmarker/float16/1/face_landmarker.task")
FACE_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
FACE_SIZE = 3758596
MANIFEST = "lipsync/lipsync-sha256-manifest.json"


def stage_face(share):
    dest = "lipsync/face_landmarker.task"
    client = share.get_file_client(dest)
    try:
        meta = client.get_file_properties().metadata or {}
        if meta.get("sha256") == FACE_SHA256 and meta.get("complete") == "true":
            print("SKIP completed verified file", dest, flush=True)
            return {"path": dest, "sha256": FACE_SHA256, "size": FACE_SIZE, "source": FACE_URL}
        client.delete_file()
    except ResourceNotFoundError:
        pass
    data = requests.get(FACE_URL, timeout=(30, 120)).content
    if len(data) != FACE_SIZE or hashlib.sha256(data).hexdigest() != FACE_SHA256:
        raise ValueError("Face landmarker checksum mismatch")
    client.upload_file(io.BytesIO(data))
    client.set_file_metadata({"complete": "true", "sha256": FACE_SHA256})
    print("VERIFIED", dest, "SHA256", FACE_SHA256, flush=True)
    return {"path": dest, "sha256": FACE_SHA256, "size": FACE_SIZE, "source": FACE_URL}


def main():
    key = os.environ.get("AZURE_STORAGE_ACCOUNT_KEY")
    if not key or os.getenv("RETAIL_LIPSYNC_ALLOW_STAGE") != "YES":
        raise ValueError("Approved staging credentials/flag missing")
    share = ShareServiceClient(account_url="https://" + ACCOUNT + ".file.core.windows.net",
                               credential=key).get_share_client(SHARE)
    ensure_directories(share, "lipsync")
    api = HfApi()
    proofs = [stage(share, api, *item) for item in HF_ITEMS]
    proofs.append(stage_face(share))
    total = sum(p["size"] for p in proofs)
    if total > 12 * 1024 ** 3:
        raise ValueError("Unexpected lip-sync model size")
    data = json.dumps({"gpu_started": False, "files": proofs, "total_bytes": total}, indent=2).encode()
    share.get_file_client(MANIFEST).upload_file(io.BytesIO(data))
    print(data.decode())
    print("READY: lip-sync weights integrity-verified, GPU never started")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("STAGING FAILED:", type(exc).__name__, str(exc)[:400], file=sys.stderr)
        sys.exit(3)
