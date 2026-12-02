-- Disposable local Supabase only. A system-failed job gives back its Trial
-- quota slot exactly once (audited); user-caused failures, restarts, the
-- per-period cap and browser access are refused.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as disposable \gset
\if :disposable
\else
select 1/0;
\endif
select to_regclass('public.feature4_creative_plans') is null as feature4_plans_missing \gset
\if :feature4_plans_missing
\i supabase/candidates/feature4_reviewed_cpu_plans_20261121.sql
\endif
select to_regclass('public.feature4_cpu_render_jobs') is null as feature4_jobs_missing \gset
\if :feature4_jobs_missing
\i supabase/candidates/feature4_cpu_render_jobs_20261121.sql
\i supabase/candidates/feature4_cpu_worker_claim_20261122.sql
\i supabase/candidates/feature4_cpu_worker_outbox_20261122.sql
\i supabase/candidates/feature4_cpu_worker_finish_20261122.sql
\i supabase/candidates/feature4_cpu_worker_poison_20261122.sql
\endif
\i supabase/candidates/trial_quota_auto_refund_20261202.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9a010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','qr-owner@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9a010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9a000000-0000-4000-8000-000000000001','9a010000-0000-4000-8000-000000000001','Quota refund shop','rg-qr-owner');
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values
 ('9a100000-0000-4000-8000-000000000001','9a000000-0000-4000-8000-000000000001','9a010000-0000-4000-8000-000000000001','QR 1',current_date),
 ('9a100000-0000-4000-8000-000000000002','9a000000-0000-4000-8000-000000000001','9a010000-0000-4000-8000-000000000001','QR 2',current_date);
-- Trial is full.
do $$ declare full_ok boolean:=false; begin
  begin
    insert into public.campaigns(id,shop_id,created_by,brief,start_date) values
     ('9a100000-0000-4000-8000-000000000003','9a000000-0000-4000-8000-000000000001','9a010000-0000-4000-8000-000000000001','QR 3',current_date);
  exception when sqlstate 'RG002' then full_ok:=true; end;
  if not full_ok then raise exception 'FAIL: Trial quota not full before refund'; end if;
end $$;
-- Browser cannot read the audit, call the operator refund, or forge a refund.
do $$ declare denied int:=0; begin
  begin perform 1 from retail_private.quota_refunds; exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.retail_quota_refund_failed_job('campaign','9a100000-0000-4000-8000-000000000001');
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform retail_private.quota_refund_decide('campaigns','9a100000-0000-4000-8000-000000000001','9a000000-0000-4000-8000-000000000001',null,'operator');
  exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>3 then raise exception 'FAIL: browser reached refund path (%)',denied; end if;
end $$;
reset role;

create function pg_temp.slots() returns bigint language sql as
 $$ select count(*) from public.shop_usage_reservations
    where shop_id='9a000000-0000-4000-8000-000000000001' and operation='campaign' $$;

-- 1. System failure refunds the slot once.
update public.campaigns set status='FAILED',planning_error_code='FOUNDRY_METERED_CALL_DENIED_OR_UNCERTAIN'
 where id='9a100000-0000-4000-8000-000000000001';
do $$ begin
  if pg_temp.slots()<>1 or (select outcome||'/'||decided_by from retail_private.quota_refunds
      where operation='campaign' and job_id='9a100000-0000-4000-8000-000000000001')<>'REFUNDED/auto'
  then raise exception 'FAIL: system failure not refunded'; end if;
end $$;
-- Same job cannot be refunded twice, and cannot restart without a slot.
do $$ declare blocked boolean:=false; begin
  begin update public.campaigns set status='PLANNING' where id='9a100000-0000-4000-8000-000000000001';
  exception when unique_violation then blocked:=true; end;
  if not blocked then raise exception 'FAIL: refunded job restarted'; end if;
end $$;

-- 2. Retry now fits in the freed slot.
set local role authenticated;
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values
 ('9a100000-0000-4000-8000-000000000003','9a000000-0000-4000-8000-000000000001','9a010000-0000-4000-8000-000000000001','QR 3',current_date);
reset role;

-- 3. User-caused failure keeps the slot; operator refund is idempotent.
update public.campaigns set status='FAILED',planning_error_code='ACCESS_REVOKED'
 where id='9a100000-0000-4000-8000-000000000002';
do $$ begin
  if pg_temp.slots()<>2 or (select outcome from retail_private.quota_refunds
      where job_id='9a100000-0000-4000-8000-000000000002')<>'USER_ERROR'
  then raise exception 'FAIL: user error refunded'; end if;
end $$;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare a jsonb; b jsonb; begin
  a:=public.retail_quota_refund_failed_job('campaign','9a100000-0000-4000-8000-000000000002');
  b:=public.retail_quota_refund_failed_job('campaign','9a100000-0000-4000-8000-000000000002');
  if a->>'outcome'<>'REFUNDED' or b->>'outcome'<>'REFUNDED' then raise exception 'FAIL: operator refund %/%',a,b; end if;
  -- Only FAILED jobs.
  begin perform public.retail_quota_refund_failed_job('campaign','9a100000-0000-4000-8000-000000000003');
    raise exception 'FAIL: operator refunded a live job';
  exception when invalid_parameter_value then null; end;
end $$;
reset role;
do $$ begin
  if pg_temp.slots()<>1 or (select count(*) from retail_private.quota_refunds
      where shop_id='9a000000-0000-4000-8000-000000000001')<>2
    or (select decided_by from retail_private.quota_refunds where job_id='9a100000-0000-4000-8000-000000000002')<>'operator'
  then raise exception 'FAIL: operator refund not single and audited'; end if;
end $$;

-- 4. Automatic refunds stop at the per-period cap (3).
update public.campaigns set status='FAILED',planning_error_code='PLANNING_FAILED'
 where id='9a100000-0000-4000-8000-000000000003';
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9a010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values
 ('9a100000-0000-4000-8000-000000000004','9a000000-0000-4000-8000-000000000001','9a010000-0000-4000-8000-000000000001','QR 4',current_date),
 ('9a100000-0000-4000-8000-000000000005','9a000000-0000-4000-8000-000000000001','9a010000-0000-4000-8000-000000000001','QR 5',current_date);
reset role;
update public.campaigns set status='FAILED',planning_error_code='RETRY_EXHAUSTED'
 where id='9a100000-0000-4000-8000-000000000004';
update public.campaigns set status='FAILED',planning_error_code='RETRY_EXHAUSTED'
 where id='9a100000-0000-4000-8000-000000000005';
do $$ begin
  if (select outcome from retail_private.quota_refunds where job_id='9a100000-0000-4000-8000-000000000004')<>'REFUNDED'
    or (select outcome from retail_private.quota_refunds where job_id='9a100000-0000-4000-8000-000000000005')<>'CAP_REACHED'
    or pg_temp.slots()<>1
  then raise exception 'FAIL: per-period cap not enforced'; end if;
  if (select count(*) from pg_trigger where not tgisinternal and tgname in
      ('quota_refund_campaign','quota_refund_render','quota_refund_cpu_render'))<>3
  then raise exception 'FAIL: refund triggers missing'; end if;
end $$;
rollback;
select 'PASS: Trial quota auto-refund boundaries' as result;
