-- Feature 1 additive AI credit pilot; SOURCE CANDIDATE, DEFAULT OFF.
-- Only disposable SQL tests may load this until separate protected release review.
-- Adapted atomic reservation/refund patterns from Ledger Fortress:
-- https://github.com/babysea-community/ledger-fortress/blob/ea9bacdc741e53b4298ec9d8d130209429535865/migrations/001_credits.sql
-- Copyright 2026 BabySea, Inc.; Apache-2.0. Modified for shop/period and terminal fencing.
-- See docs/feature1/credit-engine/LICENSE for upstream license.
begin;

create table retail_private.credit_controls (
  shop_id uuid primary key references public.shop_subscriptions(shop_id) on delete cascade,
  enabled boolean not null default false
);
create table retail_private.credit_plan_allowances (
  plan_code text primary key check(plan_code in ('TRIAL','STARTER','GROWTH','BUSINESS')),
  allowance integer not null check(allowance between 1 and 1000000)
);
insert into retail_private.credit_plan_allowances values
 ('TRIAL',100),('STARTER',500),('GROWTH',2000),('BUSINESS',7000);
create table retail_private.credit_rates (
  operation text primary key,
  credits integer not null check(credits between 1 and 100000)
);
-- Candidate internal rates, not commercial prices. Motion unit = one second.
insert into retail_private.credit_rates values
 ('campaign',10),('render',30),('poster',5),('image_generation',15),
 ('prompt',2),('campaign_copy',2),('feature4_cpu_render',30),
 ('premium_motion_second',15),('intelligent_edit',10),('voiceover',5);
create table retail_private.credit_wallets (
  shop_id uuid not null references public.shop_subscriptions(shop_id) on delete cascade,
  period_start timestamptz not null,
  period_end timestamptz not null,
  allowance integer not null check(allowance > 0),
  balance bigint not null check(balance >= 0),
  primary key(shop_id,period_start),
  check(period_start < period_end)
);
create table retail_private.credit_reservations (
  shop_id uuid not null,
  operation text not null references retail_private.credit_rates(operation),
  job_id uuid not null,
  reservation_id uuid not null default gen_random_uuid() unique,
  feature_binding_sha256 text check(feature_binding_sha256 ~ '^[a-f0-9]{64}$'),
  terminal_evidence_sha256 text check(terminal_evidence_sha256 ~ '^[a-f0-9]{64}$'),
  period_start timestamptz not null,
  quantity integer not null check(quantity between 1 and 1000),
  amount bigint not null check(amount > 0),
  actor_id uuid not null,
  state text not null default 'RESERVED' check(state in ('RESERVED','CHARGED','REFUNDED')),
  created_at timestamptz not null default now(),
  finished_at timestamptz,
  primary key(shop_id,operation,job_id),
  foreign key(shop_id,period_start) references retail_private.credit_wallets(shop_id,period_start),
  check((state='RESERVED') = (finished_at is null))
);
create table retail_private.credit_grants (
  shop_id uuid not null,
  request_id uuid not null,
  period_start timestamptz not null,
  amount integer not null check(amount between 1 and 100000),
  actor_id uuid not null,
  reason text not null check(length(trim(reason)) between 10 and 300),
  created_at timestamptz not null default now(),
  primary key(shop_id,request_id),
  foreign key(shop_id,period_start) references retail_private.credit_wallets(shop_id,period_start)
);
create table retail_private.credit_rate_audit (
  id bigint generated always as identity primary key,
  operation text not null,
  old_credits integer not null,
  new_credits integer not null,
  actor_id uuid not null,
  reason text not null check(length(trim(reason)) between 10 and 300),
  created_at timestamptz not null default now()
);
create index credit_reservations_period on retail_private.credit_reservations(shop_id,period_start,created_at desc);
create index credit_grants_period on retail_private.credit_grants(shop_id,period_start,created_at desc);
alter table retail_private.credit_controls enable row level security;
alter table retail_private.credit_plan_allowances enable row level security;
alter table retail_private.credit_rates enable row level security;
alter table retail_private.credit_wallets enable row level security;
alter table retail_private.credit_reservations enable row level security;
alter table retail_private.credit_grants enable row level security;
alter table retail_private.credit_rate_audit enable row level security;
revoke all on retail_private.credit_controls,retail_private.credit_plan_allowances,
 retail_private.credit_rates,retail_private.credit_wallets,retail_private.credit_reservations,
 retail_private.credit_grants,retail_private.credit_rate_audit from public,anon,authenticated,service_role;
-- Only a reviewed server-side release may opt a shop in; no public activation RPC.
grant select,insert,update on retail_private.credit_controls to service_role;

