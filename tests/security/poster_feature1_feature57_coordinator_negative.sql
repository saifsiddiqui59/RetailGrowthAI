-- Actual durable coordinator candidate acceptance, disposable only.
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
\ir ../../supabase/candidates/feature57_credit_coordinator_20261129.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values('fc580000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','credit-coordinator@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc580000-0000-4000-8000-000000000001',true);
insert into public.shops(id,owner_user_id,name,slug) values('fc580000-0000-4000-8000-000000000011','fc580000-0000-4000-8000-000000000001','Coordinator fixture','credit-coordinator-fixture');
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values('fc580000-0000-4000-8000-000000000012','fc580000-0000-4000-8000-000000000011','fc580000-0000-4000-8000-000000000001','Coordinator fixture',current_date);
reset role;
update public.campaigns set status='DRAFT' where id='fc580000-0000-4000-8000-000000000012';
insert into retail_private.credit_controls(shop_id,enabled) values('fc580000-0000-4000-8000-000000000011',true);
insert into retail_private.feature57_controls(shop_id) values('fc580000-0000-4000-8000-000000000011');
do $$
declare s constant uuid:='fc580000-0000-4000-8000-000000000011'; a constant uuid:='fc580000-0000-4000-8000-000000000001'; c constant uuid:='fc580000-0000-4000-8000-000000000012'; m constant uuid:='fc580000-0000-4000-8000-000000000021'; ap constant uuid:='fc580000-0000-4000-8000-000000000031';
begin
 begin
  perform retail_private.feature57_admit(m,s,c,a,'premium_motion_second',ap,repeat('a',64));
  raise exception 'disabled coordinator accepted';
 exception when sqlstate 'RG001' then null; end;
end $$;
update retail_private.feature57_controls set enabled=true where shop_id='fc580000-0000-4000-8000-000000000011';
set local role service_role;
do $$ begin
 begin
  perform retail_private.feature57_claim('fc580000-0000-4000-8000-000000000011','fc580000-0000-4000-8000-000000000021');
  raise exception 'service role directly invoked private coordinator';
 exception when insufficient_privilege then null; end;
end $$;
reset role;
do $$
declare s constant uuid:='fc580000-0000-4000-8000-000000000011'; a constant uuid:='fc580000-0000-4000-8000-000000000001'; c constant uuid:='fc580000-0000-4000-8000-000000000012';
 m constant uuid:='fc580000-0000-4000-8000-000000000021'; e constant uuid:='fc580000-0000-4000-8000-000000000022'; x constant uuid:='fc580000-0000-4000-8000-000000000023';
 ap constant uuid:='fc580000-0000-4000-8000-000000000031'; ae constant uuid:='fc580000-0000-4000-8000-000000000032'; ax constant uuid:='fc580000-0000-4000-8000-000000000033';
 v jsonb; tok uuid; oldtok uuid;
