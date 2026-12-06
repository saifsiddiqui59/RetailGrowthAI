-- Ad reel lengths (owner 2026-12-06): 30 s, 1, 3, 5, 10 and 15 minutes, on
-- CPU. A longer reel is made as 30-second parts (one script, voice and render
-- per part) from up to 20 of the shop's own photos, joined into one video.
-- GPU is used only when the retailer ticks "Allow AI motion (GPU)".
--
-- Credits: "Improve your prompt" once; script, voice and render once per
-- 30-second part (same per-step rates as the 30 s reel, from
-- retail_private.credit_rates). Reserved up front, charged per finished step,
-- refunded on failure exactly like the 30 s reel.
--
-- Storage: the media bucket holds files up to 50 MB (free plan), so lengths
-- over 1 minute are accepted by the table but refused at request time until
-- long reels have their own storage (owner decision pending).
begin;

alter table retail_private.ad_reels
  add column length_seconds integer not null default 30
    check (length_seconds in (30, 60, 180, 300, 600, 900)),
  add column photo_asset_ids uuid[] not null default '{}'::uuid[]
    check (cardinality(photo_asset_ids) <= 19);

-- A long reel's script (all parts and its shot plan) is larger than 12 KB.
alter table retail_private.ad_reels drop constraint ad_reels_script_check;
alter table retail_private.ad_reels add constraint ad_reels_script_check
  check (script is null or (jsonb_typeof(script) = 'object' and length(script::text) <= 200000));

-- Lengths the request accepts today (<= 50 MB per file on the media bucket).
create function retail_private.ad_reel_live_max_seconds()
returns integer
language sql
immutable
set search_path to ''
as $fn$ select 60 $fn$;
revoke all on function retail_private.ad_reel_live_max_seconds() from public, anon, authenticated, service_role;

-- Top up a reservation made in this transaction by p_extra more units.
create function retail_private.ad_reel_extend(p_shop uuid, p_reel uuid, p_operation text, p_extra integer)
returns bigint
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v_price integer;
  v_cost bigint;
  v_period retail_private.credit_reservations.period_start%type;
begin
  if p_extra is null or p_extra not between 1 and 100 then
    raise exception 'Invalid credit top-up' using errcode = '22023';
  end if;
  select c.period_start into v_period from retail_private.credit_reservations c
   where c.shop_id = p_shop and c.operation = p_operation and c.job_id = p_reel and c.state = 'RESERVED'
   for update;
  if not found then
    return 0;  -- unmetered reel
  end if;
  select r.credits into v_price from retail_private.credit_rates r where r.operation = p_operation;
  if not found then
    raise exception 'Unknown credit operation' using errcode = '22023';
  end if;
  v_cost := v_price::bigint * p_extra;
  update retail_private.credit_wallets set balance = balance - v_cost
   where shop_id = p_shop and period_start = v_period and balance >= v_cost;
  if not found then
    raise exception 'CREDITS_EXHAUSTED' using errcode = 'RG002';
  end if;
  update retail_private.credit_reservations
     set quantity = quantity + p_extra, amount = amount + v_cost
   where shop_id = p_shop and operation = p_operation and job_id = p_reel;
  return v_cost;
end;
$fn$;
revoke all on function retail_private.ad_reel_extend(uuid,uuid,text,integer) from public, anon, authenticated, service_role;

-- Browser: queue an ad reel of a chosen length from 1 to 20 of the shop's
-- own uploaded photos. All ad reel checks and caps apply (one open per shop,
-- 5 per shop per day, 60 per day).
create function public.ad_reel_request_length(p_shop uuid, p_photos uuid[], p_line text,
                                              p_voice text default 'female', p_seconds integer default 30,
                                              p_motion boolean default false)
returns uuid
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v_reel uuid;
  v_parts integer;
  v_extra bigint := 0;
  op text;
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'ad reel not allowed' using errcode = '42501';
  end if;
  if p_seconds is null or p_seconds not in (30, 60, 180, 300, 600, 900) then
    raise exception 'choose a reel length' using errcode = '22023';
  end if;
  if p_seconds > retail_private.ad_reel_live_max_seconds() then
    raise exception 'reels longer than 1 minute are coming soon' using errcode = '22023';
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
  if coalesce(p_motion, false) then
    v_reel := public.ad_reel_request_motion(p_shop, p_photos[1], p_line, p_voice);
  else
    v_reel := public.ad_reel_request(p_shop, p_photos[1], p_line, p_voice);
  end if;
  v_parts := p_seconds / 30;
  if v_parts > 1 then
    foreach op in array array['campaign_copy','voiceover','feature4_cpu_render'] loop
      v_extra := v_extra + retail_private.ad_reel_extend(p_shop, v_reel, op, v_parts - 1);
    end loop;
  end if;
  update retail_private.ad_reels
     set length_seconds = p_seconds,
         photo_asset_ids = coalesce(p_photos[2:20], '{}'::uuid[]),
         credits_quoted = credits_quoted + v_extra::integer
   where id = v_reel;
  return v_reel;
end;
$fn$;

-- Worker: the claimed reel's length and its extra photos (in order).
create function public.ad_reel_parts(p_request uuid, p_lease uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  v_paths jsonb;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.ad_reels where id = p_request;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  select coalesce(jsonb_agg(a.object_path order by p.ord), '[]'::jsonb) into v_paths
    from unnest(r.photo_asset_ids) with ordinality as p(id, ord)
    join public.media_assets a on a.id = p.id and a.shop_id = r.shop_id and a.source = 'UPLOAD'
                              and a.mime_type in ('image/png','image/jpeg','image/webp')
                              and a.object_path like r.shop_id::text || '/uploads/%';
  return jsonb_build_object('length_seconds', r.length_seconds, 'parts', r.length_seconds / 30,
                            'photo_object_paths', v_paths);
end;
$fn$;

-- Worker progress: same as before, with room for a long reel's script.
create or replace function public.ad_reel_progress(p_request uuid, p_lease uuid, p_step text,
                                                   p_charge text[], p_script jsonb default null)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  op text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.ad_reels where id = p_request for update;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  if p_step is null or p_step not in ('SCRIPT','VOICE','MUSIC','RENDER') then
    raise exception 'unknown step' using errcode = '22023';
  end if;
  if p_script is not null and (jsonb_typeof(p_script) <> 'object' or length(p_script::text) > 200000) then
    raise exception 'script out of range' using errcode = '22023';
  end if;
  foreach op in array coalesce(p_charge, array[]::text[]) loop
    if op not in (select s.operation from retail_private.ad_reel_steps() s) then
      raise exception 'unknown credit step' using errcode = '22023';
    end if;
    if exists (select 1 from retail_private.credit_reservations c
               where c.shop_id = r.shop_id and c.operation = op and c.job_id = r.id and c.state = 'RESERVED') then
      perform retail_private.credit_finish(r.shop_id, op, r.id, true);
    end if;
  end loop;
  update retail_private.ad_reels
     set step = p_step, script = coalesce(p_script, script)
   where id = r.id;
  return jsonb_build_object('step', p_step);
end;
$fn$;

revoke all on function public.ad_reel_request_length(uuid,uuid[],text,text,integer,boolean) from public, anon;
revoke all on function public.ad_reel_parts(uuid,uuid) from public, anon, authenticated;
grant execute on function public.ad_reel_request_length(uuid,uuid[],text,text,integer,boolean) to authenticated;
grant execute on function public.ad_reel_parts(uuid,uuid) to service_role;

commit;