-- Callers must hold the subscription row lock. Allocation is snapshotted once
-- per existing period; a refund always returns to its original period.
create function retail_private.credit_ensure_wallet(p_sub public.shop_subscriptions)
returns void language plpgsql security definer set search_path=''
as $$
declare n integer;
begin
  select allowance into strict n from retail_private.credit_plan_allowances
   where plan_code=p_sub.plan_code;
  insert into retail_private.credit_wallets(shop_id,period_start,period_end,allowance,balance)
   values(p_sub.shop_id,p_sub.period_start,p_sub.period_end,n,n)
   on conflict(shop_id,period_start) do nothing;
end $$;
revoke all on function retail_private.credit_ensure_wallet(public.shop_subscriptions) from public,anon,authenticated,service_role;

create function retail_private.credit_reserve(p_shop uuid,p_actor uuid,p_operation text,p_job uuid,p_quantity integer)
returns bigint language plpgsql security definer set search_path=''
as $$
declare s public.shop_subscriptions%rowtype; r retail_private.credit_reservations%rowtype;
        unit_price integer; cost bigint; enabled boolean;
begin
  if p_shop is null or p_actor is null or p_job is null or p_operation is null
    or p_quantity is null or p_quantity not between 1 and 1000 then
    raise exception 'Invalid credit reservation' using errcode='22023';
  end if;
  -- The same lock serializes old quotas, credit grants, reservations, and renewals.
  select * into s from public.shop_subscriptions where shop_id=p_shop for update;
  if not found then raise exception 'SUBSCRIPTION_REQUIRED' using errcode='RG001'; end if;
  select c.enabled into enabled from retail_private.credit_controls c where c.shop_id=p_shop;
  if enabled is distinct from true then return null; end if;
  if not exists(select 1 from public.shop_memberships m where m.shop_id=p_shop
    and m.user_id=p_actor and m.active and m.role in ('OWNER','EDITOR')) then
    raise exception 'Credit actor denied' using errcode='42501';
  end if;
  select * into r from retail_private.credit_reservations
    where shop_id=p_shop and operation=p_operation and job_id=p_job;
  if found then
    if r.actor_id<>p_actor or r.quantity<>p_quantity or r.state<>'RESERVED' then
      raise exception 'Credit reservation conflict' using errcode='23505';
    end if;
    return r.amount;
  end if;
  if s.status not in ('TRIAL','ACTIVE') or now()<s.valid_from or now()>=s.valid_until
     or now()<s.period_start or now()>=s.period_end then
     raise exception 'SUBSCRIPTION_REQUIRED' using errcode='RG001';
  end if;
  select credits into unit_price from retail_private.credit_rates where operation=p_operation;
  if not found then raise exception 'Unknown credit operation' using errcode='22023'; end if;
  cost:=unit_price::bigint*p_quantity;
  perform retail_private.credit_ensure_wallet(s);
  update retail_private.credit_wallets set balance=balance-cost
   where shop_id=p_shop and period_start=s.period_start and balance>=cost;
  if not found then raise exception 'CREDITS_EXHAUSTED' using errcode='RG002'; end if;
  insert into retail_private.credit_reservations(shop_id,operation,job_id,period_start,quantity,amount,actor_id)
   values(p_shop,p_operation,p_job,s.period_start,p_quantity,cost,p_actor);
  return cost;
end $$;
revoke all on function retail_private.credit_reserve(uuid,uuid,text,uuid,integer) from public,anon,authenticated,service_role;

create function retail_private.credit_finish(p_shop uuid,p_operation text,p_job uuid,p_success boolean)
returns boolean language plpgsql security definer set search_path=''
as $$
declare r retail_private.credit_reservations%rowtype; target text;
begin
  if p_success is null then raise exception 'Outcome required' using errcode='22023'; end if;
  perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
  select * into r from retail_private.credit_reservations
   where shop_id=p_shop and operation=p_operation and job_id=p_job for update;
  if not found then return false; end if; -- legacy/unmetered jobs
  target:=case when p_success then 'CHARGED' else 'REFUNDED' end;
  if r.state=target then return true; end if;
  if r.state<>'RESERVED' then raise exception 'Credit terminal conflict' using errcode='23505'; end if;
  if not p_success then
    update retail_private.credit_wallets set balance=balance+r.amount
     where shop_id=p_shop and period_start=r.period_start;
    if not found then raise exception 'Credit wallet missing'; end if;
  end if;
  update retail_private.credit_reservations set state=target,finished_at=now()
   where shop_id=p_shop and operation=p_operation and job_id=p_job;
  return true;
end $$;
revoke all on function retail_private.credit_finish(uuid,text,uuid,boolean) from public,anon,authenticated,service_role;

-- Shared service-only entry points for paths without a durable table trigger.
-- A worker must call reserve in its durable admission transaction and finish only
-- after authoritative terminal evidence. Never call finish on an ambiguous ACK.
create function public.retail_credit_reserve(p_shop uuid,p_actor uuid,p_operation text,p_job uuid,p_quantity integer default 1)
returns bigint language plpgsql security definer set search_path=''
as $$
begin
 if p_operation in ('premium_motion_second','intelligent_edit','voiceover') then
   raise exception 'Feature job requires atomic private binding' using errcode='42501'; end if;
 return retail_private.credit_reserve(p_shop,p_actor,p_operation,p_job,p_quantity);
