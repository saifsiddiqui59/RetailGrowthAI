-- REVIEW CANDIDATE ONLY. Do not apply until updated CPU worker is deployed and protected DEV review/rehearsal succeeds.
-- Based on the existing long-video stage and verified DEV RPC signatures. No changes to public ad_reel_request.
begin;
alter table retail_private.long_videos drop constraint long_videos_photo_asset_ids_check;
alter table retail_private.long_videos add constraint long_videos_photo_asset_ids_check
  check (cardinality(photo_asset_ids) between 1 and 20 or
    (cardinality(photo_asset_ids) = 0 and coalesce(options->>'video_type','') = 'cartoon_story'));
alter table retail_private.long_videos drop constraint long_videos_line_check;
alter table retail_private.long_videos add constraint long_videos_line_check
  check (length(line) between 3 and
    case when cardinality(photo_asset_ids) = 0 and options->>'video_type' = 'cartoon_story' then 2000 else 300 end);
alter table retail_private.ad_reels alter column source_asset_id drop not null;
alter table retail_private.ad_reels add constraint ad_reels_source_or_story_check
  check (source_asset_id is not null or (long_video_id is not null and not motion_allowed
    and motion_request_id is null and length_seconds >= 60 and cardinality(photo_asset_ids) = 0));

CREATE OR REPLACE FUNCTION public.ad_reel_claim()
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  r retail_private.ad_reels;
  a public.media_assets;
  v_shop_name text;
  v_standalone boolean := false;
  v_source_ok boolean := false;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  for r in select * from retail_private.ad_reels
            where status = 'RUNNING'
              and claimed_at < now() - interval '75 minutes' - make_interval(secs => length_seconds * 12)
            for update loop
    perform retail_private.ad_reel_refund_open(r.shop_id, r.id);
    update retail_private.ad_reels
       set status = 'FAILED', finished_at = now(), error_code = 'WORKER_LOST', lease_token = null
     where id = r.id;
  end loop;
  select * into r from retail_private.ad_reels
   where status = 'QUEUED' order by created_at, id limit 1 for update skip locked;
  if not found then
    return jsonb_build_object('claimed', false, 'reason', 'EMPTY');
  end if;
  if r.source_asset_id is null then
    v_standalone := not r.motion_allowed and r.motion_request_id is null and exists (
      select 1 from retail_private.long_videos v
      where v.id = r.long_video_id and v.shop_id = r.shop_id and v.reel_id = r.id
        and v.status = 'APPROVED' and v.length_seconds = r.length_seconds
        and cardinality(v.photo_asset_ids) = 0 and v.options->>'video_type' = 'cartoon_story'
        and v.script->>'kind' = 'story');
    v_source_ok := v_standalone;
  else
    select * into a from public.media_assets
     where id = r.source_asset_id and shop_id = r.shop_id and source = 'UPLOAD'
       and mime_type in ('image/png','image/jpeg','image/webp');
    v_source_ok := found;
  end if;
  if not v_source_ok or not exists (select 1 from public.shop_memberships m
                              where m.shop_id = r.shop_id and m.user_id = r.created_by
                                and m.active and m.role in ('OWNER','EDITOR')) then
    perform retail_private.ad_reel_refund_open(r.shop_id, r.id);
    update retail_private.ad_reels
       set status = 'FAILED', claimed_at = now(), finished_at = now(), error_code = 'NOT_ALLOWED'
     where id = r.id;
    return jsonb_build_object('claimed', false, 'reason', 'NOT_ALLOWED');
  end if;
  select s.name into v_shop_name from public.shops s where s.id = r.shop_id;
  update retail_private.ad_reels
     set status = 'RUNNING', step = 'SCRIPT', claimed_at = now(), lease_token = gen_random_uuid()
   where id = r.id
   returning * into r;
  return jsonb_build_object('claimed', true, 'request_id', r.id, 'shop_id', r.shop_id,
    'lease_token', r.lease_token, 'line', r.line, 'voice', r.voice,
    'shop_name', left(coalesce(v_shop_name, ''), 80),
    'standalone_story', v_standalone, 'source_object_path', a.object_path, 'source_mime_type', a.mime_type,
    'output_object_path', r.shop_id::text || '/renders/' || r.id::text || '.mp4');
end;
$function$;

CREATE OR REPLACE FUNCTION public.long_video_approve(p_video uuid)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v retail_private.long_videos;
  v_reel uuid;
  v_parts integer;
  v_extra bigint := 0;
  op text;
  v_enabled boolean;
  v_total bigint := 0;
  v_cost bigint;
  st record;
