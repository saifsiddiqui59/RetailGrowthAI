-- GPU "AI motion" shots inside the 30 s ad reel (owner 2026-12-06: the
-- script writer plans every second of the reel as photo moves and poster
-- cards on CPU, and only moments that truly need real animation as AI motion
-- on the GPU (Wan)). The retailer ticks "Allow AI motion (GPU)"; the reel
-- maker's plan then decides. When the plan has a motion shot, the worker
-- queues it as a Feature 5 premium motion request with the plan's motion
-- prompt (that queue's caps apply: one open per shop, 3 per shop per day,
-- USD 6 and 20 GPU runs per month), waits a bounded time for the clip, and
-- otherwise shows that moment as a photo move.
--
-- Credits: premium_motion_second x 2 (one ~2 s clip) are reserved with the
-- reel, charged only when the clip is used, refunded otherwise (also when the
-- reel fails or its worker is lost, via ad_reel_refund_open).
begin;

alter table retail_private.ad_reels
  add column motion_request_id uuid references retail_private.feature5_gpu_reels(id) on delete set null,
  add column motion_allowed boolean not null default false;

-- Refund every still-reserved step of a reel, the motion shot included.
create or replace function retail_private.ad_reel_refund_open(p_shop uuid, p_request uuid)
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
               and (c.operation in (select s.operation from retail_private.ad_reel_steps() s)
                    or c.operation = 'premium_motion_second')
  loop
    perform retail_private.credit_finish(p_shop, op, p_request, false);
  end loop;
end;
$fn$;
revoke all on function retail_private.ad_reel_refund_open(uuid,uuid) from public, anon, authenticated, service_role;

-- Browser: the extra price of the AI motion shot for this shop.
create function public.ad_reel_motion_quote(p_shop uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'ad reel not allowed' using errcode = '42501';
  end if;
  return jsonb_build_object('seconds', 2,
    'credits', (select r.credits * 2 from retail_private.credit_rates r where r.operation = 'premium_motion_second'));
end;
$fn$;

-- Browser: queue an ad reel that may use an AI motion shot where its plan
-- needs one. The ad reel checks apply; the GPU queue's caps apply when the
-- worker queues the shot (a refused shot becomes a photo move, refunded).
create function public.ad_reel_request_motion(p_shop uuid, p_source_asset uuid, p_line text,
                                              p_voice text default 'female')
returns uuid
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v_reel uuid;
  v_cost bigint;
begin
  v_reel := public.ad_reel_request(p_shop, p_source_asset, p_line, p_voice);
  if (select r.metered from retail_private.ad_reels r where r.id = v_reel) then
    v_cost := retail_private.credit_reserve(p_shop, (select auth.uid()), 'premium_motion_second', v_reel, 2);
    update retail_private.ad_reels
       set credits_quoted = credits_quoted + coalesce(v_cost, 0)::integer
     where id = v_reel;
  end if;
  update retail_private.ad_reels set motion_allowed = true where id = v_reel;
  return v_reel;
end;
$fn$;

-- Worker (service role): the linked motion request of a running reel.
create function public.ad_reel_motion(p_request uuid, p_lease uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  m retail_private.feature5_gpu_reels;
  v_path text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.ad_reels where id = p_request;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  if r.motion_request_id is null then
    return jsonb_build_object('motion', false, 'allowed', r.motion_allowed);
  end if;
  select * into m from retail_private.feature5_gpu_reels where id = r.motion_request_id and shop_id = r.shop_id;
  if not found then
    return jsonb_build_object('motion', true, 'status', 'FAILED');
  end if;
  if m.status = 'SUCCEEDED' then
    select a.object_path into v_path from public.media_assets a
     where a.id = m.output_asset_id and a.shop_id = r.shop_id and a.mime_type = 'video/mp4';
  end if;
  return jsonb_build_object('motion', true, 'allowed', true, 'status', m.status, 'object_path', v_path);
end;
$fn$;

-- Worker: queue the plan's motion shot on the GPU queue (same source photo,
-- the plan's motion prompt). The premium motion caps apply; when they refuse,
-- nothing is queued and the caller shows that moment as a photo move.
create function public.ad_reel_motion_start(p_request uuid, p_lease uuid, p_prompt text)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  v_prompt text := btrim(regexp_replace(coalesce(p_prompt, ''), '[[:cntrl:]]+', ' ', 'g'));
  v_motion uuid;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.ad_reels where id = p_request for update;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  if not r.motion_allowed then
    return jsonb_build_object('started', false, 'reason', 'NOT_ALLOWED');
  end if;
  if r.motion_request_id is not null then
    return jsonb_build_object('started', true, 'reason', 'ALREADY');
  end if;
  if length(v_prompt) not between 3 and 300 then
    raise exception 'motion prompt out of range' using errcode = '22023';
  end if;
  if exists (select 1 from retail_private.feature5_gpu_reels f
             where f.shop_id = r.shop_id and f.status in ('QUEUED','RUNNING')) then
    return jsonb_build_object('started', false, 'reason', 'GPU_BUSY');
  end if;
  if (select count(*) from retail_private.feature5_gpu_reels f
      where f.shop_id = r.shop_id and f.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 3 then
    return jsonb_build_object('started', false, 'reason', 'GPU_DAILY_LIMIT');
  end if;
  insert into retail_private.feature5_gpu_reels(shop_id, created_by, source_asset_id, prompt)
  values (r.shop_id, r.created_by, r.source_asset_id, v_prompt)
  returning id into v_motion;
  update retail_private.ad_reels set motion_request_id = v_motion where id = r.id;
  return jsonb_build_object('started', true);
end;
$fn$;

-- Worker: charge the motion shot's credits if the clip was used, else refund.
create function public.ad_reel_motion_settle(p_request uuid, p_lease uuid, p_used boolean)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.ad_reels where id = p_request for update;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  if exists (select 1 from retail_private.credit_reservations c
             where c.shop_id = r.shop_id and c.operation = 'premium_motion_second'
               and c.job_id = r.id and c.state = 'RESERVED') then
    perform retail_private.credit_finish(r.shop_id, 'premium_motion_second', r.id, coalesce(p_used, false));
  end if;
  return jsonb_build_object('motion_charged', coalesce(p_used, false));
end;
$fn$;

revoke all on function public.ad_reel_motion_quote(uuid) from public, anon;
revoke all on function public.ad_reel_request_motion(uuid,uuid,text,text) from public, anon;
revoke all on function public.ad_reel_motion(uuid,uuid) from public, anon, authenticated;
revoke all on function public.ad_reel_motion_settle(uuid,uuid,boolean) from public, anon, authenticated;
revoke all on function public.ad_reel_motion_start(uuid,uuid,text) from public, anon, authenticated;
grant execute on function public.ad_reel_motion_quote(uuid) to authenticated;
grant execute on function public.ad_reel_request_motion(uuid,uuid,text,text) to authenticated;
grant execute on function public.ad_reel_motion(uuid,uuid) to service_role;
grant execute on function public.ad_reel_motion_settle(uuid,uuid,boolean) to service_role;
grant execute on function public.ad_reel_motion_start(uuid,uuid,text) to service_role;

commit;
