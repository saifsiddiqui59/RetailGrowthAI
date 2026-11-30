-- Source-only companion to merged Feature1 candidate, not a deployed migration.
-- Internal transaction primitives only. No new ledger, queue or browser RPC.
begin;
create table retail_private.feature5_native_intents (
 job_id uuid primary key references retail_private.feature57_jobs(id),
 shop_id uuid not null references public.shops(id),
 attempt_token uuid not null,
 binding_sha256 text not null check(binding_sha256 ~ '^[a-f0-9]{64}$'),
 phase text not null default 'SUBMISSION_INTENT' check(phase in ('SUBMISSION_INTENT','IMPORT_INTENT','SETTLED')),
 media_sha256 text check(media_sha256 ~ '^[a-f0-9]{64}$'),
 object_path text,
 output_asset_id uuid,
 created_at timestamptz not null default now(),
 foreign key(shop_id,output_asset_id) references public.media_assets(shop_id,id),
 check((phase='SUBMISSION_INTENT' and media_sha256 is null and object_path is null and output_asset_id is null)
    or (phase='IMPORT_INTENT' and media_sha256 is not null and object_path is not null and output_asset_id is null)
    or (phase='SETTLED' and media_sha256 is not null and object_path is not null and output_asset_id is not null)),
 check(object_path is null or object_path=shop_id::text||'/renders/'||job_id::text||'/'||attempt_token::text||'.mp4')
);
alter table retail_private.feature5_native_intents enable row level security;
revoke all on retail_private.feature5_native_intents from public,anon,authenticated,service_role;

-- Current lease read, never a new claim. Caller verifies signed source/rights
-- and separate real USD authorization, neither is conferred by credit receipt.
create function retail_private.feature5_current_claim(p_shop uuid,p_job uuid,p_token uuid,p_binding text)
returns jsonb language plpgsql security definer set search_path='' as $$
declare j retail_private.feature57_jobs%rowtype;
begin
 if p_shop is null or p_job is null or p_token is null or p_binding is null then return null; end if;
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where id=p_job and shop_id=p_shop for update;
 if not found or j.operation<>'premium_motion_second' or j.status<>'RUNNING'
 or j.attempt_token is distinct from p_token or j.binding_sha256 is distinct from p_binding
 or j.lease_until<=clock_timestamp()
 or not exists(select 1 from retail_private.feature57_controls where shop_id=p_shop and enabled)
 or not exists(select 1 from retail_private.credit_controls where shop_id=p_shop and enabled)
 or not exists(select 1 from public.shop_memberships where shop_id=p_shop and user_id=j.actor_id and active and role in ('OWNER','EDITOR'))
 or not exists(select 1 from public.campaigns where shop_id=p_shop and id=j.campaign_id and status in ('DRAFT','READY'))
 or not exists(select 1 from public.shop_subscriptions where shop_id=p_shop and status in ('TRIAL','ACTIVE') and now()>=valid_from and now()<valid_until and now()>=period_start and now()<period_end)
 or not retail_private.credit_feature_current(p_shop,j.operation,j.id,j.credit_receipt,j.binding_sha256)
 then return null; end if;
 return jsonb_build_object('job_id',j.id,'shop_id',j.shop_id,'campaign_id',j.campaign_id,
 'operation',j.operation,'credit_reservation_id',j.credit_receipt,'binding_sha256',j.binding_sha256,
 'attempt_token',j.attempt_token,'lease_until',j.lease_until);
end $$;

-- One external submission intent for the whole job, not one per retry.
-- Commit BEFORE external I/O; false means never send a provider request.
create function retail_private.feature5_record_submission(p_shop uuid,p_job uuid,p_token uuid,p_binding text)
returns boolean language plpgsql security definer set search_path='' as $$
begin
 if retail_private.feature5_current_claim(p_shop,p_job,p_token,p_binding) is null then return false; end if;
 insert into retail_private.feature5_native_intents(job_id,shop_id,attempt_token,binding_sha256)
 values(p_job,p_shop,p_token,p_binding) on conflict(job_id) do nothing;
 return found;
end $$;

-- Exact private non-overwriting upload intent, after trusted native inspection.
create function retail_private.feature5_record_import(p_shop uuid,p_job uuid,p_token uuid,p_binding text,p_path text,p_media_sha text)
returns boolean language plpgsql security definer set search_path='' as $$
begin
 if p_media_sha is null or p_media_sha !~ '^[a-f0-9]{64}$'
 or p_path is distinct from p_shop::text||'/renders/'||p_job::text||'/'||p_token::text||'.mp4'
 or retail_private.feature5_current_claim(p_shop,p_job,p_token,p_binding) is null then return false; end if;
 update retail_private.feature5_native_intents set phase='IMPORT_INTENT',object_path=p_path,media_sha256=p_media_sha
 where job_id=p_job and shop_id=p_shop and attempt_token=p_token and binding_sha256=p_binding and phase='SUBMISSION_INTENT';
 return found;
