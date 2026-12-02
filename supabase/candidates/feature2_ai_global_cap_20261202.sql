-- RetailGrowthAI Feature 2 real AI: hard project-wide USD cap (owner-approved
-- 2026-12-02: USD 5 total on DEV). Every paid model reservation, through the
-- direct Feature2 RPC or the credit planner wrapper, inserts one row into
-- public.shop_ai_spend_reservations. This BEFORE INSERT trigger serializes on
-- the single cap row and rejects any reservation that would push the total
-- (settled actual, or reserved upper bound while unsettled) of all shops since
-- the cap start above the cap. Per-shop budgets still apply first.
-- No client access, no model call, no feature activation.

begin;

create table retail_private.feature2_ai_global_cap (
  singleton boolean primary key default true check (singleton),
  cap_usd numeric(10,6) not null check (cap_usd > 0 and cap_usd <= 5),
  counted_since timestamptz not null,
  created_at timestamptz not null default now()
);
alter table retail_private.feature2_ai_global_cap enable row level security;
revoke all on retail_private.feature2_ai_global_cap from public, anon, authenticated, service_role;

insert into retail_private.feature2_ai_global_cap (cap_usd, counted_since)
values (5, now());

create function retail_private.feature2_ai_enforce_global_cap()
returns trigger language plpgsql security definer set search_path = ''
as $$
declare
  cap retail_private.feature2_ai_global_cap%rowtype;
  used numeric(10,6);
begin
  select * into cap from retail_private.feature2_ai_global_cap c
   where c.singleton for update;
  if not found then
    raise exception 'AI_GLOBAL_CAP_MISSING' using errcode='RG006';
  end if;
  select coalesce(sum(case when r.state='SETTLED' then r.actual_usd
                           else r.reserved_usd end), 0)
    into used
    from public.shop_ai_spend_reservations r
   where r.created_at >= cap.counted_since;
  if used + new.reserved_usd > cap.cap_usd then
    raise exception 'AI_GLOBAL_CAP_EXCEEDED' using errcode='RG004';
  end if;
  return new;
end
$$;
revoke all on function retail_private.feature2_ai_enforce_global_cap()
  from public, anon, authenticated, service_role;

create trigger feature2_ai_global_cap_guard
before insert on public.shop_ai_spend_reservations
for each row execute function retail_private.feature2_ai_enforce_global_cap();

-- The cap may only be lowered in place; raising it needs a new reviewed migration.
create function retail_private.feature2_ai_global_cap_no_raise()
returns trigger language plpgsql security definer set search_path = ''
as $$
begin
  if new.cap_usd > old.cap_usd or new.counted_since <> old.counted_since then
    raise exception 'AI_GLOBAL_CAP_IMMUTABLE' using errcode='42501';
  end if;
  return new;
end
$$;
revoke all on function retail_private.feature2_ai_global_cap_no_raise()
  from public, anon, authenticated, service_role;
create trigger feature2_ai_global_cap_no_raise
before update on retail_private.feature2_ai_global_cap
for each row execute function retail_private.feature2_ai_global_cap_no_raise();

commit;
