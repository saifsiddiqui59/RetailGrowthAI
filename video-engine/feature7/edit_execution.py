"""Feature7 approved-edit execution for the Feature4 CPU worker.

One queue message -> one fenced attempt:
  claim -> load server-held F4 draft/snapshot + approved F7 edit -> compile with
  the existing F4 ``execute_approved_edit`` -> record dispatch -> stage private
  sources -> native CPU render -> verify MP4 -> store private output and read it
  back -> ``feature7_finish_with_output`` (records output, settles credit).

All database, storage and renderer access is injected (``deps``); the Feature4
worker wires its trusted service clients. Nothing here trusts browser input,
retries on its own, signs URLs, or calls a model/GPU. Failure policy matches the
credit SQL: a definitive failure BEFORE dispatch is FAILED (refundable); any
failure or uncertainty AFTER dispatch is UNKNOWN (hold retained for reconciliation).
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from creative_contract import CreativeContractError
from feature4_edit_execution import draft_fingerprint, edit_decision_fingerprint, execute_approved_edit
from render_adapter import run_compiled_reel, verify_mp4

QUEUE_NAME = "retail-feature7-edit-render"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
SHA = re.compile(r"^[0-9a-f]{64}$")
MAX_BYTES = 50 * 1024 * 1024
DEPS = ("claim", "load_approved_edit", "record_dispatch", "stage_sources",
        "store_output", "finish", "finish_error")


class Feature7ExecutionError(RuntimeError):
    """Execution stopped; the job was settled or left for reconciliation."""


def _uuid(value):
    return isinstance(value, str) and bool(UUID.fullmatch(value))


def _evidence(job_id, token, stage, reason):
    payload = json.dumps({"schema": "retailgrowth.feature7.edit-failure.v1", "job_id": job_id,
                          "attempt_token": token, "stage": stage, "reason": reason},
                         sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def output_object_path(shop_id, job_id, token):
    return f"{shop_id}/renders/{job_id}/{token}.mp4"


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def process_feature7_edit(shop_id, job_id, *, deps, render=run_compiled_reel, verify=verify_mp4,
                          workroot=None, timeout_seconds=720):
    """Run one claimed attempt. Returns a small receipt; never a URL or key."""
    if not (_uuid(shop_id) and _uuid(job_id)) or not all(callable(getattr(deps, n, None)) for n in DEPS):
        raise Feature7ExecutionError("Trusted worker dependencies and job identity required")
    claim = deps.claim(shop_id, job_id)
    if claim is None:
        return {"status": "NOT_CLAIMED", "job_id": job_id}
    token = claim.get("attempt_token") if isinstance(claim, dict) else None
    if not _uuid(token):
        raise Feature7ExecutionError("Claim returned no attempt token")

    def fail(outcome, stage, reason):
        evidence = _evidence(job_id, token, stage, reason)
        if not deps.finish_error(shop_id, job_id, token, outcome, evidence):
            raise Feature7ExecutionError("Failure not recorded; reconcile before retry")
        return {"status": outcome, "job_id": job_id, "stage": stage, "reason": reason}

    # Before dispatch: a definitive validation failure may release the hold.
    try:
        loaded = deps.load_approved_edit(shop_id, job_id, token)
        if not isinstance(loaded, dict) or set(loaded) != {"draft", "snapshot", "approved_edits"}:
            raise CreativeContractError("Server-held approved edit required")
        snapshot = loaded["snapshot"]
        if snapshot.get("shop_id") != shop_id:
            raise CreativeContractError("Approved edit belongs to another shop")
        bound = execute_approved_edit(loaded["draft"], snapshot, loaded["approved_edits"])
        request = bound["request"]
        duration = request["duration_seconds"]
    except (CreativeContractError, KeyError, TypeError, ValueError) as exc:
        return fail("FAILED", "compile", type(exc).__name__)
    if not deps.record_dispatch(shop_id, job_id, token):
        return fail("FAILED", "dispatch", "dispatch_denied")

    # After dispatch: anything uncertain keeps the credit hold (UNKNOWN).
    work = Path(tempfile.mkdtemp(prefix="f7-edit-", dir=workroot))
    try:
        try:
            media = work / "source"
            out = work / "encoded"
            media.mkdir(mode=0o700)
            out.mkdir(mode=0o700)
            deps.stage_sources(bound["manifest"], media)
            result = render(request, bound["manifest"], media, out, timeout_seconds=timeout_seconds)
            movie = Path(result["file_path"])
            if movie.parent.resolve() != out.resolve() or movie.is_symlink():
                raise CreativeContractError("Renderer output escaped private directory")
            verify(movie, duration=duration, width=1080, height=1920, fps=24)
            size = movie.stat().st_size
            sha = _sha256_file(movie)
            if not 100 <= size <= MAX_BYTES or result.get("output_probe", {}).get("sha256") not in (None, sha):
                raise CreativeContractError("Unbound or oversized output")
            path = output_object_path(shop_id, job_id, token)
            asset_id = deps.store_output(shop_id, job_id, token, movie, path, sha, size)
            if not _uuid(asset_id):
                raise CreativeContractError("Private output not registered")
        except Exception as exc:  # noqa: BLE001 - every post-dispatch failure is uncertain
            return fail("UNKNOWN", "render", type(exc).__name__)
        if not deps.finish(shop_id, job_id, token, asset_id, size, sha):
            return fail("UNKNOWN", "finish", "finish_denied")
        return {"status": "SUCCEEDED", "job_id": job_id, "output_asset_id": asset_id,
                "output_sha256": sha, "output_bytes": size, "object_path": path}
    finally:
        shutil.rmtree(work, ignore_errors=True)


class Feature7WorkerRpc:
    """Claim/dispatch/settle half of ``deps`` over the service-role RPCs.

    ``rpc(name, body)`` is the worker's trusted PostgREST caller (service key,
    no redirects). The Feature4 worker supplies ``load_approved_edit`` (it owns
    the server-held F4 draft and snapshot; ``review`` returns the F7 side),
    ``stage_sources`` and ``store_output``.
    """

    def __init__(self, rpc):
        if not callable(rpc):
            raise Feature7ExecutionError("Trusted RPC caller required")
        self._rpc = rpc

    def claim(self, shop_id, job_id):
        return self._rpc("feature7_worker_claim", {"p_shop": shop_id, "p_job": job_id})

    def review(self, shop_id, job_id, token):
        return self._rpc("feature7_worker_review", {"p_shop": shop_id, "p_job": job_id, "p_token": token})

    def approved_edit(self, shop_id, job_id, token):
        return self._rpc("feature7_worker_approved_edit", {"p_shop": shop_id, "p_job": job_id, "p_token": token})

    def register_output(self, shop_id, job_id, token, size, sha):
        asset = self._rpc("feature7_worker_register_output", {"p_shop": shop_id, "p_job": job_id,
                                                              "p_token": token, "p_bytes": size,
                                                              "p_sha256": sha})
        return asset if _uuid(asset) else None

    def record_dispatch(self, shop_id, job_id, token):
        return self._rpc("feature7_worker_record_dispatch",
                         {"p_shop": shop_id, "p_job": job_id, "p_token": token}) is True

    def finish(self, shop_id, job_id, token, asset_id, size, sha):
        return self._rpc("feature7_worker_finish", {"p_shop": shop_id, "p_job": job_id, "p_token": token,
                                                    "p_asset": asset_id, "p_bytes": size,
                                                    "p_sha256": sha}) is True

    def finish_error(self, shop_id, job_id, token, outcome, evidence):
        return self._rpc("feature7_worker_finish_error", {"p_shop": shop_id, "p_job": job_id,
                                                          "p_token": token, "p_outcome": outcome,
                                                          "p_evidence": evidence}) is True


def approved_edit_from_worker_row(row, f4_snapshot, *, shop_id):
    """Map ``feature7_worker_approved_edit`` plus the F4 worker's own trusted
    snapshot (branding, script, the retailer video assets) into the
    ``load_approved_edit`` result. Both hashes are re-checked here and again
    by ``execute_approved_edit``; nothing comes from the browser.
    """
    if not isinstance(row, dict) or not isinstance(f4_snapshot, dict):
        raise CreativeContractError("Server-held approved edit required")
    text, edits, plan = row.get("draft_canonical"), row.get("approved_edits"), row.get("edit_plan")
    if not (isinstance(text, str) and isinstance(edits, dict) and isinstance(plan, dict)):
        raise CreativeContractError("Server-held approved edit required")
    draft = json.loads(text)
    if (row.get("shop_id") != shop_id or f4_snapshot.get("shop_id") != shop_id
            or edits.get("shop_id") != shop_id or draft_fingerprint(draft) != edits.get("draft_sha256")
            or {k: edits.get(k) for k in plan} != plan):
        raise CreativeContractError("Approved edit does not match its persisted review")
    snapshot = {**f4_snapshot, "edit_plan": dict(plan),
                "edit_decision_sha256": edit_decision_fingerprint(edits)}
    return {"draft": draft, "snapshot": snapshot, "approved_edits": edits}


def enqueue_pending_feature7_edits(rpc, send, *, limit=10):
    """Timer body: re-enqueue QUEUED edit jobs as ``"<shop_id>:<job_id>"`` messages.

    Duplicates are harmless (claims are fenced). Returns the number sent.
    """
    rows = rpc("feature7_worker_pending", {"p_limit": limit})
    if not isinstance(rows, list) or len(rows) > 50:
        raise Feature7ExecutionError("Unexpected pending-job listing")
    sent = 0
    for row in rows:
        if not (isinstance(row, dict) and _uuid(row.get("shop_id")) and _uuid(row.get("job_id"))):
            raise Feature7ExecutionError("Malformed pending job")
        send(row["shop_id"] + ":" + row["job_id"])
        sent += 1
    return sent


def parse_queue_message(body):
    """Decode one queue message; never trusts anything but two canonical UUIDs."""
    if not isinstance(body, str) or len(body) != 73 or body[36] != ":":
        raise Feature7ExecutionError("Malformed Feature7 edit message")
    shop_id, job_id = body[:36], body[37:]
    if not (_uuid(shop_id) and _uuid(job_id)):
        raise Feature7ExecutionError("Malformed Feature7 edit message")
    return shop_id, job_id
