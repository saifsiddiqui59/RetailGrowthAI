-- Long video Cancel: the retailer stops the step that is running (script
-- writing, rewrite, dialogue or the video render). Work keeps running on the
-- server when the app closes; only this button stops it.
-- A first script is dropped. A rewrite keeps the earlier script and gives the
-- rewrite back. A video in progress returns to its approved script, and every
-- credit step not yet charged is refunded.
begin;
create function public.long_video_cancel(p_video uuid)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
  r retail_private.ad_reels;
begin
  if (select auth.uid()) is null then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or v.discarded_at is not null
     or not retail_private.has_role(v.shop_id, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if v.status in ('QUEUED','WRITING') then
    if v.script is null then
      update retail_private.long_videos
         set status = 'FAILED', discarded_at = now(), error_code = 'CANCELLED_BY_USER',
             lease_token = null, updated_at = now()
       where id = v.id;
      return jsonb_build_object('cancelled', true, 'kept_script', false);
    end if;
    update retail_private.long_videos
       set status = 'READY', error_code = 'CANCELLED_BY_USER', lease_token = null, feedback = null,
           rewrites = case when v.feedback is null or v.feedback = 'DIALOGUE_FROM_PLAN' then rewrites
                           else greatest(rewrites - 1, 0) end,
           updated_at = now()
     where id = v.id;
    return jsonb_build_object('cancelled', true, 'kept_script', true);
  end if;
  if v.status = 'APPROVED' and v.reel_id is not null then
    select * into r from retail_private.ad_reels
     where id = v.reel_id and shop_id = v.shop_id and long_video_id = v.id for update;
    if found and r.status in ('QUEUED','RUNNING') then
      perform retail_private.ad_reel_refund_open(r.shop_id, r.id);
      update retail_private.ad_reels
         set status = 'FAILED', claimed_at = coalesce(claimed_at, now()), finished_at = now(),
             lease_token = null, error_code = 'CANCELLED_BY_USER'
       where id = r.id;
      update retail_private.long_videos
         set status = 'READY', reel_id = null, error_code = null, updated_at = now()
       where id = v.id;
      return jsonb_build_object('cancelled', true, 'kept_script', true, 'video', true);
    end if;
  end if;
  raise exception 'nothing is running to cancel' using errcode = '55000';
end;
$fn$;
revoke all on function public.long_video_cancel(uuid) from public, anon, authenticated, service_role;
grant execute on function public.long_video_cancel(uuid) to authenticated;

-- Worker: was this job stopped by the retailer? Lets it stop early instead
-- of spending AI calls or CPU on work nobody will see.
create function public.long_video_job_cancelled(p_job uuid, p_phase text)
returns boolean
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  if p_phase = 'script' then
    return exists (select 1 from retail_private.long_videos v
                    where v.id = p_job and v.error_code = 'CANCELLED_BY_USER' and v.lease_token is null);
  elsif p_phase = 'render' then
    return exists (select 1 from retail_private.ad_reels r
                    where r.id = p_job and r.error_code = 'CANCELLED_BY_USER' and r.status = 'FAILED');
  end if;
  return false;
end;
$fn$;
revoke all on function public.long_video_job_cancelled(uuid, text) from public, anon, authenticated, service_role;
grant execute on function public.long_video_job_cancelled(uuid, text) to service_role;

create function public.long_video_cancel_available()
returns boolean
language sql
stable
set search_path to ''
as $fn$ select true $fn$;
revoke all on function public.long_video_cancel_available() from public, anon, authenticated, service_role;
grant execute on function public.long_video_cancel_available() to authenticated;
commit;
