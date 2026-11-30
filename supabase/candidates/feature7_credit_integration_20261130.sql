-- Review-only F7 standalone edit credit integration. Depends on Feature1,
-- feature57 coordinator and durable F7 review. No hosted activation.
begin;
create table retail_private.feature7_credit_dispatch (
 job_id uuid primary key references retail_private.feature57_jobs(id),
 attempt_token uuid not null,
 created_at timestamptz not null default now()
);
alter table retail_private.feature7_credit_dispatch enable row level security;
revoke all on retail_private.feature7_credit_dispatch from public,anon,authenticated,service_role;

-- Actual signed persisted approval and current source snapshot, not a
-- browser digest. Caller independently verifies CPU authorization and bytes.
create function retail_private.feature7_credit_review(p_shop uuid,p_review uuid)
returns public.feature7_private_reviews language plpgsql security definer set search_path='' as $review$
declare r public.feature7_private_reviews%rowtype;
begin
 select * into r from public.feature7_private_reviews
 where shop_id=p_shop and id=p_review and state='APPROVED' and revision=1
 and decided_by=reviewer_id and revoked_at is null for update;
 if not found then return null; end if;
 perform 1 from public.shop_memberships m where m.shop_id=p_shop
 and m.user_id=r.reviewer_id and m.active and m.role in ('OWNER','EDITOR') for share;
 if not found then return null; end if;
 perform 1 from public.campaigns c where c.shop_id=p_shop
 and c.id=r.campaign_id and c.status in ('DRAFT','READY') for share;
 if not found then return null; end if;
 if retail_private.feature7_current_video_snapshot(p_shop,r.source_ids) is distinct from r.media_snapshot
 or encode(extensions.digest(convert_to(r.proposal::text,'UTF8'),'sha256'),'hex') is distinct from r.proposal_sha256
 then return null; end if;
 return r;
end $review$;

create function retail_private.feature7_credit_binding(p_job uuid,r public.feature7_private_reviews)
returns text language sql immutable set search_path='' as $binding$
 select encode(extensions.digest(convert_to(jsonb_build_object(
 'schema','retailgrowth.feature7-credit-binding.v1','job_id',p_job,'shop_id',r.shop_id,
 'campaign_id',r.campaign_id,'approval_id',r.id,'actor_id',r.reviewer_id,'revision',r.revision,
 'draft',r.canonical_draft_sha256,'candidate',r.candidate_sha256,
 'proposal',r.proposal_sha256,'rights_snapshot',r.media_snapshot_sha256)::text,'UTF8'),'sha256'),'hex')
$binding$;

-- Trusted standalone edit coordinator ONLY; preview/review and F4-only
-- render handoff must not call this function. No separate charge for review.
create function retail_private.feature7_credit_admit(p_shop uuid,p_review uuid,p_job uuid)
returns uuid language plpgsql security definer set search_path='' as $admit$
declare r public.feature7_private_reviews%rowtype;
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 r:=retail_private.feature7_credit_review(p_shop,p_review);
 if r.id is null or r.expires_at<=clock_timestamp() then return null; end if;
 return retail_private.feature57_admit(p_job,p_shop,r.campaign_id,r.reviewer_id,
 'intelligent_edit',r.id,retail_private.feature7_credit_binding(p_job,r));
end $admit$;

create function retail_private.feature7_credit_claim(p_shop uuid,p_job uuid)
returns jsonb language plpgsql security definer set search_path='' as $claim$
declare j retail_private.feature57_jobs%rowtype; r public.feature7_private_reviews%rowtype;
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' for update;
 if not found then return null; end if;
 -- Expired attempts become UNKNOWN even if rights were later revoked.
 if j.status='RUNNING' and j.lease_until<=clock_timestamp() then
  update retail_private.feature57_jobs set status='UNKNOWN',attempt_token=null,lease_until=null where id=p_job;
  return null;
 end if;
 r:=retail_private.feature7_credit_review(p_shop,j.approval_id);
 if r.id is null or r.expires_at<=clock_timestamp()
 or retail_private.feature7_credit_binding(p_job,r) is distinct from j.binding_sha256
 then return null; end if;
 return retail_private.feature57_claim(p_shop,p_job);
end $claim$;

