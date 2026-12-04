-- One-click "Make my ad reel" (owner decision 2026-12-04): the retailer picks
-- one uploaded cloth photo and writes one line; the app enhances the prompt,
-- writes the script, voices it, adds captions and music and renders a ~30 s
-- vertical reel on CPU.
--
-- The browser only queues and lists requests. A protected GitHub workflow
-- (retail-dev-ad-reel.yml) claims one with the service role, runs every step
-- on a CPU runner and registers the MP4 as <shop>/renders/<request>.mp4,
-- which the existing private-media gateway serves to current members only.
--
-- Credits: when the shop is on the credit pilot, every step is reserved up
-- front at the current retail_private.credit_rates (so the retailer sees and
-- pays the full price before anything runs), charged when that step succeeds
-- and refunded when the reel fails before it. Caps: one open reel per shop,
-- 5 per shop per UTC day, 60 per UTC day in total.
begin;

create table retail_private.ad_reels (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null references public.shops(id) on delete cascade,
  created_by uuid not null references auth.users(id),
  source_asset_id uuid not null,
  line text not null check (length(line) between 3 and 300),
  voice text not null default 'female' check (voice in ('female','male')),
  status text not null default 'QUEUED'
    check (status in ('QUEUED','RUNNING','SUCCEEDED','FAILED')),
  step text not null default 'QUEUED'
    check (step in ('QUEUED','SCRIPT','VOICE','MUSIC','RENDER','DONE')),
  credits_quoted integer not null default 0 check (credits_quoted between 0 and 100000),
  metered boolean not null default false,
  script jsonb check (script is null or (jsonb_typeof(script) = 'object' and length(script::text) <= 12000)),
  lease_token uuid,
  claimed_at timestamptz,
  finished_at timestamptz,
  cost_inr numeric(8,2) check (cost_inr is null or cost_inr between 0 and 500),
  output_asset_id uuid,
  error_code text check (error_code is null or error_code ~ '^[A-Z0-9_]{3,64}$'),
  created_at timestamptz not null default now(),
  foreign key (shop_id, source_asset_id) references public.media_assets(shop_id, id) on delete cascade,
  foreign key (shop_id, output_asset_id) references public.media_assets(shop_id, id) on delete set null (output_asset_id),
  check ((status = 'QUEUED') = (claimed_at is null)),
  check ((status in ('SUCCEEDED','FAILED')) = (finished_at is not null)),
  check (status = 'SUCCEEDED' or output_asset_id is null)
);
create index ad_reels_shop_recent on retail_private.ad_reels(shop_id, created_at desc);
create index ad_reels_queue on retail_private.ad_reels(created_at) where status = 'QUEUED';
create unique index ad_reels_one_open_per_shop on retail_private.ad_reels(shop_id)
  where status in ('QUEUED','RUNNING');
alter table retail_private.ad_reels enable row level security;
revoke all on retail_private.ad_reels from public, anon, authenticated, service_role;

-- The fixed step -> credit operation map. Rates themselves stay in
-- retail_private.credit_rates (Super Admin can change them there).
create function retail_private.ad_reel_steps()
returns table(step text, operation text, label text)
language sql
immutable
set search_path to ''
as $fn$
  values ('SCRIPT','prompt','Improve your prompt'),
         ('SCRIPT','campaign_copy','Write the script and shot list'),
         ('VOICE','voiceover','Voice the script'),
         ('RENDER','feature4_cpu_render','Captions, music and video render')
$fn$;
revoke all on function retail_private.ad_reel_steps() from public, anon, authenticated, service_role;

-- Refund every step of a reel that is still only reserved.
create function retail_private.ad_reel_refund_open(p_shop uuid, p_request uuid)
returns void
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare op text;
begin
  for op in select c.operation from retail_private.credit_reservations c
             where c.shop_id = p_shop and c.job_id = p_request and c.state = 'RESERVED'
               and c.operation in (select s.operation from retail_private.ad_reel_steps() s)
  loop
    perform retail_private.credit_finish(p_shop, op, p_request, false);
  end loop;
end;
$fn$;
revoke all on function retail_private.ad_reel_refund_open(uuid,uuid) from public, anon, authenticated, service_role;