begin
 if retail_private.feature57_admit(m,s,c,a,'premium_motion_second',ap,repeat('a',64)) is distinct from m then raise exception 'F5 admission missing'; end if;
 if retail_private.feature57_admit(m,s,c,a,'premium_motion_second',ap,repeat('a',64)) is distinct from m then raise exception 'F5 replay missing'; end if;
 begin
  perform retail_private.feature57_admit(x,s,c,a,'premium_motion_second',ap,repeat('b',64));
  raise exception 'duplicate approval accepted';
 exception when unique_violation then null; end;
 perform retail_private.feature57_admit(e,s,c,a,'intelligent_edit',ae,repeat('b',64));
 if (select balance from retail_private.credit_wallets where shop_id=s) is distinct from 15::bigint then raise exception 'wallet double debit'; end if;
 update retail_private.credit_controls set enabled=false where shop_id=s;
 if retail_private.feature57_claim(s,m) is not null then raise exception 'Claim allowed during rollback'; end if;
 update retail_private.credit_controls set enabled=true where shop_id=s;
 v:=retail_private.feature57_claim(s,m); tok:=(v->>'attempt_token')::uuid;
 if tok is null or (v->>'credit_reservation_id')::uuid is distinct from (select credit_receipt from retail_private.feature57_jobs where id=m) then raise exception 'invalid claim receipt'; end if;
 if retail_private.feature57_claim(s,m) is not null then raise exception 'duplicate claim'; end if;
 if retail_private.feature57_finish(s,m,gen_random_uuid(),'SUCCEEDED',repeat('d',64)) then raise exception 'stale worker completed'; end if;
 update retail_private.credit_controls set enabled=false where shop_id=s;
 if not retail_private.feature57_finish(s,m,tok,'SUCCEEDED',repeat('d',64)) then raise exception 'Existing hold could not settle during rollback'; end if;
 update retail_private.credit_controls set enabled=true where shop_id=s;
 if not retail_private.feature57_cancel_unstarted(s,e,repeat('e',64)) then raise exception 'F7 cancel failed'; end if;
 if (select balance from retail_private.credit_wallets where shop_id=s) is distinct from 25::bigint then raise exception 'refund not exact'; end if;
 perform retail_private.feature57_admit(x,s,c,a,'intelligent_edit',ax,repeat('c',64));
 v:=retail_private.feature57_claim(s,x); oldtok:=(v->>'attempt_token')::uuid;
 if not retail_private.feature57_finish(s,x,oldtok,'RETRYABLE',repeat('f',64)) then raise exception 'proven retry failed'; end if;
 v:=retail_private.feature57_claim(s,x); tok:=(v->>'attempt_token')::uuid;
 if tok is null or tok=oldtok then raise exception 'retry fence not rotated'; end if;
 if retail_private.feature57_finish(s,x,oldtok,'FAILED',repeat('d',64)) then raise exception 'stale refund accepted'; end if;
 update retail_private.feature57_jobs set lease_until=now()-interval '1 second' where id=x;
 if retail_private.feature57_claim(s,x) is not null then raise exception 'expired ambiguous claim retried'; end if;
 if retail_private.feature57_cancel_unstarted(s,x,repeat('e',64)) then raise exception 'ambiguous job refunded'; end if;
 if (select status from retail_private.feature57_jobs where id=x)<>'UNKNOWN'
 or (select balance from retail_private.credit_wallets where shop_id=s) is distinct from 15::bigint
 or not exists(select 1 from retail_private.credit_reservations where shop_id=s and job_id=x and state='RESERVED')
 then raise exception 'unknown hold lost'; end if;
 if not exists(select 1 from retail_private.feature57_attempt_history where job_id=x and attempt_token=tok
  and attempt_no=2 and outcome='UNKNOWN' and ended_at is not null)
 or not exists(select 1 from retail_private.feature57_attempt_history where job_id=x and attempt_token=oldtok
  and outcome='RETRYABLE' and evidence_sha256=repeat('f',64)) then raise exception 'Attempt history missing'; end if;
 if has_function_privilege('authenticated','retail_private.feature57_reconcile_unknown(uuid,uuid,uuid,uuid,text,text,text)','EXECUTE')
 or has_function_privilege('service_role','retail_private.feature57_reconcile_unknown(uuid,uuid,uuid,uuid,text,text,text)','EXECUTE')
 then raise exception 'Direct unknown settlement exposed'; end if;
 if retail_private.feature57_reconcile_unknown(s,x,oldtok,(v->>'credit_reservation_id')::uuid,repeat('c',64),'FAILED',repeat('e',64))
 or retail_private.feature57_reconcile_unknown(s,x,tok,gen_random_uuid(),repeat('c',64),'FAILED',repeat('e',64))
 or retail_private.feature57_reconcile_unknown(s,x,tok,(v->>'credit_reservation_id')::uuid,repeat('c',64),'FAILED',null)
 then raise exception 'Invalid reconciliation accepted'; end if;
 -- Synthetic trusted terminal evidence: actual provider proof remains a hosted gate.
 if not retail_private.feature57_reconcile_unknown(s,x,tok,(v->>'credit_reservation_id')::uuid,repeat('c',64),'FAILED',repeat('e',64))
 or not retail_private.feature57_reconcile_unknown(s,x,tok,(v->>'credit_reservation_id')::uuid,repeat('c',64),'FAILED',repeat('e',64))
 or retail_private.feature57_reconcile_unknown(s,x,tok,(v->>'credit_reservation_id')::uuid,repeat('c',64),'SUCCEEDED',repeat('e',64))
 then raise exception 'Reconciliation replay or conflict failed'; end if;
 if (select balance from retail_private.credit_wallets where shop_id=s) is distinct from 25::bigint
 or not exists(select 1 from retail_private.feature57_attempt_history where job_id=x and attempt_token=tok
 and resolution='FAILED' and resolution_evidence=repeat('e',64)) then raise exception 'Reconciled refund not exact'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','fc580000-0000-4000-8000-000000000001',true);
do $denied$ begin
 begin
  perform public.retail_credit_admin_pending('fc580000-0000-4000-8000-000000000011');
  raise exception 'Non-ROOT pending inventory exposed';
 exception when insufficient_privilege then null; end;
end $denied$;
reset role;
insert into retail_private.platform_admins(user_id) values('fc580000-0000-4000-8000-000000000001');
set local role authenticated;
do $inventory$ declare v jsonb; begin
 v:=public.retail_credit_admin_pending('fc580000-0000-4000-8000-000000000011');
 if v->>'pending_count' is distinct from '0' or v->'items' is distinct from '[]'::jsonb then
 raise exception 'Reconciled inventory mismatch'; end if;
end $inventory$;
reset role;
rollback;
\echo 'PASS feature57 durable coordinator admission, claim fence, terminal charge/refund and unknown hold'
