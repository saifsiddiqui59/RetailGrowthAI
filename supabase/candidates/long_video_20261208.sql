-- Long video tab (owner 2026-12-08): the same one-click ad reel pipeline
-- (CPU only), but the retailer
--   1. picks the length with a minutes slider (any whole minute, 1 to 15),
--      photos, one line and tick-box options (video type, audience, mood,
--      style, language, captions, music, notes for the director);
--   2. gets the Creative Director's full script FIRST (free, capped), reads
--      it, edits any line or asks for a rewrite with their own words
--      (at most 3 rewrites);
--   3. only then approves: the video is queued as an ad reel of that length
--      with the approved script (same credits, caps, refunds and storage as
--      the ad reel; nothing is reserved before approval).
-- No GPU anywhere. Only the service role (the ad reel worker) claims a
-- draft and saves its script; the worker re-validates every edited line.
begin;

-- Any whole number of 30-second parts up to 15 minutes (was a fixed list).
alter table retail_private.ad_reels drop constraint ad_reels_length_seconds_check;
alter table retail_private.ad_reels add constraint ad_reels_length_seconds_check
  check (length_seconds between 30 and 900 and length_seconds % 30 = 0);
alter table retail_private.ad_reels add column long_video_id uuid;

create table retail_private.long_videos (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null references public.shops(id) on delete cascade,
  created_by uuid not null references auth.users(id),
  photo_asset_ids uuid[] not null check (cardinality(photo_asset_ids) between 1 and 20),
  line text not null check (length(line) between 3 and 300),
  voice text not null default 'female' check (voice in ('female','male')),
  length_seconds integer not null check (length_seconds between 60 and 900 and length_seconds % 60 = 0),
  options jsonb not null default '{}'::jsonb check (jsonb_typeof(options) = 'object' and length(options::text) <= 2000),
  status text not null default 'QUEUED'
    check (status in ('QUEUED','WRITING','READY','FAILED','APPROVED')),
  feedback text check (feedback is null or length(feedback) between 3 and 500),
  rewrites integer not null default 0 check (rewrites between 0 and 3),
  edited boolean not null default false,
  script jsonb check (script is null or (jsonb_typeof(script) = 'object' and length(script::text) <= 400000)),
  lease_token uuid,
  claimed_at timestamptz,
  reel_id uuid,
  error_code text check (error_code is null or error_code ~ '^[A-Z0-9_]{3,64}$'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (status <> 'APPROVED' or reel_id is not null)
);
create index long_videos_shop_recent on retail_private.long_videos(shop_id, created_at desc);
create index long_videos_queue on retail_private.long_videos(updated_at) where status = 'QUEUED';
create unique index long_videos_one_writing_per_shop on retail_private.long_videos(shop_id)
  where status in ('QUEUED','WRITING');
alter table retail_private.long_videos enable row level security;
revoke all on retail_private.long_videos from public, anon, authenticated, service_role;

-- The tick-box options the director understands. Unknown keys or values are refused.
create function retail_private.long_video_options_ok(p jsonb)
returns boolean
language plpgsql
immutable
set search_path to ''
as $fn$
declare
  k text;
begin
  if p is null or jsonb_typeof(p) <> 'object' or length(p::text) > 2000 then
    return false;
  end if;
  for k in select jsonb_object_keys(p) loop
    if k not in ('video_type','audience','mood','style','language','captions','music','notes') then
      return false;
    end if;
  end loop;
  if p ? 'video_type' and coalesce(p->>'video_type', '') not in
     ('product_showcase','offer_sale','shop_story','style_guide','festival_special','how_to_wear') then
    return false;
  end if;
  if p ? 'mood' and coalesce(p->>'mood', '') not in ('fun','premium','emotional','energetic','calm') then
    return false;
  end if;
  if p ? 'style' and coalesce(p->>'style', '') not in
     ('auto','festive_glow','luxury_editorial','bridal_cinematic','everyday_clean','bold_sale','street_trend','kids_playful') then
    return false;
  end if;
  if p ? 'language' and coalesce(p->>'language', '') not in ('english','hinglish') then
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
  return true;
end;
$fn$;
revoke all on function retail_private.long_video_options_ok(jsonb) from public, anon, authenticated, service_role;

-- Browser: ask the Creative Director for a script (free; 10 a day per shop,
-- 100 a day in all; one being written per shop at a time).
create function public.long_video_draft(p_shop uuid, p_photos uuid[], p_line text, p_voice text,
                                        p_seconds integer, p_options jsonb)
returns uuid
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v_id uuid;
  v_line text := btrim(regexp_replace(coalesce(p_line, ''), '[[:cntrl:]]+', ' ', 'g'));
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if p_seconds is null or p_seconds not between 60 and 900 or p_seconds % 60 <> 0 then
    raise exception 'choose 1 to 15 minutes' using errcode = '22023';
  end if;
  if length(v_line) not between 3 and 300 then
    raise exception 'describe your video in 3 to 300 characters' using errcode = '22023';
  end if;
  if coalesce(p_voice, '') not in ('female','male') then
    raise exception 'choose a female or male voice' using errcode = '22023';
  end if;
  if not retail_private.long_video_options_ok(coalesce(p_options, '{}'::jsonb)) then
    raise exception 'unknown video option' using errcode = '22023';
  end if;
  if p_photos is null or cardinality(p_photos) not between 1 and 20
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
$fn$;

-- Browser: this shop's recent long videos with their script and the
-- progress of the approved video (any active member).
create function public.long_videos(p_shop uuid, p_limit integer default 5)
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
     where v.shop_id = p_shop
     order by v.created_at desc
     limit greatest(1, least(coalesce(p_limit, 5), 20))) s), '[]'::jsonb);