end $$;
create function public.retail_credit_finish(p_shop uuid,p_operation text,p_job uuid,p_success boolean)
returns boolean language plpgsql security definer set search_path=''
as $$
begin
 if p_operation in ('premium_motion_second','intelligent_edit','voiceover') then
   raise exception 'Feature job requires atomic private settlement' using errcode='42501'; end if;
 return retail_private.credit_finish(p_shop,p_operation,p_job,p_success);
end $$;
revoke all on function public.retail_credit_reserve(uuid,uuid,text,uuid,integer),
 public.retail_credit_finish(uuid,text,uuid,boolean) from public,anon,authenticated;
grant execute on function public.retail_credit_reserve(uuid,uuid,text,uuid,integer),
 public.retail_credit_finish(uuid,text,uuid,boolean) to service_role;


-- F5/F7 transaction primitives: use the SAME reservation row and wallet.
-- Never expose these as standalone RPCs, even to service_role. An authorized
-- SECURITY DEFINER coordinator must check current rights, immutable approved
-- lineage, USD/compute limits, and write its job in the SAME transaction.
-- F5 native Wan2.2 currently accepts exactly five seconds; F7 one approved
-- edit dispatch. No archived Wan2.7 profile or browser-supplied quantity.
create function retail_private.credit_feature_admit(
 p_shop uuid,p_actor uuid,p_operation text,p_job uuid,p_quantity integer,p_binding_sha256 text)
returns uuid language plpgsql security definer set search_path=''
as $$
declare amount bigint; r retail_private.credit_reservations%rowtype;
begin
 if p_operation is null or p_operation not in ('premium_motion_second','intelligent_edit')
    or p_quantity is null
    or (p_operation='premium_motion_second' and p_quantity<>5)
    or (p_operation='intelligent_edit' and p_quantity<>1)
    or p_binding_sha256 is null or p_binding_sha256 !~ '^[a-f0-9]{64}$' then
   raise exception 'Invalid feature credit binding' using errcode='22023'; end if;
 amount:=retail_private.credit_reserve(p_shop,p_actor,p_operation,p_job,p_quantity);
 if amount is null then raise exception 'Feature credit pilot not active' using errcode='RG001'; end if;
 select * into strict r from retail_private.credit_reservations
  where shop_id=p_shop and operation=p_operation and job_id=p_job for update;
 if r.feature_binding_sha256 is not null and r.feature_binding_sha256<>p_binding_sha256 then
   raise exception 'Feature credit lineage conflict' using errcode='23505'; end if;
 update retail_private.credit_reservations set feature_binding_sha256=p_binding_sha256
  where shop_id=p_shop and operation=p_operation and job_id=p_job;
 return r.reservation_id;
end $$;

-- Read within the authoritative claim transaction, AFTER checking the active
-- job lease, rights, provider budget, immutable lineage and exact job scope.
-- No new charge, no inferred authorization from the returned receipt.
create function retail_private.credit_feature_current(
 p_shop uuid,p_operation text,p_job uuid,p_receipt uuid,p_binding_sha256 text)
returns boolean language sql stable security definer set search_path=''
as $$
 select coalesce(p_operation in ('premium_motion_second','intelligent_edit') and exists(
  select 1 from retail_private.credit_reservations r
   where r.shop_id=p_shop and r.operation=p_operation and r.job_id=p_job
   and r.reservation_id=p_receipt and r.feature_binding_sha256=p_binding_sha256
   and r.state='RESERVED'
   and ((p_operation='premium_motion_second' and r.quantity=5)
     or (p_operation='intelligent_edit' and r.quantity=1))
 ),false)
$$;

-- Call only after the authoritative coordinator locks the job row, fences the
-- current attempt, verifies terminal evidence (private output byte readback
-- for success; definitive failure or never-submitted cancellation for refund),
-- and updates the job in this transaction. UNKNOWN and RETRYABLE do not settle.
-- This function cannot itself certify a provider response or a worker lease.
create function retail_private.credit_feature_finish(
 p_shop uuid,p_operation text,p_job uuid,p_receipt uuid,p_binding_sha256 text,
 p_outcome text,p_evidence_sha256 text)
