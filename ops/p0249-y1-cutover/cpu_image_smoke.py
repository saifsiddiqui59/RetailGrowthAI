"""Offline, network-isolated smoke of the actual Y1 CPU container.
Runs as the image's non-root user; no Azure credentials or queue consumers.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, "/app/ops/p0249-y1-cutover")
sys.path.insert(0, "/app/azure-functions/campaign-api")
import cpu_render_job
import render_worker
import admin_store
import private_media
from azure.storage.queue import QueueClient


def run():
    assert os.getuid() == 65532, "container user mismatch"
    assert callable(render_worker.process_render) and callable(QueueClient.from_connection_string)
    assert callable(admin_store.AdminStore) and callable(private_media.PrivateMedia)
    try:
        cpu_render_job.preflight({})
    except RuntimeError:
        pass
    else:
        raise AssertionError("missing activation must fail")
    font = subprocess.check_output(["fc-match", "-f", "%{family}", "DejaVu Sans"], text=True, timeout=10)
    assert "DejaVu Sans" in font, "renderer font missing"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "synthetic.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=c=navy:s=1080x1920:r=30",
                        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                        "-vf", "drawtext=font=DejaVu Sans:text=CPU smoke:fontsize=48:fontcolor=white:x=40:y=60",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-threads", "2", "-c:a", "aac", "-t", "2", str(path)],
                       check=True, timeout=90)
        result = json.loads(subprocess.check_output(["ffprobe", "-v", "error",
            "-show_streams", "-show_format", "-of", "json", str(path)], timeout=20))
        video = [s for s in result["streams"] if s["codec_type"] == "video"]
        audio = [s for s in result["streams"] if s["codec_type"] == "audio"]
        assert len(video) == len(audio) == 1
        assert (video[0]["codec_name"], video[0]["width"], video[0]["height"]) == ("h264", 1080, 1920)
        assert audio[0]["codec_name"] == "aac"
        assert 1.9 <= float(result["format"]["duration"]) <= 2.2
    print("P0249_CPU_CONTAINER_NONROOT_IMPORT_CODEC_FONT_SMOKE=PASS")
    print("P0249_CPU_IMAGE_HOSTED_ACTIVATION=false")


if __name__ == "__main__":
    run()
