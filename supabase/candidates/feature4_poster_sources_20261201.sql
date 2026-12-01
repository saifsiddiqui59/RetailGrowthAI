-- Feature 3 -> Feature 4: allow this shop's own CPU poster outputs as reel
-- stills. Incremental CANDIDATE applied AFTER the six installed F4 candidates
-- (feature4_cpu_release_bundle.py). Replaces exactly two function bodies,
-- copied verbatim from feature4_reviewed_cpu_plans_20261121.sql and
-- feature4_cpu_worker_claim_20261122.sql except for the shared eligibility
-- check below. Signatures, grants, ownership and RLS are unchanged; no table,
-- column, status or poster_jobs write. Disposable CI first; hosted DEV apply
-- only through a protected release.
begin;
do $rgai_f4_poster_preflight$
begin
  if to_regprocedure('retail_private.feature4_review_cpu_plan_internal(uuid,text)') is null
     or to_regprocedure('retail_private.feature4_cpu_authorized(uuid)') is null
     or to_regclass('public.poster_jobs') is null
  then
    raise exception 'F4 poster sources blocked: base F4 or poster schema absent';
  end if;
end
$rgai_f4_poster_preflight$;

create or replace function retail_private.feature4_source_still_eligible(
  p_shop_id uuid,p_asset_id uuid
) returns boolean language sql stable security definer set search_path=''
as $eligible$
  select coalesce((
    select a.shop_id=p_shop_id
      and a.storage_bucket='retailgrowth-media'
      and coalesce(pg_catalog.lower(a.license_name),'')='owned'
      and (
        (a.source='UPLOAD'
          and a.mime_type in ('image/png','image/jpeg','image/webp')
          and pg_catalog.left(a.object_path,pg_catalog.length(p_shop_id::text)+9)
              = p_shop_id::text||'/uploads/')
        or
        -- license_name is user-editable, so 'GENERATED + owned' alone is not
        -- provenance. Require the exact SUCCEEDED same-shop CPU poster job
        -- output at the path complete_poster_job writes for that poster.
        (a.source='GENERATED' and a.mime_type='image/png'
          and exists (
            select 1 from public.poster_jobs j
             where j.shop_id=p_shop_id and j.output_asset_id=a.id
               and j.status='SUCCEEDED'
               and a.object_path ~ ('^'||p_shop_id::text||'/posters/'
                   ||j.poster_id::text||'/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-'
                   ||'[0-9a-f]{4}-[0-9a-f]{12}\.png$')))
      )
    from public.media_assets a
    where a.id=p_asset_id and a.shop_id=p_shop_id), false)
$eligible$;
revoke all on function retail_private.feature4_source_still_eligible(uuid,uuid)
  from public,anon,authenticated;

create or replace function retail_private.feature4_review_cpu_plan_internal(
  p_plan_id uuid,p_expected_source_sha256 text
) returns jsonb
language plpgsql volatile security definer set search_path=''
as $function$
declare
  actor uuid := (select auth.uid());
  plan public.feature4_creative_plans%rowtype;
  media public.media_assets%rowtype;
  asset uuid;
  seen uuid[] := array[]::uuid[];
  shot jsonb;
  raw_id text;
  position_ms numeric := 0;
  seconds numeric;
  payload jsonb;
  reviewed jsonb;
  digest text;
  snapshot jsonb := '[]'::jsonb;