returns boolean language plpgsql security definer set search_path=''
as $$
declare r retail_private.credit_reservations%rowtype; target text;
begin
 if p_operation is null or p_operation not in ('premium_motion_second','intelligent_edit')
    or p_receipt is null or p_binding_sha256 is null or p_binding_sha256 !~ '^[a-f0-9]{64}$'
    or p_outcome is null or p_outcome not in ('SUCCEEDED','FAILED','CANCELED','UNKNOWN','RETRYABLE') then
   raise exception 'Invalid feature credit outcome' using errcode='22023'; end if;
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into r from retail_private.credit_reservations where shop_id=p_shop and operation=p_operation
  and job_id=p_job and reservation_id=p_receipt and feature_binding_sha256=p_binding_sha256 for update;
 if not found then raise exception 'Feature credit receipt denied' using errcode='42501'; end if;
 if p_outcome in ('UNKNOWN','RETRYABLE') then
   if r.state<>'RESERVED' then raise exception 'Feature credit terminal conflict' using errcode='23505'; end if;
   return false;
 end if;
 if p_evidence_sha256 is null or p_evidence_sha256 !~ '^[a-f0-9]{64}$' then
   raise exception 'Definitive terminal evidence required' using errcode='22023'; end if;
 target:=case when p_outcome='SUCCEEDED' then 'CHARGED' else 'REFUNDED' end;
 if r.state<>'RESERVED' then
   if r.state=target and r.terminal_evidence_sha256=p_evidence_sha256 then return true; end if;
   raise exception 'Feature credit terminal conflict' using errcode='23505';
 end if;
 if retail_private.credit_finish(p_shop,p_operation,p_job,p_outcome='SUCCEEDED') is distinct from true then
   raise exception 'Feature credit settlement missing'; end if;
 update retail_private.credit_reservations set terminal_evidence_sha256=p_evidence_sha256
  where shop_id=p_shop and operation=p_operation and job_id=p_job;
 return true;
end $$;
revoke all on function retail_private.credit_feature_admit(uuid,uuid,text,uuid,integer,text),
 retail_private.credit_feature_current(uuid,text,uuid,uuid,text),
 retail_private.credit_feature_finish(uuid,text,uuid,uuid,text,text,text)
 from public,anon,authenticated,service_role;

-- Database hooks are in the original job transaction, not a second network call.
-- Only the known table names and columns may be mapped here.
create function retail_private.credit_job_lifecycle()
returns trigger language plpgsql security definer set search_path=''
as $$
declare kind text; actor uuid; success boolean;
begin
  if tg_table_schema<>'public' then raise exception 'Invalid credit hook'; end if;
  case tg_table_name
    when 'campaigns' then kind:='campaign'; actor:=new.created_by;
    when 'render_jobs' then kind:='render'; actor:=new.requested_by;
    when 'poster_jobs' then kind:='poster'; actor:=new.requested_by;
    when 'feature3_gpu_jobs' then kind:='image_generation'; actor:=new.requested_by;
    when 'feature4_cpu_render_jobs' then kind:='feature4_cpu_render'; actor:=new.requested_by;
    else raise exception 'Invalid credit hook';
  end case;
  if tg_op='INSERT' then
    -- Same subscription lock as reserve and renewal; no opt-in race.
    perform 1 from public.shop_subscriptions where shop_id=new.shop_id for update;
    if not exists(select 1 from retail_private.credit_controls where shop_id=new.shop_id and enabled) then return new; end if;
    if (kind='campaign' and new.status<>'PLANNING') or
       (kind<>'campaign' and new.status<>'QUEUED') then
      raise exception 'Invalid initial credit job status' using errcode='22023';
    end if;
    perform retail_private.credit_reserve(new.shop_id,actor,kind,new.id,1);
  elsif new.status is distinct from old.status then
    if kind='campaign' and old.status<>'PLANNING' then
      if old.status='FAILED' and exists(select 1 from retail_private.credit_reservations where
        shop_id=new.shop_id and operation=kind and job_id=new.id and state='REFUNDED') then
        raise exception 'Refunded campaign cannot restart' using errcode='23505';
      end if;
      return new; -- editorial status changes are not a second generation
    end if;
    if (kind='campaign' and new.status in ('DRAFT','READY')) or
       (kind<>'campaign' and new.status='SUCCEEDED') then success:=true;
    elsif new.status='FAILED' then success:=false;
    else
      if exists(select 1 from retail_private.credit_reservations where
        shop_id=new.shop_id and operation=kind and job_id=new.id and state='REFUNDED') then
        raise exception 'Refunded job cannot restart' using errcode='23505';
      end if;
      return new;
    end if;
    perform retail_private.credit_finish(new.shop_id,kind,new.id,success);
  end if;
  return new;
end $$;
revoke all on function retail_private.credit_job_lifecycle() from public,anon,authenticated,service_role;
create trigger feature1_credit_campaign after insert or update of status on public.campaigns
 for each row execute function retail_private.credit_job_lifecycle();
create trigger feature1_credit_render after insert or update of status on public.render_jobs
 for each row execute function retail_private.credit_job_lifecycle();
create trigger feature1_credit_poster after insert or update of status on public.poster_jobs
 for each row execute function retail_private.credit_job_lifecycle();
create trigger feature1_credit_gpu_image after insert or update of status on public.feature3_gpu_jobs
 for each row execute function retail_private.credit_job_lifecycle();
