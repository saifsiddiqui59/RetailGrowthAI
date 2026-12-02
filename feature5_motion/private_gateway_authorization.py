"""F5 review-byte gateway authorization; no public signed URL or route.

Call only from the reviewed server gateway. The trusted fetcher must read the
fixed private object through the backend transport, never a browser URL.
Each full byte response requires current JWT membership, settled credit and
source rights, before and after bounded byte read/hash. No Range passthrough:
a future range protocol needs independently verified immutable object identity.
"""
from hashlib import sha256
import re

from .contracts import canonical_uuid
from .private_review_delivery import FIELDS
from .wan22_motion_adapter import WanCompatibilityError

MAX_BYTES=50*1024*1024
HEX=re.compile(r"^[a-f0-9]{64}$")


def read_private_motion_bytes(*, token, shop_id, job_id, asset_id, tenant_store,
                              verify_user, read_authorized_settlement,
                              fetch_private_chunks, enabled=False):
    if enabled is not True or not all(callable(x) for x in
            (verify_user,read_authorized_settlement,fetch_private_chunks)):
        raise WanCompatibilityError("Private motion gateway disabled")
    if type(token) is not str or not 0<len(token)<=16384:
        raise WanCompatibilityError("Current authentication required")
    try:
        if any(type(x) is not str for x in (shop_id,job_id,asset_id)):
            raise ValueError("Exact identifiers required")
        shop,job,asset=map(canonical_uuid,(shop_id,job_id,asset_id))
        actor=verify_user(token)
        if type(actor) is not str:
            raise ValueError("Verified actor required")
        actor=canonical_uuid(actor)

        def current():
            if verify_user(token)!=actor or tenant_store.member(token,actor,shop,write=True) is not True:
                raise WanCompatibilityError("Current reviewer role required")
            row=read_authorized_settlement(token,actor,shop,job)
            if type(row) is not dict or set(row)!=FIELDS:
                raise WanCompatibilityError("Private settlement unavailable")
            row=dict(row)
            if any(type(row[k]) is not str for k in FIELDS-{"rights_current"}):
                raise WanCompatibilityError("Invalid private settlement fields")
            if ((row["shop_id"],row["job_id"],row["asset_id"],row["status"],row["phase"],row["credit_state"])
                    !=(shop,job,asset,"SUCCEEDED","SETTLED","CHARGED")
                    or row["rights_current"] is not True or not HEX.fullmatch(row["media_sha256"])):
                raise WanCompatibilityError("Current private motion rights denied")
            attempt=canonical_uuid(row["attempt_token"])
            key=f"{shop}/renders/{job}/{attempt}.mp4"
            media=tenant_store.feature4_media(token,shop,asset)
            if (type(media) is not dict or media.get("id")!=asset or media.get("shop_id")!=shop
                    or media.get("storage_bucket")!="retailgrowth-media"
                    or media.get("object_path")!=key or media.get("mime_type")!="video/mp4"
                    or media.get("source")!="GENERATED"):
                raise WanCompatibilityError("Private media identity denied")
            return row,key

        row,key=current()
        stream=iter(fetch_private_chunks("retailgrowth-media",key))
        digest=sha256()
        data=bytearray()
        try:
            for chunk in stream:
                if type(chunk) is not bytes or not chunk or len(data)+len(chunk)>MAX_BYTES:
                    raise WanCompatibilityError("Private motion byte limit exceeded")
                digest.update(chunk)
                data.extend(chunk)
        finally:
            close=getattr(stream,"close",None)
            if callable(close):
                close()
        if not data or digest.hexdigest()!=row["media_sha256"]:
            raise WanCompatibilityError("Private motion digest mismatch")
        if current()!=(row,key):
            raise WanCompatibilityError("Private motion authorization changed")
        return bytes(data),{"Content-Type":"video/mp4","Cache-Control":"private, no-store",
                            "X-Content-Type-Options":"nosniff"}
    except Exception as exc:
        # No paths, credentials or exception details leave the gateway.
        raise WanCompatibilityError("Private motion review denied") from exc
