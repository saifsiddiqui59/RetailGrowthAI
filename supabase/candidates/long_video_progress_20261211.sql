-- Additive DEV candidate: bounded telemetry, no billing/status changes.
begin;
create table retail_private.long_video_progress (
  video_id uuid not null references retail_private.long_videos(id) on delete cascade,
  phase text not null check (phase in ('script','render')),
  lease_token uuid not null,
  stage text not null,
  completed integer not null check (completed between 0 and 1000000),
  total integer not null check (total between 0 and 1000000 and completed <= total),
  seconds_done integer not null check (seconds_done between 0 and 3600),
  seconds_total integer not null check (seconds_total between 0 and 3600 and seconds_done <= seconds_total),
  started_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key(video_id,phase)
);
alter table retail_private.long_video_progress enable row level security;
revoke all on retail_private.long_video_progress from public, anon, authenticated, service_role;

create function public.long_video_report_progress(p_job uuid,p_lease uuid,p_phase text,p_stage text,p_done integer,p_total integer,p_seconds_done integer,p_seconds_total integer)
returns boolean language plpgsql security definer set search_path to ''
as $fn$
declare v_id uuid;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode='42501';
  end if;
  if p_lease is null or p_job is null or p_phase is null or p_stage is null
     or p_done is null or p_total is null or p_seconds_done is null or p_seconds_total is null
     or p_done not between 0 and p_total or p_total not between 0 and 1000000
     or p_seconds_done not between 0 and p_seconds_total or p_seconds_total not between 0 and 3600 then
    raise exception 'invalid progress' using errcode='22023';
  end if;
  if p_phase='script' and p_stage in ('planning','writing','reviewing','saving') then
    select v.id into v_id from retail_private.long_videos v
      where v.id=p_job and v.status='WRITING' and v.lease_token=p_lease for update;
  elsif p_phase='render' and p_stage in ('preparing','voices','music','animating','assembling','checking','uploading') then
    select v.id into v_id from retail_private.ad_reels r join retail_private.long_videos v
      on v.id=r.long_video_id and v.shop_id=r.shop_id and v.reel_id=r.id
      where r.id=p_job and r.status='RUNNING' and r.lease_token=p_lease and v.status='APPROVED' for update of r;
  else
    raise exception 'invalid progress stage' using errcode='22023';
  end if;
  if v_id is null then return false; end if;
  insert into retail_private.long_video_progress as old(video_id,phase,lease_token,stage,completed,total,seconds_done,seconds_total)
  values(v_id,p_phase,p_lease,p_stage,p_done,p_total,p_seconds_done,p_seconds_total)
  on conflict(video_id,phase) do update set lease_token=excluded.lease_token,stage=excluded.stage,
    completed=excluded.completed,total=excluded.total,seconds_done=excluded.seconds_done,seconds_total=excluded.seconds_total,
    started_at=case when old.lease_token=excluded.lease_token then old.started_at else now() end,updated_at=now();
  return true;
end;
$fn$;

create function public.long_video_progress(p_shop uuid,p_video uuid)
returns jsonb language plpgsql stable security definer set search_path to ''
as $fn$
declare v retail_private.long_videos; r retail_private.ad_reels; p retail_private.long_video_progress;
begin
  if (select auth.uid()) is null or p_shop is null or not retail_private.has_role(p_shop,array['OWNER','EDITOR','VIEWER']) then
    raise exception 'long video not allowed' using errcode='42501';
  end if;
  select * into v from retail_private.long_videos where id=p_video and shop_id=p_shop;
  if not found then return null; end if;
  if v.status='APPROVED' then
    select * into r from retail_private.ad_reels where id=v.reel_id and shop_id=p_shop;
    if r.status='RUNNING' then
      select * into p from retail_private.long_video_progress where video_id=v.id and phase='render' and lease_token=r.lease_token;
    end if;
  elsif v.status='WRITING' then
    select * into p from retail_private.long_video_progress where video_id=v.id and phase='script' and lease_token=v.lease_token;
  end if;
  return jsonb_build_object('video_id',v.id,'stage',p.stage,'phase',p.phase,'completed',p.completed,'total',p.total,
    'seconds_done',p.seconds_done,'seconds_total',p.seconds_total,'started_at',coalesce(p.started_at,r.claimed_at,v.claimed_at),
    'updated_at',coalesce(p.updated_at,r.claimed_at,v.updated_at),'queued_at',case when v.status='APPROVED' then r.created_at else v.created_at end);
end;
$fn$;
revoke all on function public.long_video_report_progress(uuid,uuid,text,text,integer,integer,integer,integer) from public, anon, authenticated, service_role;
grant execute on function public.long_video_report_progress(uuid,uuid,text,text,integer,integer,integer,integer) to service_role;
revoke all on function public.long_video_progress(uuid,uuid) from public, anon, authenticated, service_role;
grant execute on function public.long_video_progress(uuid,uuid) to authenticated;
-- Lightweight recent terminal events for the signed-in workspace banner.
-- No story content, user names, asset paths, or credentials in the response.
create function public.long_video_recent_events(p_shop uuid)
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
    where v.shop_id=p_shop and v.id=(select x.id from retail_private.long_videos x where x.shop_id=p_shop order by x.created_at desc,x.id desc limit 1) and (v.status in ('READY','FAILED') or (v.status='APPROVED' and r.status in ('SUCCEEDED','FAILED')))
      and (case when v.status='APPROVED' then r.finished_at else v.updated_at end) >= now()-interval '24 hours'
    order by updated_at desc limit 5
  ) e),'[]'::jsonb);
end;
$fn$;
revoke all on function public.long_video_recent_events(uuid) from public, anon, authenticated, service_role;
grant execute on function public.long_video_recent_events(uuid) to authenticated;
commit;
