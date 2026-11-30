-- Candidate ONLY: disposable CI, not a canonical migration or hosted authorization.
-- Additive F7 registration and durable human review. Existing F4 render/billing
-- contracts are unchanged; no dispatch, signing, provider or queue is activated.
begin;
create table retail_private.feature7_video_sources (
  asset_id uuid primary key,
  shop_id uuid not null,
  storage_object_id uuid not null,
  object_updated_at timestamptz not null,
  source_sha256 text not null check(source_sha256 ~ '^[0-9a-f]{64}$'),
  rights_evidence_sha256 text not null check(rights_evidence_sha256 ~ '^[0-9a-f]{64}$'),
  rights_revision bigint not null default 1 check(rights_revision>=1),
  source_bytes bigint not null check(source_bytes between 100 and 26214400),
  duration_ms integer not null check(duration_ms between 500 and 600000),
  registered_at timestamptz not null default now(),
  revoked_at timestamptz,
  foreign key(shop_id,asset_id) references public.media_assets(shop_id,id)
);
alter table retail_private.feature7_video_sources enable row level security;
revoke all on retail_private.feature7_video_sources from public,anon,authenticated,service_role;
grant select,update(revoked_at,rights_revision) on retail_private.feature7_video_sources to service_role;

-- Only the existing non-replaceable upload location; no update grants or
-- broader bucket access. Registration remains service-only after byte probe.
create policy retailgrowth_f7_video_insert on storage.objects
  for insert to authenticated with check (
    bucket_id='retailgrowth-media'
    and retail_private.has_role(retail_private.media_path_shop(name),array['OWNER','EDITOR'])
    and name ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}/uploads/[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}[.]mp4$'
  );

