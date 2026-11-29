"""F3 retained DEV source-pair acceptance adapter, GET-only.

Only call from an explicitly authorized protected runner holding both marked
retailer sessions. No credential provisioning, password rotation, queue,
registration, model review, deployment, or paid inference. No entrypoint.
A successful run proves registered-source metadata and exact retained synthetic private bytes, not generated PNG rights.
"""
import json
import time
from urllib.error import HTTPError
from urllib.request import Request

import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_media as media
import p0249_retained_y1_campaign_parity as parity

UNAUTHORIZED=(401,{"error":"UNAUTHORIZED"})
NOT_FOUND=(404,{"error":"NOT_FOUND"})


def _source_request(shop_id, asset_id, token):
    sid, aid=fixtures.canonical(shop_id), fixtures.canonical(asset_id)
    headers={"Accept":"application/json","Cache-Control":"no-store"}
    if token is not None:
        fixtures.require(type(token) is str and 1<=len(token)<=16384 and
                         all(33<=ord(c)<=126 for c in token),
                         "INVALID_SIGNED_TOKEN")
        headers["Authorization"]="Bearer "+token
    url=parity.ORIGINS[1]+"/api/shops/"+sid+"/feature3-source-assets/"+aid
    req=Request(url,headers=headers,method="GET")
    start=time.monotonic()
    try:
        response=fixtures.helper.NO_REDIRECT_OPENER.open(req,timeout=parity.TIMEOUT)
    except HTTPError as exc:
        response=exc
    with response:
        fixtures.require(response.geturl()==url and
                         bool(response.headers.get("X-Request-ID")),
                         "F3_HOSTED_RESPONSE_UNVERIFIED")
        status=response.code
        raw=response.read(parity.MAX_BODY+1)
    fixtures.require(time.monotonic()-start<parity.TIMEOUT and
                     len(raw)<=parity.MAX_BODY,"F3_HOSTED_RESPONSE_BOUND_EXCEEDED")
    try:
        return status,json.loads(raw)
    except (UnicodeError,ValueError):
        raise RuntimeError("F3_HOSTED_JSON_INVALID") from None


def verify_retained_feature3_sources(subjects, request=_source_request):
    """Require positive owned proofs + both kinds of reciprocal foreign denial.

    A disabled route or all-404 response is not a PASS. Test actual retained
    media row identities; UUID5 fixture object names are never sent as IDs.
    Returns counts only; does not print tokens, metadata, paths or bodies.
    """
    fixtures.require(type(subjects) is list and len(subjects)==2 and
                     {s[2] for s in subjects}=={"a","b"},
                     "F3_TWO_RETAINED_SUBJECTS_REQUIRED")
    shops=[s[1] for s in subjects]
    fixtures.require(len({s["id"] for s in shops})==2 and
                     len({s["owner_user_id"] for s in shops})==2,
                     "F3_DISTINCT_TENANTS_REQUIRED")
    tokens=[parity.bearer_token(b,shop) for b,shop,_,_ in subjects]
    fixtures.require(tokens[0]!=tokens[1],"F3_DISTINCT_SESSIONS_REQUIRED")
    names={slot:name for slot,_,name in fixtures.ACCOUNTS}
    expected=[media.expected_metadata(shop) for shop in shops]
    ids=[]
    # All current membership/media checks complete before any F3 API call.
    for i,(bearer,shop,slot,_) in enumerate(subjects):
        fixtures.require(shop==fixtures.expected_shop(slot,names[slot],shop["owner_user_id"])
                         and fixtures.validate_memberships(bearer,shop["id"])
                         and fixtures.read_shop(bearer,shop["id"])==[shop]
                         and fixtures.read_shop(bearer,shops[1-i]["id"])==[],
                         "F3_RETAINED_OWNER_SCOPE_REQUIRED")
        rows=media.metadata(bearer,expected[i])
        fixtures.require(type(rows) is list and len(rows)==1 and type(rows[0]) is dict,
                         "F3_OWNED_REGISTERED_SOURCE_REQUIRED")
        aid=fixtures.canonical(rows[0].get("id"))
        fixtures.require(rows[0]=={"id":aid,**expected[i]} and
                         media.metadata(bearer,expected[1-i])==[],
                         "F3_MEDIA_IDENTITY_OR_RLS_MISMATCH")
        own_path=expected[i]["object_path"]
        foreign_path=expected[1-i]["object_path"]
        fixtures.require(media.storage(bearer,own_path)==(200,media.png(slot)),
                         "F3_OWN_PRIVATE_BYTES_MISMATCH")
        code,raw=media.storage(bearer,foreign_path)
        fixtures.require(code in (400,403,404) and raw==b"",
                         "F3_FOREIGN_PRIVATE_BYTES_NOT_DENIED")
        fixtures.require(media.metadata(bearer,expected[i])==[{"id":aid,**expected[i]}]
                         and media.metadata(bearer,expected[1-i])==[]
                         and fixtures.validate_memberships(bearer,shop["id"]),
                         "F3_SOURCE_CHANGED_DURING_PRIVATE_READ")
        ids.append(aid)
    fixtures.require(ids[0]!=ids[1],"F3_DISTINCT_ASSET_IDS_REQUIRED")
    counts={"owned_metadata":0,"foreign_denied":0,"invalid_denied":0,
            "owned_private_bytes":2,"foreign_storage_denied":2}
    for i,shop in enumerate(shops):
        sid,aid=shop["id"],ids[i]
        expected_receipt={"shop_id":sid,"media_asset_id":aid,
                          "mime_type":"image/png","license_name":"owned",
                          "registered":True,"private_bytes_verified":False,
                          "model_reviewed":False,"gpu_eligible":False}
        fixtures.require(request(sid,aid,tokens[i])==(200,expected_receipt),
                         "F3_POSITIVE_SOURCE_METADATA_UNVERIFIED")
        counts["owned_metadata"]+=1
        for target,asset in ((sid,ids[1-i]),(shops[1-i]["id"],ids[1-i])):
            fixtures.require(request(target,asset,tokens[i])==NOT_FOUND,
                             "F3_FOREIGN_SOURCE_NOT_DENIED")
            counts["foreign_denied"]+=1
        for bad in (None,parity.changed_signature(tokens[i])):
            fixtures.require(request(sid,aid,bad)==UNAUTHORIZED,
                             "F3_INVALID_JWT_NOT_DENIED")
            counts["invalid_denied"]+=1
    return counts
