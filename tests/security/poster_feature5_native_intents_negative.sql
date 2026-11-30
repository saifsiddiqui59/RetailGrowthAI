-- Disposable SQL acceptance, no actual storage bytes or paid calls.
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
\ir ../../supabase/candidates/feature5_native_intents_20261130.sql
begin;
\if :{?f5_review_query}
select set_config('rgai.f5_review_query', :'f5_review_query', true) is not null as f5_query_supplied \gset
\endif
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values('f5500000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','native-f5-fixture@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','f5500000-0000-4000-8000-000000000001',true);
insert into public.shops(id,owner_user_id,name,slug) values('f5500000-0000-4000-8000-000000000011','f5500000-0000-4000-8000-000000000001','Native F5 fixture','native-f5-fixture');
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values('f5500000-0000-4000-8000-000000000012','f5500000-0000-4000-8000-000000000011','f5500000-0000-4000-8000-000000000001','Native fixture',current_date);
reset role;
update public.campaigns set status='DRAFT' where id='f5500000-0000-4000-8000-000000000012';
insert into retail_private.credit_controls(shop_id,enabled) values('f5500000-0000-4000-8000-000000000011',true);
insert into retail_private.feature57_controls(shop_id,enabled) values('f5500000-0000-4000-8000-000000000011',true);
set local role service_role;
do $$ begin
 begin
  perform retail_private.feature5_record_submission(gen_random_uuid(),gen_random_uuid(),gen_random_uuid(),repeat('a',64));
  raise exception 'Service role invoked private primitive';
 exception when insufficient_privilege then null; end;
end $$;
reset role;
do $$
declare s constant uuid:='f5500000-0000-4000-8000-000000000011'; a constant uuid:='f5500000-0000-4000-8000-000000000001'; c constant uuid:='f5500000-0000-4000-8000-000000000012';
 j constant uuid:='f5500000-0000-4000-8000-000000000021'; k constant uuid:='f5500000-0000-4000-8000-000000000022'; asset constant uuid:='f5500000-0000-4000-8000-000000000041';
 b constant text:=repeat('a',64); hash constant text:=repeat('b',64); evidence constant text:=repeat('c',64);
 row jsonb; tok uuid; path text; review record; matched bigint; review_query text;
begin
 perform retail_private.feature57_admit(j,s,c,a,'premium_motion_second','f5500000-0000-4000-8000-000000000031',b);
 row:=retail_private.feature57_claim(s,j); tok:=(row->>'attempt_token')::uuid;
 path:=s::text||'/renders/'||j::text||'/'||tok::text||'.mp4';
 if tok is null or retail_private.feature5_current_claim(s,j,tok,b) is distinct from row then raise exception 'Missing current lease'; end if;
 if retail_private.feature5_record_submission(gen_random_uuid(),j,tok,b)
 or retail_private.feature5_record_submission(s,j,gen_random_uuid(),b)
 or retail_private.feature5_record_submission(s,j,tok,repeat('d',64))
 or retail_private.feature5_record_import(s,j,tok,b,path,hash)
 then raise exception 'Invalid scope or premature import allowed'; end if;
 if not retail_private.feature5_record_submission(s,j,tok,b) then raise exception 'Initial submission missing'; end if;
 if retail_private.feature5_record_submission(s,j,tok,b) then raise exception 'Duplicate submission intent'; end if;
 if retail_private.feature5_record_import(s,j,tok,b,'foreign/path.mp4',hash)
 or not retail_private.feature5_record_import(s,j,tok,b,path,hash)
 or retail_private.feature5_record_import(s,j,tok,b,path,hash)
 then raise exception 'Import CAS invalid'; end if;
 if retail_private.feature5_settle_private(s,j,tok,b,asset,hash,1000,evidence) then raise exception 'Settled absent private media'; end if;
 -- Disposable metadata only; not actual Storage byte readback.
 insert into storage.objects(bucket_id,name,metadata) values('retailgrowth-media',path,'{"mimetype":"video/mp4","size":1000}');
 insert into public.media_assets(id,shop_id,created_by,storage_bucket,object_path,mime_type,source)
 values(asset,s,a,'retailgrowth-media',path,'video/mp4','GENERATED');
 if retail_private.feature5_settle_private(s,j,tok,b,asset,repeat('d',64),1000,evidence)
 or retail_private.feature5_settle_private(s,j,tok,b,asset,hash,1001,evidence)
 or retail_private.feature5_settle_private(s,j,tok,b,asset,hash,52428801,evidence)
 or not retail_private.feature5_settle_private(s,j,tok,b,asset,hash,1000,evidence)
 then raise exception 'Invalid private settlement'; end if;
 if retail_private.feature5_settle_private(s,j,tok,b,asset,hash,1000,evidence)
 or not exists(select 1 from retail_private.credit_reservations where job_id=j and state='CHARGED')
 or not exists(select 1 from retail_private.feature5_native_intents where job_id=j and phase='SETTLED' and output_asset_id=asset)
 then raise exception 'Settlement replay or charge state invalid'; end if;
 -- Dedicated consolidated workflow supplies the actual worker query. The
 -- standard local SQL test still runs all native transaction checks.
 review_query:=current_setting('rgai.f5_review_query',true);
 if review_query is not null and review_query<>'' then
  execute review_query into review using a,s,j;
  get diagnostics matched=row_count;
  if matched<>1 or review.output_asset_id is distinct from asset::text
     or review.media_sha256 is distinct from hash then
   raise exception 'Current owner private settlement query failed'; end if;
  execute review_query into review using gen_random_uuid(),s,j;
  get diagnostics matched=row_count;
  if matched<>0 then raise exception 'Foreign user private settlement query leaked'; end if;
  execute review_query into review using a,gen_random_uuid(),j;
  get diagnostics matched=row_count;
  if matched<>0 then raise exception 'Foreign shop private settlement query leaked'; end if;
  update public.shop_memberships set active=false where shop_id=s and user_id=a;
  execute review_query into review using a,s,j;
  get diagnostics matched=row_count;
  if matched<>0 then raise exception 'Revoked member private settlement query leaked'; end if;
  raise notice 'PASS actual F5 settlement reader SQL: owner, foreign user/shop and revoked membership';
 end if;
