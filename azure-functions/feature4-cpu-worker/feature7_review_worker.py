"""Feature7 "Auto-edit this video" dependencies for the isolated F4 CPU worker.

``process_feature7_auto_edit`` (video-engine/feature7/review_producer_job.py)
owns the claim -> verify -> transcribe -> stage order. This module only wires
the worker's trusted service clients into its ``deps``: the fenced
service-role auto-edit RPCs, private downloads by the claimed object key, and
the F4 snapshot from the campaign's approved plan. Nothing comes from the
queue body except two canonical UUIDs; nothing signs a URL or uses a GPU.
"""
from review_producer_job import Feature7ProducerError


class Feature7ReviewDeps:
    def __init__(self, store, media):
        if not callable(getattr(store, "feature7_auto_edit_rpc", None)):
            raise ValueError("Trusted Feature7 auto-edit store required")
        self._store, self._media = store, media

    def rpc(self, name, body):
        return self._store.feature7_auto_edit_rpc(name, body)

    def claim(self, shop_id, request_id):
        return self.rpc("feature7_auto_edit_claim", {"p_shop": shop_id, "p_request": request_id})

    def download(self, shop_id, object_path, destination):
        self._media.download(shop_id, object_path, destination)

    def upload_short(self, shop_id, short_id, media_file, token):
        # Private preview Short at <shop>/renders/<short id>/<attempt token>.mp4, SHA read back.
        from cpu_backend import VerifiedFeature4Media
        return VerifiedFeature4Media(self._media).upload(shop_id, short_id, media_file,
                                                         lease_token=token)

    def snapshot(self, shop_id, campaign_id, request_id, asset_id, object_path):
        try:
            return self._store.feature7_auto_edit_snapshot(
                shop_id, campaign_id, request_id, asset_id, object_path)
        except Exception as exc:  # noqa: BLE001 - no approved plan is a retailer-visible state
            raise Feature7ProducerError("approve_video_plan_first") from exc

    def fail(self, shop_id, request_id, token, reason):
        return self.rpc("feature7_auto_edit_fail", {"p_shop": shop_id, "p_request": request_id,
                                                    "p_token": token, "p_reason": reason}) is True

    def finish(self, shop_id, request_id, token, review_id):
        return self.rpc("feature7_auto_edit_finish", {"p_shop": shop_id, "p_request": request_id,
                                                      "p_token": token, "p_review": review_id}) is True