end $$;

-- Caller must have independently streamed and hashed the actual private bytes,
-- rechecked source rights, and registered the exact generated media in THIS
-- transaction. SQL metadata is not proof of bytes, model origin or human QA.
create function retail_private.feature5_settle_private(p_shop uuid,p_job uuid,p_token uuid,p_binding text,p_asset uuid,p_media_sha text,p_bytes bigint,p_evidence text)
returns boolean language plpgsql security definer set search_path='' as $$
declare i retail_private.feature5_native_intents%rowtype; actor uuid;
begin
 if p_asset is null or p_bytes is null or p_bytes not between 1 and 52428800
 or p_media_sha is null or p_media_sha !~ '^[a-f0-9]{64}$'
 or p_evidence is null or p_evidence !~ '^[a-f0-9]{64}$'
 or retail_private.feature5_current_claim(p_shop,p_job,p_token,p_binding) is null then return false; end if;
 select * into i from retail_private.feature5_native_intents
 where job_id=p_job and shop_id=p_shop and attempt_token=p_token and binding_sha256=p_binding for update;
 if not found or i.phase<>'IMPORT_INTENT' or i.media_sha256 is distinct from p_media_sha then return false; end if;
 select actor_id into actor from retail_private.feature57_jobs where id=p_job and shop_id=p_shop;
 if not exists(select 1 from public.media_assets a where a.id=p_asset and a.shop_id=p_shop and a.created_by=actor
   and a.storage_bucket='retailgrowth-media' and a.object_path=i.object_path and a.mime_type='video/mp4' and a.source='GENERATED')
 or not exists(select 1 from storage.buckets where id='retailgrowth-media' and public=false and file_size_limit>=p_bytes)
 or not exists(select 1 from storage.objects where bucket_id='retailgrowth-media' and name=i.object_path
   and metadata->>'mimetype'='video/mp4' and metadata->>'size'=p_bytes::text)
 then return false; end if;
 -- Shared job and existing credit hold settle together, or transaction rolls back.
 if retail_private.feature57_finish(p_shop,p_job,p_token,'SUCCEEDED',p_evidence) is distinct from true
 then raise exception 'Native settlement denied'; end if;
 update retail_private.feature5_native_intents set phase='SETTLED',output_asset_id=p_asset where job_id=p_job;
 return true;
end $$;

-- F5 service must use this wrapper instead of generic finish for errors.
-- Any consumed intent means unknown hold; never retry/refund on lost ACK.
create function retail_private.feature5_finish_error(p_shop uuid,p_job uuid,p_token uuid,p_binding text,p_outcome text,p_evidence text)
returns boolean language plpgsql security definer set search_path='' as $$
declare j retail_private.feature57_jobs%rowtype;
begin
 if p_outcome is null or p_outcome not in ('UNKNOWN','FAILED','RETRYABLE') then return false; end if;
 -- A stop/opt-out/rights change must not prevent a worker from recording
 -- uncertainty on its exact still-current attempt. This path does NOT
 -- authorize any new provider request or private upload.
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where id=p_job and shop_id=p_shop
 and operation='premium_motion_second' and status='RUNNING' for update;
 if not found or p_token is null or p_binding is null
 or j.attempt_token is distinct from p_token or j.binding_sha256 is distinct from p_binding
 or j.lease_until<=clock_timestamp() then return false; end if;
 if p_outcome='UNKNOWN' or exists(select 1 from retail_private.feature5_native_intents where job_id=p_job)
 or retail_private.feature5_current_claim(p_shop,p_job,p_token,p_binding) is null then
  return retail_private.feature57_finish(p_shop,p_job,p_token,'UNKNOWN',null);
 end if;
 -- A definitive no-side-effect failure/retry requires trusted evidence.
 if p_outcome<>'UNKNOWN' and (p_evidence is null or p_evidence !~ '^[a-f0-9]{64}$') then return false; end if;
 return retail_private.feature57_finish(p_shop,p_job,p_token,p_outcome,p_evidence);
end $$;

revoke all on function retail_private.feature5_current_claim(uuid,uuid,uuid,text),
 retail_private.feature5_record_submission(uuid,uuid,uuid,text),
 retail_private.feature5_record_import(uuid,uuid,uuid,text,text,text),
 retail_private.feature5_settle_private(uuid,uuid,uuid,text,uuid,text,bigint,text),
 retail_private.feature5_finish_error(uuid,uuid,uuid,text,text,text)
 from public,anon,authenticated,service_role;
commit;
