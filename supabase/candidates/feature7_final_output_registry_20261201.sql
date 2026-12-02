-- Feature7 authoritative final-output registry and private delivery read.
-- Depends on feature7_private_video_review, feature7_credit_integration and
-- the feature57 coordinator. Disposable-tested only; no hosted activation.
--
-- The worker settles an approved intelligent edit through
-- feature7_finish_with_output: the server computes the versioned evidence
-- digest (identical to video-engine/feature7/private_final_delivery.mjs
-- finalOutputEvidenceSha256), records the exact private output and settles
-- credit in ONE transaction. public.feature7_final_output is the
-- service-role-only read used by the private final delivery adapter; it
-- returns null unless the job, attempt, review, rights, membership, private
-- bucket and stored object all still agree.
begin;
create table retail_private.feature7_final_outputs (
 job_id uuid primary key references retail_private.feature57_jobs(id),
 attempt_token uuid not null,
 output_asset_id uuid not null unique references public.media_assets(id),
 object_id uuid not null,
 object_path text not null,
 output_sha256 text not null check(output_sha256 ~ '^[a-f0-9]{64}$'),
 output_bytes bigint not null check(output_bytes between 100 and 52428800),
 evidence_sha256 text not null check(evidence_sha256 ~ '^[a-f0-9]{64}$'),
 recorded_at timestamptz not null default now()
);
alter table retail_private.feature7_final_outputs enable row level security;
revoke all on retail_private.feature7_final_outputs from public,anon,authenticated,service_role;

create function retail_private.feature7_final_output_evidence(
 p_shop uuid,p_campaign uuid,p_actor uuid,p_review uuid,p_job uuid,p_asset uuid,
 p_token uuid,p_object uuid,p_binding text,p_sha256 text,p_bytes bigint,p_path text)
returns text language sql immutable set search_path='' as $evidence$
 select encode(extensions.digest(convert_to(concat_ws(E'\n',
  'retailgrowth.feature7.final-output.v1',p_shop::text,p_campaign::text,p_actor::text,
  p_review::text,p_job::text,p_asset::text,p_token::text,p_object::text,p_binding,
  p_sha256,p_bytes::text,p_path),'UTF8'),'sha256'),'hex')
$evidence$;

-- Caller (trusted CPU worker) MUST have rendered the approved edit, read the
-- private bytes back and verified p_sha256 / p_bytes before calling.
create function retail_private.feature7_finish_with_output(
 p_shop uuid,p_job uuid,p_token uuid,p_asset uuid,p_bytes bigint,p_sha256 text)
returns boolean language plpgsql security definer set search_path='' as $finish$
declare j retail_private.feature57_jobs%rowtype; r public.feature7_private_reviews%rowtype;
 obj uuid; path text; evidence text;
begin
 if p_sha256 is null or p_sha256 !~ '^[a-f0-9]{64}$' or p_bytes is null
 or p_bytes not between 100 and 52428800 or p_asset is null or p_token is null then return false; end if;
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' and status='RUNNING' and attempt_token=p_token for share;
 if not found then return false; end if;
 r:=retail_private.feature7_credit_review(p_shop,j.approval_id);
 if r.id is null then return false; end if;
 path:=p_shop::text||'/renders/'||p_job::text||'/'||p_token::text||'.mp4';
 select o.id into obj from storage.objects o where o.bucket_id='retailgrowth-media' and o.name=path;
 if obj is null then return false; end if;
 evidence:=retail_private.feature7_final_output_evidence(p_shop,r.campaign_id,j.actor_id,r.id,
  p_job,p_asset,p_token,obj,j.binding_sha256,p_sha256,p_bytes,path);
 if not retail_private.feature7_credit_finish_private(p_shop,p_job,p_token,p_asset,p_bytes,evidence)
 then return false; end if;
 insert into retail_private.feature7_final_outputs(job_id,attempt_token,output_asset_id,object_id,
  object_path,output_sha256,output_bytes,evidence_sha256)
 values(p_job,p_token,p_asset,obj,path,p_sha256,p_bytes,evidence);
 return true;
end $finish$;

create function retail_private.feature7_final_output_internal(
 p_shop uuid,p_campaign uuid,p_actor uuid,p_review uuid,p_job uuid)
