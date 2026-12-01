-- Disposable CI only. Included via the existing poster*.sql security glob.
-- Verify disabled default, then test the opt-in accounting against isolated fixture.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as credit_disposable \gset
\if :credit_disposable
\else
  select 1/0;
\endif
-- Stage the reviewed credit candidate in disposable PostgreSQL only.
select to_regclass('retail_private.credit_controls') is null as credit_candidate_missing \gset
\if :credit_candidate_missing
\ir ../../supabase/candidates/feature1_credit_pilot_20261129.sql
\endif
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values
('fc000000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000',
 'authenticated','authenticated','credit-owner@example.invalid','!',now(),now()),
('fc000000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000',
 'authenticated','authenticated','credit-foreign@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000001',true);
insert into public.shops(id,owner_user_id,name,slug) values
('fc000000-0000-4000-8000-000000000011','fc000000-0000-4000-8000-000000000001',
 'Credit pilot owner','rg-credit-pilot-fixture');
do $$
declare v jsonb;
begin
 v:=public.retail_credit_owner_summary('fc000000-0000-4000-8000-000000000011');
 if v->>'enabled'<>'false' or v->>'balance' is not null then raise exception 'pilot not disabled'; end if;
 v:=public.retail_credit_estimate('fc000000-0000-4000-8000-000000000011','campaign');
 if v->>'enabled' is distinct from 'false' or v->>'credits' is not null then raise exception 'disabled estimate exposed a charge'; end if;
 begin
  perform public.retail_credit_estimate('fc000000-0000-4000-8000-000000000011','premium_motion_second');
  raise exception 'unintegrated operation was quoted';
 exception when invalid_parameter_value then null; end;
 begin
   perform public.retail_credit_reserve('fc000000-0000-4000-8000-000000000011',
    'fc000000-0000-4000-8000-000000000001','campaign','fc000000-0000-4000-8000-000000000021',1);
   raise exception 'browser reserved directly';
 exception when insufficient_privilege then null; end;
 begin
   perform public.retail_credit_admin_grant('fc000000-0000-4000-8000-000000000011',
    'fc000000-0000-4000-8000-000000000088',50,'Unauthorised grant attempt',now());
   raise exception 'browser granted credits';
 exception when insufficient_privilege then null; end;
 begin
  perform public.retail_credit_admin_grant_receipt('fc000000-0000-4000-8000-000000000011','fc000000-0000-4000-8000-000000000088');
  raise exception 'non-admin grant receipt allowed';
 exception when insufficient_privilege then null; end;
 begin
  perform public.retail_credit_admin_period_audit('fc000000-0000-4000-8000-000000000011',now());
  raise exception 'non-admin audit allowed';
 exception when insufficient_privilege then null; end;
end $$;
reset role;
update public.shop_subscriptions set valid_from=now()-interval '1 day',period_start=now()-interval '1 hour'
 where shop_id='fc000000-0000-4000-8000-000000000011';
insert into retail_private.credit_controls(shop_id,enabled)
 values('fc000000-0000-4000-8000-000000000011',true);
set local role service_role;
select set_config('request.jwt.claim.role','service_role',true);
do $$
declare s constant uuid:='fc000000-0000-4000-8000-000000000011';
 a constant uuid:='fc000000-0000-4000-8000-000000000001';
 j constant uuid:='fc000000-0000-4000-8000-000000000021';
