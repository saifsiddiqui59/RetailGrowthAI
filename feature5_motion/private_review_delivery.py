"""Private F5 review-link adapter; inert until connected to a trusted handler.

Reuse existing tenant-store member/feature4_media/sign_download methods, with
the actual user's verified JWT. Never expose a service-role signed URL or
accept a path, user ID, review decision or settlement receipt from a browser.
This does not change existing bucket RLS, and is not a publication approval.
"""
from urllib.parse import urlsplit, parse_qs
import re

from .contracts import canonical_uuid
from .wan22_motion_adapter import WanCompatibilityError

HEX = re.compile(r"^[a-f0-9]{64}$")
FIELDS = frozenset({"shop_id","job_id","attempt_token","asset_id","media_sha256",
                    "status","phase","credit_state","rights_current"})


def private_review_link(*, token, shop_id, job_id, tenant_store, verify_user,
                        read_authorized_settlement, enabled=False):
    """Return a short-lived reviewer preview, not public/publish permission.

    verify_user must return the server-verified auth user ID, or deny.
    read_authorized_settlement must independently read the current job,
    intent, reservation and source rights for the authenticated shop/user.
    It must not trust browser-supplied evidence. The JWT is also used for
    membership, exact media metadata and signing in the existing tenant store.
    """
    if enabled is not True or not callable(verify_user) or not callable(read_authorized_settlement):
        raise WanCompatibilityError("Private review delivery disabled")
    if not isinstance(token,str) or not token or len(token)>16384:
        raise WanCompatibilityError("Current user authentication required")
    try:
        shop, job = canonical_uuid(shop_id), canonical_uuid(job_id)
        user = canonical_uuid(verify_user(token))
        def authorized():
            if tenant_store.member(token,user,shop,write=True) is not True:
                raise WanCompatibilityError("Current reviewer role required")
            row = read_authorized_settlement(token,user,shop,job)
            if type(row) is not dict or set(row)!=FIELDS:
                raise WanCompatibilityError("Private settlement unavailable")
            row = dict(row)
            if (row["shop_id"]!=shop or row["job_id"]!=job
                    or row["status"]!="SUCCEEDED" or row["phase"]!="SETTLED"
                    or row["credit_state"]!="CHARGED" or row["rights_current"] is not True
                    or not isinstance(row["media_sha256"],str)
                    or not HEX.fullmatch(row["media_sha256"])):
                raise WanCompatibilityError("Private settlement or current rights denied")
            asset,attempt=canonical_uuid(row["asset_id"]),canonical_uuid(row["attempt_token"])
            key=f"{shop}/renders/{job}/{attempt}.mp4"
            media=tenant_store.feature4_media(token,shop,asset)
            if (type(media) is not dict or media.get("id")!=asset or media.get("shop_id")!=shop
                    or media.get("storage_bucket")!="retailgrowth-media"
                    or media.get("object_path")!=key or media.get("mime_type")!="video/mp4"
                    or media.get("source")!="GENERATED"):
                raise WanCompatibilityError("Current private asset identity denied")
            return row,key
        row,key=authorized()
        link=tenant_store.sign_download(token,shop,key)
        if type(link) is not str or len(link)>32768:
            raise WanCompatibilityError("Invalid private signed response")
        origin=urlsplit(tenant_store.origin)
        signed=urlsplit(link)
        query=parse_qs(signed.query,strict_parsing=True)
        if (origin.scheme!="https" or signed.scheme!="https" or signed.netloc!=origin.netloc
                or signed.username is not None or signed.password is not None or signed.fragment
                or signed.path!="/storage/v1/object/sign/retailgrowth-media/"+key
                or set(query)!={"token"} or len(query["token"])!=1 or not query["token"][0]):
            raise WanCompatibilityError("Invalid private signed response")
        # Suppress returning a URL if membership/rights/identity changed while
        # the existing signer performed network I/O. Issued links remain
        # bounded by the existing 60-second Storage expiry; no instant revoke.
        if authorized()!=(row,key):
            raise WanCompatibilityError("Private review authorization changed")
        return {"asset_id":row["asset_id"],"preview_url":link,"expires_in_seconds":60,
                "approved_for_feature4":False,"can_publish":False}
    except (KeyError,TypeError,ValueError,AttributeError) as exc:
        raise WanCompatibilityError("Private review delivery denied") from exc
