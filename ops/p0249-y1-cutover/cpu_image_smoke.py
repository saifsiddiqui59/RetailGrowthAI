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



def actual_worker_smoke():
    """Run the real legacy worker with synthetic PNGs and in-memory I/O.

    No production rights override, network, cloud data or actual queue writes.
    The simulated store authorizes only the exact synthetic fixture; actual
    PrivateMedia upload/readback code and actual FFmpeg render are exercised.
    """
    from io import BytesIO
    from types import SimpleNamespace
    from PIL import Image
    import hashlib
    from uuid import UUID

    ids = [str(UUID(int=i)) for i in range(1, 8)]
    sid, cid, did, jid, lease, image_a, image_b = ids
    origin = "https://offline.invalid"
    prefix = origin + "/storage/v1/object/retailgrowth-media/"
    inputs = {}
    assets = {}
    for aid, color in ((image_a, (20, 70, 130)), (image_b, (120, 55, 20))):
        buf = BytesIO()
        Image.new("RGB", (360, 640), color).save(buf, format="PNG")
        key = sid + "/uploads/" + aid + ".png"
        inputs[prefix + key] = buf.getvalue()
        assets[aid] = {"shop_id": sid, "storage_bucket": "retailgrowth-media",
                       "license_name": "owned", "attribution": "Local synthetic CI image",
                       "source": "UPLOADED", "mime_type": "image/png", "object_path": key}
    day = {"id": did, "shop_id": sid, "campaign_id": cid, "day_index": 1,
           "review_status": "DRAFT", "instagram": {"reel": {
               "duration_seconds": 30, "aspect_ratio": "9:16", "cta": "Synthetic CI",
               "storyboard": [{"start_seconds": i * 15, "duration_seconds": 15,
                               "asset_id": aid, "overlay_text": "Offline fixture " + str(i+1)}
                              for i, aid in enumerate((image_a, image_b))]}}}
    job = {"id": jid, "shop_id": sid, "campaign_id": cid, "day_id": did,
           "preset": "instagram_reel_30s", "attempts": 1, "render_claim_token": lease}
    events, uploaded = [], {}

    class Response(BytesIO):
        status = 200

    def transport(request, timeout):
        url = request.full_url
        assert url.startswith(prefix) and timeout in (30, 60)
        if request.get_method() == "POST":
            assert not uploaded and url == prefix + sid + "/renders/" + jid + "/" + lease + ".mp4"
            assert request.get_header("X-upsert") == "false"
            assert request.data[4:8] == b"ftyp"
            uploaded[url] = request.data
            events.append("upload")
            return Response(b"{}")
        assert request.get_method() == "GET"
        if url in inputs:
            return Response(inputs[url])
        assert url in uploaded and events == ["receive", "claim", "authorize", "upload"]
        events.append("readback")
        return Response(uploaded[url])

    class Admin:
        def render_status(self, value):
            assert value == jid
            return "QUEUED"

        def claim_render(self, value):
            assert value == jid
            events.append("claim")
            return job

        def render_authorized(self, value):
            assert value == job
            events.append("authorize")
            return True

        def render_sources(self, value):
            assert value == job
            return {"id": cid, "shop_id": sid, "status": "DRAFT"}, day, assets

        def complete_render(self, value, object_path):
            assert value == job and events[-1] == "readback"
            assert prefix + object_path in uploaded
            events.append("complete")

        def render_failure(self, *args, **kwargs):
            raise AssertionError("actual synthetic render unexpectedly failed")

    class Queue:
        def receive_messages(self, *, messages_per_page, visibility_timeout):
            assert messages_per_page == 1 and visibility_timeout == 2100
            events.append("receive")
            return iter([SimpleNamespace(content=jid, dequeue_count=1,
                                         id="offline-id", pop_receipt="offline-receipt")])

        def delete_message(self, mid, receipt):
            assert (mid, receipt) == ("offline-id", "offline-receipt")
            assert events[-1] == "complete"
            events.append("ack")

    backing = private_media.PrivateMedia(origin, "sb_secret_OFFLINE_SYNTHETIC_NOT_A_REAL_KEY", transport=transport)
    result = cpu_render_job.process_one(Queue(), Admin(), cpu_render_job.VerifiedPrivateMedia(backing),
                                        render_worker.process_render)
    assert result == "SUCCEEDED"
    assert events == ["receive", "claim", "authorize", "upload", "readback", "complete", "ack"]
    assert len(uploaded) == 1
    data = next(iter(uploaded.values()))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "worker-output.mp4"
        path.write_bytes(data)
        meta = json.loads(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            timeout=30))
        video = [s for s in meta["streams"] if s["codec_type"] == "video"]
        audio = [s for s in meta["streams"] if s["codec_type"] == "audio"]
        assert len(meta["streams"]) == 2 and len(video) == len(audio) == 1
        assert (video[0]["codec_name"], video[0]["width"], video[0]["height"]) == ("h264", 1080, 1920)
        assert audio[0]["codec_name"] == "aac"
        assert abs(float(meta["format"]["duration"]) - 30) <= 0.12
        assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(data).digest()
    print("P0249_CPU_ACTUAL_30S_WORKER_UPLOAD_READBACK_ACK=OFFLINE_PASS", flush=True)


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
    actual_worker_smoke()
    print("P0249_CPU_CONTAINER_NONROOT_IMPORT_CODEC_FONT_SMOKE=PASS")
    print("P0249_CPU_IMAGE_HOSTED_ACTIVATION=false")


if __name__ == "__main__":
    run()