begin
 begin
  perform public.retail_credit_reserve(s,a,'voiceover',j,1);
  raise exception 'Unintegrated voiceover admitted';
 exception when insufficient_privilege then null; end;
 if public.retail_credit_reserve(s,a,'campaign',j,1)<>10 then raise exception 'bad reserve'; end if;
 if public.retail_credit_reserve(s,a,'campaign',j,1)<>10 then raise exception 'bad replay'; end if;
 begin
   perform public.retail_credit_reserve(s,a,'campaign',j,2);
   raise exception 'changed replay accepted';
 exception when unique_violation then null; end;
 begin
   perform public.retail_credit_reserve(s,a,'render','fc000000-0000-4000-8000-000000000022',4);
   raise exception 'overspend accepted';
 exception when sqlstate 'RG002' then null; end;
 if not public.retail_credit_finish(s,'campaign',j,false) then raise exception 'refund failed'; end if;
 if not public.retail_credit_finish(s,'campaign',j,false) then raise exception 'refund replay failed'; end if;
 begin
   perform public.retail_credit_finish(s,'campaign',j,true);
   raise exception 'opposite terminal accepted';
 exception when unique_violation then null; end;
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000001',true);
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values
 ('fc000000-0000-4000-8000-000000000023','fc000000-0000-4000-8000-000000000011',
  'fc000000-0000-4000-8000-000000000001','Credit fixture','2026-11-30');
do $$ declare v jsonb; begin
 v:=public.retail_credit_owner_summary('fc000000-0000-4000-8000-000000000011');
 if (v->>'balance')::integer<>90 then raise exception 'expected exactly one 10-credit hold: %',v; end if;
 v:=public.retail_credit_estimate('fc000000-0000-4000-8000-000000000011','campaign');
 if v->>'enabled' is distinct from 'true' or (v->>'credits')::integer is distinct from 10 or v ? 'balance' then
   raise exception 'incorrect or overbroad action estimate: %',v; end if;
end $$;
reset role;
-- Legacy metered planner: one customer reservation, independent provider USD.
insert into public.shop_ai_budget_controls(shop_id,enabled,period_cap_usd,approved_until)
 values('fc000000-0000-4000-8000-000000000011',true,0.05,now()+interval '1 day');
set local role service_role;
select set_config('request.jwt.claim.role','service_role',true);
do $$
declare s constant uuid:='fc000000-0000-4000-8000-000000000011';
 a constant uuid:='fc000000-0000-4000-8000-000000000001';
 j constant uuid:='fc000000-0000-4000-8000-000000000023';
 receipt uuid;
begin
 begin
  perform public.feature2_reserve_ai_budget(s,a,'campaign_copy',0.001,j);
  raise exception 'Untyped planner would double charge';
 exception when insufficient_privilege then null; end;
 begin
  perform public.retail_credit_planner_reserve_ai_budget(s,a,0.001,'fc000000-0000-4000-8000-000000000024');
  raise exception 'Nonexistent campaign accepted';
 exception when insufficient_privilege then null; end;
 receipt:=public.retail_credit_planner_reserve_ai_budget(s,a,0.001,j);
 if public.feature2_settle_ai_budget(receipt,0.0008) is distinct from true then
  raise exception 'Planner USD settlement failed'; end if;
end $$;
reset role;
do $$ begin
 if (select balance from retail_private.credit_wallets
     where shop_id='fc000000-0000-4000-8000-000000000011') is distinct from 90::bigint
   or exists(select 1 from retail_private.credit_reservations
     where shop_id='fc000000-0000-4000-8000-000000000011' and operation='campaign_copy')
   or not exists(select 1 from public.shop_ai_spend_reservations
     where request_id='fc000000-0000-4000-8000-000000000023' and state='SETTLED' and actual_usd=0.0008)
 then raise exception 'Planner charged twice or lost USD accounting'; end if;
 if has_function_privilege('authenticated','public.retail_credit_planner_reserve_ai_budget(uuid,uuid,numeric,uuid)','EXECUTE')
 then raise exception 'Browser can select planner-only budget path'; end if;
end $$;
update public.campaigns set status='DRAFT' where id='fc000000-0000-4000-8000-000000000023';
do $$ begin
 if not exists(select 1 from retail_private.credit_reservations where
 job_id='fc000000-0000-4000-8000-000000000023' and state='CHARGED')
 then raise exception 'campaign did not settle'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000002',true);