end;
$fn$;

-- Browser: save the retailer's own wording. p_lines = [{part, line, say,
-- caption}] (0-based part and line). Spoken text 3-180 characters, caption
-- up to 34 (empty = taken from the spoken text by the worker).
create function public.long_video_edit(p_video uuid, p_lines jsonb)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
  e jsonb;
  s jsonb;
  v_say text;
  v_cap text;
  p integer;
  l integer;
begin
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or (select auth.uid()) is null
     or not retail_private.has_role(v.shop_id, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if v.status <> 'READY' or v.script is null then
    raise exception 'the script is not ready to edit' using errcode = '55000';
  end if;
  if p_lines is null or jsonb_typeof(p_lines) <> 'array' or jsonb_array_length(p_lines) not between 1 and 400 then
    raise exception 'nothing to save' using errcode = '22023';
  end if;
  s := v.script;
  for e in select * from jsonb_array_elements(p_lines) loop
    if jsonb_typeof(e) <> 'object' or jsonb_typeof(e->'part') <> 'number' or jsonb_typeof(e->'line') <> 'number' then
      raise exception 'line not found' using errcode = '22023';
    end if;
    p := (e->>'part')::integer;
    l := (e->>'line')::integer;
    if p < 0 or l < 0 or s #> array['parts', p::text, 'lines', l::text] is null then
      raise exception 'line not found' using errcode = '22023';
    end if;
    v_say := btrim(regexp_replace(coalesce(e->>'say', ''), '[[:cntrl:]]+', ' ', 'g'));
    v_cap := btrim(regexp_replace(coalesce(e->>'caption', ''), '[[:cntrl:]]+', ' ', 'g'));
    if length(v_say) not between 3 and 180 or length(v_cap) > 34 then
      raise exception 'each line needs 3 to 180 characters (caption up to 34)' using errcode = '22023';
    end if;
    s := jsonb_set(s, array['parts', p::text, 'lines', l::text, 'say'], to_jsonb(v_say));
    s := jsonb_set(s, array['parts', p::text, 'lines', l::text, 'caption'], to_jsonb(v_cap));
  end loop;
  if length(s::text) > 400000 then
    raise exception 'script too long' using errcode = '22023';
  end if;
  update retail_private.long_videos set script = s, edited = true, updated_at = now() where id = v.id;
  return jsonb_build_object('saved', jsonb_array_length(p_lines));
end;
$fn$;

-- Browser: ask the director to rewrite with the retailer's own words (3 times at most).
create function public.long_video_revise(p_video uuid, p_feedback text)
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
  if v.status not in ('READY','FAILED') or v.script is null then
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

-- Browser: the retailer approves the script. Only now is the video queued
-- (as an ad reel of this length) and its credits reserved.
create function public.long_video_approve(p_video uuid)
returns uuid
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
  v_reel uuid;
  v_parts integer;
  v_extra bigint := 0;
  op text;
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
  v_reel := public.ad_reel_request(v.shop_id, v.photo_asset_ids[1], v.line, v.voice);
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
$fn$;

-- Worker: QUEUED reels plus QUEUED scripts, so the 2-minute timer wakes the
-- worker for either.
create or replace function public.ad_reel_pending()
returns integer
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  return (select count(*)::integer from retail_private.ad_reels where status = 'QUEUED')
       + (select count(*)::integer from retail_private.long_videos where status = 'QUEUED');
end;
$fn$;

-- Worker: claim the oldest script to write. A script stuck in WRITING for
-- 40 minutes (worker lost) goes back to READY if it had an earlier script,
-- else FAILED; a retailer no longer OWNER/EDITOR is refused.
create function public.long_video_claim()
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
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
    'shop_name', left(coalesce(v_shop_name, ''), 80), 'photo_object_paths', to_jsonb(v_paths));
