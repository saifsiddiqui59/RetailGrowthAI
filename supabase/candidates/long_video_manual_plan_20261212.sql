-- Long video Manual story mode: plan first (characters, voices, plot), the
-- retailer edits it, then the dialogue is written. Auto stays the default.
begin;
create or replace function retail_private.long_video_options_ok(p jsonb)
returns boolean
language plpgsql
immutable
set search_path to ''
as $fn$
declare
  k text;
  v_story boolean;
begin
  if p is null or jsonb_typeof(p) <> 'object' or length(p::text) > 2000 then
    return false;
  end if;
  for k in select jsonb_object_keys(p) loop
    if k not in ('video_type','audience','mood','style','language','captions','music','notes','cast','control') then
      return false;
    end if;
  end loop;
  if p ? 'video_type' and coalesce(p->>'video_type', '') not in
     ('product_showcase','offer_sale','shop_story','style_guide','festival_special','how_to_wear','cartoon_story') then
    return false;
  end if;
  v_story := coalesce(p->>'video_type', '') = 'cartoon_story';
  if p ? 'mood' and coalesce(p->>'mood', '') not in ('fun','premium','emotional','energetic','calm') then
    return false;
  end if;
  if p ? 'style' and coalesce(p->>'style', '') not in
     ('auto','festive_glow','luxury_editorial','bridal_cinematic','everyday_clean','bold_sale','street_trend','kids_playful') then
    return false;
  end if;
  if p ? 'language' and coalesce(p->>'language', '') not in ('english','hinglish','hindi') then
    return false;
  end if;
  -- Hindi (Devanagari) dialogue only in a cartoon story, and a cartoon story is always Hindi.
  if v_story and p ? 'language' and p->>'language' <> 'hindi' then
    return false;
  end if;
  if not v_story and coalesce(p->>'language', '') = 'hindi' then
    return false;
  end if;
  if (p ? 'captions' and jsonb_typeof(p->'captions') <> 'boolean')
     or (p ? 'music' and jsonb_typeof(p->'music') <> 'boolean') then
    return false;
  end if;
  if p ? 'notes' and (jsonb_typeof(p->'notes') <> 'string' or length(p->>'notes') > 300) then
    return false;
  end if;
  if p ? 'audience' then
    if jsonb_typeof(p->'audience') <> 'array' or jsonb_array_length(p->'audience') > 6 then
      return false;
    end if;
    if exists (select 1 from jsonb_array_elements(p->'audience') x
               where jsonb_typeof(x) <> 'string' or x #>> '{}' not in
                 ('young_adults','women','men','families','wedding_shoppers','office_wear','kids_parents')) then
      return false;
    end if;
  end if;
  -- Story control: auto (the AI decides everything) or manual (plan first, the retailer edits).
  if p ? 'control' and (not v_story or jsonb_typeof(p->'control') <> 'string' or p->>'control' not in ('auto','manual')) then
    return false;
  end if;
  if p ? 'cast' then
    if not v_story or jsonb_typeof(p->'cast') <> 'array' or jsonb_array_length(p->'cast') not between 2 and 9 then
      return false;
    end if;
    if exists (select 1 from jsonb_array_elements(p->'cast') x
               where jsonb_typeof(x) <> 'string' or x #>> '{}' not in
                 ('sheru','mishti','chiku','grey','black','tux','fluffy','aunty','host'))
       or (select count(distinct x #>> '{}') from jsonb_array_elements(p->'cast') x) <> jsonb_array_length(p->'cast') then
      return false;
    end if;
  elsif v_story then
    return false;
  end if;
  return true;
end;
$fn$;
revoke all on function retail_private.long_video_options_ok(jsonb) from public, anon, authenticated, service_role;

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
  -- Manual mode: a plan has no dialogue yet; write the dialogue first.
  if coalesce(v.script->>'stage', '') = 'plan' then
    raise exception 'write the dialogue before making the video' using errcode = '55000';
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
revoke all on function public.long_video_approve(uuid) from public, anon;

-- Manual mode: save the retailer's plan edits (names, roles, character sheets,
-- voices, scene summaries). The worker re-validates every field before use.
create function public.long_video_plan_save(p_video uuid, p_edits jsonb)
returns jsonb
language plpgsql
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
  k text;
begin
  if (select auth.uid()) is null then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or v.discarded_at is not null
     or not retail_private.has_role(v.shop_id, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if v.status <> 'READY' or v.script is null or coalesce(v.script->>'stage', '') <> 'plan' then
    raise exception 'the plan is not ready to change' using errcode = '55000';
  end if;
  if p_edits is null or jsonb_typeof(p_edits) <> 'object' or length(p_edits::text) > 20000 then
    raise exception 'plan changes are too long' using errcode = '22023';
  end if;
  for k in select jsonb_object_keys(p_edits) loop
    if k not in ('characters','scenes') then
      raise exception 'unknown plan change' using errcode = '22023';
    end if;
  end loop;
  if (p_edits ? 'characters' and jsonb_typeof(p_edits->'characters') <> 'object')
     or (p_edits ? 'scenes' and (jsonb_typeof(p_edits->'scenes') <> 'array'
         or jsonb_array_length(p_edits->'scenes') > 16)) then
    raise exception 'unknown plan change' using errcode = '22023';
  end if;
  update retail_private.long_videos
     set script = jsonb_set(v.script, '{plan_edits}', p_edits), edited = true, updated_at = now()
   where id = v.id;
  return jsonb_build_object('saved', true);
end;
$fn$;
revoke all on function public.long_video_plan_save(uuid, jsonb) from public, anon, authenticated, service_role;
grant execute on function public.long_video_plan_save(uuid, jsonb) to authenticated;

-- Manual mode: the retailer is happy with the plan; queue the dialogue.
-- Does not use one of the 3 rewrites.
create function public.long_video_write_dialogue(p_video uuid)
returns jsonb
language plpgsql
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
begin
  if (select auth.uid()) is null then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or v.discarded_at is not null
     or not retail_private.has_role(v.shop_id, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if v.status <> 'READY' or v.script is null or coalesce(v.script->>'stage', '') <> 'plan' then
    raise exception 'the plan is not ready' using errcode = '55000';
  end if;
  if exists (select 1 from retail_private.long_videos o
             where o.shop_id = v.shop_id and o.status in ('QUEUED','WRITING')) then
    raise exception 'a script is already being written' using errcode = 'RG071';
  end if;
  update retail_private.long_videos
     set status = 'QUEUED', feedback = 'DIALOGUE_FROM_PLAN', error_code = null,
         lease_token = null, claimed_at = null, updated_at = now()
   where id = v.id;
  return jsonb_build_object('status', 'QUEUED');
end;
$fn$;
revoke all on function public.long_video_write_dialogue(uuid) from public, anon, authenticated, service_role;
grant execute on function public.long_video_write_dialogue(uuid) to authenticated;

create function public.long_video_manual_available()
returns boolean
language sql
stable
set search_path to ''
as $fn$ select true $fn$;
revoke all on function public.long_video_manual_available() from public, anon, authenticated, service_role;
grant execute on function public.long_video_manual_available() to authenticated;
commit;