do $$ begin
 begin
  perform public.retail_credit_owner_summary('fc000000-0000-4000-8000-000000000011');
  raise exception 'foreign credit read';
 exception when insufficient_privilege then null; end;
 begin
  perform public.retail_credit_estimate('fc000000-0000-4000-8000-000000000011','campaign');
  raise exception 'foreign quote accepted';
 exception when insufficient_privilege then null; end;
end $$;

reset role;
-- Preserve the existing trial provider-call quota, even after USD settlement.
set local role service_role;
select set_config('request.jwt.claim.role','service_role',true);
do $trial_quota$
begin
 begin
  perform public.feature2_reserve_ai_budget('fc000000-0000-4000-8000-000000000011',
   'fc000000-0000-4000-8000-000000000001','prompt',0.001,
   'fc000000-0000-4000-8000-000000000092');
  raise exception 'Trial provider call quota was bypassed';
 exception when sqlstate 'RG004' then null; end;
end $trial_quota$;
reset role;
-- Fixture-only upgrade: retain the original period wallet snapshot (100),
-- and allocate the Starter allowance (500) only in the next period.
update public.shop_subscriptions set plan_code='STARTER',status='ACTIVE'
 where shop_id='fc000000-0000-4000-8000-000000000011';
-- F2 known rejected content must refund customer credits but preserve USD usage.
set local role service_role;
select set_config('request.jwt.claim.role','service_role',true);
do $$
declare receipt uuid;
begin
 receipt:=public.feature2_reserve_ai_budget('fc000000-0000-4000-8000-000000000011',
  'fc000000-0000-4000-8000-000000000001','prompt',0.001,
  'fc000000-0000-4000-8000-000000000092');
 if public.retail_credit_feature2_settle(receipt,0.0008,false) is distinct from true then raise exception 'F2 rejected settlement failed'; end if;
 if public.retail_credit_feature2_settle(receipt,0.0008,false) is distinct from true then raise exception 'F2 settlement replay failed'; end if;
 begin
  perform public.retail_credit_feature2_settle(receipt,0.0008,true);
  raise exception 'opposite F2 terminal outcome accepted';
 exception when unique_violation then null; end;
end $$;
reset role;
do $$ begin
 if not exists(select 1 from public.shop_ai_spend_reservations where
  request_id='fc000000-0000-4000-8000-000000000092' and state='SETTLED' and actual_usd=0.0008)
 then raise exception 'F2 provider usage was lost'; end if;
 if not exists(select 1 from retail_private.credit_reservations where shop_id='fc000000-0000-4000-8000-000000000011'
  and operation='prompt' and state='REFUNDED' and amount=2)
 then raise exception 'F2 customer refund not recorded'; end if;
end $$;
-- Distinct platform admin, audited grant and compare-and-set rate update.
insert into retail_private.platform_admins(user_id)
values('fc000000-0000-4000-8000-000000000002');
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000002',true);
do $$
declare s constant uuid:='fc000000-0000-4000-8000-000000000011';
 k constant uuid:='fc000000-0000-4000-8000-000000000081'; v jsonb;
begin
 if public.retail_credit_admin_grant(s,k,20,'Verified pilot manual credit',now()-interval '1 hour') is distinct from true then raise exception 'admin grant failed'; end if;
 if public.retail_credit_admin_grant(s,k,20,'Verified pilot manual credit',now()-interval '1 hour') is distinct from true then raise exception 'admin grant replay failed'; end if;
 v:=public.retail_credit_admin_summary(s);
 if (v->>'balance')::integer is distinct from 110 then raise exception 'grant duplicated: %',v; end if;
 begin
  perform public.retail_credit_admin_grant(s,k,21,'Verified pilot manual credit',now()-interval '1 hour');
  raise exception 'changed grant replay accepted';
 exception when unique_violation then null; end;
 if public.retail_credit_admin_set_rate('campaign',10,11,'Verified pilot rate correction') is distinct from true then raise exception 'rate failed'; end if;
 begin
  perform public.retail_credit_admin_set_rate('campaign',10,12,'Stale candidate credit rate');
  raise exception 'stale price change accepted';
 exception when unique_violation then null; end;
