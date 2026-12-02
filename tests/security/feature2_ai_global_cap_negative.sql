-- Feature 2 hard global AI USD cap, disposable PostgreSQL only. Every fixture rolls back.
\set ON_ERROR_STOP on
begin;

do $preflight$
begin
  if to_regclass('retail_private.feature2_ai_global_cap') is null then
    raise exception 'Global AI cap table missing';
  end if;
  if (select cap_usd from retail_private.feature2_ai_global_cap) <> 5 then
    raise exception 'Global AI cap is not USD 5';
  end if;
  if has_table_privilege('authenticated','retail_private.feature2_ai_global_cap','SELECT')
     or has_table_privilege('service_role','retail_private.feature2_ai_global_cap','UPDATE')
     or has_table_privilege('anon','retail_private.feature2_ai_global_cap','SELECT') then
    raise exception 'Global AI cap is reachable by an API role';
  end if;
  if not exists (select 1 from pg_catalog.pg_trigger t
                  where t.tgname='feature2_ai_global_cap_guard'
                    and t.tgrelid='public.shop_ai_spend_reservations'::regclass
                    and t.tgenabled='O') then
    raise exception 'Global AI cap trigger missing or disabled';
  end if;
end
$preflight$;

insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values ('f2c40000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000',
 'authenticated','authenticated','f2-ai-cap-owner@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims',
 '{"role":"authenticated","sub":"f2c40000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('f2c40000-0000-4000-8000-0000000000aa','f2c40000-0000-4000-8000-000000000001',
       'Isolated AI global cap shop','f2-ai-global-cap-negative-ci');
reset role;

-- Lower the cap to 6 cents for the test (lowering is allowed, raising is not).
update retail_private.feature2_ai_global_cap set cap_usd=0.06;

insert into public.shop_ai_spend_reservations
  (shop_id,request_id,actor_id,operation,period_start,reserved_usd)
values ('f2c40000-0000-4000-8000-0000000000aa',gen_random_uuid(),
        'f2c40000-0000-4000-8000-000000000001','campaign_copy',now(),0.05);

do $cap$
begin
  begin
    insert into public.shop_ai_spend_reservations
      (shop_id,request_id,actor_id,operation,period_start,reserved_usd)
    values ('f2c40000-0000-4000-8000-0000000000aa',gen_random_uuid(),
            'f2c40000-0000-4000-8000-000000000001','prompt',now(),0.02);
    raise exception 'Reservation above the global cap was accepted';
  exception when sqlstate 'RG004' then null;
  end;
  begin
    update retail_private.feature2_ai_global_cap set cap_usd=5;
    raise exception 'Global cap was raised in place';
  exception when insufficient_privilege then null;
  end;
end
$cap$;

-- A settled lower actual frees headroom; a 0.01 reservation then fits.
update public.shop_ai_spend_reservations set state='SETTLED', actual_usd=0.01
 where shop_id='f2c40000-0000-4000-8000-0000000000aa';
insert into public.shop_ai_spend_reservations
  (shop_id,request_id,actor_id,operation,period_start,reserved_usd)
values ('f2c40000-0000-4000-8000-0000000000aa',gen_random_uuid(),
        'f2c40000-0000-4000-8000-000000000001','prompt',now(),0.05);

rollback;
select 'F2_AI_GLOBAL_CAP_NEGATIVE=PASS';
