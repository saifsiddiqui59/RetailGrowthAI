"""Framework-agnostic HTTP boundary for retailer Premium AI Motion requests.

Source-only and DISABLED by default. Not registered in the Azure Functions app:
route registration belongs to the Y1 release owner and must be a separate,
reviewed change. GPU stays OFF; this module never calls a provider.

Two operations:
- submit: a verified retailer asks to queue one already-approved shot. The body
  carries identifiers only. Packages, prompts, prices, credit amounts or any
  other caller-chosen field are rejected, because the authoritative approved
  package, rights and budget are read server-side by ``NativeJobAdmission``.
- status: a verified shop member reads retailer-safe job status through the
  ``public.feature5_motion_jobs`` RPC, executed with the caller's own JWT so
  Postgres enforces membership (see supabase/candidates/feature5_motion_status_*).

Responses never echo internal exception text, binding hashes, attempt tokens,
lease times, credit receipts, object paths or media hashes.
"""
from __future__ import annotations

import json
import re

from .contracts import canonical_uuid

SUBMIT_KEYS = frozenset({"shop_id", "campaign_id", "approval_id", "job_id"})
STATUS_KEYS = frozenset({"job_id", "campaign_id", "status", "created_at",
                         "output_ready", "output_asset_id"})
JOB_STATES = frozenset({"QUEUED", "RUNNING", "UNKNOWN", "SUCCEEDED", "FAILED", "CANCELED"})
MAX_BODY = 4096
MAX_TOKEN = 16384
MAX_STATUS_LIMIT = 50
_HEADERS = {"Content-Type": "application/json", "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"}
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}(?::?\d{2})?)")
_BEARER = re.compile(r"Bearer ([A-Za-z0-9._~+/=-]+)")


class MotionHttpDenied(Exception):
    """Raised by an injected reader when Postgres denies membership (42501)."""


def _response(status, payload):
    return status, dict(_HEADERS), payload


def _error(status, code):
    return _response(status, {"error": code})


def _bearer(headers):
    if not isinstance(headers, dict):
        return None
    values = [v for k, v in headers.items() if isinstance(k, str) and k.lower() == "authorization"]
    if len(values) != 1 or not isinstance(values[0], str):
        return None
    match = _BEARER.fullmatch(values[0])
    if not match or not 0 < len(match.group(1)) <= MAX_TOKEN:
        return None
    return match.group(1)


def _unique_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate request field")
        result[key] = value
    return result


def _uuid(value):
    try:
        return canonical_uuid(value)
    except Exception:
        return None


def _status_row(row):
    if not isinstance(row, dict) or set(row) != STATUS_KEYS:
        raise ValueError("status row shape")
    job, campaign = _uuid(row["job_id"]), _uuid(row["campaign_id"])
    if job is None or campaign is None:
        raise ValueError("status identifiers")
    if row["status"] not in JOB_STATES:
        raise ValueError("status value")
    if type(row["output_ready"]) is not bool:
        raise ValueError("ready flag")
    if not isinstance(row["created_at"], str) or not _TIMESTAMP.fullmatch(row["created_at"]):
        raise ValueError("created_at")
    asset = row["output_asset_id"]
    ready = row["output_ready"]
    if ready:
        if row["status"] != "SUCCEEDED" or _uuid(asset) is None:
            raise ValueError("ready output")
    elif asset is not None:
        raise ValueError("unready output exposed")
    return {"job_id": job, "campaign_id": campaign, "status": row["status"],
            "created_at": row["created_at"], "output_ready": ready,
            "output_asset_id": asset if ready else None}


