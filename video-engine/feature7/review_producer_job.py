"""Feature7 "Auto-edit this video": one queue message -> one fenced attempt.

claim request -> read the exact upload generation -> download the private MP4
-> verify bytes/codecs -> record the retailer's declared owner rights for those
bytes -> register it as a verified F7 video source -> build a
one-scene F4 draft from the campaign's APPROVED plan -> real CPU faster-whisper
transcript + review engine (review_producer.mjs) -> stage a PENDING F7 review
for the same retailer -> attach the server-held draft -> (optional, flag OFF)
save private preview Shorts -> settle the request.

All database and storage access is injected (``deps``); nothing comes from the
queue body except two canonical UUIDs. No render, credit, approval, URL or GPU.
A definitive problem settles FAILED with a bounded reason the retailer sees;
anything uncertain is re-raised, and the SQL claim becomes reclaimable after
30 minutes (at most three attempts).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from creative_contract import CreativeContractError
from feature4_review_bridge import build_feature7_review_view

QUEUE_NAME = "retail-feature7-review-produce"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
MAX_BYTES = 25 * 1024 * 1024
DURATIONS = (60, 30, 15)
HERE = Path(__file__).resolve().parent
DEPS = ("claim", "rpc", "download", "snapshot", "fail", "finish")
SHORT_MEDIA = re.compile(r"short-0([1-3])(\.captioned)?\.mp4")
SHORT_CROPS = ("FACE_TRACK", "CENTER", "FIT")


class Feature7ProducerError(RuntimeError):
    """A definitive, retailer-visible reason (bounded code)."""

    def __init__(self, code):
        if not re.fullmatch(r"[a-z_]{1,40}", code or ""):
            code = "review_engine_failed"
        super().__init__(code)
        self.code = code


def _uuid(value):
    return isinstance(value, str) and bool(UUID.fullmatch(value))


def parse_queue_message(body):
    if not isinstance(body, str) or len(body) != 73 or body[36] != ":":
        raise ValueError("Malformed Feature7 auto-edit message")
    shop_id, request_id = body[:36], body[37:]
    if not (_uuid(shop_id) and _uuid(request_id)):
        raise ValueError("Malformed Feature7 auto-edit message")
    return shop_id, request_id


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def probe(path, ffprobe="ffprobe"):
    """Codec/duration facts from actual bytes; never browser metadata."""
    out = subprocess.run([ffprobe, "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
                          "-show_entries", "format=duration:stream=codec_type,codec_name",
                          "-of", "json", str(path)], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise Feature7ProducerError("video_unreadable")
    data = json.loads(out.stdout or "{}")
    streams = data.get("streams") or []
    video = [s for s in streams if s.get("codec_type") == "video"]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    try:
        duration = float((data.get("format") or {}).get("duration"))
    except (TypeError, ValueError):
        raise Feature7ProducerError("video_unreadable") from None
    if len(video) != 1 or video[0].get("codec_name") not in ("h264", "hevc"):
        raise Feature7ProducerError("unsupported_video_format")
    if len(audio) != 1 or audio[0].get("codec_name") not in ("aac", "mp3", "opus"):
        raise Feature7ProducerError("no_speech_audio")
    if not 15.0 <= duration <= 120.0:
        raise Feature7ProducerError("video_length_15_to_120_seconds")
    return duration


def build_draft(shop_id, asset_id, script, duration):
    """One retailer-video scene filling the longest supported reel length."""
    texts = script.get("approved_text") if isinstance(script, dict) else None
    if not (isinstance(texts, list) and texts and isinstance(texts[0], str) and texts[0]):
        raise Feature7ProducerError("approve_video_plan_first")
    length = next(d for d in DURATIONS if d <= duration)
    return {
        "version": "rg_video_v2", "shop_id": shop_id, "mode": "media",
        "template": "cinematic", "duration_seconds": length,
        "output": {"width": 1080, "height": 1920, "fps": 24},
        "scenes": [{"start": 0, "duration": length, "headline": texts[0],
                    "asset_id": asset_id, "trim_start": 0}],
        "cta": script.get("cta"), "music_asset_id": None,
    }


def _engine():
    # Packaged worker: the Node engine lives in feature7/ next to the flat
    # Python modules; in the repository it sits beside this file.
    for script in (HERE / "feature7" / "review_producer.mjs", HERE / "review_producer.mjs"):
        if script.is_file() and not script.is_symlink():
            return script
    raise RuntimeError("Feature7 review engine missing from this image")


def run_producer(job, *, node="node", env=None, timeout=None):
    script = _engine()
    # Shorts add up to three CPU 9:16 renders; still inside the 20 min host limit.
    timeout = timeout or (1080 if job.get("shorts") else 600)
    proc = subprocess.run([node, str(script)], input=json.dumps(job),
                          capture_output=True, text=True, timeout=timeout, env=env,
                          cwd=str(script.parent))
    if proc.returncode:
        marker = re.search(r"F7_PRODUCER_FAILED:([a-z_]{1,40})", proc.stderr or "")
        raise Feature7ProducerError(marker.group(1) if marker else "review_engine_failed")
    return json.loads(proc.stdout)


def _save_shorts(deps, shop_id, request_id, token, manifest, out):
    """Best effort: a preview problem never fails or delays the auto-edit request."""
    saved = 0
    if not callable(getattr(deps, "upload_short", None)):
        return saved
    try:
        items = manifest.get("shorts") if isinstance(manifest, dict) else None
        for item in (items if isinstance(items, list) else [])[:3]:
            media = SHORT_MEDIA.fullmatch(str(item.get("media")))
            index = item.get("index")
            if not (media and type(index) is int and media.group(1) == str(index)
                    and item.get("subtitles") == f"short-0{index}.srt"
                    and item.get("crop_mode") in SHORT_CROPS
                    and type(item.get("start_ms")) is int and type(item.get("end_ms")) is int
                    and type(item.get("captions_burned")) is bool):
                continue
            local, srt = out / media.group(0), out / item["subtitles"]
            if (local.is_symlink() or not local.is_file() or srt.is_symlink() or not srt.is_file()
                    or _sha256(local) != item.get("media_sha256")):
                continue
            short_id = str(uuid.uuid4())
            key = deps.upload_short(shop_id, short_id, local, token)
            if key != f"{shop_id}/renders/{short_id}/{token}.mp4":
                continue
            if deps.rpc("feature7_shorts_save", {
                    "p_shop": shop_id, "p_request": request_id, "p_token": token, "p_short": short_id,
                    "p_index": index, "p_start_ms": item["start_ms"], "p_end_ms": item["end_ms"],
                    "p_crop": item["crop_mode"], "p_burned": item["captions_burned"],
                    "p_subtitles": srt.read_text(encoding="utf-8")}) == short_id:
                saved += 1
    except Exception:  # noqa: BLE001 - previews are optional; the review is already staged
        pass
    return saved


def process_feature7_auto_edit(shop_id, request_id, *, deps, asr, producer=run_producer,
                               ffprobe="ffprobe", workroot=None, shorts=None):
    if not (_uuid(shop_id) and _uuid(request_id)) or not all(callable(getattr(deps, n, None)) for n in DEPS):
        raise ValueError("Trusted worker dependencies and request identity required")
    claim = deps.claim(shop_id, request_id)
    if claim is None:
        return {"status": "NOT_CLAIMED", "request_id": request_id}
    token, actor, campaign, path = (claim.get("attempt_token"), claim.get("actor_id"),
                                    claim.get("campaign_id"), claim.get("object_path"))
    if not (_uuid(token) and _uuid(actor) and _uuid(campaign) and isinstance(path, str)
            and claim.get("shop_id") == shop_id and path.startswith(shop_id + "/uploads/")):
        raise ValueError("Claim returned an unexpected request")
    work = Path(tempfile.mkdtemp(prefix="f7-auto-", dir=workroot))
    try:
        try:
            gen = deps.rpc("feature7_read_upload_generation",
                           {"p_shop": shop_id, "p_actor": actor, "p_path": path})
            if not isinstance(gen, dict) or gen.get("object_path") != path:
                raise Feature7ProducerError("video_not_uploaded")
            size = gen.get("source_bytes")
            if type(size) is not int or not 100 <= size <= MAX_BYTES:
                raise Feature7ProducerError("video_too_large")
            root = work / "private"
            root.mkdir(mode=0o700)
            local = root / "source.mp4"
            deps.download(shop_id, path, local)
            if local.is_symlink() or not local.is_file() or local.stat().st_size != size:
                raise Feature7ProducerError("video_changed_during_upload")
            sha = _sha256(local)
            duration = probe(local, ffprobe)
            rights = hashlib.sha256(json.dumps({
                "basis": "retailer_declared_owned_upload", "request_id": request_id,
                "actor_id": actor, "object_path": path, "source_sha256": sha},
                sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            # The retailer's "I own this video" declaration (recorded with the
            # request) becomes the owner-rights row for these exact bytes.
            if deps.rpc("feature7_auto_edit_provision_rights", {
                    "p_shop": shop_id, "p_request": request_id, "p_token": token,
                    "p_sha": sha, "p_rights_sha": rights}) is not True:
                raise Feature7ProducerError("confirm_video_ownership")
            asset = deps.rpc("feature7_register_verified_video", {
                "p_shop": shop_id, "p_actor": actor, "p_path": path, "p_sha": sha,
                "p_rights_sha": rights, "p_bytes": size, "p_duration": int(duration * 1000),
                "p_attribution": "Retailer-declared ownership of this private upload",
                "p_expected_object_id": gen.get("object_id"),
                "p_expected_object_updated_at": gen.get("object_updated_at")})
            if not _uuid(asset):
                raise Feature7ProducerError("video_registration_refused")
            try:
                snapshot = deps.snapshot(shop_id, campaign, request_id, asset, path)
                draft = build_draft(shop_id, asset, snapshot.get("script"), duration)
                view = build_feature7_review_view(draft, snapshot)
            except (CreativeContractError, KeyError, TypeError, ValueError) as exc:
                raise Feature7ProducerError("approve_video_plan_first") from exc
            job = {
                "shop_id": shop_id, "campaign_id": campaign, "actor_id": actor,
                "request_id": request_id, "role": "EDITOR", "f4_view": view,
                "video": {"asset_id": asset, "root": str(root), "relative_path": local.name,
                          "sha256": sha, "rights_revision": "1", "has_audio": True},
                "asr": asr}
            if shorts:
                (work / "shorts").mkdir(mode=0o700)
                job["shorts"] = {**shorts, "out_dir": str(work / "shorts")}
            result = producer(job)
            req = result.get("request") if isinstance(result, dict) else None
            if not (isinstance(req, dict) and req.get("shop_id") == shop_id
                    and req.get("campaign_id") == campaign and req.get("actor_id") == actor
                    and req.get("source_ids") == [asset]):
                raise Feature7ProducerError("review_engine_failed")
        except Feature7ProducerError as exc:
            if not deps.fail(shop_id, request_id, token, exc.code):
                raise RuntimeError("Failure not recorded; request stays reclaimable") from exc
            return {"status": "FAILED", "request_id": request_id, "reason": exc.code}
        staged = deps.rpc("feature7_stage_verified_review", {
            "p_shop": shop_id, "p_campaign": campaign, "p_actor": actor,
            "p_draft": req["canonical_draft_sha256"], "p_candidate": req["candidate_sha256"],
            "p_proposal": req["proposal"], "p_ids": req["source_ids"]})
        review = staged.get("review_id") if isinstance(staged, dict) else None
        if not (_uuid(review) and staged.get("state") == "PENDING"):
            raise RuntimeError("Review staging unconfirmed; request stays reclaimable")
        if deps.rpc("feature7_attach_review_draft", {"p_shop": shop_id, "p_review": review,
                                                    "p_draft": req["canonical_draft_text"]}) is not True:
            raise RuntimeError("Server-held draft not attached")
        # Saved while this attempt still holds the RUNNING request (SQL fence).
        saved = _save_shorts(deps, shop_id, request_id, token, result.get("shorts"),
                             work / "shorts") if shorts else 0
        if not deps.finish(shop_id, request_id, token, review):
            raise RuntimeError("Auto-edit request not settled")
        summary = result.get("summary") or {}
        return {"status": "STAGED", "request_id": request_id, "review_id": review,
                "word_count": summary.get("word_count"),
                "pause_trim_candidates": summary.get("pause_trim_candidates"),
                "shorts_saved": saved}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def asr_runtime_from_env(environ=os.environ):
    """The image's pinned ASR venv/model (see asr_runtime/ and the Dockerfile)."""
    keys = ("FEATURE7_ASR_PYTHON", "FEATURE7_ASR_MODEL_DIR", "FEATURE7_ASR_MODEL_MANIFEST")
    values = [environ.get(k, "") for k in keys]
    if not all(v.startswith("/") for v in values):
        raise RuntimeError("Feature7 ASR runtime not provisioned in this image")
    return {"python_bin": values[0], "model_dir": values[1], "model_manifest": values[2], "threads": 2}


def shorts_runtime_from_env(environ=os.environ):
    """"Shorts from my video" runtime, or None while FEATURE7_SHORTS_ENABLED is not "true"."""
    flag = environ.get("FEATURE7_SHORTS_ENABLED", "false")
    if flag not in ("true", "false"):
        raise ValueError("FEATURE7_SHORTS_ENABLED must be exactly true or false")
    if flag == "false":
        return None
    keys = {"python": "FEATURE7_SHORTS_PYTHON", "face_model": "FEATURE7_SHORTS_FACE_MODEL",
            "fontsdir": "FEATURE7_SHORTS_FONTS", "ffmpeg": "FEATURE7_SHORTS_FFMPEG",
            "ffprobe": "FEATURE7_SHORTS_FFPROBE"}
    cfg = {k: environ.get(v, "") for k, v in keys.items()}
    if not all(v.startswith("/") and Path(v).exists() for v in cfg.values()):
        raise RuntimeError("Feature7 Shorts runtime not provisioned in this image")
    return cfg
