-- Disposable-review candidate. Private server transactions only; no dispatch route.
-- Depends on feature1 credit, shared coordinator and F7 durable review.
begin;
create function retail_private.feature7_credit_binding(p_shop uuid,p_review uuid)
returns text language plpgsql security definer set search_path='' as $f7$
declare v public.feature7_private_reviews%rowtype; snap jsonb;
begin
 select * into v from public.feature7_private_reviews
 where id=p_review and shop_id=p_shop and state='APPROVED' and revision=1 and expires_at>clock_timestamp() for share;
 if not found then return null; end if;
 perform 1 from public.shop_memberships where shop_id=p_shop and user_id=v.reviewer_id
 and active and role in ('OWNER','EDITOR') for share;
 if not found then return null; end if;
 snap:=retail_private.feature7_current_video_snapshot(p_shop,v.source_ids);
 if snap is distinct from v.media_snapshot then return null; end if;
 if encode(extensions.digest(convert_to(v.proposal::text,'UTF8'),'sha256'),'hex') is distinct from v.proposal_sha256 then return null; end if;
 return encode(extensions.digest(convert_to(jsonb_build_object('schema','f7-credit-v1','shop',p_shop,'review',v.id,'campaign',v.campaign_id,
 'actor',v.reviewer_id,'draft',v.canonical_draft_sha256,'candidate',v.candidate_sha256,'proposal',v.proposal_sha256,'media',v.media_snapshot_sha256)::text,'UTF8'),'sha256'),'hex');
end $f7$;
-- Caller must hold separate authorized compute/rights budget, not infer from credits.
create function retail_private.feature7_credit_admit(p_shop uuid,p_review uuid,p_job uuid)
returns uuid language plpgsql security definer set search_path='' as $f7$
declare v public.feature7_private_reviews%rowtype; b text;
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 b:=retail_private.feature7_credit_binding(p_shop,p_review);
 if b is null then raise exception 'Current F7 review required' using errcode='42501'; end if;
 select * into strict v from public.feature7_private_reviews where id=p_review and shop_id=p_shop;
 return retail_private.feature57_admit(p_job,p_shop,v.campaign_id,v.reviewer_id,'intelligent_edit',v.id,b);
end $f7$;
create function retail_private.feature7_credit_claim(p_shop uuid,p_job uuid)
returns jsonb language plpgsql security definer set search_path='' as $f7$
declare j retail_private.feature57_jobs%rowtype;
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where id=p_job and shop_id=p_shop and operation='intelligent_edit' for update;
 if not found or retail_private.feature7_credit_binding(p_shop,j.approval_id) is distinct from j.binding_sha256 then return null; end if;
 return retail_private.feature57_claim(p_shop,p_job);
end $f7$;
-- Success requires the caller's independently verified private MP4 byte readback,
-- plus registered same-shop output and current approval. Metadata is not byte proof.
create function retail_private.feature7_credit_finish(p_shop uuid,p_job uuid,p_token uuid,p_outcome text,p_asset uuid,p_evidence text)
returns boolean language plpgsql security definer set search_path='' as $f7$
declare j retail_private.feature57_jobs%rowtype; path text;
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where id=p_job and shop_id=p_shop and operation='intelligent_edit' for update;
 if not found or j.status<>'RUNNING' or j.attempt_token is distinct from p_token or j.lease_until<=clock_timestamp() then return false; end if;
 if p_outcome='SUCCEEDED' then
  path:=p_shop::text||'/renders/'||p_job::text||'/'||p_token::text||'.mp4';
  if retail_private.feature7_credit_binding(p_shop,j.approval_id) is distinct from j.binding_sha256
   or not exists(select 1 from public.media_assets a join storage.objects o on o.bucket_id=a.storage_bucket and o.name=a.object_path
    join storage.buckets b on b.id=o.bucket_id and not b.public
    where a.id=p_asset and a.shop_id=p_shop and a.storage_bucket='retailgrowth-media' and a.object_path=path and a.source='GENERATED' and a.mime_type='video/mp4')
  then return false; end if;
 elsif p_outcome='FAILED' then
  -- Only definitive trusted failure evidence can refund. No timeout refunds.
  if p_asset is not null or p_evidence is null or p_evidence !~ '^[a-f0-9]{64}$' then return false; end if;
 elsif p_outcome='UNKNOWN' then
  if p_asset is not null then return false; end if;
 else return false;
 end if;
 return retail_private.feature57_finish(p_shop,p_job,p_token,p_outcome,p_evidence);
end $f7$;
revoke all on function retail_private.feature7_credit_binding(uuid,uuid),retail_private.feature7_credit_admit(uuid,uuid,uuid),
 retail_private.feature7_credit_claim(uuid,uuid),retail_private.feature7_credit_finish(uuid,uuid,uuid,text,uuid,text) from public,anon,authenticated,service_role;
commit;