class NativeMotionHttp:
    """Pure request handlers. Hosting code adapts its request/response objects.

    ``admission`` is a ``NativeJobAdmission`` (or compatible) instance.
    ``read_status(token, shop_id, limit)`` must call the status RPC with the
    caller's JWT, raise ``MotionHttpDenied`` on a membership denial and return
    the decoded JSON array.
    """

    def __init__(self, *, admission=None, read_status=None, enabled=False):
        self._admission = admission
        self._read_status = read_status
        self._enabled = enabled

    def _ready(self, dependency):
        return self._enabled is True and dependency is not None

    def submit(self, *, method, headers, body, route_shop_id=None):
        if not self._ready(self._admission) or not callable(getattr(self._admission, "admit", None)):
            return _error(503, "premium_motion_disabled")
        if method != "POST":
            return _error(405, "method_not_allowed")
        token = _bearer(headers)
        if token is None:
            return _error(401, "authentication_required")
        if not isinstance(body, (bytes, bytearray)) or not 0 < len(body) <= MAX_BODY:
            return _error(400, "invalid_request")
        try:
            payload = json.loads(bytes(body).decode("utf-8"), object_pairs_hook=_unique_json_keys)
        except (UnicodeDecodeError, ValueError):
            return _error(400, "invalid_request")
        if not isinstance(payload, dict) or set(payload) != SUBMIT_KEYS:
            return _error(400, "invalid_request")
        ids = {key: _uuid(payload[key]) for key in SUBMIT_KEYS}
        if any(value is None for value in ids.values()):
            return _error(400, "invalid_request")
        # Hosts routing by shops/{shop_id}/premium-motion/jobs must pass the
        # path shop; a body naming another shop is rejected before admission.
        if route_shop_id is not None and route_shop_id != ids["shop_id"]:
            return _error(400, "invalid_request")
        try:
            admitted = self._admission.admit(token=token, **ids)
        except ValueError:
            # Includes WanCompatibilityError/MotionError: tenant, approval,
            # rights, budget or disabled-shop denial. Never echo the reason.
            return _error(409, "premium_motion_not_admitted")
        except Exception:
            return _error(503, "premium_motion_unavailable")
        if admitted != ids["job_id"]:
            return _error(503, "premium_motion_unavailable")
        return _response(202, {"job_id": admitted, "status": "QUEUED"})

    def status(self, *, method, headers, query):
        if not self._ready(self._read_status) or not callable(self._read_status):
            return _error(503, "premium_motion_disabled")
        if method != "GET":
            return _error(405, "method_not_allowed")
        token = _bearer(headers)
        if token is None:
            return _error(401, "authentication_required")
        if not isinstance(query, dict) or not set(query) <= {"shop_id", "limit"}:
            return _error(400, "invalid_request")
        shop = _uuid(query.get("shop_id"))
        raw_limit = query.get("limit", "20")
        if shop is None or not isinstance(raw_limit, str) or not re.fullmatch(r"[1-9][0-9]?", raw_limit):
            return _error(400, "invalid_request")
        limit = int(raw_limit)
        if limit > MAX_STATUS_LIMIT:
            return _error(400, "invalid_request")
        try:
            rows = self._read_status(token, shop, limit)
        except MotionHttpDenied:
            return _error(403, "forbidden")
        except Exception:
            return _error(503, "premium_motion_unavailable")
        try:
            if not isinstance(rows, list) or len(rows) > limit:
                raise ValueError("status list")
            jobs = [_status_row(row) for row in rows]
            if len({job["job_id"] for job in jobs}) != len(jobs):
                raise ValueError("duplicate job")
        except ValueError:
            return _error(503, "premium_motion_unavailable")
        return _response(200, {"jobs": jobs})


def postgrest_status_reader(*, supabase_url, publishable_key, post_json):
    """Build ``read_status`` that calls the RPC as the end user.

    ``post_json(url, headers, body_bytes)`` is the host's HTTPS transport and
    returns ``(status_code, decoded_json)``. The user's JWT is sent as the
    bearer, so Postgres evaluates ``auth.uid()``; no service role is used.
    """
    if not isinstance(supabase_url, str) or not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::443)?", supabase_url):
        raise ValueError("Supabase HTTPS origin required")
    if not isinstance(publishable_key, str) or not publishable_key or not callable(post_json):
        raise ValueError("Status reader configuration incomplete")
    url = supabase_url + "/rest/v1/rpc/feature5_motion_jobs"

    def read(token, shop_id, limit):
        headers = {"apikey": publishable_key, "Authorization": "Bearer " + token,
                   "Content-Type": "application/json", "Accept": "application/json"}
        body = json.dumps({"p_shop": shop_id, "p_limit": limit}, separators=(",", ":")).encode()
        status, payload = post_json(url, headers, body)
        if status in (401, 403):
            raise MotionHttpDenied()
        if status == 200:
            return payload
        # PostgREST maps 42501 to 403 for authenticated callers; anything else
        # is an outage, not a denial.
        raise RuntimeError("status RPC unavailable")

    return read