end $$;
reset role;
do $$ begin
 if (select count(*) from retail_private.credit_rate_audit where operation='campaign' and old_credits=10 and new_credits=11)<>1 then raise exception 'missing rate audit'; end if;
end $$;
set local role service_role;
select set_config('request.jwt.claim.role','service_role',true);
do $$ begin
 if public.retail_credit_reserve('fc000000-0000-4000-8000-000000000011',
 'fc000000-0000-4000-8000-000000000001','campaign','fc000000-0000-4000-8000-000000000091',1) is distinct from 11::bigint
 then raise exception 'price update not applied'; end if;
end $$;
reset role;
-- Move subscription to a distinct current period. Refund remains in old wallet.
update public.shop_subscriptions set period_start=now()
 where shop_id='fc000000-0000-4000-8000-000000000011';
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000002',true);
do $$
declare s constant uuid:='fc000000-0000-4000-8000-000000000011';
begin
 if public.retail_credit_admin_grant(s,'fc000000-0000-4000-8000-000000000081',20,'Verified pilot manual credit',now()-interval '1 hour') is distinct from true then
  raise exception 'old committed grant replay failed'; end if;
 begin
  perform public.retail_credit_admin_grant(s,'fc000000-0000-4000-8000-000000000094',20,'Uncommitted old period grant',now()-interval '1 hour');
  raise exception 'stale new grant credited renewed wallet';
 exception when unique_violation then null; end;
end $$;
reset role;
set local role service_role;
do $$ begin
 if public.retail_credit_finish('fc000000-0000-4000-8000-000000000011','campaign',
 'fc000000-0000-4000-8000-000000000091',false) is distinct from true then raise exception 'late refund failed'; end if;
 if public.retail_credit_reserve('fc000000-0000-4000-8000-000000000011',
 'fc000000-0000-4000-8000-000000000001','campaign','fc000000-0000-4000-8000-000000000093',1) is distinct from 11::bigint
 then raise exception 'new period did not allocate allowance'; end if;
end $$;
reset role;
do $$ begin
 if (select balance from retail_private.credit_wallets where shop_id='fc000000-0000-4000-8000-000000000011'
 and period_start=now()-interval '1 hour') is distinct from 110::bigint then raise exception 'refund moved to new period'; end if;
 if (select balance from retail_private.credit_wallets where shop_id='fc000000-0000-4000-8000-000000000011'
 and period_start=now()) is distinct from 489::bigint then raise exception 'renewal allowance incorrect'; end if;
end $$;

set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000002',true);
do $$
declare s constant uuid:='fc000000-0000-4000-8000-000000000011'; v jsonb;
begin
 v:=public.retail_credit_admin_grant_receipt(s,'fc000000-0000-4000-8000-000000000081');
 if v->>'found' is distinct from 'true' or (v->>'amount')::integer is distinct from 20 or (v->>'period_start')::timestamptz is distinct from now()-interval '1 hour' then
  raise exception 'historical grant receipt incorrect: %',v; end if;
 v:=public.retail_credit_admin_grant_receipt(s,'fc000000-0000-4000-8000-000000000094');
 if v->>'found' is distinct from 'false' then raise exception 'uncommitted grant receipt invented'; end if;
 v:=public.retail_credit_admin_period_audit(s,now()-interval '1 hour');
 if v->>'consistent' is distinct from 'true' or (v->>'balance')::bigint is distinct from 110
    or (v->>'charged')::bigint is distinct from 10 or (v->>'held')::bigint is distinct from 0
    or (v->>'refunded')::bigint is distinct from 23 then raise exception 'historic wallet reconciliation failed: %',v; end if;
 v:=public.retail_credit_admin_period_audit(s,now());
 if v->>'consistent' is distinct from 'true' or (v->>'balance')::bigint is distinct from 489
    or (v->>'held')::bigint is distinct from 11 or (v->>'pending_count')::bigint is distinct from 1 then raise exception 'renewed wallet reconciliation failed: %',v; end if;