begin
  if p_plan_id is null or p_expected_source_sha256 is null
      or p_expected_source_sha256 !~ '^[0-9a-f]{64}$'
      or actor is null
      or (select auth.jwt())->>'role' is distinct from 'authenticated'
      or actor::text is distinct from (select auth.jwt())->>'sub'
      or (select auth.jwt())->>'is_anonymous'='true' then
    return null;
  end if;

  select * into plan from public.feature4_creative_plans p
  where p.id=p_plan_id and p.proposal_sha256=p_expected_source_sha256
  for update;
  if not found or plan.state='REVOKED'
      or not exists (
        select 1 from public.shop_memberships m
        where m.shop_id=plan.shop_id and m.user_id=actor
          and m.active and m.role in ('OWNER','EDITOR')
      )
      or not exists (
        select 1 from public.campaigns c
        where c.id=plan.campaign_id and c.shop_id=plan.shop_id
          and c.status in ('DRAFT','READY')
      )
  then return null; end if;
  -- Missing JSON approval keys evaluate to SQL NULL. Reject UNKNOWN.
  -- Check real server-issued proposal bytes; never trust a client-provided
  -- hash alone, and recheck the full existing revision on every invocation.
  if plan.proposal->>'shop_id' is distinct from plan.shop_id::text
      or plan.proposal->>'campaign_id' is distinct from plan.campaign_id::text
      or plan.proposal->>'version' is distinct from 'creative_direction_v1'
      or plan.proposal->>'source_feature' is distinct from 'feature2'
      or plan.proposal->'approved' is distinct from 'false'::jsonb
      or plan.proposal->'script'->'approved' is distinct from 'false'::jsonb
      or plan.proposal ? 'review_hash'
      or plan.proposal->'script'->>'source_feature' is distinct from 'feature2'
      or plan.proposal->'script'->>'cta' is distinct from plan.proposal->>'cta'
      or pg_catalog.jsonb_typeof(plan.proposal->'scenes') is distinct from 'array'
      or pg_catalog.jsonb_typeof(plan.proposal->'script'->'approved_text') is distinct from 'array'
      or (plan.proposal->>'duration_seconds' ~ '^(15|30|60)$') is not true
      or pg_catalog.jsonb_array_length(plan.proposal->'scenes') not between 1 and 12
      or plan.proposal_sha256 <> pg_catalog.encode(
          extensions.digest(pg_catalog.convert_to(
             retail_private.python_json_v1(plan.proposal),'UTF8'),'sha256'),'hex')
  then return null; end if;

  for shot in select value from pg_catalog.jsonb_array_elements(
      plan.proposal->'scenes') loop
    if pg_catalog.jsonb_typeof(shot) <> 'object'
        or pg_catalog.jsonb_typeof(shot->'duration') is distinct from 'number'
        or pg_catalog.jsonb_typeof(shot->'headline') is distinct from 'string'
        or (shot->>'asset_id' ~ '^[0-9a-f-]{36}$') is not true
        or ((plan.proposal->'script'->'approved_text') ? (shot->>'headline')) is not true
        or pg_catalog.char_length(shot->>'headline') not between 1 and 110
        or (shot->>'headline') ~ '[<>]'
    then return null; end if;
    raw_id := shot->>'asset_id';
    asset := raw_id::uuid;
    if asset::text <> raw_id or not asset=any(plan.media_asset_ids)
       then return null; end if;
    if not asset=any(seen) then seen:=pg_catalog.array_append(seen,asset); end if;
    seconds := (shot->>'duration')::numeric;
    if seconds < 0.5 or seconds > 30 or seconds*1000 <>
       pg_catalog.trunc(seconds*1000) then return null; end if;
    position_ms:=position_ms + seconds*1000;
  end loop;
  if position_ms <> (plan.proposal->>'duration_seconds')::integer * 1000
      or cardinality(seen) <> cardinality(plan.media_asset_ids)
      or (plan.proposal->'script'->'approved_text') ?
            (plan.proposal->>'cta') is not true
  then return null; end if;

  -- Customer-owned private UPLOAD stills, or this shop's own Feature 3 CPU
  -- poster outputs bound to a SUCCEEDED poster job. STOCK, unreviewed F3 GPU
  -- outputs, licensed songs and video clips stay ineligible.
  for asset in select unnest(plan.media_asset_ids) loop
    select * into media from public.media_assets a
      where a.id=asset and a.shop_id=plan.shop_id for share;
    if not found
        or retail_private.feature4_source_still_eligible(plan.shop_id,media.id)
           is not true
    then return null; end if;
    snapshot := snapshot || pg_catalog.jsonb_build_array(
      pg_catalog.jsonb_build_object('id',media.id,'shop_id',media.shop_id,
        'path',media.object_path,'mime',media.mime_type,
        'source',media.source,'license',media.license_name));
  end loop;
  -- A source tied to a saved campaign day becomes stale when the retailer
  -- edits/rejects its original reel. Never approve an earlier source revision.
  if (plan.proposal ? 'source_reel') then
    if pg_catalog.jsonb_typeof(plan.proposal->'source_reel') <> 'object'
       or plan.proposal->'music_asset_id' is distinct from 'null'::jsonb
       or plan.proposal->>'day_id' is null
       or (plan.proposal->>'day_id') !~
          '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
       or not exists (
           select 1 from public.campaign_days d
             where d.id=(plan.proposal->>'day_id')::uuid
               and d.campaign_id=plan.campaign_id
               and d.shop_id=plan.shop_id
               and d.review_status='DRAFT'
               and d.instagram->'reel'=plan.proposal->'source_reel'
       ) then return null; end if;
  end if;
  if plan.state='APPROVED' then
    return pg_catalog.jsonb_build_object(
      'approval_id',plan.id,'shop_id',plan.shop_id,
      'campaign_id',plan.campaign_id,'review_hash',plan.review_sha256,
      'status','APPROVED');
  end if;

  reviewed := plan.proposal || pg_catalog.jsonb_build_object(
    'approved',true,'approval_id',plan.id::text,
    'script',(plan.proposal->'script') ||
      pg_catalog.jsonb_build_object('approved',true,'approval_id',plan.id::text));
  -- Match Python direction_review_digest: SHA256 of the entire approved
  -- direction (excluding its own review_hash) with an explicit NUL domain
  -- separator. A browser never supplies this digest or the approved flag.
  digest := pg_catalog.encode(extensions.digest(
    pg_catalog.convert_to('rgai-f2-f4-approved-v1','UTF8') ||
    pg_catalog.decode('00','hex') ||
    pg_catalog.convert_to(retail_private.python_json_v1(reviewed),'UTF8'),
    'sha256'),'hex');
  update public.feature4_creative_plans
     set state='APPROVED',
         approved_direction=reviewed ||
             pg_catalog.jsonb_build_object('review_hash',digest),
         media_snapshot=snapshot,
         review_sha256=digest, reviewed_by=actor,reviewed_at=now()
   where id=plan.id;
  return pg_catalog.jsonb_build_object(
    'approval_id',plan.id,'shop_id',plan.shop_id,
    'campaign_id',plan.campaign_id,'review_hash',digest,
    'status','APPROVED');
