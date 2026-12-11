-- Draft lifecycle, history and queue clock; retain quota and approved media records.
begin;
alter table retail_private.long_videos add column discarded_at timestamptz;
create table retail_private.long_video_versions (
  id bigint generated always as identity primary key,
  video_id uuid not null references retail_private.long_videos(id) on delete cascade,
  script jsonb not null check (jsonb_typeof(script)='object' and length(script::text)<=400000),
  edited boolean not null,
  saved_at timestamptz not null
);
create index long_video_versions_recent on retail_private.long_video_versions(video_id,id desc);
alter table retail_private.long_video_versions enable row level security;
revoke all on retail_private.long_video_versions from public, anon, authenticated, service_role;

create function retail_private.long_video_archive_version()
returns trigger language plpgsql security definer set search_path to ''
as $fn$
begin
  if old.script is not null and old.script is distinct from new.script then
    insert into retail_private.long_video_versions(video_id,script,edited,saved_at)
      values(old.id,old.script,old.edited,old.updated_at);
    -- Bound retained history to the 10 most recent versions per draft.
    delete from retail_private.long_video_versions where video_id=old.id and id not in (
      select id from retail_private.long_video_versions where video_id=old.id order by id desc limit 10);
  end if;
  return new;
end;
$fn$;
revoke all on function retail_private.long_video_archive_version() from public, anon, authenticated, service_role;
create trigger long_video_archive_version before update of script on retail_private.long_videos
for each row execute function retail_private.long_video_archive_version();

create function public.long_video_discard(p_video uuid)
returns jsonb language plpgsql security definer set search_path to ''
as $fn$
declare v retail_private.long_videos;
begin
  if (select auth.uid()) is null then raise exception 'long video not allowed' using errcode='42501'; end if;
  select * into v from retail_private.long_videos where id=p_video for update;
  if not found or not retail_private.has_role(v.shop_id,array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode='42501';
  end if;
  if v.discarded_at is not null then return jsonb_build_object('discarded',true); end if;
  if v.status not in ('QUEUED','READY','FAILED') or v.reel_id is not null then
    raise exception 'Only queued or completed unapproved drafts can be discarded' using errcode='55000';
  end if;
  update retail_private.long_videos set discarded_at=now(),status='FAILED',lease_token=null,
    error_code='DRAFT_DISCARDED',updated_at=now() where id=v.id;
  return jsonb_build_object('discarded',true);
end;
$fn$;
revoke all on function public.long_video_discard(uuid) from public, anon, authenticated, service_role;
grant execute on function public.long_video_discard(uuid) to authenticated;

create function public.long_video_versions(p_video uuid)
returns jsonb language plpgsql stable security definer set search_path to ''
as $fn$
declare v retail_private.long_videos;
begin
  if (select auth.uid()) is null then raise exception 'long video not allowed' using errcode='42501'; end if;
  select * into v from retail_private.long_videos where id=p_video;
  if not found or v.discarded_at is not null or not retail_private.has_role(v.shop_id,array['OWNER','EDITOR','VIEWER']) then
    raise exception 'long video not allowed' using errcode='42501';
  end if;
  return coalesce((select jsonb_agg(jsonb_build_object('id',id,'script',script,'edited',edited,'saved_at',saved_at) order by id desc)
    from (select * from retail_private.long_video_versions where video_id=v.id order by id desc limit 10) h),'[]'::jsonb);
end;
$fn$;
revoke all on function public.long_video_versions(uuid) from public, anon, authenticated, service_role;
grant execute on function public.long_video_versions(uuid) to authenticated;

create or replace function public.long_videos(p_shop uuid, p_limit integer default 5)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR','VIEWER']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  return coalesce((select jsonb_agg(x order by x->>'created_at' desc) from (
    select jsonb_build_object(
      'id', v.id, 'status', v.status, 'length_seconds', v.length_seconds, 'line', v.line, 'voice', v.voice,
      'options', v.options, 'photo_asset_ids', to_jsonb(v.photo_asset_ids), 'feedback', v.feedback,
      'rewrites', v.rewrites, 'rewrites_left', 3 - v.rewrites, 'edited', v.edited, 'script', v.script,
      'error_code', v.error_code, 'created_at', v.created_at, 'updated_at', v.updated_at,
      'queue_position', case when v.status = 'QUEUED' then
        (select count(*)::integer from retail_private.long_videos q
          where q.status = 'QUEUED' and (q.updated_at, q.id) <= (v.updated_at, v.id)) end,
      'reel', case when r.id is null then null else jsonb_build_object(
        'id', r.id, 'status', r.status, 'step', r.step, 'output_asset_id', r.output_asset_id,
        'credits_quoted', r.credits_quoted, 'error_code', r.error_code, 'finished_at', r.finished_at) end) as x
      from retail_private.long_videos v
      left join retail_private.ad_reels r on r.id = v.reel_id and r.shop_id = v.shop_id
     where v.shop_id = p_shop and v.discarded_at is null
     order by v.created_at desc
     limit greatest(1, least(coalesce(p_limit, 5), 20))) s), '[]'::jsonb);