end $$;
reset role;


-- ROOT-only platform credit watch: stale holds, wallet drift and low balance.
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000001',true);
do $$ begin
 begin
  perform public.retail_credit_admin_watch(24);
  raise exception 'non-admin credit watch allowed';
 exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000002',true);
do $$
declare s constant text:='fc000000-0000-4000-8000-000000000011'; v jsonb;
begin
 begin
  perform public.retail_credit_admin_watch(0);
  raise exception 'invalid hold age accepted';
 exception when invalid_parameter_value then null; end;
 v:=public.retail_credit_admin_watch(24);
 if (v->>'hold_hours')::integer is distinct from 24 or (v->>'opted_in_shops')::bigint<1 then raise exception 'watch header wrong: %',v; end if;
 if exists(select 1 from jsonb_array_elements(v->'aged_shops') e where e->>'shop_id'=s) then raise exception 'fresh hold reported as aged: %',v; end if;
 if exists(select 1 from jsonb_array_elements(v->'drift') e where e->>'shop_id'=s) then raise exception 'consistent wallet reported as drift: %',v; end if;
 if exists(select 1 from jsonb_array_elements(v->'low_balance') e where e->>'shop_id'=s) then raise exception 'healthy wallet reported low: %',v; end if;
end $$;
reset role;
-- Simulate an abandoned 11-credit hold and an out-of-band balance corruption.
update retail_private.credit_reservations set created_at=now()-interval '48 hours'
 where shop_id='fc000000-0000-4000-8000-000000000011' and state='RESERVED';
update retail_private.credit_wallets set balance=40
 where shop_id='fc000000-0000-4000-8000-000000000011' and period_start=now();
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc000000-0000-4000-8000-000000000002',true);
do $$
declare s constant text:='fc000000-0000-4000-8000-000000000011'; v jsonb; e jsonb;
begin
 v:=public.retail_credit_admin_watch(24);
 select x into e from jsonb_array_elements(v->'aged_shops') x where x->>'shop_id'=s;
 if e is null or (e->>'holds')::bigint<>1 or (e->>'credits')::bigint<>11 then raise exception 'aged hold missed: %',v; end if;
 if (v->>'aged_hold_count')::bigint<1 or (v->>'aged_hold_credits')::bigint<11 then raise exception 'aged totals wrong: %',v; end if;
 select x into e from jsonb_array_elements(v->'drift') x where x->>'shop_id'=s;
 if e is null or (e->>'balance')::bigint<>40 or (e->>'expected_balance')::bigint<>489 then raise exception 'drift missed: %',v; end if;
 select x into e from jsonb_array_elements(v->'low_balance') x where x->>'shop_id'=s;
 if e is null or (e->>'allocated')::bigint<>500 then raise exception 'low balance missed: %',v; end if;
 v:=public.retail_credit_admin_watch(72);
 if exists(select 1 from jsonb_array_elements(v->'aged_shops') x where x->>'shop_id'=s) then raise exception 'hold age threshold ignored: %',v; end if;
end $$;
reset role;
-- Watch is read-only: nothing was released or repaired.
do $$ begin
 if not exists(select 1 from retail_private.credit_reservations where shop_id='fc000000-0000-4000-8000-000000000011'
   and state='RESERVED' and created_at<now()-interval '24 hours')
 or (select balance from retail_private.credit_wallets where shop_id='fc000000-0000-4000-8000-000000000011' and period_start=now()) is distinct from 40::bigint
 then raise exception 'watch changed ledger state'; end if;
end $$;

rollback;
\echo 'PASS feature1 credit pilot disabled default, reservation, replay, refund, terminal conflict and tenant checks'