returns jsonb language plpgsql security definer set search_path='' as $read$
declare j retail_private.feature57_jobs%rowtype; r public.feature7_private_reviews%rowtype;
 f retail_private.feature7_final_outputs%rowtype; h retail_private.feature57_attempt_history%rowtype;
 o storage.objects%rowtype; private_bucket boolean; asset_mime text;
begin
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' and status='SUCCEEDED' and actor_id=p_actor
 and campaign_id=p_campaign and approval_id=p_review;
 if not found then return null; end if;
 select * into f from retail_private.feature7_final_outputs where job_id=p_job;
 if not found then return null; end if;
 select * into h from retail_private.feature57_attempt_history where job_id=p_job
 and attempt_token=f.attempt_token and outcome='SUCCEEDED';
 if not found then return null; end if;
 r:=retail_private.feature7_credit_review(p_shop,p_review);
 if r.id is null or r.reviewer_id<>p_actor or r.campaign_id<>p_campaign then return null; end if;
 perform 1 from public.shop_memberships m where m.shop_id=p_shop and m.user_id=p_actor
 and m.active and m.role in ('OWNER','EDITOR');
 if not found then return null; end if;
 select * into o from storage.objects where bucket_id='retailgrowth-media' and name=f.object_path;
 if not found or o.id<>f.object_id or o.metadata->>'size' is distinct from f.output_bytes::text
 or o.metadata->>'mimetype' is distinct from 'video/mp4' then return null; end if;
 select not b.public into private_bucket from storage.buckets b where b.id='retailgrowth-media';
 select a.mime_type into asset_mime from public.media_assets a where a.id=f.output_asset_id
 and a.shop_id=p_shop and a.object_path=f.object_path and a.storage_bucket='retailgrowth-media'
 and a.source='GENERATED';
 if asset_mime is null then return null; end if;
 return jsonb_build_object('shop_id',p_shop,'campaign_id',p_campaign,'actor_id',p_actor,
  'review_id',p_review,'job_id',p_job,'operation',j.operation,'status',j.status,
  'review_revision',r.revision,'review_current',true,'rights_current',true,
  'active_membership',true,'private_bucket',coalesce(private_bucket,false),
  'native_output_verified',true,'output_asset_id',f.output_asset_id,
  'attempt_token',f.attempt_token,'object_id',f.object_id,
  'object_updated_at',to_char(o.updated_at at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
  'binding_sha256',j.binding_sha256,'output_sha256',f.output_sha256,
  'output_bytes',f.output_bytes,'mime_type',asset_mime,'object_path',f.object_path,
  'terminal_evidence_sha256',j.terminal_evidence,'attempt_evidence_sha256',h.evidence_sha256);
end $read$;

create function public.feature7_final_output(
 p_shop uuid,p_campaign uuid,p_actor uuid,p_review uuid,p_job uuid)
returns jsonb language sql security definer set search_path='' as $wrap$
 select retail_private.feature7_final_output_internal(p_shop,p_campaign,p_actor,p_review,p_job)
$wrap$;

-- Server-held original F4 storyboard for a review. The exact bytes are F4's
-- draft_fingerprint serialisation, so its SQL digest IS canonical_draft_sha256.
create table retail_private.feature7_review_drafts (
 review_id uuid primary key references public.feature7_private_reviews(id),
 shop_id uuid not null,
 draft_canonical text not null check(octet_length(draft_canonical) between 2 and 96000),
 attached_at timestamptz not null default now()
);
alter table retail_private.feature7_review_drafts enable row level security;
revoke all on retail_private.feature7_review_drafts from public,anon,authenticated,service_role;

create function public.feature7_attach_review_draft(p_shop uuid,p_review uuid,p_draft text)
returns boolean language plpgsql security definer set search_path='' as $att$
declare r public.feature7_private_reviews%rowtype; d jsonb; old text;
begin
 if (select auth.jwt())->>'role' is distinct from 'service_role' or p_shop is null or p_review is null
 or p_draft is null or octet_length(p_draft) not between 2 and 96000 then return false; end if;
 select * into r from public.feature7_private_reviews where id=p_review and shop_id=p_shop for update;
 if not found or encode(extensions.digest(convert_to(p_draft,'UTF8'),'sha256'),'hex') is distinct from r.canonical_draft_sha256
 then return false; end if;
 select draft_canonical into old from retail_private.feature7_review_drafts where review_id=p_review;
 if found then return old=p_draft; end if;
 if r.state<>'PENDING' then return false; end if;
 begin d:=p_draft::jsonb; exception when others then return false; end;
 if jsonb_typeof(d) is distinct from 'object' or d->>'shop_id' is distinct from p_shop::text
 or d->>'campaign_id' is distinct from r.campaign_id::text then return false; end if;
 insert into retail_private.feature7_review_drafts(review_id,shop_id,draft_canonical) values(p_review,p_shop,p_draft);
 return true;
end $att$;

-- Worker read of everything load_approved_edit needs, rebuilt from the
-- persisted human decision (same shape as review_fence.buildFeature4EditHandoff;
-- approval_id = review id). The media snapshot is rechecked against current
-- rows by feature7_credit_review. Null unless the attempt is still current.
create function public.feature7_worker_approved_edit(p_shop uuid,p_job uuid,p_token uuid)
returns jsonb language plpgsql security definer set search_path='' as $wae$
declare j retail_private.feature57_jobs%rowtype; r public.feature7_private_reviews%rowtype; d text; plan jsonb;
begin
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' and status='RUNNING' and attempt_token=p_token
 and lease_until>clock_timestamp();
 if not found then return null; end if;
 r:=retail_private.feature7_credit_review(p_shop,j.approval_id);
 if r.id is null or retail_private.feature7_credit_binding(p_job,r) is distinct from j.binding_sha256
 or jsonb_typeof(r.proposal->'scenes') is distinct from 'array' then return null; end if;
 select draft_canonical into d from retail_private.feature7_review_drafts where review_id=r.id and shop_id=p_shop;
 if not found or encode(extensions.digest(convert_to(d,'UTF8'),'sha256'),'hex') is distinct from r.canonical_draft_sha256
 then return null; end if;
 plan:=jsonb_build_object('source_feature','feature7','approved',true,'approval_id',r.id::text,
  'timeline_version','creative_reel_v1');
 return jsonb_build_object('review_id',r.id,'shop_id',r.shop_id,'campaign_id',r.campaign_id,
  'actor_id',r.reviewer_id,'draft_canonical',d,'edit_plan',plan,
  'approved_edits',plan||jsonb_build_object('shop_id',r.shop_id::text,'campaign_id',r.campaign_id::text,
    'draft_sha256',r.canonical_draft_sha256,'scenes',r.proposal->'scenes'),
  'media_snapshot',(select jsonb_agg(e||jsonb_build_object('mime_type','video/mp4','source','UPLOAD',
    'storage_bucket','retailgrowth-media','shop_id',r.shop_id) order by e->>'asset_id')
    from jsonb_array_elements(r.media_snapshot) e));
end $wae$;

-- Registers the worker's uploaded private render as the job's GENERATED
-- asset. Fenced on the live attempt and a recorded dispatch; actor from the job.
create function public.feature7_worker_register_output(
 p_shop uuid,p_job uuid,p_token uuid,p_bytes bigint,p_sha256 text)
returns uuid language plpgsql security definer set search_path='' as $reg$
declare j retail_private.feature57_jobs%rowtype; path text; asset uuid;
begin
 if p_bytes is null or p_bytes not between 100 and 52428800 or p_sha256 is null
 or p_sha256 !~ '^[a-f0-9]{64}$' then return null; end if;
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' and status='RUNNING' and attempt_token=p_token
 and lease_until>clock_timestamp() for update;
 if not found or not exists(select 1 from retail_private.feature7_credit_dispatch
  where job_id=p_job and attempt_token=p_token) then return null; end if;
 path:=p_shop::text||'/renders/'||p_job::text||'/'||p_token::text||'.mp4';
 perform 1 from storage.objects o join storage.buckets b on b.id=o.bucket_id
 where o.bucket_id='retailgrowth-media' and o.name=path and not b.public
 and o.metadata->>'mimetype'='video/mp4' and o.metadata->>'size'=p_bytes::text for share of o;
 if not found then return null; end if;
 select id into asset from public.media_assets where storage_bucket='retailgrowth-media' and object_path=path
 and shop_id=p_shop and created_by=j.actor_id and mime_type='video/mp4' and source='GENERATED';
 if found then return asset; end if;
 insert into public.media_assets(shop_id,created_by,storage_bucket,object_path,mime_type,source,license_name,attribution)
 values(p_shop,j.actor_id,'retailgrowth-media',path,'video/mp4','GENERATED','owned','RetailGrowthAI Feature7 edit')
 on conflict(storage_bucket,object_path) do nothing returning id into asset;
 return asset;
end $reg$;

-- Service-role worker entry points for the F4 CPU worker (video-engine/feature7/
-- edit_execution.py). Thin wrappers over the fenced internal routines; the
-- browser roles can call none of them.
create function public.feature7_worker_claim(p_shop uuid,p_job uuid)
returns jsonb language sql security definer set search_path='' as $wc$
 select retail_private.feature7_credit_claim(p_shop,p_job)
$wc$;
create function public.feature7_worker_review(p_shop uuid,p_job uuid,p_token uuid)
returns jsonb language plpgsql security definer set search_path='' as $wr$
declare j retail_private.feature57_jobs%rowtype; r public.feature7_private_reviews%rowtype;
begin
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_job
 and operation='intelligent_edit' and status='RUNNING' and attempt_token=p_token
 and lease_until>clock_timestamp();
 if not found then return null; end if;
 r:=retail_private.feature7_credit_review(p_shop,j.approval_id);
 if r.id is null or retail_private.feature7_credit_binding(p_job,r) is distinct from j.binding_sha256
 then return null; end if;
 return jsonb_build_object('review_id',r.id,'shop_id',r.shop_id,'campaign_id',r.campaign_id,
  'actor_id',r.reviewer_id,'revision',r.revision,'canonical_draft_sha256',r.canonical_draft_sha256,
  'candidate_sha256',r.candidate_sha256,'proposal_sha256',r.proposal_sha256,'proposal',r.proposal,
  'source_ids',to_jsonb(r.source_ids),'binding_sha256',j.binding_sha256);
end $wr$;
create function public.feature7_worker_record_dispatch(p_shop uuid,p_job uuid,p_token uuid)
returns boolean language sql security definer set search_path='' as $wd$
 select retail_private.feature7_credit_record_dispatch(p_shop,p_job,p_token)
$wd$;
create function public.feature7_worker_finish(
 p_shop uuid,p_job uuid,p_token uuid,p_asset uuid,p_bytes bigint,p_sha256 text)
returns boolean language sql security definer set search_path='' as $wf$
 select retail_private.feature7_finish_with_output(p_shop,p_job,p_token,p_asset,p_bytes,p_sha256)
$wf$;
create function public.feature7_worker_finish_error(
 p_shop uuid,p_job uuid,p_token uuid,p_outcome text,p_evidence text)
returns boolean language sql security definer set search_path='' as $we$
 select retail_private.feature7_credit_finish_error(p_shop,p_job,p_token,p_outcome,p_evidence)
$we$;

-- Retailer-side admission: the reviewer of an APPROVED, still-current review
-- asks for its edit to be rendered. Holds one credit through the existing
-- coordinator; replay returns the same job. No browser-supplied identity.
create function public.feature7_request_edit_render(p_review uuid)
returns jsonb language plpgsql security definer set search_path='' as $req$
declare uid uuid:=auth.uid(); r public.feature7_private_reviews%rowtype;
 j retail_private.feature57_jobs%rowtype; job uuid;
begin
 if uid is null or p_review is null then return null; end if;
 select * into r from public.feature7_private_reviews where id=p_review and reviewer_id=uid;
 if not found then return null; end if;
 select * into j from retail_private.feature57_jobs where shop_id=r.shop_id
 and operation='intelligent_edit' and approval_id=r.id;
 if found then
  if j.actor_id<>uid then return null; end if;
  return jsonb_build_object('job_id',j.id,'status',j.status,'review_id',r.id);
 end if;
 if not exists(select 1 from retail_private.feature7_review_drafts where review_id=r.id and shop_id=r.shop_id)
 then return null; end if;
 job:=retail_private.feature7_credit_admit(r.shop_id,r.id,gen_random_uuid());
 if job is null then return null; end if;
 return jsonb_build_object('job_id',job,'status','QUEUED','review_id',r.id);
end $req$;

-- Retailer read of their own finished edit: only ids and digests, and only
-- when feature7_final_output_internal (job, attempt, review, rights, OWNER/
-- EDITOR membership, private object) still holds. Bytes are then fetched
-- through the private-media gateway, which rechecks the live session.
create function public.feature7_my_final_output(p_review uuid)
returns jsonb language plpgsql security definer set search_path='' as $mine$
declare uid uuid:=auth.uid(); j retail_private.feature57_jobs%rowtype; o jsonb;
begin
 if uid is null or p_review is null or (select auth.jwt())->>'role' is distinct from 'authenticated'
 or coalesce((select auth.jwt())->>'is_anonymous','false')='true' then return null; end if;
 select * into j from retail_private.feature57_jobs where operation='intelligent_edit'
 and approval_id=p_review and actor_id=uid and status='SUCCEEDED';
 if not found then return null; end if;
 o:=retail_private.feature7_final_output_internal(j.shop_id,j.campaign_id,uid,p_review,j.id);
 if o is null then return null; end if;
 return jsonb_build_object('review_id',p_review,'job_id',j.id,'shop_id',j.shop_id,
  'output_asset_id',o->'output_asset_id','output_sha256',o->'output_sha256','output_bytes',o->'output_bytes');
end $mine$;

-- Worker dispatch timer: queued edit jobs to (re)enqueue. Duplicate messages
-- are harmless because every claim is fenced.
create function public.feature7_worker_pending(p_limit integer)
returns jsonb language sql stable security definer set search_path='' as $pend$
 select coalesce(jsonb_agg(jsonb_build_object('shop_id',q.shop_id,'job_id',q.id) order by q.created_at),'[]'::jsonb)
 from (select shop_id,id,created_at from retail_private.feature57_jobs
  where operation='intelligent_edit' and status='QUEUED'
  order by created_at limit greatest(1,least(coalesce(p_limit,10),50))) q
$pend$;

revoke all on function retail_private.feature7_final_output_evidence(uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,text,text,bigint,text),
 retail_private.feature7_finish_with_output(uuid,uuid,uuid,uuid,bigint,text),
 retail_private.feature7_final_output_internal(uuid,uuid,uuid,uuid,uuid),
 public.feature7_final_output(uuid,uuid,uuid,uuid,uuid),
 public.feature7_worker_claim(uuid,uuid),public.feature7_worker_review(uuid,uuid,uuid),
 public.feature7_worker_record_dispatch(uuid,uuid,uuid),
 public.feature7_worker_finish(uuid,uuid,uuid,uuid,bigint,text),
 public.feature7_worker_finish_error(uuid,uuid,uuid,text,text),
 public.feature7_request_edit_render(uuid),public.feature7_worker_pending(integer),
 public.feature7_attach_review_draft(uuid,uuid,text),public.feature7_worker_approved_edit(uuid,uuid,uuid),
 public.feature7_worker_register_output(uuid,uuid,uuid,bigint,text),public.feature7_my_final_output(uuid)
 from public,anon,authenticated,service_role;
grant execute on function public.feature7_request_edit_render(uuid),public.feature7_my_final_output(uuid) to authenticated;
grant execute on function public.feature7_final_output(uuid,uuid,uuid,uuid,uuid),
 public.feature7_worker_claim(uuid,uuid),public.feature7_worker_review(uuid,uuid,uuid),
 public.feature7_worker_record_dispatch(uuid,uuid,uuid),
 public.feature7_worker_finish(uuid,uuid,uuid,uuid,bigint,text),
 public.feature7_worker_finish_error(uuid,uuid,uuid,text,text),
 public.feature7_worker_pending(integer),public.feature7_attach_review_draft(uuid,uuid,text),
 public.feature7_worker_approved_edit(uuid,uuid,uuid),
 public.feature7_worker_register_output(uuid,uuid,uuid,bigint,text) to service_role;
commit;
