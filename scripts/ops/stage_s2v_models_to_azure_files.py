"""Stage Wan 2.2 S2V-14B (speech-to-video) weights into the shared model share (no GPU).

Owner 2026-12-07: "Lets start on A100" (flat ad talking shots made from the
presenter photo plus the voice, instead of LatentSync on a still). Same checks
as stage_feature35_models_to_azure_files.stage(): official Hugging Face
revision, LFS SHA-256, byte count, Azure read-back. Files land under s2v/ of
share retailgrowth-models (mounted read-only at /mnt/retailgrowth-models/s2v);
the umt5 text encoder is reused from feature5/text_encoders.
Licence: Wan 2.2 weights Apache 2.0 (Wan-AI), Comfy-Org repackage; wav2vec2
large English (facebook, Apache 2.0).
"""
import io
import json
import os
import sys
from pathlib import Path

from huggingface_hub import HfApi
from azure.storage.fileshare import ShareServiceClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage_feature35_models_to_azure_files import ACCOUNT, SHARE, ensure_directories, stage  # noqa: E402

REPO = "Comfy-Org/Wan_2.2_ComfyUI_Repackaged"
HF_ITEMS = [
    ("s2v/diffusion_models", REPO, "split_files/diffusion_models/wan2.2_s2v_14B_fp8_scaled.safetensors"),
    ("s2v/audio_encoders", REPO, "split_files/audio_encoders/wav2vec2_large_english_fp16.safetensors"),
    ("s2v/vae", REPO, "split_files/vae/wan_2.1_vae.safetensors"),
]
MANIFEST = "s2v/s2v-sha256-manifest.json"
# fp8 scaled (~16 GB): the bf16 file (~32 GB) is over the 18 GiB per-file
# staging limit and would take twice as long to load on every paid A100 run.
MAX_BYTES = 24 * 1024 ** 3


def main():
    key = os.environ.get("AZURE_STORAGE_ACCOUNT_KEY")
    if not key or os.getenv("RETAIL_S2V_ALLOW_STAGE") != "YES":
        raise ValueError("Approved staging credentials/flag missing")
    share = ShareServiceClient(account_url="https://" + ACCOUNT + ".file.core.windows.net",
                               credential=key).get_share_client(SHARE)
    ensure_directories(share, "s2v")
    api = HfApi()
    proofs = [stage(share, api, *item) for item in HF_ITEMS]
    total = sum(p["size"] for p in proofs)
    if total > MAX_BYTES:
        raise ValueError("Unexpected S2V model size")
    data = json.dumps({"gpu_started": False, "files": proofs, "total_bytes": total}, indent=2).encode()
    share.get_file_client(MANIFEST).upload_file(io.BytesIO(data))
    print(data.decode())
    print("READY: Wan 2.2 S2V weights integrity-verified, GPU never started")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("STAGING FAILED:", type(exc).__name__, str(exc)[:400], file=sys.stderr)
        sys.exit(3)
