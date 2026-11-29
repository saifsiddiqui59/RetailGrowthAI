-- Disposable CI only. Included via the existing poster*.sql security glob.
-- Verify disabled default, then test the opt-in accounting against isolated fixture.
\set ON_ERROR_STOP on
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
 begin
   perform public.retail_credit_reserve('fc000000-0000-4000-8000-000000000011',
    'fc000000-0000-4000-8000-000000000001','campaign','fc000000-0000-4000-8000-000000000021',1);
   raise exception 'browser reserved directly';
 exception when insufficient_privilege then null; end;
 begin
   perform public.retail_credit_admin_grant('fc000000-0000-4000-8000-000000000011',
    'fc000000-0000-4000-8000-000000000088',50,'Unauthorised grant attempt');
   raise exception 'browser granted credits';
 exception when insufficient_privilege then null; end;
end $$;
reset role;
insert into retail_private.credit_controls(shop_id,enabled)
 values('fc000000-0000-4000-8000-000000000011',true);
set local role service_role;
select set_config('request.jwt.claim.role','service_role',true);
do $$
declare s constant uuid:='fc000000-0000-4000-8000-000000000011';
 a constant uuid:='fc000000-0000-4000-8000-000000000001';
 j constant uuid:='fc000000-0000-4000-8000-000000000021';
begin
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
end $$;
reset role;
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
end $$;
rollback;
\echo 'PASS feature1 credit pilot disabled default, reservation, replay, refund, terminal conflict and tenant checks'