end;
$fn$;

-- Worker: save the written script (READY) or the failure. A failed rewrite
-- keeps the earlier script (READY, with the error code shown).
create function public.long_video_save(p_video uuid, p_lease uuid, p_script jsonb, p_error text default null)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or v.status <> 'WRITING' or p_lease is null or v.lease_token is distinct from p_lease then
    raise exception 'lease lost' using errcode = '55000';
  end if;
  if p_error is null then
    if p_script is null or jsonb_typeof(p_script) <> 'object' or jsonb_typeof(p_script->'parts') <> 'array'
       or jsonb_array_length(p_script->'parts') <> v.length_seconds / 30 or length(p_script::text) > 400000 then
      raise exception 'script does not fit the video length' using errcode = '22023';
    end if;
    update retail_private.long_videos
       set status = 'READY', script = p_script, edited = false, error_code = null, lease_token = null,
           updated_at = now()
     where id = v.id;
    return jsonb_build_object('status', 'READY');
  end if;
  if p_error !~ '^[A-Z0-9_]{3,64}$' then
    raise exception 'bad error code' using errcode = '22023';
  end if;
  update retail_private.long_videos
     set status = case when script is null then 'FAILED' else 'READY' end,
         error_code = p_error, lease_token = null, updated_at = now()
   where id = v.id
   returning * into v;
  return jsonb_build_object('status', v.status);
end;
$fn$;

-- Worker: the approved script (with the retailer's edits) and options of
-- the reel it is making, or null for an ordinary ad reel.
create function public.long_video_for_reel(p_request uuid, p_lease uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  v retail_private.long_videos;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.ad_reels where id = p_request;
  if not found or r.status <> 'RUNNING' or p_lease is null or r.lease_token is distinct from p_lease then
    raise exception 'lease lost' using errcode = '55000';
  end if;
  if r.long_video_id is null then
    return null;
  end if;
  select * into v from retail_private.long_videos
   where id = r.long_video_id and shop_id = r.shop_id and status = 'APPROVED' and reel_id = r.id;
  if not found then
    return null;
  end if;
  return jsonb_build_object('video_id', v.id, 'script', v.script, 'options', v.options, 'edited', v.edited);
end;
$fn$;

revoke all on function public.long_video_draft(uuid,uuid[],text,text,integer,jsonb) from public, anon, authenticated;
revoke all on function public.long_videos(uuid,integer) from public, anon, authenticated;
revoke all on function public.long_video_edit(uuid,jsonb) from public, anon, authenticated;
revoke all on function public.long_video_revise(uuid,text) from public, anon, authenticated;
revoke all on function public.long_video_approve(uuid) from public, anon, authenticated;
revoke all on function public.ad_reel_pending() from public, anon, authenticated;
revoke all on function public.long_video_claim() from public, anon, authenticated;
revoke all on function public.long_video_save(uuid,uuid,jsonb,text) from public, anon, authenticated;
revoke all on function public.long_video_for_reel(uuid,uuid) from public, anon, authenticated;
grant execute on function public.long_video_draft(uuid,uuid[],text,text,integer,jsonb) to authenticated;
grant execute on function public.long_videos(uuid,integer) to authenticated;
grant execute on function public.long_video_edit(uuid,jsonb) to authenticated;
grant execute on function public.long_video_revise(uuid,text) to authenticated;
grant execute on function public.long_video_approve(uuid) to authenticated;
grant execute on function public.ad_reel_pending() to service_role;
grant execute on function public.long_video_claim() to service_role;
grant execute on function public.long_video_save(uuid,uuid,jsonb,text) to service_role;
grant execute on function public.long_video_for_reel(uuid,uuid) to service_role;

commit;
