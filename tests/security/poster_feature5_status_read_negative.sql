-- Disposable SQL acceptance for the retailer-facing F5 motion status read.
-- Local fixture only: no hosted DB, storage bytes, provider or paid calls.
-- Named to sort after poster_feature5_native_intents_negative.sql: the shared
-- security job runs fixtures alphabetically and that fixture applies the
-- intents candidate unconditionally; this one only applies what is missing.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as disposable \gset
\if :disposable
\else
select 1/0;
\endif
select to_regclass('retail_private.credit_controls') is null as missing_credit \gset
\if :missing_credit
\ir ../../supabase/candidates/feature1_credit_pilot_20261129.sql
\endif
select to_regclass('retail_private.feature57_jobs') is null as missing_jobs \gset
\if :missing_jobs
\ir ../../supabase/candidates/feature57_credit_coordinator_20261129.sql
\endif
select to_regclass('retail_private.feature5_native_intents') is null as missing_intents \gset
\if :missing_intents
\ir ../../supabase/candidates/feature5_native_intents_20261130.sql
\endif
select to_regprocedure('public.feature5_motion_jobs(uuid,integer)') is null as missing_status \gset
\if :missing_status
\ir ../../supabase/candidates/feature5_motion_status_20261201.sql
\endif
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
('f5510000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f5-status-owner@example.invalid','!',now(),now()),
('f5510000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f5-status-foreign@example.invalid','!',now(),now()),
('f5510000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f5-status-viewer@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','f5510000-0000-4000-8000-000000000001',true);
insert into public.shops(id,owner_user_id,name,slug) values('f5510000-0000-4000-8000-000000000011','f5510000-0000-4000-8000-000000000001','F5 status shop A','f5-status-a');
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values('f5510000-0000-4000-8000-000000000012','f5510000-0000-4000-8000-000000000011','f5510000-0000-4000-8000-000000000001','Status fixture',current_date);
select set_config('request.jwt.claim.sub','f5510000-0000-4000-8000-000000000002',true);
insert into public.shops(id,owner_user_id,name,slug) values('f5510000-0000-4000-8000-000000000013','f5510000-0000-4000-8000-000000000002','F5 status shop B','f5-status-b');
reset role;
update public.campaigns set status='DRAFT' where id='f5510000-0000-4000-8000-000000000012';
insert into public.shop_memberships(shop_id,user_id,role,active) values('f5510000-0000-4000-8000-000000000011','f5510000-0000-4000-8000-000000000003','VIEWER',true)
on conflict (shop_id,user_id) do update set role='VIEWER',active=true;
insert into retail_private.credit_controls(shop_id,enabled) values('f5510000-0000-4000-8000-000000000011',true);
insert into retail_private.feature57_controls(shop_id,enabled) values('f5510000-0000-4000-8000-000000000011',true);
select retail_private.feature57_admit('f5510000-0000-4000-8000-000000000021','f5510000-0000-4000-8000-000000000011',
 'f5510000-0000-4000-8000-000000000012','f5510000-0000-4000-8000-000000000001','premium_motion_second',
 'f5510000-0000-4000-8000-000000000031',repeat('a',64)) is not null as admitted \gset
\if :admitted
\else
select 1/0;
\endif

-- Privilege boundary: anon and service_role cannot execute the reader.
set local role anon;
do $$ begin
 begin perform public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011'::uuid,20);
  raise exception 'Anon read motion status';
 exception when insufficient_privilege then null; end;
end $$;
reset role;
set local role service_role;
do $$ begin
 begin perform public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011'::uuid,20);
  raise exception 'Service role read motion status';
 exception when insufficient_privilege then null; end;
end $$;
reset role;

-- Owner sees the queued job with only retailer-safe keys.
set local role authenticated;
select set_config('request.jwt.claim.sub','f5510000-0000-4000-8000-000000000001',true);
do $$
declare r jsonb; e jsonb; k text;
begin
 r:=public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011',20);
 if jsonb_typeof(r)<>'array' or jsonb_array_length(r)<>1 then raise exception 'Owner job list wrong: %',r; end if;
 e:=r->0;
 if e->>'job_id'<>'f5510000-0000-4000-8000-000000000021' or e->>'status'<>'QUEUED'
 or (e->>'output_ready')::boolean or e->'output_asset_id'<>'null'::jsonb then raise exception 'Owner job wrong: %',e; end if;
 for k in select jsonb_object_keys(e) loop
  if k not in ('job_id','campaign_id','status','created_at','output_ready','output_asset_id') then
   raise exception 'Internal field leaked: %',k; end if;
 end loop;
 begin perform public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011',0); raise exception 'Zero limit accepted';
 exception when invalid_parameter_value then null; end;
 begin perform public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011',51); raise exception 'Oversized limit accepted';
 exception when invalid_parameter_value then null; end;
 begin perform public.feature5_motion_jobs(null,20); raise exception 'Null shop accepted';
 exception when invalid_parameter_value then null; end;
end $$;

-- Active viewer may read status of its own shop.
select set_config('request.jwt.claim.sub','f5510000-0000-4000-8000-000000000003',true);
do $$ begin
 if jsonb_array_length(public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011',20))<>1 then
  raise exception 'Viewer status read failed'; end if;
end $$;

-- Foreign shop owner is denied for shop A and sees nothing in its own shop.
select set_config('request.jwt.claim.sub','f5510000-0000-4000-8000-000000000002',true);
do $$ begin
 begin perform public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011',20);
  raise exception 'Foreign user read shop A motion status';
 exception when insufficient_privilege then null; end;
 if public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000013',20)<>'[]'::jsonb then
  raise exception 'Shop A job leaked into shop B'; end if;
end $$;

-- Missing JWT subject is denied.
select set_config('request.jwt.claim.sub','',true);
do $$ begin
 begin perform public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011',20);
  raise exception 'Unauthenticated status read';
 exception when insufficient_privilege then null; end;
end $$;
reset role;

-- A claimed job is reported as RUNNING without lease/attempt details.
select (retail_private.feature57_claim('f5510000-0000-4000-8000-000000000011','f5510000-0000-4000-8000-000000000021') is not null) as claimed \gset
\if :claimed
\else
select 1/0;
\endif
set local role authenticated;
select set_config('request.jwt.claim.sub','f5510000-0000-4000-8000-000000000001',true);
do $$ declare e jsonb; begin
 e:=public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011',20)->0;
 if e->>'status'<>'RUNNING' or e ? 'attempt_token' or e ? 'lease_until' or e ? 'binding_sha256' then
  raise exception 'Running job exposure wrong: %',e; end if;
end $$;
reset role;

-- Revoked membership loses read access immediately.
update public.shop_memberships set active=false
 where shop_id='f5510000-0000-4000-8000-000000000011' and user_id='f5510000-0000-4000-8000-000000000003';
set local role authenticated;
select set_config('request.jwt.claim.sub','f5510000-0000-4000-8000-000000000003',true);
do $$ begin
 begin perform public.feature5_motion_jobs('f5510000-0000-4000-8000-000000000011',20);
  raise exception 'Revoked viewer read motion status';
 exception when insufficient_privilege then null; end;
end $$;
reset role;
rollback;
\echo 'PASS F5 motion status read: owner/viewer, foreign, anon, service_role, revoked, limits and no internal fields'
