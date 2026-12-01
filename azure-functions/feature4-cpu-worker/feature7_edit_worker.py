"""Feature7 approved-edit dependencies for the isolated Feature4 CPU worker.

``process_feature7_edit`` (video-engine/feature7/edit_execution.py) owns the
claim -> compile -> render -> settle order and its failure policy. This module
only wires the worker's trusted service clients into its ``deps``:

* claim / review / dispatch / finish over the fenced service-role F7 RPCs;
* ``load_approved_edit``: the SQL-fenced persisted F4 draft and approved F7
  decision, plus F4's own trusted snapshot (approved campaign script, shop
  branding, SQL-rechecked retailer-owned private MP4 uploads);
* ``stage_sources``: private downloads by the snapshot's object keys only;
* ``store_output``: no-upsert private upload at the attempt-scoped path, SHA
  read-back, then the fenced ``feature7_worker_register_output`` RPC.

Nothing here comes from the queue body except two canonical UUIDs, and nothing
signs a URL or calls a model or GPU.
"""
from pathlib import Path

from creative_contract import CreativeContractError
from edit_execution import (Feature7ExecutionError, Feature7WorkerRpc,
                            approved_edit_from_worker_row)
from tenant_store import StorageUnavailable


class Feature7EditDeps:
    """One instance per queue message; holds the loaded object keys only."""

    def __init__(self, store, media):
        if not callable(getattr(store, "feature7_worker_rpc", None)):
            raise Feature7ExecutionError("Trusted Feature7 worker store required")
        self._store, self._media = store, media
        self._rpc = Feature7WorkerRpc(store.feature7_worker_rpc)
        self._objects = None

    def claim(self, shop_id, job_id):
        return self._rpc.claim(shop_id, job_id)

    def record_dispatch(self, shop_id, job_id, token):
        return self._rpc.record_dispatch(shop_id, job_id, token)

    def finish(self, shop_id, job_id, token, asset_id, size, sha):
        return self._rpc.finish(shop_id, job_id, token, asset_id, size, sha)

    def finish_error(self, shop_id, job_id, token, outcome, evidence):
        return self._rpc.finish_error(shop_id, job_id, token, outcome, evidence)

    def load_approved_edit(self, shop_id, job_id, token):
        row = self._rpc.approved_edit(shop_id, job_id, token)
        if not isinstance(row, dict) or row.get("shop_id") != shop_id:
            raise CreativeContractError("Approved Feature7 edit unavailable")
        try:
            snapshot = self._store.feature7_edit_snapshot(
                shop_id, row.get("campaign_id"), job_id, row.get("media_snapshot"))
        except (StorageUnavailable, ValueError) as exc:
            # Before dispatch: no CPU work ran, so a refundable FAILED is right.
            raise CreativeContractError("Trusted Feature4 snapshot unavailable") from exc
        loaded = approved_edit_from_worker_row(row, snapshot, shop_id=shop_id)
        self._objects = {aid: asset["object_path"]
                         for aid, asset in loaded["snapshot"]["assets"].items()}
        return loaded

    def stage_sources(self, manifest, dest):
        if self._objects is None or not isinstance(manifest, dict):
            raise Feature7ExecutionError("Approved edit not loaded")
        shop_id, assets = manifest.get("shop_id"), manifest.get("assets")
        if not isinstance(assets, dict) or set(assets) - set(self._objects):
            raise Feature7ExecutionError("Manifest references unloaded media")
        root = Path(dest).resolve()
        for asset_id, entry in assets.items():
            target = (root / entry["path"])
            if target.parent.resolve() != root:
                raise Feature7ExecutionError("Staged media escaped private directory")
            self._media.download(shop_id, self._objects[asset_id], target)
            if target.is_symlink() or not target.is_file():
                raise Feature7ExecutionError("Private media source was not staged safely")

    def store_output(self, shop_id, job_id, token, movie, path, sha, size):
        key = self._media.upload(shop_id, job_id, Path(movie), lease_token=token)
        if key != path:
            raise Feature7ExecutionError("Private output stored at an unexpected path")
        if self._media.verify_uploaded_mp4(shop_id, key, sha) is not True:
            raise Feature7ExecutionError("Private output checksum not verified")
        return self._rpc.register_output(shop_id, job_id, token, size, sha)