end $$;
-- Separate shop has insufficient trial wallet for two motion jobs; grant a
-- separate fixture shop in a future multi-job test. Reuse the first job only
-- for success; the second case rolls back independently below.
rollback;
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values('f5500000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','native-f5-unknown@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','f5500000-0000-4000-8000-000000000002',true);
insert into public.shops(id,owner_user_id,name,slug) values('f5500000-0000-4000-8000-000000000013','f5500000-0000-4000-8000-000000000002','Native unknown fixture','native-f5-unknown');
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values('f5500000-0000-4000-8000-000000000014','f5500000-0000-4000-8000-000000000013','f5500000-0000-4000-8000-000000000002','Unknown fixture',current_date);
reset role;
update public.campaigns set status='DRAFT' where id='f5500000-0000-4000-8000-000000000014';
insert into retail_private.credit_controls(shop_id,enabled) values('f5500000-0000-4000-8000-000000000013',true);
insert into retail_private.feature57_controls(shop_id,enabled) values('f5500000-0000-4000-8000-000000000013',true);
do $$
declare s constant uuid:='f5500000-0000-4000-8000-000000000013'; a constant uuid:='f5500000-0000-4000-8000-000000000002'; c constant uuid:='f5500000-0000-4000-8000-000000000014';
 j constant uuid:='f5500000-0000-4000-8000-000000000022'; b constant text:=repeat('a',64); tok uuid; row jsonb;
begin
 perform retail_private.feature57_admit(j,s,c,a,'premium_motion_second','f5500000-0000-4000-8000-000000000032',b);
 row:=retail_private.feature57_claim(s,j); tok:=(row->>'attempt_token')::uuid;
 if not retail_private.feature5_finish_error(s,j,tok,b,'RETRYABLE',repeat('c',64)) then
  raise exception 'Safe pre-submission retry denied'; end if;
 if not exists(select 1 from retail_private.credit_reservations where job_id=j and state='RESERVED') then
  raise exception 'Retry lost credit hold'; end if;
 row:=retail_private.feature57_claim(s,j);
 if row is null or (row->>'attempt_token')::uuid=tok then raise exception 'Retry reused old lease'; end if;
 tok:=(row->>'attempt_token')::uuid;
 if not retail_private.feature5_record_submission(s,j,tok,b) then raise exception 'Initial submission missing'; end if;
 update retail_private.credit_controls set enabled=false where shop_id=s;
 if retail_private.feature5_current_claim(s,j,tok,b) is not null
 or retail_private.feature5_record_submission(s,j,tok,b)
 or retail_private.feature5_record_import(s,j,tok,b,s::text||'/renders/'||j::text||'/'||tok::text||'.mp4',repeat('b',64))
 or retail_private.feature5_finish_error(s,j,gen_random_uuid(),b,'FAILED',repeat('c',64))
 then raise exception 'Rollback or stale token fence bypassed'; end if;
 if not retail_private.feature5_finish_error(s,j,tok,b,'RETRYABLE',repeat('c',64)) then raise exception 'Unknown transition denied during opt-out'; end if;
 update retail_private.credit_controls set enabled=true where shop_id=s;
 if not exists(select 1 from retail_private.feature57_attempt_history where job_id=j and attempt_token=tok and outcome='UNKNOWN') then
 raise exception 'Unknown attempt audit missing'; end if;
 if retail_private.feature57_claim(s,j) is not null
 or not exists(select 1 from retail_private.feature57_jobs where id=j and status='UNKNOWN')
 or not exists(select 1 from retail_private.credit_reservations where job_id=j and state='RESERVED')
 then raise exception 'Uncertain submission retried or refunded'; end if;
end $$;
rollback;
\echo 'PASS native F5 current claim, single-use intent, exact private metadata settlement and unknown credit hold'