-- Browser: the price of one ad reel for this shop, step by step.
create function public.ad_reel_quote(p_shop uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
declare
  v_enabled boolean;
  v_balance bigint;
  v_steps jsonb;
  v_total integer;
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'ad reel not allowed' using errcode = '42501';
  end if;
  select coalesce(c.enabled, false) into v_enabled from retail_private.credit_controls c where c.shop_id = p_shop;
  v_enabled := coalesce(v_enabled, false);
  select w.balance into v_balance from retail_private.credit_wallets w
    join public.shop_subscriptions s on s.shop_id = w.shop_id and s.period_start = w.period_start
   where w.shop_id = p_shop;
  select jsonb_agg(jsonb_build_object('step', st.step, 'operation', st.operation, 'label', st.label,
                                      'credits', r.credits) order by ord),
         sum(r.credits)::integer
    into v_steps, v_total
    from retail_private.ad_reel_steps() with ordinality as st(step, operation, label, ord)
    join retail_private.credit_rates r on r.operation = st.operation;
  return jsonb_build_object('metered', v_enabled, 'steps', v_steps, 'total', v_total,
                            'balance', case when v_enabled then v_balance end);
end;
$fn$;

-- Browser: queue one ad reel from an uploaded photo in the caller's shop.
-- Reserves every step's credits up front (CREDITS_EXHAUSTED aborts it all).
create function public.ad_reel_request(p_shop uuid, p_source_asset uuid, p_line text, p_voice text default 'female')
returns uuid
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v_id uuid;
  v_line text := btrim(regexp_replace(coalesce(p_line, ''), '[[:cntrl:]]+', ' ', 'g'));
  v_enabled boolean;
  v_total bigint := 0;
  v_cost bigint;
  st record;
begin
  if (select auth.uid()) is null or p_shop is null or p_source_asset is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'ad reel not allowed' using errcode = '42501';
  end if;
  if length(v_line) not between 3 and 300 then
    raise exception 'describe your ad in 3 to 300 characters' using errcode = '22023';
  end if;
  if coalesce(p_voice, '') not in ('female','male') then
    raise exception 'choose a female or male voice' using errcode = '22023';
  end if;
  if not exists (select 1 from public.media_assets a
                 where a.id = p_source_asset and a.shop_id = p_shop and a.source = 'UPLOAD'
                   and a.mime_type in ('image/png','image/jpeg','image/webp')
                   and a.object_path like p_shop::text || '/uploads/%') then
    raise exception 'choose one of your uploaded photos' using errcode = '22023';
  end if;
  if exists (select 1 from retail_private.ad_reels r
             where r.shop_id = p_shop and r.status in ('QUEUED','RUNNING')) then
    raise exception 'an ad reel is already being made' using errcode = 'RG061';
  end if;
  if (select count(*) from retail_private.ad_reels r
      where r.shop_id = p_shop and r.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 5 then
    raise exception 'daily ad reel limit reached' using errcode = 'RG062';
  end if;
  perform pg_advisory_xact_lock(hashtext('retailgrowth.ad_reel_request'));
  if (select count(*) from retail_private.ad_reels r
      where r.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 60 then
    raise exception 'ad reels are busy today, try tomorrow' using errcode = 'RG063';
  end if;
  insert into retail_private.ad_reels(shop_id, created_by, source_asset_id, line, voice)
  values (p_shop, (select auth.uid()), p_source_asset, v_line, p_voice)
  returning id into v_id;
  select coalesce(c.enabled, false) into v_enabled from retail_private.credit_controls c where c.shop_id = p_shop;
  if coalesce(v_enabled, false) then
    for st in select s.operation from retail_private.ad_reel_steps() s loop
      v_cost := retail_private.credit_reserve(p_shop, (select auth.uid()), st.operation, v_id, 1);
      v_total := v_total + coalesce(v_cost, 0);
    end loop;
    update retail_private.ad_reels set metered = true, credits_quoted = v_total where id = v_id;
  end if;
  return v_id;
end;
$fn$;

-- Browser: this shop's recent ad reels (any active member).
create function public.ad_reels(p_shop uuid, p_limit integer default 10)
returns table(id uuid, status text, step text, line text, voice text, source_asset_id uuid,
              output_asset_id uuid, script jsonb, credits_quoted integer, credits_charged integer,
              error_code text, created_at timestamptz, claimed_at timestamptz, finished_at timestamptz,
              queue_position integer)
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR','VIEWER']) then
    raise exception 'ad reel not allowed' using errcode = '42501';
  end if;
  return query
    select r.id, r.status, r.step, r.line, r.voice, r.source_asset_id, r.output_asset_id, r.script,
           r.credits_quoted,
           (select coalesce(sum(c.amount), 0)::integer from retail_private.credit_reservations c
             where c.shop_id = r.shop_id and c.job_id = r.id and c.state = 'CHARGED'
               and c.operation in (select s.operation from retail_private.ad_reel_steps() s)),
           r.error_code, r.created_at, r.claimed_at, r.finished_at,
           case when r.status = 'QUEUED' then
             (select count(*)::integer from retail_private.ad_reels q
              where q.status = 'QUEUED' and q.created_at <= r.created_at) end
    from retail_private.ad_reels r
    where r.shop_id = p_shop
    order by r.created_at desc
    limit least(greatest(coalesce(p_limit, 10), 1), 20);
end;
$fn$;

-- Worker (service role): how many requests wait. Cheap poll.
create function public.ad_reel_pending()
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
  return (select count(*)::integer from retail_private.ad_reels where status = 'QUEUED');
end;
$fn$;

-- Worker: claim the oldest request. Stale RUNNING rows (worker died) fail
-- first and get their open credits back, so a shop is never stuck.
create function public.ad_reel_claim()
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  a public.media_assets;
  v_shop_name text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  for r in select * from retail_private.ad_reels
            where status = 'RUNNING' and claimed_at < now() - interval '75 minutes' for update loop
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
  select * into a from public.media_assets
   where id = r.source_asset_id and shop_id = r.shop_id and source = 'UPLOAD'
     and mime_type in ('image/png','image/jpeg','image/webp');
  if not found or not exists (select 1 from public.shop_memberships m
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
    'source_object_path', a.object_path, 'source_mime_type', a.mime_type,
    'output_object_path', r.shop_id::text || '/renders/' || r.id::text || '.mp4');
end;
$fn$;

-- Worker: a step finished. Charges exactly the listed steps' credits and
-- moves the visible progress on. The script is shown to the retailer.
create function public.ad_reel_progress(p_request uuid, p_lease uuid, p_step text,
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
  if p_script is not null and (jsonb_typeof(p_script) <> 'object' or length(p_script::text) > 12000) then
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

-- Worker: finish a claimed request. Success registers the uploaded MP4 as a
-- GENERATED media asset of the same shop at the one fixed path and charges
-- any step still reserved; failure refunds every step not yet charged.
create function public.ad_reel_finish(p_request uuid, p_lease uuid, p_ok boolean,
                                      p_cost_inr numeric, p_error_code text)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  v_path text;
  v_asset uuid;
  op text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.ad_reels where id = p_request for update;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  if p_cost_inr is null or p_cost_inr < 0 or p_cost_inr > 500 then
    raise exception 'cost out of range' using errcode = '22023';
  end if;
  if p_ok then
    v_path := r.shop_id::text || '/renders/' || r.id::text || '.mp4';
    if not exists (select 1 from storage.objects o where o.bucket_id = 'retailgrowth-media' and o.name = v_path) then
      raise exception 'reel output not uploaded' using errcode = '55000';
    end if;
    insert into public.media_assets(shop_id, created_by, storage_bucket, object_path, mime_type, source,
                                    license_name, attribution)
    values (r.shop_id, r.created_by, 'retailgrowth-media', v_path, 'video/mp4', 'GENERATED',
            'Made for this shop from its own photo', 'Ad reel: AI script, AI voice (non-commercial pilot model), generated music')
    returning id into v_asset;
    for op in select c.operation from retail_private.credit_reservations c
               where c.shop_id = r.shop_id and c.job_id = r.id and c.state = 'RESERVED'
                 and c.operation in (select s.operation from retail_private.ad_reel_steps() s) loop
      perform retail_private.credit_finish(r.shop_id, op, r.id, true);
    end loop;
    update retail_private.ad_reels
       set status = 'SUCCEEDED', step = 'DONE', finished_at = now(), output_asset_id = v_asset,
           cost_inr = p_cost_inr, lease_token = null, error_code = null
     where id = r.id;
    return jsonb_build_object('status', 'SUCCEEDED', 'output_asset_id', v_asset);
  end if;
  if p_error_code is null or p_error_code !~ '^[A-Z0-9_]{3,64}$' then
    raise exception 'error code required' using errcode = '22023';
  end if;
  perform retail_private.ad_reel_refund_open(r.shop_id, r.id);
  update retail_private.ad_reels
     set status = 'FAILED', finished_at = now(), cost_inr = p_cost_inr,
         lease_token = null, error_code = p_error_code
   where id = r.id;
  return jsonb_build_object('status', 'FAILED');
end;
$fn$;

-- Owner report (service role): cost and outcome of recent ad reels.
create function public.ad_reel_report(p_limit integer default 20)
returns table(id uuid, shop_id uuid, status text, step text, error_code text, credits_quoted integer,
              cost_inr numeric, created_at timestamptz, claimed_at timestamptz, finished_at timestamptz)
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  return query
    select r.id, r.shop_id, r.status, r.step, r.error_code, r.credits_quoted, r.cost_inr,
           r.created_at, r.claimed_at, r.finished_at
    from retail_private.ad_reels r
    order by r.created_at desc
    limit least(greatest(coalesce(p_limit, 20), 1), 100);
end;
$fn$;

revoke all on function public.ad_reel_quote(uuid) from public, anon;
revoke all on function public.ad_reel_request(uuid,uuid,text,text) from public, anon;
revoke all on function public.ad_reels(uuid,integer) from public, anon;
revoke all on function public.ad_reel_pending() from public, anon, authenticated;
revoke all on function public.ad_reel_claim() from public, anon, authenticated;
revoke all on function public.ad_reel_progress(uuid,uuid,text,text[],jsonb) from public, anon, authenticated;
revoke all on function public.ad_reel_finish(uuid,uuid,boolean,numeric,text) from public, anon, authenticated;
revoke all on function public.ad_reel_report(integer) from public, anon, authenticated;
grant execute on function public.ad_reel_quote(uuid) to authenticated;
grant execute on function public.ad_reel_request(uuid,uuid,text,text) to authenticated;
grant execute on function public.ad_reels(uuid,integer) to authenticated;
grant execute on function public.ad_reel_pending() to service_role;
grant execute on function public.ad_reel_claim() to service_role;
grant execute on function public.ad_reel_progress(uuid,uuid,text,text[],jsonb) to service_role;
grant execute on function public.ad_reel_finish(uuid,uuid,boolean,numeric,text) to service_role;
grant execute on function public.ad_reel_report(integer) to service_role;

commit;