create table public.feature7_private_reviews (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null,
  campaign_id uuid not null,
  reviewer_id uuid not null references auth.users(id),
  canonical_draft_sha256 text not null check(canonical_draft_sha256 ~ '^[0-9a-f]{64}$'),
  candidate_sha256 text not null check(candidate_sha256 ~ '^[0-9a-f]{64}$'),
  proposal jsonb not null check(pg_column_size(proposal)<=96000),
  proposal_sha256 text not null check(proposal_sha256 ~ '^[0-9a-f]{64}$'),
  source_ids uuid[] not null check(cardinality(source_ids) between 1 and 12),
  media_snapshot jsonb not null,
  media_snapshot_sha256 text not null check(media_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
  revision integer not null default 0 check(revision between 0 and 2),
  state text not null default 'PENDING' check(state in ('PENDING','APPROVED','REJECTED','REVOKED')),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  decided_at timestamptz,
  decided_by uuid references auth.users(id),
  revoked_at timestamptz,
  foreign key(shop_id,campaign_id) references public.campaigns(shop_id,id),
  unique(shop_id,campaign_id,reviewer_id,candidate_sha256,media_snapshot_sha256),
  check ((state='PENDING' and revision=0 and decided_at is null and decided_by is null and revoked_at is null)
      or (state in ('APPROVED','REJECTED') and revision=1 and decided_at is not null
          and decided_by=reviewer_id and revoked_at is null)
      or (state='REVOKED' and revision=2 and decided_at is not null
          and decided_by=reviewer_id and revoked_at is not null))
);
create index feature7_review_shop_campaign_idx on public.feature7_private_reviews(shop_id,campaign_id);
alter table public.feature7_private_reviews enable row level security;
revoke all on public.feature7_private_reviews from public,anon,authenticated,service_role;
grant select on public.feature7_private_reviews to authenticated,service_role;
create policy feature7_own_review_read on public.feature7_private_reviews
  for select to authenticated using (
    reviewer_id=(select auth.uid())
    and retail_private.has_role(shop_id,array['OWNER','EDITOR','VIEWER'])
    and coalesce((select auth.jwt())->>'is_anonymous','false')<>'true'
  );

-- Service-only generation read, BEFORE downloading and probing bytes.
-- Registration locks and compares this exact UUID and update timestamp.
create function retail_private.feature7_upload_generation_internal(
  p_shop uuid,p_actor uuid,p_path text
) returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare obj storage.objects%rowtype;
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role'
    or p_shop is null or p_actor is null or p_path is null
    or p_path !~ ('^'||p_shop::text||'/uploads/[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}[.]mp4$')
  then return null; end if;
  perform 1 from public.shop_memberships m where m.shop_id=p_shop and m.user_id=p_actor
    and m.active and m.role in ('OWNER','EDITOR') for share;
  if not found then return null; end if;
  select * into obj from storage.objects o where o.bucket_id='retailgrowth-media'
    and o.name=p_path and o.owner_id=p_actor::text for share;
  if not found or obj.updated_at is null or obj.metadata->>'mimetype' is distinct from 'video/mp4'
    or coalesce(obj.metadata->>'size','') !~ '^[0-9]{1,10}$'
  then return null; end if;
  if (obj.metadata->>'size')::bigint not between 100 and 26214400 then return null; end if;
  return jsonb_build_object('shop_id',p_shop,'actor_id',p_actor,'object_path',p_path,
    'object_id',obj.id,'object_updated_at',obj.updated_at,'source_bytes',(obj.metadata->>'size')::bigint);
end $$;
revoke all on function retail_private.feature7_upload_generation_internal(uuid,uuid,text) from public,anon,authenticated,service_role;
grant usage on schema retail_private to service_role;
grant execute on function retail_private.feature7_upload_generation_internal(uuid,uuid,text) to service_role;
create function public.feature7_read_upload_generation(p_shop uuid,p_actor uuid,p_path text)
returns jsonb language sql volatile security invoker set search_path='' as $$
 select retail_private.feature7_upload_generation_internal($1,$2,$3)
$$;
revoke all on function public.feature7_read_upload_generation(uuid,uuid,text) from public,anon,authenticated,service_role;
grant execute on function public.feature7_read_upload_generation(uuid,uuid,text) to service_role;

-- Trusted worker has already verified actual MP4 bytes, codec and human
-- rights evidence. Database binds that attestation to the non-replaceable
-- storage object and current uploader membership; metadata alone is NOT proof.
create function retail_private.feature7_register_video_internal(
  p_shop uuid,p_actor uuid,p_path text,p_sha text,p_rights_sha text,
  p_bytes bigint,p_duration integer,p_attribution text,
  p_expected_object_id uuid,p_expected_object_updated_at timestamptz
) returns uuid language plpgsql volatile security definer set search_path='' as $$
declare obj storage.objects%rowtype; asset uuid;
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role'
     or p_shop is null or p_actor is null or p_sha is null or p_sha !~ '^[0-9a-f]{64}$'
     or p_rights_sha is null or p_rights_sha !~ '^[0-9a-f]{64}$'
     or p_bytes is null or p_bytes not between 100 and 26214400
     or p_duration is null or p_duration not between 500 and 600000
     or p_expected_object_id is null or p_expected_object_updated_at is null
     or p_attribution is null or length(trim(p_attribution)) not between 10 and 500
     or p_path is null or p_path !~ ('^'||p_shop::text||'/uploads/[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}[.]mp4$')
  then return null; end if;
  perform 1 from public.shop_memberships m where m.shop_id=p_shop and m.user_id=p_actor
    and m.active and m.role in ('OWNER','EDITOR') for share;
  if not found then return null; end if;
  select * into obj from storage.objects o where o.bucket_id='retailgrowth-media'
    and o.name=p_path and o.owner_id=p_actor::text for share;
  if not found or obj.id is distinct from p_expected_object_id
     or obj.updated_at is distinct from p_expected_object_updated_at
     or obj.metadata->>'mimetype' is distinct from 'video/mp4'
     or coalesce(obj.metadata->>'size','') !~ '^[0-9]{1,10}$'
  then return null; end if;
  if (obj.metadata->>'size')::bigint<>p_bytes then return null; end if;
  -- Existing uniqueness and storage DELETE policy protect the registered object.
  insert into public.media_assets(shop_id,created_by,storage_bucket,object_path,mime_type,source,license_name,attribution)
    values(p_shop,p_actor,'retailgrowth-media',p_path,'video/mp4','UPLOAD','owned',trim(p_attribution))
    on conflict(storage_bucket,object_path) do nothing returning id into asset;
  if asset is null then return null; end if;
  insert into retail_private.feature7_video_sources(asset_id,shop_id,storage_object_id,object_updated_at,
      source_sha256,rights_evidence_sha256,source_bytes,duration_ms)
    values(asset,p_shop,obj.id,obj.updated_at,p_sha,p_rights_sha,p_bytes,p_duration);
  return asset;
end $$;
revoke all on function retail_private.feature7_register_video_internal(uuid,uuid,text,text,text,bigint,integer,text,uuid,timestamptz) from public,anon,authenticated,service_role;
grant usage on schema retail_private to service_role;
grant execute on function retail_private.feature7_register_video_internal(uuid,uuid,text,text,text,bigint,integer,text,uuid,timestamptz) to service_role;
create function public.feature7_register_verified_video(
  p_shop uuid,p_actor uuid,p_path text,p_sha text,p_rights_sha text,
  p_bytes bigint,p_duration integer,p_attribution text,
  p_expected_object_id uuid,p_expected_object_updated_at timestamptz
)
returns uuid language sql volatile security invoker set search_path='' as $$
 select retail_private.feature7_register_video_internal($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
$$;
revoke all on function public.feature7_register_verified_video(uuid,uuid,text,text,text,bigint,integer,text,uuid,timestamptz) from public,anon,authenticated,service_role;
grant execute on function public.feature7_register_verified_video(uuid,uuid,text,text,text,bigint,integer,text,uuid,timestamptz) to service_role;

-- Internal only: ordered locks, same-shop source registration, current storage
-- identity, current licensing metadata, and exact immutable source hash.
create function retail_private.feature7_current_video_snapshot(p_shop uuid,p_ids uuid[])
returns jsonb language plpgsql volatile security invoker set search_path='' as $$
declare asset uuid; item record; snap jsonb:='[]'::jsonb;
begin
  if p_ids is null or cardinality(p_ids) not between 1 and 12
     or (select count(distinct v) from unnest(p_ids) v)<>cardinality(p_ids)
  then return null; end if;
  for asset in select v from unnest(p_ids) v order by v loop
    select s.source_sha256,s.rights_evidence_sha256,s.rights_revision,s.source_bytes,s.duration_ms,
      m.object_path,m.created_by,m.license_name,m.license_url,m.attribution,
      o.id object_id,o.updated_at object_updated_at
      into item from retail_private.feature7_video_sources s
      join public.media_assets m on m.shop_id=s.shop_id and m.id=s.asset_id
      join storage.objects o on o.id=s.storage_object_id and o.bucket_id=m.storage_bucket and o.name=m.object_path
      where s.shop_id=p_shop and s.asset_id=asset and s.revoked_at is null
       and m.source='UPLOAD' and m.mime_type='video/mp4' and m.license_name='owned'
       and o.owner_id=m.created_by::text and o.updated_at=s.object_updated_at
       and o.metadata->>'mimetype'='video/mp4'
       and o.metadata->>'size'=s.source_bytes::text
      for share of s,m,o;
    if not found then return null; end if;
    snap:=snap||jsonb_build_array(to_jsonb(item)||jsonb_build_object('asset_id',asset));
  end loop;
  return snap;
end $$;
revoke all on function retail_private.feature7_current_video_snapshot(uuid,uuid[]) from public,anon,authenticated,service_role;

-- Only service can issue an exact verified candidate after trim/caption
-- reconstruction/reprojection. No automatic approval or job submission.
create function retail_private.feature7_stage_review_internal(
  p_shop uuid,p_campaign uuid,p_actor uuid,p_draft text,p_candidate text,
  p_proposal jsonb,p_ids uuid[]
) returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare snap jsonb; sd text; pd text; row public.feature7_private_reviews%rowtype;
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role'
    or p_shop is null or p_campaign is null or p_actor is null
    or p_draft is null or p_draft !~ '^[0-9a-f]{64}$'
    or p_candidate is null or p_candidate !~ '^[0-9a-f]{64}$'
    or jsonb_typeof(p_proposal) is distinct from 'object'
    or pg_column_size(p_proposal)>96000
    or p_proposal->>'shop_id' is distinct from p_shop::text
    or p_proposal->>'campaign_id' is distinct from p_campaign::text
    or p_proposal->>'source_feature' is distinct from 'feature7'
    or p_proposal->'approved' is distinct from 'false'::jsonb
    or p_proposal->'renderable' is distinct from 'false'::jsonb
  then return null; end if;
  perform 1 from public.shop_memberships m where m.shop_id=p_shop and m.user_id=p_actor
    and m.active and m.role in ('OWNER','EDITOR') for share;
  if not found then return null; end if;
  perform 1 from public.campaigns c where c.shop_id=p_shop and c.id=p_campaign
    and c.status in ('DRAFT','READY') for share;
  if not found then return null; end if;
  snap:=retail_private.feature7_current_video_snapshot(p_shop,p_ids);
  if snap is null then return null; end if;
  sd:=encode(extensions.digest(convert_to(snap::text,'UTF8'),'sha256'),'hex');
  pd:=encode(extensions.digest(convert_to(p_proposal::text,'UTF8'),'sha256'),'hex');
  insert into public.feature7_private_reviews(shop_id,campaign_id,reviewer_id,canonical_draft_sha256,
    candidate_sha256,proposal,proposal_sha256,source_ids,media_snapshot,media_snapshot_sha256,expires_at)
    values(p_shop,p_campaign,p_actor,p_draft,p_candidate,p_proposal,pd,p_ids,snap,sd,now()+interval '10 minutes')
    on conflict(shop_id,campaign_id,reviewer_id,candidate_sha256,media_snapshot_sha256)
    do nothing returning * into row;
  if not found then return null; end if;
  return jsonb_build_object('review_id',row.id,'shop_id',row.shop_id,'campaign_id',row.campaign_id,
    'revision',row.revision,'state',row.state,'candidate_sha256',row.candidate_sha256,
    'proposal_sha256',row.proposal_sha256,'approved',false,'renderable',false);
end $$;
revoke all on function retail_private.feature7_stage_review_internal(uuid,uuid,uuid,text,text,jsonb,uuid[]) from public,anon,authenticated,service_role;
grant execute on function retail_private.feature7_stage_review_internal(uuid,uuid,uuid,text,text,jsonb,uuid[]) to service_role;
create function public.feature7_stage_verified_review(
  p_shop uuid,p_campaign uuid,p_actor uuid,p_draft text,p_candidate text,
  p_proposal jsonb,p_ids uuid[]
)
returns jsonb language sql volatile security invoker set search_path='' as $$
 select retail_private.feature7_stage_review_internal($1,$2,$3,$4,$5,$6,$7)
$$;
revoke all on function public.feature7_stage_verified_review(uuid,uuid,uuid,text,text,jsonb,uuid[]) from public,anon,authenticated,service_role;
grant execute on function public.feature7_stage_verified_review(uuid,uuid,uuid,text,text,jsonb,uuid[]) to service_role;

-- Human decision is a separate signed click on the persisted exact revision.
-- No browser candidate payload, user-supplied actor or source rights grant.
create function retail_private.feature7_decide_review_internal(
  p_id uuid,p_revision integer,p_candidate text,p_proposal text,p_action text,p_confirmed boolean
) returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare actor uuid:=(select auth.uid()); row public.feature7_private_reviews%rowtype; snap jsonb;
begin
  if actor is null or (select auth.jwt())->>'role' is distinct from 'authenticated'
    or actor::text is distinct from (select auth.jwt())->>'sub'
    or coalesce((select auth.jwt())->>'is_anonymous','false')='true'
    or p_id is null or p_revision is null or p_confirmed is distinct from true
    or p_candidate is null or p_candidate !~ '^[0-9a-f]{64}$'
    or p_proposal is null or p_proposal !~ '^[0-9a-f]{64}$'
    or p_action is null or p_action not in ('APPROVE','REJECT','REVOKE')
  then return null; end if;
  select * into row from public.feature7_private_reviews v where v.id=p_id
    and v.reviewer_id=actor and v.revision=p_revision
    and v.candidate_sha256=p_candidate and v.proposal_sha256=p_proposal for update;
  if not found then return null; end if;
  perform 1 from public.shop_memberships m where m.shop_id=row.shop_id and m.user_id=actor
    and m.active and m.role in ('OWNER','EDITOR') for share;
  if not found then return null; end if;
  if p_action='REVOKE' then
    if row.state<>'APPROVED' then return null; end if;
    update public.feature7_private_reviews set state='REVOKED',revision=revision+1,revoked_at=now()
      where id=p_id;
  else
    if row.state<>'PENDING' or row.expires_at<=now() then return null; end if;
    perform 1 from public.campaigns c where c.shop_id=row.shop_id and c.id=row.campaign_id
      and c.status in ('DRAFT','READY') for share;
    if not found then return null; end if;
    snap:=retail_private.feature7_current_video_snapshot(row.shop_id,row.source_ids);
    if snap is distinct from row.media_snapshot
      or encode(extensions.digest(convert_to(row.proposal::text,'UTF8'),'sha256'),'hex')
         is distinct from row.proposal_sha256 then return null; end if;
    update public.feature7_private_reviews set state=case p_action when 'APPROVE' then 'APPROVED' else 'REJECTED' end,
      revision=revision+1,decided_at=now(),decided_by=actor where id=p_id;
  end if;
  select * into row from public.feature7_private_reviews where id=p_id;
  return jsonb_build_object('review_id',row.id,'shop_id',row.shop_id,'campaign_id',row.campaign_id,
    'revision',row.revision,'state',row.state,'candidate_sha256',row.candidate_sha256,
    'proposal_sha256',row.proposal_sha256,'renderable',false);
end $$;
revoke all on function retail_private.feature7_decide_review_internal(uuid,integer,text,text,text,boolean) from public,anon,authenticated,service_role;
grant execute on function retail_private.feature7_decide_review_internal(uuid,integer,text,text,text,boolean) to authenticated;
create function public.feature7_decide_private_review(
  p_id uuid,p_revision integer,p_candidate text,p_proposal text,p_action text,p_confirmed boolean
)
returns jsonb language sql volatile security invoker set search_path='' as $$
 select retail_private.feature7_decide_review_internal($1,$2,$3,$4,$5,$6)
$$;
revoke all on function public.feature7_decide_private_review(uuid,integer,text,text,text,boolean) from public,anon,authenticated,service_role;
grant execute on function public.feature7_decide_private_review(uuid,integer,text,text,text,boolean) to authenticated;
commit;