begin
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or (select auth.uid()) is null
     or not retail_private.has_role(v.shop_id, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if v.status <> 'READY' or v.script is null then
    raise exception 'the script is not ready to approve' using errcode = '55000';
  end if;
  if v.length_seconds > retail_private.ad_reel_live_max_seconds() then
    raise exception 'reels longer than 1 minute are coming soon' using errcode = '22023';
  end if;
  if exists (select 1 from unnest(v.photo_asset_ids) as x
             where not exists (select 1 from public.media_assets a
                               where a.id = x and a.shop_id = v.shop_id and a.source = 'UPLOAD'
                                 and a.mime_type in ('image/png','image/jpeg','image/webp')
                                 and a.object_path like v.shop_id::text || '/uploads/%')) then
    raise exception 'choose one of your uploaded photos' using errcode = '22023';
  end if;
  if cardinality(v.photo_asset_ids) = 0 then
    if coalesce(v.options->>'video_type','') <> 'cartoon_story' or coalesce(v.script->>'kind','') <> 'story' then
      raise exception 'standalone story required' using errcode = '22023';
    end if;
    -- Same lock, tenant/day caps and credit reservations as ad_reel_request.
    -- No public ad_reel_request null-source escape hatch.
    perform pg_advisory_xact_lock(hashtext('retailgrowth.ad_reel_request'));
    if exists (select 1 from retail_private.ad_reels r where r.shop_id = v.shop_id and r.status in ('QUEUED','RUNNING')) then
      raise exception 'an ad reel is already being made' using errcode = 'RG061';
    end if;
    if (select count(*) from retail_private.ad_reels r where r.shop_id = v.shop_id
        and r.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 5 then
      raise exception 'daily ad reel limit reached' using errcode = 'RG062';
    end if;
    if (select count(*) from retail_private.ad_reels r
        where r.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 60 then
      raise exception 'ad reels are busy today, try tomorrow' using errcode = 'RG063';
    end if;
    insert into retail_private.ad_reels(shop_id, created_by, source_asset_id, line, voice, length_seconds, long_video_id, motion_allowed)
    values (v.shop_id, (select auth.uid()), null, left(v.line,300), v.voice, v.length_seconds, v.id, false)
    returning id into v_reel;
    select coalesce(c.enabled, false) into v_enabled from retail_private.credit_controls c where c.shop_id = v.shop_id;
    if coalesce(v_enabled, false) then
      for st in select s.operation from retail_private.ad_reel_steps() s loop
        v_cost := retail_private.credit_reserve(v.shop_id, (select auth.uid()), st.operation, v_reel, 1);
        v_total := v_total + coalesce(v_cost, 0);
      end loop;
      update retail_private.ad_reels set metered = true, credits_quoted = v_total where id = v_reel;
    end if;
  else
    v_reel := public.ad_reel_request(v.shop_id, v.photo_asset_ids[1], v.line, v.voice);
  end if;
  v_parts := v.length_seconds / 30;
  foreach op in array array['campaign_copy','voiceover','feature4_cpu_render'] loop
    v_extra := v_extra + retail_private.ad_reel_extend(v.shop_id, v_reel, op, v_parts - 1);
  end loop;
  update retail_private.ad_reels
     set length_seconds = v.length_seconds,
         photo_asset_ids = coalesce(v.photo_asset_ids[2:20], '{}'::uuid[]),
         credits_quoted = credits_quoted + v_extra::integer,
         long_video_id = v.id
   where id = v_reel;
  update retail_private.long_videos
     set status = 'APPROVED', reel_id = v_reel, updated_at = now()
   where id = v.id;
  return v_reel;
end;
$function$;

CREATE OR REPLACE FUNCTION public.long_video_claim()
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v retail_private.long_videos;
  v_paths text[];
  v_shop_name text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  update retail_private.long_videos
     set status = case when script is null then 'FAILED' else 'READY' end,
         error_code = 'WORKER_LOST', lease_token = null, updated_at = now()
   where status = 'WRITING' and claimed_at < now() - interval '40 minutes';
  select * into v from retail_private.long_videos
   where status = 'QUEUED' order by updated_at, id limit 1 for update skip locked;
  if not found then
    return jsonb_build_object('claimed', false, 'reason', 'EMPTY');
  end if;
  select array_agg(a.object_path order by p.n) into v_paths
    from unnest(v.photo_asset_ids) with ordinality as p(id, n)
    join public.media_assets a on a.id = p.id and a.shop_id = v.shop_id and a.source = 'UPLOAD'
                              and a.mime_type in ('image/png','image/jpeg','image/webp')
                              and a.object_path like v.shop_id::text || '/uploads/%';
  if coalesce(cardinality(v_paths), 0) <> cardinality(v.photo_asset_ids)
     or not exists (select 1 from public.shop_memberships m
                    where m.shop_id = v.shop_id and m.user_id = v.created_by
                      and m.active and m.role in ('OWNER','EDITOR')) then
    update retail_private.long_videos
       set status = 'FAILED', error_code = 'NOT_ALLOWED', updated_at = now()
     where id = v.id;
    return jsonb_build_object('claimed', false, 'reason', 'NOT_ALLOWED');
  end if;
  select s.name into v_shop_name from public.shops s where s.id = v.shop_id;
  update retail_private.long_videos
     set status = 'WRITING', claimed_at = now(), lease_token = gen_random_uuid(), updated_at = now()
   where id = v.id
   returning * into v;
  return jsonb_build_object('claimed', true, 'video_id', v.id, 'shop_id', v.shop_id,
    'lease_token', v.lease_token, 'line', v.line, 'voice', v.voice, 'length_seconds', v.length_seconds,
    'options', v.options, 'feedback', v.feedback, 'previous_script', v.script,
    'shop_name', left(coalesce(v_shop_name, ''), 80), 'photo_object_paths', to_jsonb(coalesce(v_paths, '{}'::text[])));
end;
$function$;

CREATE OR REPLACE FUNCTION public.long_video_draft(p_shop uuid, p_photos uuid[], p_line text, p_voice text, p_seconds integer, p_options jsonb)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_id uuid;
  v_standalone boolean := coalesce(p_options->>'video_type','') = 'cartoon_story' and coalesce(cardinality(p_photos),-1) = 0;
  v_line text := btrim(regexp_replace(coalesce(p_line, ''), '[[:cntrl:]]+', ' ', 'g'));
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if p_seconds is null or p_seconds not between 60 and 900 or p_seconds % 60 <> 0 then
    raise exception 'choose 1 to 15 minutes' using errcode = '22023';
  end if;
  if length(v_line) not between 3 and (case when v_standalone then 2000 else 300 end) then
    raise exception 'story brief or video description out of range' using errcode = '22023';
  end if;
  if coalesce(p_voice, '') not in ('female','male') then
    raise exception 'choose a female or male voice' using errcode = '22023';
  end if;
  if not retail_private.long_video_options_ok(coalesce(p_options, '{}'::jsonb)) then
    raise exception 'unknown video option' using errcode = '22023';
  end if;
  if p_photos is null or cardinality(p_photos) not between (case when v_standalone then 0 else 1 end) and 20
     or array_position(p_photos, null) is not null
     or (select count(distinct x) from unnest(p_photos) as x) <> cardinality(p_photos) then
    raise exception 'choose 1 to 20 of your uploaded photos' using errcode = '22023';
  end if;
  if exists (select 1 from unnest(p_photos) as x
             where not exists (select 1 from public.media_assets a
                               where a.id = x and a.shop_id = p_shop and a.source = 'UPLOAD'
                                 and a.mime_type in ('image/png','image/jpeg','image/webp')
                                 and a.object_path like p_shop::text || '/uploads/%')) then
    raise exception 'choose one of your uploaded photos' using errcode = '22023';
  end if;
  if exists (select 1 from retail_private.long_videos v
             where v.shop_id = p_shop and v.status in ('QUEUED','WRITING')) then
    raise exception 'a script is already being written' using errcode = 'RG071';
  end if;
  if (select count(*) from retail_private.long_videos v
      where v.shop_id = p_shop and v.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 10 then
    raise exception 'daily long video script limit reached' using errcode = 'RG072';
  end if;
  perform pg_advisory_xact_lock(hashtext('retailgrowth.long_video_draft'));
  if (select count(*) from retail_private.long_videos v
      where v.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 100 then
    raise exception 'long videos are busy today, try tomorrow' using errcode = 'RG073';
  end if;
  insert into retail_private.long_videos(shop_id, created_by, photo_asset_ids, line, voice, length_seconds, options)
  values (p_shop, (select auth.uid()), p_photos, v_line, p_voice, p_seconds, coalesce(p_options, '{}'::jsonb))
  returning id into v_id;
  return v_id;
end;
$function$;
-- Retain current role boundaries and explicit search_path.
revoke all on function public.long_video_draft(uuid,uuid[],text,text,integer,jsonb) from public, anon, authenticated;
grant execute on function public.long_video_draft(uuid,uuid[],text,text,integer,jsonb) to authenticated;
revoke all on function public.long_video_approve(uuid) from public, anon, authenticated;
grant execute on function public.long_video_approve(uuid) to authenticated;
revoke all on function public.long_video_claim() from public, anon, authenticated;
grant execute on function public.long_video_claim() to service_role;
revoke all on function public.ad_reel_claim() from public, anon, authenticated;
grant execute on function public.ad_reel_claim() to service_role;

-- Feature discovery is read-only, returns no tenant data and runs with caller privileges.
create function public.long_video_standalone_available()
returns boolean language sql stable security invoker set search_path to ''
as $$ select true $$;
revoke all on function public.long_video_standalone_available() from public, anon, authenticated;
grant execute on function public.long_video_standalone_available() to authenticated;
commit;