-- F4 CPU is an independently staged candidate, not in canonical migrations.
-- Attach in this transaction if present; otherwise use the companion candidate.
do $$ begin
  if to_regclass('public.feature4_cpu_render_jobs') is not null then
    execute 'create trigger feature1_credit_cpu_render after insert or update of status on public.feature4_cpu_render_jobs for each row execute function retail_private.credit_job_lifecycle()';
  end if;
end $$;

-- F2 synchronous paid prompt/copy reserve is in the existing USD admission
-- transaction. F3 is metered on its durable image job only, never twice.
create function retail_private.credit_feature2_reserve()
returns trigger language plpgsql security definer set search_path=''
as $$
begin
 if new.operation in ('prompt','campaign_copy') then
   perform 1 from public.shop_subscriptions where shop_id=new.shop_id for update;
   if exists(select 1 from retail_private.credit_controls where shop_id=new.shop_id and enabled) then
     -- The durable campaign has its own admission/terminal credit hook.
     -- Only the trusted planner RPC may select the USD-only suboperation.
     if new.operation='campaign_copy' and exists(
       select 1 from public.campaigns c where c.id=new.request_id
         and c.shop_id=new.shop_id and c.created_by=new.actor_id
     ) then
       if current_setting('retail.credit_planner_campaign',true) is distinct from new.request_id::text
         or not exists(select 1 from retail_private.credit_reservations r
           where r.shop_id=new.shop_id and r.operation='campaign'
             and r.job_id=new.request_id and r.actor_id=new.actor_id and r.state='RESERVED') then
         raise exception 'Typed planner credit admission required' using errcode='42501';
       end if;
       return new;
     end if;
     perform retail_private.credit_reserve(new.shop_id,new.actor_id,new.operation,new.id,1);
   end if;
 end if;
 return new;
end $$;
revoke all on function retail_private.credit_feature2_reserve() from public,anon,authenticated,service_role;
create trigger feature1_credit_feature2_admission after insert on public.shop_ai_spend_reservations
 for each row execute function retail_private.credit_feature2_reserve();

-- Backend-only metered legacy planner: reuse the existing USD guard, but
-- the durable campaign reservation is the sole customer credit charge.
create function public.retail_credit_planner_reserve_ai_budget(
 p_shop_id uuid,p_actor_id uuid,p_upper_cost_usd numeric,p_request_id uuid)
returns uuid language plpgsql security definer set search_path=''
as $$
declare receipt uuid; previous_marker text;
begin
 if auth.role() is distinct from 'service_role' then
   raise exception 'Backend planner required' using errcode='42501';
 end if;
 perform 1 from public.shop_subscriptions where shop_id=p_shop_id for update;
 if not exists(select 1 from public.campaigns c
   where c.id=p_request_id and c.shop_id=p_shop_id and c.created_by=p_actor_id
     and c.status='PLANNING') then
   raise exception 'Current shop campaign required' using errcode='42501';
 end if;
 previous_marker:=current_setting('retail.credit_planner_campaign',true);
 perform set_config('retail.credit_planner_campaign',p_request_id::text,true);
 receipt:=public.feature2_reserve_ai_budget(p_shop_id,p_actor_id,'campaign_copy',p_upper_cost_usd,p_request_id);
 perform set_config('retail.credit_planner_campaign',coalesce(previous_marker,''),true);
 return receipt;
end $$;
revoke all on function public.retail_credit_planner_reserve_ai_budget(uuid,uuid,numeric,uuid) from public,anon,authenticated;
grant execute on function public.retail_credit_planner_reserve_ai_budget(uuid,uuid,numeric,uuid) to service_role;

-- Explicit outcome is separate from provider USD usage. Rejected model copy
-- can consume real provider budget yet refund the customer. Unknown outcome
-- leaves both reservations held, never an automatic zero-cost release.
create function public.retail_credit_feature2_settle(p_reservation_id uuid,p_actual_usd numeric,p_accepted boolean)
returns boolean language plpgsql security definer set search_path=''
as $$
declare s uuid; kind text; ok boolean;
begin
 if auth.role() is distinct from 'service_role' or p_accepted is null then
    raise exception 'Backend outcome required' using errcode='42501';
 end if;
 select shop_id,operation into s,kind from public.shop_ai_spend_reservations where id=p_reservation_id;
 if not found or kind not in ('prompt','campaign_copy') then
    raise exception 'Invalid Feature2 settlement' using errcode='22023'; end if;
 perform 1 from public.shop_subscriptions where shop_id=s for update;
 ok:=public.feature2_settle_ai_budget(p_reservation_id,p_actual_usd);
 if ok is not true then return false; end if;
 perform retail_private.credit_finish(s,kind,p_reservation_id,p_accepted);
 return true;
end $$;
revoke all on function public.retail_credit_feature2_settle(uuid,numeric,boolean) from public,anon,authenticated;
grant execute on function public.retail_credit_feature2_settle(uuid,numeric,boolean) to service_role;