create function retail_private.feature7_credit_record_dispatch(p_shop uuid,p_job uuid,p_token uuid)
returns boolean language plpgsql security definer set search_path='' as $dispatch$
declare j retail_private.feature57_jobs%rowtype; r public.feature7_private_reviews%rowtype;
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' and status='RUNNING' and attempt_token=p_token
 and lease_until>clock_timestamp() for update;
 if not found then return false; end if;
 r:=retail_private.feature7_credit_review(p_shop,j.approval_id);
 if r.id is null or r.expires_at<=clock_timestamp()
 or retail_private.feature7_credit_binding(p_job,r) is distinct from j.binding_sha256
 or not exists(select 1 from retail_private.feature57_controls where shop_id=p_shop and enabled)
 or not exists(select 1 from retail_private.credit_controls where shop_id=p_shop and enabled)
 or not exists(select 1 from public.shop_subscriptions where shop_id=p_shop and status in ('TRIAL','ACTIVE')
  and clock_timestamp()>=valid_from and clock_timestamp()<valid_until
  and clock_timestamp()>=period_start and clock_timestamp()<period_end)
 or not retail_private.credit_feature_current(p_shop,j.operation,j.id,j.credit_receipt,j.binding_sha256)
 then return false; end if;
 insert into retail_private.feature7_credit_dispatch(job_id,attempt_token)
 values(p_job,p_token) on conflict(job_id) do nothing;
 return found;
end $dispatch$;

-- Caller must stream/read back actual private bytes and verify output
-- quality, approved edit and digest before calling; metadata alone is not proof.
create function retail_private.feature7_credit_finish_private(
 p_shop uuid,p_job uuid,p_token uuid,p_asset uuid,p_bytes bigint,p_evidence text)
returns boolean language plpgsql security definer set search_path='' as $finish$
declare j retail_private.feature57_jobs%rowtype; r public.feature7_private_reviews%rowtype;
begin
 if p_asset is null or p_bytes is null or p_bytes not between 100 and 52428800
 or p_evidence is null or p_evidence !~ '^[a-f0-9]{64}$' then return false; end if;
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' and status='RUNNING' and attempt_token=p_token
 and lease_until>clock_timestamp() for update;
 if not found then return false; end if;
 r:=retail_private.feature7_credit_review(p_shop,j.approval_id);
 if r.id is null or retail_private.feature7_credit_binding(p_job,r) is distinct from j.binding_sha256
 or not exists(select 1 from retail_private.feature7_credit_dispatch where job_id=p_job and attempt_token=p_token)
 or not exists(select 1 from public.media_assets a join storage.objects o
 on o.bucket_id=a.storage_bucket and o.name=a.object_path
 join storage.buckets b on b.id=o.bucket_id
 where a.shop_id=p_shop and a.id=p_asset and a.created_by=j.actor_id
 and a.storage_bucket='retailgrowth-media' and not b.public and b.file_size_limit>=p_bytes
 and a.object_path=p_shop::text||'/renders/'||p_job::text||'/'||p_token::text||'.mp4'
 and a.mime_type='video/mp4' and a.source='GENERATED'
 and o.metadata->>'mimetype'='video/mp4' and o.metadata->>'size'=p_bytes::text)
 then return false; end if;
 return retail_private.feature57_finish(p_shop,p_job,p_token,'SUCCEEDED',p_evidence);
end $finish$;

-- An uncertain dispatched job retains the hold; only definitive pre-dispatch
-- failure may refund. Caller verifies evidence, not browser state.
create function retail_private.feature7_credit_finish_error(
 p_shop uuid,p_job uuid,p_token uuid,p_outcome text,p_evidence text)
returns boolean language plpgsql security definer set search_path='' as $error$
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 perform 1 from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' and status='RUNNING' and attempt_token=p_token
 and lease_until>clock_timestamp() for update;
 if not found or p_outcome is null or p_outcome not in ('FAILED','RETRYABLE','UNKNOWN') then return false; end if;
 if exists(select 1 from retail_private.feature7_credit_dispatch where job_id=p_job) then
  return retail_private.feature57_finish(p_shop,p_job,p_token,'UNKNOWN',null);
 end if;
 if p_outcome<>'UNKNOWN' and (p_evidence is null or p_evidence !~ '^[a-f0-9]{64}$') then return false; end if;
 return retail_private.feature57_finish(p_shop,p_job,p_token,p_outcome,p_evidence);
end $error$;
revoke all on function retail_private.feature7_credit_review(uuid,uuid),
 retail_private.feature7_credit_binding(uuid,public.feature7_private_reviews),
 retail_private.feature7_credit_admit(uuid,uuid,uuid),retail_private.feature7_credit_claim(uuid,uuid),
 retail_private.feature7_credit_record_dispatch(uuid,uuid,uuid),
 retail_private.feature7_credit_finish_private(uuid,uuid,uuid,uuid,bigint,text),
 retail_private.feature7_credit_finish_error(uuid,uuid,uuid,text,text)
 from public,anon,authenticated,service_role;
commit;
