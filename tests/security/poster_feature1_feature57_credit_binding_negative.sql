-- Disposable SQL only: exact feature billing contract, NOT a hosted worker.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as credit_disposable \gset
\if :credit_disposable
\else
select 1/0;
\endif
select to_regclass('retail_private.credit_controls') is null as credit_candidate_missing \gset
\if :credit_candidate_missing
\ir ../../supabase/candidates/feature1_credit_pilot_20261129.sql
\endif
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values
('fc570000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','credit-f57@example.invalid','!',now(),now()),
('fc570000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','credit-f57-foreign@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc570000-0000-4000-8000-000000000001',true);
insert into public.shops(id,owner_user_id,name,slug)
 values('fc570000-0000-4000-8000-000000000011','fc570000-0000-4000-8000-000000000001','Credit F57','credit-f57-fixture');
do $$ begin
 begin
  perform retail_private.credit_feature_admit('fc570000-0000-4000-8000-000000000011','fc570000-0000-4000-8000-000000000001','intelligent_edit','fc570000-0000-4000-8000-000000000021',1,repeat('a',64));
  raise exception 'browser invoked private admission';
 exception when insufficient_privilege then null; end;
end $$;
reset role;
-- This fixture-only table stands in for the future coordinator-owned durable
-- job transaction. The actual credit functions are exercised in real Postgres.
create temp table f57_job_fixture(job_id uuid primary key,receipt_id uuid not null,state text not null);
do $$
declare s constant uuid:='fc570000-0000-4000-8000-000000000011';
 a constant uuid:='fc570000-0000-4000-8000-000000000001';
 m constant uuid:='fc570000-0000-4000-8000-000000000021';
begin
 begin
  perform retail_private.credit_feature_admit(s,a,'premium_motion_second',m,5,repeat('a',64));
  raise exception 'disabled feature admission accepted';
 exception when sqlstate 'RG001' then null; end;
end $$;
insert into retail_private.credit_controls(shop_id,enabled) values('fc570000-0000-4000-8000-000000000011',true);
set local role service_role;
select set_config('request.jwt.claim.role','service_role',true);
do $$
declare s constant uuid:='fc570000-0000-4000-8000-000000000011';
 a constant uuid:='fc570000-0000-4000-8000-000000000001';
 j constant uuid:='fc570000-0000-4000-8000-000000000021';
begin
 begin
  perform public.retail_credit_reserve(s,a,'premium_motion_second',j,5);
  raise exception 'standalone premium debit accepted';
 exception when insufficient_privilege then null; end;
 begin
  perform retail_private.credit_feature_admit(s,a,'intelligent_edit',j,1,repeat('a',64));
  raise exception 'service role called private admission outside coordinator';
 exception when insufficient_privilege then null; end;
 begin
  perform public.retail_credit_finish(s,'intelligent_edit',j,true);
  raise exception 'standalone feature settlement accepted';
 exception when insufficient_privilege then null; end;
end $$;
reset role;
do $$
declare s constant uuid:='fc570000-0000-4000-8000-000000000011';
 a constant uuid:='fc570000-0000-4000-8000-000000000001';
 m constant uuid:='fc570000-0000-4000-8000-000000000021';
 e constant uuid:='fc570000-0000-4000-8000-000000000022';
 x constant uuid:='fc570000-0000-4000-8000-000000000023';
 mr uuid; er uuid;