end
$function$;
revoke all on function retail_private.feature4_review_cpu_plan_internal(uuid,text)
  from public,anon,authenticated;
grant execute on function retail_private.feature4_review_cpu_plan_internal(uuid,text)
  to authenticated;

create or replace function retail_private.feature4_cpu_authorized(p_id uuid)
returns boolean language plpgsql stable security definer set search_path=''
as $f$
declare j public.feature4_cpu_render_jobs%rowtype;
        p public.feature4_creative_plans%rowtype;
        item jsonb; a public.media_assets%rowtype; digest text;
begin
 select * into j from public.feature4_cpu_render_jobs where id=p_id;
 if not found then return false; end if;
 select * into p from public.feature4_creative_plans where id=j.plan_id
   and shop_id=j.shop_id and campaign_id=j.campaign_id;
 if not found or p.state<>'APPROVED' or p.revoked_at is not null
   or p.review_sha256 is distinct from j.approved_review_sha256
   or p.reviewed_by is null or p.approved_direction->>'review_hash' is distinct from p.review_sha256
   or p.approved_direction->>'approval_id' is distinct from p.id::text
   or p.approved_direction->>'shop_id' is distinct from j.shop_id::text
   or p.approved_direction->>'campaign_id' is distinct from j.campaign_id::text
   or p.approved_direction->>'version' is distinct from 'creative_direction_v1'
   or p.approved_direction->'approved' is distinct from 'true'::jsonb
   or p.approved_direction->'script'->'approved' is distinct from 'true'::jsonb
   or pg_catalog.jsonb_typeof(p.media_snapshot) is distinct from 'array'
   or pg_catalog.jsonb_array_length(p.media_snapshot) not between 1 and 12
   or pg_catalog.jsonb_array_length(p.media_snapshot) is distinct from cardinality(p.media_asset_ids)
 then return false; end if;
 digest:=pg_catalog.encode(extensions.digest(
   pg_catalog.convert_to('rgai-f2-f4-approved-v1','UTF8')||
   pg_catalog.decode('00','hex')||
   pg_catalog.convert_to(retail_private.python_json_v1(
      p.approved_direction-'review_hash'),'UTF8'),'sha256'),'hex');
 if digest is distinct from j.approved_review_sha256 then return false; end if;
 if not exists(select 1 from public.shop_memberships m where
     m.shop_id=j.shop_id and m.user_id=p.reviewed_by and m.active
     and m.role in ('OWNER','EDITOR'))
   or not exists(select 1 from public.shop_memberships m where
     m.shop_id=j.shop_id and m.user_id=j.requested_by and m.active
     and m.role in ('OWNER','EDITOR'))
   or not exists(select 1 from public.campaigns c where
     c.id=j.campaign_id and c.shop_id=j.shop_id and c.status in ('DRAFT','READY'))
 then return false; end if;
 if p.approved_direction ? 'source_reel' then
   if p.approved_direction->>'day_id' is null
     or p.approved_direction->>'day_id' !~
       '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
     or not exists(select 1 from public.campaign_days d
       where d.id=(p.approved_direction->>'day_id')::uuid
       and d.shop_id=j.shop_id and d.campaign_id=j.campaign_id
       and d.review_status='DRAFT'
       and d.instagram->'reel'=p.approved_direction->'source_reel')
   then return false; end if;
 end if;
 for item in select value from pg_catalog.jsonb_array_elements(p.media_snapshot) loop
   if pg_catalog.jsonb_typeof(item)<>'object'
     or item->>'id' !~
       '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
   then return false; end if;
   select * into a from public.media_assets where id=(item->>'id')::uuid
     and shop_id=j.shop_id;
   if not found or not a.id=any(p.media_asset_ids)
     or retail_private.feature4_source_still_eligible(j.shop_id,a.id)
        is not true
     or item<>pg_catalog.jsonb_build_object(
       'id',a.id,'shop_id',a.shop_id,'path',a.object_path,
       'mime',a.mime_type,'source',a.source,'license',a.license_name)
   then return false; end if;
 end loop;
 return true;
end $f$;
revoke all on function retail_private.feature4_cpu_authorized(uuid)
  from public,anon,authenticated;
grant execute on function retail_private.feature4_cpu_authorized(uuid) to service_role;
commit;
