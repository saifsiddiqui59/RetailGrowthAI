-- Automatic quota refund when a campaign or render job FAILS for a system
-- reason. A Trial shop has 2 campaigns + 2 renders per period; before this a
-- system failure (AI provider denied, worker crash, retries exhausted) still
-- used the slot, so the retailer hit QUOTA_EXCEEDED on retry.
--
-- * One decision per job: retail_private.quota_refunds has PK (operation,job_id),
--   so a job is refunded at most once (idempotent) and every decision is audited.
-- * Refund = delete that job's shop_usage_reservations row (the same thing the
--   walk-through's manual refund did). Reservations are created only on job
--   INSERT, so a refunded job can never re-reserve.
-- * User-caused codes (ACCESS_REVOKED: member removed or media rights revoked)
--   are NOT refunded. Automatic refunds are capped per shop/operation/period so
--   a crafted failure loop cannot turn into unlimited free AI or render work.
-- * A refunded FAILED job cannot restart without a slot.
-- * retail_quota_refund_failed_job: service-role-only operator refund of a
--   FAILED job (same audit row, same idempotency, no cap).
-- No credit, AI, render, GPU, WineShopPOS or client-facing grant changes.
begin;

create table retail_private.quota_refund_user_error_codes (
  code text primary key check (code ~ '^[A-Z][A-Z0-9_]{2,79}$'),
  note text not null
);
insert into retail_private.quota_refund_user_error_codes(code,note) values
  ('ACCESS_REVOKED','Shop member removed or media rights revoked by the retailer');

create table retail_private.quota_refunds (
  operation text not null check (operation in ('campaign','render')),
  job_id uuid not null,
  shop_id uuid not null references public.shops(id) on delete cascade,
  source_table text not null
    check (source_table in ('campaigns','render_jobs','feature4_cpu_render_jobs')),
  error_code text,
  period_start timestamptz,
  outcome text not null
    check (outcome in ('REFUNDED','NO_RESERVATION','USER_ERROR','CAP_REACHED')),
  decided_by text not null check (decided_by in ('auto','operator','backfill')),
  decided_at timestamptz not null default now(),
  primary key (operation,job_id)
);
create index quota_refunds_shop_period
  on retail_private.quota_refunds(shop_id,operation,period_start);
alter table retail_private.quota_refunds enable row level security;
alter table retail_private.quota_refund_user_error_codes enable row level security;
revoke all on retail_private.quota_refunds from public,anon,authenticated,service_role;
revoke all on retail_private.quota_refund_user_error_codes from public,anon,authenticated,service_role;
grant select on retail_private.quota_refunds to service_role;
grant select on retail_private.quota_refund_user_error_codes to service_role;

-- Core decision. Caller must already hold the job row (UPDATE or FOR UPDATE).
create function retail_private.quota_refund_decide(
  p_table text,p_job uuid,p_shop uuid,p_code text,p_by text
) returns text language plpgsql volatile security definer set search_path=''
as $f$
declare
  kind text;
  sub public.shop_subscriptions%rowtype;
  res public.shop_usage_reservations%rowtype;
  verdict text;
  done text;
  refunded integer;
  cap constant integer := 3;
begin
  kind := case p_table when 'campaigns' then 'campaign'
    when 'render_jobs' then 'render' when 'feature4_cpu_render_jobs' then 'render' end;
  if kind is null or p_job is null or p_shop is null
     or p_by not in ('auto','operator','backfill') then
    raise exception 'Invalid quota refund request' using errcode='22023';
  end if;
  -- Same lock order as reserve_subscription_unit / F4 submit: serializes the
  -- cap count against concurrent reservations and refunds for this shop.
  select * into sub from public.shop_subscriptions where shop_id=p_shop for update;
  select outcome into done from retail_private.quota_refunds
    where operation=kind and job_id=p_job for update;
  if done='REFUNDED' or (done is not null and p_by<>'operator') then
    return coalesce(done,'REFUNDED'); -- idempotent: one decision per job
  end if;
  select * into res from public.shop_usage_reservations
    where shop_id=p_shop and operation=kind and job_id=p_job;
  if not found then
    verdict := 'NO_RESERVATION';
  elsif p_by<>'operator' and exists(
      select 1 from retail_private.quota_refund_user_error_codes c where c.code=p_code) then
    verdict := 'USER_ERROR';
  else
    if p_by<>'operator' then
      select pg_catalog.count(*) into refunded from retail_private.quota_refunds q
        where q.shop_id=p_shop and q.operation=kind and q.outcome='REFUNDED'
          and q.decided_by<>'operator' and q.period_start=res.period_start;
    end if;
    if p_by<>'operator' and refunded>=cap then
      verdict := 'CAP_REACHED';
    else
      delete from public.shop_usage_reservations
        where shop_id=p_shop and operation=kind and job_id=p_job;
      verdict := 'REFUNDED';
    end if;
  end if;
  insert into retail_private.quota_refunds
    (operation,job_id,shop_id,source_table,error_code,period_start,outcome,decided_by)
  values (kind,p_job,p_shop,p_table,left(p_code,80),res.period_start,verdict,p_by)
  on conflict (operation,job_id) do update set
    error_code=excluded.error_code,period_start=excluded.period_start,
    outcome=excluded.outcome,decided_by=excluded.decided_by,decided_at=now();
  return verdict;
