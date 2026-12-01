"""Read actual retained legacy rendered outputs through signed Y1 download APIs.

No job creation, storage write or signed URL persistence. Verify exact existing
fixture lineage, tenant status/download denial, actual MP4 stream metadata
and bounded byte parity with authenticated storage. This is not a full decode.
"""
import hashlib
import json
import math
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request

import f4_reusable_dev_campaign as campaign
import f4_reusable_dev_fixtures as fixtures
import p0249_y1_api_denials as denials
import p0249_retained_y1_campaign_parity as parity

BUCKET = "retailgrowth-media"
ORIGIN = fixtures.helper.SUPABASE
MAX_BYTES = {"video/mp4": 80 * 1024 * 1024, "image/png": 12 * 1024 * 1024}


def require(ok, reason):
    fixtures.require(ok, reason)


def exactly_one(rows, reason):
    require(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict), reason)
    return rows[0]


def rows(bearer, table, **query):
    return fixtures.user_call(bearer, "/rest/v1/" + table + "?" + urlencode(query))


def asset_path(asset, sid, jid, kind, poster_id=None):
    sid, jid = fixtures.canonical(sid), fixtures.canonical(jid)
    mime = "video/mp4" if kind == "render" else "image/png"
    require(asset.get("shop_id") == sid and asset.get("storage_bucket") == BUCKET
            and asset.get("mime_type") == mime and asset.get("source") == "GENERATED"
            and asset.get("license_name") == "owned", "RENDERED_ASSET_LINEAGE_UNVERIFIED")
    path = asset.get("object_path")
    prefix = (sid + "/renders/" + jid + "/" if kind == "render"
              else sid + "/posters/" + fixtures.canonical(poster_id) + "/")
    suffix = ".mp4" if kind == "render" else ".png"
    require(isinstance(path, str) and path.startswith(prefix) and path.endswith(suffix),
            "UNVERSIONED_RENDERED_ASSET")
    fixtures.canonical(path[len(prefix):-len(suffix)])
    return path, mime


def validate_signed_url(url, object_path):
    require(isinstance(url, str) and 0 < len(url) <= 8192
            and not any(c in url for c in "\r\n"), "SIGNED_LINK_INVALID")
    u = urlsplit(url)
    expected = urlsplit(ORIGIN)
    query = parse_qs(u.query, keep_blank_values=True)
    require(u.scheme == "https" and u.netloc == expected.netloc and not u.fragment
            and u.path == "/storage/v1/object/sign/" + BUCKET + "/" + quote(object_path, safe="/")
            and set(query) == {"token"} and len(query["token"]) == 1
            and bool(re.fullmatch(r"[A-Za-z0-9_.-]{16,8192}", query["token"][0])),
            "SIGNED_LINK_SCOPE_UNVERIFIED")
    return url


def verify_mp4_codec(path, runner=subprocess.run):
    # Inspect only locally captured bounded bytes, never a signed URL.
    # Restrict protocols and demuxer; no network or arbitrary playlist input.
    result = runner(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                     "-f", "mov", "-show_streams", "-show_format", "-of", "json",
                     str(path)], capture_output=True, text=True, timeout=30, check=False)
    require(result.returncode == 0 and len(result.stdout) <= 100_000,
            "PRIVATE_MP4_PROBE_FAILED")
    try:
        meta = json.loads(result.stdout)
        streams = meta["streams"]
        duration = float(meta["format"]["duration"])
        video = [row for row in streams if row.get("codec_type") == "video"]
        audio = [row for row in streams if row.get("codec_type") == "audio"]
        valid = (len(streams) == 2 and len(video) == len(audio) == 1
                 and video[0].get("codec_name") == "h264"
                 and video[0].get("width") == 1080 and video[0].get("height") == 1920
                 and audio[0].get("codec_name") == "aac"
                 and math.isfinite(duration) and abs(duration - 30) <= 0.12)
    except (ValueError, TypeError, KeyError, AttributeError):
        valid = False
    require(valid, "PRIVATE_MP4_CODEC_CONTRACT_FAILED")


def read_bytes(url, mime, headers=None):
    # Callers construct exact private DEV object URLs or first validate the
    # short-lived signed URL. No redirect may receive a JWT or signed token.
    req = Request(url, headers={**(headers or {}), "Cache-Control": "no-store"})
    # Private temporary directory; never persist media, tokens or customer data
    # as a CI artifact. Probe precisely the bytes used for the digest.
    with tempfile.TemporaryDirectory(prefix="rgai-private-readback-") as directory:
        path = Path(directory) / "captured.mp4"
        with path.open("wb") as local, fixtures.helper.NO_REDIRECT_OPENER.open(req, timeout=60) as response:
            require(response.geturl() == req.full_url and response.status == 200,
                    "PRIVATE_DOWNLOAD_RESPONSE_UNVERIFIED")
            digest, total, prefix = hashlib.sha256(), 0, b""
            while True:
                block = response.read(min(1024 * 1024, MAX_BYTES[mime] + 1 - total))
                if not block:
                    break
                total += len(block)
                require(total <= MAX_BYTES[mime], "PRIVATE_OUTPUT_SIZE_EXCEEDED")
                prefix = (prefix + block)[:32]
                digest.update(block)
                if mime == "video/mp4":
                    local.write(block)
        require(total >= 100 and (prefix.startswith(b"\x89PNG\r\n\x1a\n") if mime == "image/png"
                                  else prefix[4:8] == b"ftyp"), "PRIVATE_OUTPUT_SIGNATURE_INVALID")
        if mime == "video/mp4":
            verify_mp4_codec(path)
        return total, digest.hexdigest()


