-- Long video tab, "Cartoon story" type (owner 2026-12-08): the Creative
-- Director story mode writes a Hindi 2D cartoon (scenes of dialogue beats)
-- that the retailer reads, edits or sends back before anything is made; the
-- approved story is rendered on CPU (cairo puppets, Kokoro voices) and ends
-- on the shop's own photo. No GPU anywhere.
--
-- Changes only two functions of the long_video stage:
--   * options: video type 'cartoon_story', its cast (fixed character
--     library) and language 'hindi' (cartoon stories only);
--   * save: a story script has one part per scene (1 to 16), not one per
--     30 seconds.
-- Approval, credits, caps, edits and rewrites are unchanged.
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
    if k not in ('video_type','audience','mood','style','language','captions','music','notes','cast') then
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

-- Worker: save the written script (READY) or the failure. A product video
-- has one part per 30 seconds; a cartoon story one part per scene (1-16).
create or replace function public.long_video_save(p_video uuid, p_lease uuid, p_script jsonb, p_error text default null)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
  v_story boolean;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or v.status <> 'WRITING' or p_lease is null or v.lease_token is distinct from p_lease then
    raise exception 'lease lost' using errcode = '55000';
  end if;
  if p_error is null then
    v_story := coalesce(v.options->>'video_type', '') = 'cartoon_story';
    if p_script is null or jsonb_typeof(p_script) <> 'object' or jsonb_typeof(p_script->'parts') <> 'array'
       or length(p_script::text) > 400000
       or (coalesce(p_script->>'kind', '') = 'story') <> v_story
       or (not v_story and jsonb_array_length(p_script->'parts') <> v.length_seconds / 30)
       or (v_story and jsonb_array_length(p_script->'parts') not between 1 and 16) then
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
revoke all on function public.long_video_save(uuid,uuid,jsonb,text) from public, anon, authenticated;
grant execute on function public.long_video_save(uuid,uuid,jsonb,text) to service_role;

commit;
