"""Trusted DB reader for F5 private review links; no route or credential grant.

Use verified user identity from private_review_link. This reader joins the
existing private intent, shared credit reservation and current tenant role.
Independent source-rights verifier is required; no new approval is minted.
"""
from .contracts import canonical_uuid
from .wan22_motion_adapter import WanCompatibilityError

SETTLED = """select j.shop_id::text,j.id::text,i.attempt_token::text,
 i.output_asset_id::text,i.media_sha256,j.status,i.phase,r.state,
 j.approval_id::text,j.campaign_id::text,j.binding_sha256
 from retail_private.feature57_jobs j
 join retail_private.feature5_native_intents i on i.job_id=j.id and i.shop_id=j.shop_id
   and i.binding_sha256=j.binding_sha256
 join retail_private.credit_reservations r on r.reservation_id=j.credit_receipt
   and r.shop_id=j.shop_id and r.job_id=j.id and r.operation=j.operation
   and r.feature_binding_sha256=j.binding_sha256
 join public.shop_memberships m on m.shop_id=j.shop_id and m.user_id=%s
   and m.active and m.role in ('OWNER','EDITOR')
 where j.shop_id=%s and j.id=%s and j.operation='premium_motion_second'
   and j.status='SUCCEEDED' and i.phase='SETTLED' and r.state='CHARGED'
   and j.terminal_evidence=r.terminal_evidence_sha256
   and r.terminal_evidence_sha256 is not null
 for share of j,i,r,m"""
FIELDS=("shop_id","job_id","attempt_token","asset_id","media_sha256","status","phase","credit_state",
        "approval_id","campaign_id","binding_sha256")

class PrivateSettlementReader:
    def __init__(self, *, connection_factory, verify_locked_source_rights, enabled=False):
        self._factory=connection_factory
        self._rights=verify_locked_source_rights
        self._enabled=enabled

    def __call__(self, token,user_id,shop_id,job_id):
        # Token is never sent to the privileged database or logged.
        if self._enabled is not True or not callable(self._factory) or not callable(self._rights):
            raise WanCompatibilityError("Private settlement reader disabled")
        user,shop,job=map(canonical_uuid,(user_id,shop_id,job_id))
        conn=self._factory()
        try:
            if getattr(conn,"autocommit",True) is not False:
                raise WanCompatibilityError("Explicit read transaction required")
            with conn.cursor() as cur:
                cur.execute(SETTLED,(user,shop,job))
                row=cur.fetchone()
                if row is None:
                    result=None
                else:
                    if not isinstance(row,(tuple,list)) or len(row)!=len(FIELDS) or cur.fetchone() is not None:
                        raise WanCompatibilityError("Ambiguous private settlement")
                    facts=dict(zip(FIELDS,row))
                    if (facts["shop_id"],facts["job_id"],facts["status"],facts["phase"],facts["credit_state"])!=(
                            shop,job,"SUCCEEDED","SETTLED","CHARGED"):
                        raise WanCompatibilityError("Foreign or unsettled native job")
                    for key in ("attempt_token","asset_id","approval_id","campaign_id"):
                        canonical_uuid(facts[key])
                    if self._rights(cur,user,dict(facts)) is not True:
                        raise WanCompatibilityError("Current private source rights denied")
                    result={key:facts[key] for key in FIELDS[:8]}
                    result["rights_current"]=True
            conn.commit()
            return result
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