end $f$;
revoke all on function retail_private.quota_refund_decide(text,uuid,uuid,text,text)
  from public,anon,authenticated,service_role;

-- Trigger: job just became FAILED -> decide; refunded FAILED job restarting -> refuse.
create function retail_private.quota_refund_on_failure()
returns trigger language plpgsql security definer set search_path=''
as $f$
declare kind text; code text;
begin
  if tg_table_schema<>'public'
     or tg_table_name not in ('campaigns','render_jobs','feature4_cpu_render_jobs') then
    raise exception 'Invalid quota refund hook';
  end if;
  kind := case tg_table_name when 'campaigns' then 'campaign' else 'render' end;
  if old.status='FAILED' and new.status is distinct from 'FAILED' then
    if exists(select 1 from retail_private.quota_refunds q
              where q.operation=kind and q.job_id=new.id and q.outcome='REFUNDED') then
      raise exception 'Quota-refunded job cannot restart' using errcode='23505';
    end if;
    return new;
  end if;
  if new.status='FAILED' and old.status is distinct from 'FAILED' then
    code := case tg_table_name when 'campaigns'
      then pg_catalog.to_jsonb(new)->>'planning_error_code'
      else pg_catalog.to_jsonb(new)->>'error_code' end;
    perform retail_private.quota_refund_decide(tg_table_name,new.id,new.shop_id,code,'auto');
  end if;
  return new;
end $f$;
revoke all on function retail_private.quota_refund_on_failure()
  from public,anon,authenticated,service_role;

create trigger quota_refund_campaign after update of status on public.campaigns
  for each row execute function retail_private.quota_refund_on_failure();
create trigger quota_refund_render after update of status on public.render_jobs
  for each row execute function retail_private.quota_refund_on_failure();
create trigger quota_refund_cpu_render after update of status on public.feature4_cpu_render_jobs
  for each row execute function retail_private.quota_refund_on_failure();

-- Operator refund of a FAILED job (replaces the walk-through's raw DELETE).
create function public.retail_quota_refund_failed_job(p_operation text,p_job_id uuid)
returns jsonb language plpgsql volatile security definer set search_path=''
as $f$
declare tbl text; shop uuid; st text; verdict text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'Service role required' using errcode='42501';
  end if;
  if p_operation='campaign' then
    select 'campaigns',c.shop_id,c.status into tbl,shop,st
      from public.campaigns c where c.id=p_job_id for update;
  elsif p_operation='render' then
    select 'feature4_cpu_render_jobs',j.shop_id,j.status into tbl,shop,st
      from public.feature4_cpu_render_jobs j where j.id=p_job_id for update;
    if tbl is null then
      select 'render_jobs',j.shop_id,j.status into tbl,shop,st
        from public.render_jobs j where j.id=p_job_id for update;
    end if;
  else
    raise exception 'Invalid operation' using errcode='22023';
  end if;
  if tbl is null or st<>'FAILED' then
    raise exception 'Only a FAILED job can be refunded' using errcode='22023';
  end if;
  verdict := retail_private.quota_refund_decide(tbl,p_job_id,shop,null,'operator');
  return pg_catalog.jsonb_build_object('operation',p_operation,'job_id',p_job_id,
    'shop_id',shop,'outcome',verdict);
end $f$;
revoke all on function public.retail_quota_refund_failed_job(text,uuid)
  from public,anon,authenticated;
grant execute on function public.retail_quota_refund_failed_job(text,uuid) to service_role;

-- Backfill: system failures that happened before this release still holding a slot.
do $backfill$
declare r record;
begin
  for r in
    select 'campaigns' t,c.id,c.shop_id,c.planning_error_code code,c.created_at
      from public.campaigns c where c.status='FAILED'
    union all
    select 'render_jobs',j.id,j.shop_id,j.error_code,j.created_at
      from public.render_jobs j where j.status='FAILED'
    union all
    select 'feature4_cpu_render_jobs',j.id,j.shop_id,j.error_code,j.created_at
      from public.feature4_cpu_render_jobs j where j.status='FAILED'
    order by 5
  loop
    perform retail_private.quota_refund_decide(r.t,r.id,r.shop_id,r.code,'backfill');
  end loop;
end $backfill$;

commit;