create function retail_private.credit_summary(p_shop uuid)
returns jsonb language plpgsql stable security definer set search_path=''
as $$
declare s public.shop_subscriptions%rowtype; w retail_private.credit_wallets%rowtype;
  on_flag boolean; active boolean; history jsonb; grants jsonb; rate_card jsonb; n integer;
begin
  select * into s from public.shop_subscriptions where shop_id=p_shop;
  if not found then raise exception 'Unknown subscription' using errcode='42501'; end if;
  select enabled into on_flag from retail_private.credit_controls where shop_id=p_shop;
  active:=s.status in ('TRIAL','ACTIVE') and now()>=s.valid_from and now()<s.valid_until
    and now()>=s.period_start and now()<s.period_end;
  select * into w from retail_private.credit_wallets where shop_id=p_shop and period_start=s.period_start;
  select allowance into n from retail_private.credit_plan_allowances where plan_code=s.plan_code;
  select coalesce(jsonb_agg(to_jsonb(h) order by h.created_at desc),'[]'::jsonb) into history
   from (select operation,job_id,amount,state,created_at,finished_at
     from retail_private.credit_reservations where shop_id=p_shop and period_start=s.period_start
     order by created_at desc,job_id limit 50) h;
  select coalesce(jsonb_agg(to_jsonb(g) order by g.created_at desc),'[]'::jsonb) into grants
   from (select request_id,amount,created_at from retail_private.credit_grants
     where shop_id=p_shop and period_start=s.period_start order by created_at desc,request_id limit 50) g;
  select jsonb_object_agg(operation,credits) into rate_card from retail_private.credit_rates;
  return jsonb_build_object('shop_id',p_shop,'enabled',coalesce(on_flag,false),'active',active,
    'period_start',s.period_start,'period_end',s.period_end,'allowance',coalesce(w.allowance,n),
    'balance',case when on_flag and active then coalesce(w.balance,n::bigint) else null end,
    'history',history,'grants',grants,'rates',rate_card);
end $$;
revoke all on function retail_private.credit_summary(uuid) from public,anon,authenticated,service_role;

create function public.retail_credit_owner_summary(p_shop uuid)
returns jsonb language plpgsql stable security definer set search_path=''
as $$
begin
  if not retail_private.has_role(p_shop,array['OWNER']) then
    raise exception 'Credit read denied' using errcode='42501'; end if;
  return retail_private.credit_summary(p_shop);
end $$;
create function public.retail_credit_admin_summary(p_shop uuid)
returns jsonb language plpgsql stable security definer set search_path=''
as $$ begin perform retail_private.assert_platform_admin(); return retail_private.credit_summary(p_shop); end $$;
create function public.retail_credit_admin_grant(p_shop uuid,p_request uuid,p_amount integer,p_reason text,p_expected_period_start timestamptz)
returns boolean language plpgsql security definer set search_path=''
as $$
declare s public.shop_subscriptions%rowtype; g retail_private.credit_grants%rowtype;
begin
  perform retail_private.assert_platform_admin();
  if p_expected_period_start is null or p_request is null or p_amount is null or p_amount not between 1 and 100000
    or p_reason is null or length(trim(p_reason)) not between 10 and 300 then
    raise exception 'Invalid grant' using errcode='22023'; end if;
  select * into s from public.shop_subscriptions where shop_id=p_shop for update;
  if not found then raise exception 'Unknown subscription' using errcode='42501'; end if;
  select * into g from retail_private.credit_grants where shop_id=p_shop and request_id=p_request;
  if found then
    if g.amount<>p_amount or g.reason<>trim(p_reason) or g.actor_id<>auth.uid() or g.period_start<>p_expected_period_start then
      raise exception 'Credit grant conflict' using errcode='23505'; end if;
    return true;
  end if;
  if s.period_start is distinct from p_expected_period_start then
    raise exception 'Credit grant period changed; reconcile original request' using errcode='23505'; end if;
  if not exists(select 1 from retail_private.credit_controls where shop_id=p_shop and enabled)
    or s.status not in ('TRIAL','ACTIVE') or now()<s.valid_from or now()>=s.valid_until
    or now()<s.period_start or now()>=s.period_end then
    raise exception 'Credit pilot inactive' using errcode='RG001'; end if;
  perform retail_private.credit_ensure_wallet(s);
  update retail_private.credit_wallets set balance=balance+p_amount
    where shop_id=p_shop and period_start=s.period_start and balance+p_amount<=10000000;
  if not found then raise exception 'Credit grant cap exceeded' using errcode='22023'; end if;
  insert into retail_private.credit_grants(shop_id,request_id,period_start,amount,actor_id,reason)
    values(p_shop,p_request,s.period_start,p_amount,auth.uid(),trim(p_reason));
  return true;