begin
 -- The real ledger debit and job insertion must roll back together.
 begin
  mr:=retail_private.credit_feature_admit(s,a,'premium_motion_second',m,5,repeat('a',64));
  insert into f57_job_fixture values(m,mr,'QUEUED');
  raise exception 'synthetic coordinator transaction rollback' using errcode='P0570';
 exception when sqlstate 'P0570' then null; end;
 if exists(select 1 from retail_private.credit_reservations where shop_id=s) or exists(select 1 from f57_job_fixture)
  then raise exception 'failed job transaction stranded credit'; end if;
 begin
  perform retail_private.credit_feature_admit(s,a,'premium_motion_second',m,2,repeat('a',64));
  raise exception 'unverified duration accepted';
 exception when invalid_parameter_value then null; end;
 begin
  perform retail_private.credit_feature_admit(s,'fc570000-0000-4000-8000-000000000002','intelligent_edit',e,1,repeat('b',64));
  raise exception 'foreign actor admitted';
 exception when insufficient_privilege then null; end;
 mr:=retail_private.credit_feature_admit(s,a,'premium_motion_second',m,5,repeat('a',64));
 insert into f57_job_fixture values(m,mr,'QUEUED');
 if retail_private.credit_feature_admit(s,a,'premium_motion_second',m,5,repeat('a',64)) is distinct from mr then raise exception 'F5 retry changed receipt'; end if;
 begin
  perform retail_private.credit_feature_admit(s,a,'premium_motion_second',m,5,repeat('c',64));
  raise exception 'changed creative binding accepted';
 exception when unique_violation then null; end;
 er:=retail_private.credit_feature_admit(s,a,'intelligent_edit',e,1,repeat('b',64));
 insert into f57_job_fixture values(e,er,'QUEUED');
 if mr=er or (select balance from retail_private.credit_wallets where shop_id=s) is distinct from 15::bigint then raise exception 'wrong shared wallet hold'; end if;
 begin
  perform retail_private.credit_feature_admit(s,a,'premium_motion_second',x,5,repeat('c',64));
  raise exception 'shared-wallet overspend accepted';
 exception when sqlstate 'RG002' then null; end;
 if not retail_private.credit_feature_current(s,'premium_motion_second',m,mr,repeat('a',64))
  or retail_private.credit_feature_current(s,'premium_motion_second',m,er,repeat('a',64))
  or retail_private.credit_feature_current(s,'intelligent_edit',e,er,repeat('a',64)) then raise exception 'receipt scope mismatch'; end if;
 if retail_private.credit_feature_finish(s,'premium_motion_second',m,mr,repeat('a',64),'UNKNOWN',null) is distinct from false
  or retail_private.credit_feature_finish(s,'intelligent_edit',e,er,repeat('b',64),'RETRYABLE',null) is distinct from false then raise exception 'ambiguous outcome settled'; end if;
 begin
  perform retail_private.credit_feature_finish(s,'premium_motion_second',m,er,repeat('a',64),'SUCCEEDED',repeat('d',64));
  raise exception 'wrong receipt accepted';
 exception when insufficient_privilege then null; end;
 begin
  perform retail_private.credit_feature_finish(s,'premium_motion_second',m,mr,repeat('a',64),'SUCCEEDED',null);
  raise exception 'missing terminal evidence accepted';
 exception when invalid_parameter_value then null; end;
 begin
  update f57_job_fixture set state='SUCCEEDED' where job_id=m;
  perform retail_private.credit_feature_finish(s,'premium_motion_second',m,mr,repeat('a',64),'SUCCEEDED',repeat('d',64));
  raise exception 'synthetic terminal transaction rollback' using errcode='P0570';
 exception when sqlstate 'P0570' then null; end;
 if not retail_private.credit_feature_current(s,'premium_motion_second',m,mr,repeat('a',64))
  or (select state from f57_job_fixture where job_id=m)<>'QUEUED' then raise exception 'terminal rollback lost hold'; end if;
 update f57_job_fixture set state='SUCCEEDED' where job_id=m;
 if retail_private.credit_feature_finish(s,'premium_motion_second',m,mr,repeat('a',64),'SUCCEEDED',repeat('d',64)) is distinct from true then raise exception 'F5 settlement failed'; end if;
 if retail_private.credit_feature_finish(s,'premium_motion_second',m,mr,repeat('a',64),'SUCCEEDED',repeat('d',64)) is distinct from true then raise exception 'F5 exact settlement replay failed'; end if;
 begin
  perform retail_private.credit_feature_finish(s,'premium_motion_second',m,mr,repeat('a',64),'SUCCEEDED',repeat('e',64));
  raise exception 'changed terminal evidence accepted';
 exception when unique_violation then null; end;
 begin
  perform retail_private.credit_feature_finish(s,'premium_motion_second',m,mr,repeat('a',64),'FAILED',repeat('d',64));
  raise exception 'opposite terminal outcome accepted';
 exception when unique_violation then null; end;
 update f57_job_fixture set state='FAILED' where job_id=e;
 if retail_private.credit_feature_finish(s,'intelligent_edit',e,er,repeat('b',64),'FAILED',repeat('f',64)) is distinct from true then raise exception 'F7 refund failed'; end if;
 if retail_private.credit_feature_finish(s,'intelligent_edit',e,er,repeat('b',64),'FAILED',repeat('f',64)) is distinct from true then raise exception 'F7 refund replay failed'; end if;
 if (select balance from retail_private.credit_wallets where shop_id=s) is distinct from 25::bigint
  or (select count(*) from retail_private.credit_reservations where shop_id=s and state='CHARGED' and amount=75)<>1
  or (select count(*) from retail_private.credit_reservations where shop_id=s and state='REFUNDED' and amount=10)<>1
  or retail_private.credit_feature_current(s,'premium_motion_second',m,mr,repeat('a',64))
 then raise exception 'F5/F7 shared wallet terminal invariant incorrect'; end if;
end $$;
rollback;
\echo 'PASS F5/F7 private credit binding: atomic rollback, exact receipt, shared wallet, uncertainty, terminal replay'