end;
$fn$;
create or replace function public.long_video_progress(p_shop uuid,p_video uuid)
returns jsonb language plpgsql stable security definer set search_path to ''
as $fn$
declare v retail_private.long_videos; r retail_private.ad_reels; p retail_private.long_video_progress;
begin
  if (select auth.uid()) is null or p_shop is null or not retail_private.has_role(p_shop,array['OWNER','EDITOR','VIEWER']) then
    raise exception 'long video not allowed' using errcode='42501';
  end if;
  select * into v from retail_private.long_videos where id=p_video and shop_id=p_shop;
  if not found or v.discarded_at is not null then return null; end if;
  if v.status='APPROVED' then
    select * into r from retail_private.ad_reels where id=v.reel_id and shop_id=p_shop;
    if r.status='RUNNING' then
      select * into p from retail_private.long_video_progress where video_id=v.id and phase='render' and lease_token=r.lease_token;
    end if;
  elsif v.status='WRITING' then
    select * into p from retail_private.long_video_progress where video_id=v.id and phase='script' and lease_token=v.lease_token;
  end if;
  return jsonb_build_object('video_id',v.id,'stage',p.stage,'phase',p.phase,'completed',p.completed,'total',p.total,
    'seconds_done',p.seconds_done,'seconds_total',p.seconds_total,'started_at',case when v.status='QUEUED' or r.status='QUEUED' then null else coalesce(r.claimed_at,v.claimed_at,p.started_at) end,
    'updated_at',coalesce(p.updated_at,r.claimed_at,v.updated_at),'queued_at',case when v.status='APPROVED' then r.created_at when v.status='QUEUED' then v.updated_at else coalesce(v.claimed_at,v.updated_at) end);
end;
$fn$;
create or replace function public.long_video_recent_events(p_shop uuid)
returns jsonb language plpgsql stable security definer set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null or not retail_private.has_role(p_shop,array['OWNER','EDITOR','VIEWER']) then
    raise exception 'long video not allowed' using errcode='42501';
  end if;
  return coalesce((select jsonb_agg(to_jsonb(e) order by e.updated_at desc) from (
    select v.id as video_id,
      case when v.status='READY' and v.error_code is null then 'SCRIPT_READY'
           when v.status='READY' or v.status='FAILED' then 'SCRIPT_FAILED'
           when r.status='SUCCEEDED' then 'VIDEO_READY' else 'VIDEO_FAILED' end as event,
      case when v.status='APPROVED' then r.finished_at else v.updated_at end as updated_at
    from retail_private.long_videos v left join retail_private.ad_reels r on r.id=v.reel_id and r.shop_id=v.shop_id
    where v.shop_id=p_shop and v.discarded_at is null and v.id=(select x.id from retail_private.long_videos x where x.shop_id=p_shop and x.discarded_at is null order by x.created_at desc,x.id desc limit 1) and (v.status in ('READY','FAILED') or (v.status='APPROVED' and r.status in ('SUCCEEDED','FAILED')))
      and (case when v.status='APPROVED' then r.finished_at else v.updated_at end) >= now()-interval '24 hours'
    order by updated_at desc limit 5
  ) e),'[]'::jsonb);
end;
$fn$;
-- A discarded draft must never be eligible for revise even by a stale browser.
create or replace function public.long_video_revise(p_video uuid, p_feedback text)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
  v_text text := btrim(regexp_replace(coalesce(p_feedback, ''), '[[:cntrl:]]+', ' ', 'g'));
begin
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or (select auth.uid()) is null
     or not retail_private.has_role(v.shop_id, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if v.discarded_at is not null or v.status not in ('READY','FAILED') or v.script is null then
    raise exception 'the script is not ready to change' using errcode = '55000';
  end if;
  if v.rewrites >= 3 then
    raise exception 'no rewrites left' using errcode = 'RG074';
  end if;
  if length(v_text) not between 3 and 500 then
    raise exception 'say what to change in 3 to 500 characters' using errcode = '22023';
  end if;
  if exists (select 1 from retail_private.long_videos o
             where o.shop_id = v.shop_id and o.status in ('QUEUED','WRITING')) then
    raise exception 'a script is already being written' using errcode = 'RG071';
  end if;
  update retail_private.long_videos
     set status = 'QUEUED', feedback = v_text, rewrites = rewrites + 1, error_code = null,
         lease_token = null, claimed_at = null, updated_at = now()
   where id = v.id;
  return jsonb_build_object('status', 'QUEUED', 'rewrites_left', 2 - v.rewrites);
end;
$fn$;
create function public.long_video_draft_controls_available()
returns boolean language sql stable security invoker set search_path to ''
as $$ select true $$;
revoke all on function public.long_video_draft_controls_available() from public, anon, authenticated, service_role;
grant execute on function public.long_video_draft_controls_available() to authenticated;
commit;