end $$;
create function public.retail_credit_admin_set_rate(p_operation text,p_expected integer,p_credits integer,p_reason text)
returns boolean language plpgsql security definer set search_path=''
as $$
declare prior integer;
begin
  perform retail_private.assert_platform_admin();
  if p_expected is null or p_credits is null or p_credits not between 1 and 100000
    or p_reason is null or length(trim(p_reason)) not between 10 and 300 then
    raise exception 'Invalid credit rate' using errcode='22023'; end if;
  select credits into prior from retail_private.credit_rates where operation=p_operation for update;
  if not found or prior<>p_expected then raise exception 'Rate changed; refresh' using errcode='23505'; end if;
  if prior=p_credits then return true; end if;
  update retail_private.credit_rates set credits=p_credits where operation=p_operation;
  insert into retail_private.credit_rate_audit(operation,old_credits,new_credits,actor_id,reason)
    values(p_operation,prior,p_credits,auth.uid(),trim(p_reason));
  return true;
end $$;
revoke all on function public.retail_credit_owner_summary(uuid),public.retail_credit_admin_summary(uuid),
 public.retail_credit_admin_grant(uuid,uuid,integer,text,timestamptz),public.retail_credit_admin_set_rate(text,integer,integer,text)
 from public,anon;
grant execute on function public.retail_credit_owner_summary(uuid),public.retail_credit_admin_summary(uuid),
 public.retail_credit_admin_grant(uuid,uuid,integer,text,timestamptz),public.retail_credit_admin_set_rate(text,integer,integer,text)
 to authenticated;
-- Read-only, non-binding price preview for existing durable job operations.
-- No wallet, usage history, reservation, authorization to generate, or payment.
create function public.retail_credit_estimate(p_shop uuid,p_operation text)
returns jsonb language plpgsql stable security definer set search_path=''
as $$
declare enabled boolean; amount integer; s public.shop_subscriptions%rowtype; attached boolean;
begin
 if not retail_private.has_role(p_shop,array['OWNER','EDITOR']) then
   raise exception 'Credit estimate denied' using errcode='42501'; end if;
 if p_operation is null or p_operation not in ('campaign','render','poster','feature4_cpu_render') then
   raise exception 'Unsupported credit estimate operation' using errcode='22023'; end if;
 select * into s from public.shop_subscriptions where shop_id=p_shop;
 if not found then raise exception 'Subscription missing' using errcode='RG001'; end if;
 select c.enabled into enabled from retail_private.credit_controls c where c.shop_id=p_shop;
 select r.credits into strict amount from retail_private.credit_rates r where r.operation=p_operation;
 attached:=case when p_operation='feature4_cpu_render' then exists(
   select 1 from pg_catalog.pg_trigger where tgrelid=to_regclass('public.feature4_cpu_render_jobs')
     and tgname='feature1_credit_cpu_render' and not tgisinternal and tgenabled in ('O','A'))
   else true end;
 enabled:=coalesce(enabled,false) and attached;
 return jsonb_build_object('shop_id',p_shop,'operation',p_operation,'enabled',enabled,
   'active',s.status in ('TRIAL','ACTIVE') and now()>=s.valid_from and now()<s.valid_until and now()>=s.period_start and now()<s.period_end,
   'credits',case when enabled then amount else null end);
end $$;
revoke all on function public.retail_credit_estimate(uuid,text) from public,anon;
grant execute on function public.retail_credit_estimate(uuid,text) to authenticated;

-- Read-only support reconciliation, including historical periods. Neither
-- missing receipt nor a pending reservation authorizes a retry or refund.
create function public.retail_credit_admin_grant_receipt(p_shop uuid,p_request uuid)
returns jsonb language plpgsql stable security definer set search_path=''
as $$
declare g retail_private.credit_grants%rowtype;
begin
 perform retail_private.assert_platform_admin();
 if p_shop is null or p_request is null then
   raise exception 'Invalid grant receipt scope' using errcode='22023'; end if;
 select * into g from retail_private.credit_grants where shop_id=p_shop and request_id=p_request;
 if not found then return jsonb_build_object('shop_id',p_shop,'request_id',p_request,'found',false); end if;
 return jsonb_build_object('shop_id',g.shop_id,'request_id',g.request_id,'found',true,
  'period_start',g.period_start,'amount',g.amount,'created_at',g.created_at);
end $$;
create function public.retail_credit_admin_period_audit(p_shop uuid,p_period_start timestamptz)
returns jsonb language plpgsql stable security definer set search_path=''
as $$
declare w retail_private.credit_wallets%rowtype; grants_total bigint;
 held bigint; charged bigint; refunded bigint; expected bigint; holds bigint;