def inventory(bearer, shop, saved, kind):
    sid, cid, did = shop["id"], saved["campaign_id"], saved["day_id"]
    if kind == "render":
        job = exactly_one(rows(bearer, "render_jobs", shop_id="eq." + sid, campaign_id="eq." + cid,
                    day_id="eq." + did, select="id,shop_id,campaign_id,day_id,requested_by,status,output_asset_id,error_code",
                    limit=2), "EXACT_RETAINED_RENDER_REQUIRED")
        require(job.get("campaign_id") == cid and job.get("day_id") == did, "RENDER_DAY_MISMATCH")
        parent = None
    else:
        draft = exactly_one(rows(bearer, "poster_drafts", shop_id="eq." + sid,
                      campaign_id="eq." + cid, day_id="eq." + did,
                      select="id,shop_id,campaign_id,day_id,status,output_asset_id", limit=2),
                      "EXACT_RETAINED_POSTER_REQUIRED")
        parent = fixtures.canonical(draft["id"])
        require(draft.get("shop_id") == sid and draft.get("campaign_id") == cid
                and draft.get("day_id") == did and draft.get("status") == "READY",
                "POSTER_DRAFT_LINEAGE_UNVERIFIED")
        job = exactly_one(rows(bearer, "poster_jobs", shop_id="eq." + sid,
                    poster_id="eq." + parent, select="id,shop_id,poster_id,requested_by,status,output_asset_id,error_code",
                    limit=2), "EXACT_RETAINED_POSTER_JOB_REQUIRED")
        require(job.get("poster_id") == parent and job.get("output_asset_id") == draft.get("output_asset_id"),
                "POSTER_OUTPUT_MISMATCH")
    jid, aid = fixtures.canonical(job["id"]), fixtures.canonical(job["output_asset_id"])
    require(job.get("shop_id") == sid and job.get("requested_by") == shop["owner_user_id"]
            and job.get("status") == "SUCCEEDED" and job.get("error_code") is None,
            "RETAINED_JOB_NOT_SUCCEEDED")
    asset = exactly_one(rows(bearer, "media_assets", id="eq." + aid, shop_id="eq." + sid,
                     select="id,shop_id,storage_bucket,object_path,mime_type,source,license_name", limit=2),
                     "RETAINED_GENERATED_ASSET_REQUIRED")
    require(asset.get("id") == aid, "RETAINED_ASSET_MISMATCH")
    path, mime = asset_path(asset, sid, jid, kind, parent)
    status = {"job_id": jid, "status": "SUCCEEDED", "output_asset_id": aid, "error_code": None}
    if parent is not None:
        status["poster_id"] = parent
    return jid, aid, path, mime, status


def verify(subjects, request=denials._request, fetch=read_bytes):
    tokens = denials.validate_subjects(subjects)
    pair = campaign.read_saved_pair(subjects)
    expected = {}
    for i, (bearer, shop, _, _) in enumerate(subjects):
        for kind in ("render", "poster"):
            expected[i, kind] = inventory(bearer, shop, pair[i], kind)
    require(len({v[0] for v in expected.values()}) == 4, "DISTINCT_RENDERED_JOBS_REQUIRED")
    for (i, kind), (jid, aid, path, mime, status) in expected.items():
        bearer, shop, _, _ = subjects[i]
        foreign = subjects[1-i][0]
        route = "/api/" + ("render-jobs/" if kind == "render" else "poster-jobs/") + jid
        require(request("GET", route, tokens[i]) == (200, status), "OWN_RENDERED_STATUS_UNVERIFIED")
        for token in (tokens[1-i], None, parity.changed_signature(tokens[i])):
            expected_denial = denials.NOT_FOUND if token == tokens[1-i] else denials.UNAUTHORIZED
            require(request("GET", route, token) == expected_denial
                    and request("GET", route + "/download", token) == expected_denial,
                    "PRIVATE_API_DENIAL_UNVERIFIED")
        require(rows(foreign, "media_assets", id="eq." + aid, select="id", limit=1) == [],
                "FOREIGN_GENERATED_ASSET_VISIBLE")
        code, payload = request("GET", route + "/download", tokens[i])
        require(code == 200 and isinstance(payload, dict) and set(payload) == {"url"},
                "OWN_SIGNED_DOWNLOAD_UNVERIFIED")
        signed = validate_signed_url(payload["url"], path)
        signed_bytes = fetch(signed, mime)
        # Compare actual signed download bytes with the exact private object
        # bytes, not response metadata. Do not forward auth to the signed URL.
        # Registered media is backend-only: the reference read goes through the
        # private-media gateway, which re-checks session and membership.
        raw_url = ORIGIN + "/functions/v1/private-media?" + urlencode(
            {"shop_id": fixtures.canonical(shop["id"]), "asset_id": aid})
        require(fetch(raw_url, mime, bearer) == signed_bytes, "PRIVATE_DOWNLOAD_BYTE_MISMATCH")
    return {"own_status": 4, "own_download": 4, "foreign_or_invalid_denials": 24}