begin
 perform retail_private.assert_platform_admin();
 if p_shop is null or p_period_start is null then
   raise exception 'Invalid period audit scope' using errcode='22023'; end if;
 select * into w from retail_private.credit_wallets where shop_id=p_shop and period_start=p_period_start;
 if not found then return jsonb_build_object('shop_id',p_shop,'period_start',p_period_start,'found',false); end if;
 select coalesce(sum(amount),0) into grants_total from retail_private.credit_grants
 where shop_id=p_shop and period_start=p_period_start;
 select coalesce(sum(amount) filter(where state='RESERVED'),0),
        coalesce(sum(amount) filter(where state='CHARGED'),0),
        coalesce(sum(amount) filter(where state='REFUNDED'),0),
        count(*) filter(where state='RESERVED')
 into held,charged,refunded,holds from retail_private.credit_reservations
 where shop_id=p_shop and period_start=p_period_start;
 expected:=w.allowance+grants_total-held-charged;
 return jsonb_build_object('shop_id',p_shop,'period_start',p_period_start,'found',true,
  'allowance',w.allowance,'grants',grants_total,'held',held,'charged',charged,'refunded',refunded,
  'pending_count',holds,'balance',w.balance,'expected_balance',expected,'consistent',w.balance=expected);
end $$;
revoke all on function public.retail_credit_admin_grant_receipt(uuid,uuid),
 public.retail_credit_admin_period_audit(uuid,timestamptz) from public,anon;
grant execute on function public.retail_credit_admin_grant_receipt(uuid,uuid),
 public.retail_credit_admin_period_audit(uuid,timestamptz) to authenticated;

-- ROOT-only, read-only operator watch across all shops. It reports stale holds
-- and current-period wallet drift; it never releases, refunds or grants.
create function public.retail_credit_admin_watch(p_hold_hours integer default 24)
returns jsonb language plpgsql stable security definer set search_path=''
as $$
declare cutoff timestamptz; aged jsonb; drift jsonb; low jsonb;
 aged_n bigint; aged_credits bigint; oldest timestamptz; drift_n bigint; low_n bigint; opted bigint;
begin
 perform retail_private.assert_platform_admin();
 if p_hold_hours is null or p_hold_hours not between 1 and 168 then
   raise exception 'Invalid hold age' using errcode='22023'; end if;
 cutoff:=now()-make_interval(hours=>p_hold_hours);
 select count(*) into opted from retail_private.credit_controls where enabled;
 select count(*),coalesce(sum(amount),0),min(created_at) into aged_n,aged_credits,oldest
 from retail_private.credit_reservations where state='RESERVED' and created_at<=cutoff;
 select coalesce(jsonb_agg(to_jsonb(x) order by x.oldest_hold_at,x.shop_id),'[]'::jsonb) into aged
 from (select r.shop_id,left(sh.name,120) as name,count(*) as holds,sum(r.amount) as credits,min(r.created_at) as oldest_hold_at
  from retail_private.credit_reservations r join public.shops sh on sh.id=r.shop_id
  where r.state='RESERVED' and r.created_at<=cutoff group by r.shop_id,sh.name
  order by min(r.created_at),r.shop_id limit 25) x;
 with cur as (
  select w.shop_id,left(sh.name,120) as name,w.period_start,w.allowance,w.balance,
   coalesce((select sum(g.amount) from retail_private.credit_grants g where g.shop_id=w.shop_id and g.period_start=w.period_start),0) as grants,
   coalesce((select sum(r.amount) from retail_private.credit_reservations r where r.shop_id=w.shop_id and r.period_start=w.period_start and r.state in ('RESERVED','CHARGED')),0) as used
  from retail_private.credit_wallets w join public.shop_subscriptions s on s.shop_id=w.shop_id and s.period_start=w.period_start
  join public.shops sh on sh.id=w.shop_id),
 d as (select shop_id,name,period_start,balance,allowance+grants-used as expected_balance from cur where balance<>allowance+grants-used),
 l as (select c.shop_id,c.name,c.period_start,c.balance,c.allowance+c.grants as allocated from cur c
  join retail_private.credit_controls k on k.shop_id=c.shop_id and k.enabled
  where c.balance*10<c.allowance+c.grants)
 select (select count(*) from d),
  (select coalesce(jsonb_agg(to_jsonb(x) order by x.shop_id),'[]'::jsonb) from (select * from d order by shop_id limit 25) x),
  (select count(*) from l),
  (select coalesce(jsonb_agg(to_jsonb(x) order by x.balance,x.shop_id),'[]'::jsonb) from (select * from l order by balance,shop_id limit 25) x)
 into drift_n,drift,low_n,low;
 return jsonb_build_object('checked_at',now(),'hold_hours',p_hold_hours,'opted_in_shops',opted,
  'aged_hold_count',aged_n,'aged_hold_credits',aged_credits,'oldest_hold_at',oldest,'aged_shops',aged,
  'drift_count',drift_n,'drift',drift,'low_balance_count',low_n,'low_balance',low);
end $$;
revoke all on function public.retail_credit_admin_watch(integer) from public,anon,service_role;
grant execute on function public.retail_credit_admin_watch(integer) to authenticated;

commit;
