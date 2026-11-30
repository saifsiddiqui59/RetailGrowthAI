-- Run parent approval fixture with credit-specific assertions before rights revocation.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as disposable \gset
\if :disposable
\else
select 1/0;
\endif
select to_regclass('retail_private.credit_controls') is null as credit_missing \gset
\if :credit_missing
\i supabase/candidates/feature1_credit_pilot_20261129.sql
\endif
select to_regclass('retail_private.feature57_jobs') is null as coordinator_missing \gset
\if :coordinator_missing
\i supabase/candidates/feature57_credit_coordinator_20261129.sql
\endif
-- Disposable local Supabase only. No hosted writes. Storage rows and source
-- digests are synthetic DB fixtures, not actual verified media.
\set ON_ERROR_STOP on
\i supabase/candidates/feature7_private_video_review_20261130.sql
\i supabase/candidates/feature7_credit_integration_20261130.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values
 ('f7010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f7-owner@example.invalid','!',now(),now()),
 ('f7010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f7-foreign@example.invalid','!',now(),now()),
 ('f7010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f7-viewer@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('f7000000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001','F7 source owner','rg-f7-owner');
insert into public.shop_memberships(shop_id,user_id,role)
values('f7000000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000003','VIEWER');
insert into public.campaigns(id,shop_id,created_by,brief,start_date)
values('f7100000-0000-4000-8000-000000000001','f7000000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001','F7 synthetic test campaign',current_date);
insert into storage.objects(bucket_id,name,owner_id,metadata)
values('retailgrowth-media','f7000000-0000-4000-8000-000000000001/uploads/f7200000-0000-4000-8000-000000000001.mp4','f7010000-0000-4000-8000-000000000001','{"mimetype":"video/mp4","size":2048}');
do $$
declare denied boolean:=false;
begin
  begin
    perform public.feature7_register_verified_video('f7000000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001','f7000000-0000-4000-8000-000000000001/uploads/f7200000-0000-4000-8000-000000000001.mp4',repeat('a',64),repeat('b',64),2048,15000,'Synthetic test rights receipt','f7200000-0000-4000-8000-000000000001',now());
  exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: browser registered verified video'; end if;
end $$;
reset role;
update public.campaigns set status='DRAFT' where id='f7100000-0000-4000-8000-000000000001';
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$
declare asset uuid; receipt jsonb; generation jsonb; proposal jsonb:='{"shop_id":"f7000000-0000-4000-8000-000000000001","campaign_id":"f7100000-0000-4000-8000-000000000001","source_feature":"feature7","approved":false,"renderable":false}';
begin
  generation:=public.feature7_read_upload_generation(
    p_shop=>'f7000000-0000-4000-8000-000000000001',
    p_actor=>'f7010000-0000-4000-8000-000000000001',
    p_path=>'f7000000-0000-4000-8000-000000000001/uploads/f7200000-0000-4000-8000-000000000001.mp4');
  if generation is null or generation->>'source_bytes'<>'2048' then raise exception 'FAIL: generation read'; end if;
  if public.feature7_read_upload_generation(
    p_shop=>'f7000000-0000-4000-8000-000000000001',
    p_actor=>'f7010000-0000-4000-8000-000000000002',
    p_path=>'f7000000-0000-4000-8000-000000000001/uploads/f7200000-0000-4000-8000-000000000001.mp4') is not null then raise exception 'FAIL: foreign generation read'; end if;
  if public.feature7_register_verified_video(
    p_shop=>'f7000000-0000-4000-8000-000000000001',p_actor=>'f7010000-0000-4000-8000-000000000001',
    p_path=>generation->>'object_path',p_sha=>repeat('a',64),p_rights_sha=>repeat('b',64),
    p_bytes=>2048,p_duration=>15000,p_attribution=>'Synthetic test rights receipt',
    p_expected_object_id=>(generation->>'object_id')::uuid,
    p_expected_object_updated_at=>(generation->>'object_updated_at')::timestamptz - interval '1 second')
    is not null then raise exception 'FAIL: stale generation registered'; end if;
  asset:=public.feature7_register_verified_video(
    p_shop=>'f7000000-0000-4000-8000-000000000001',p_actor=>'f7010000-0000-4000-8000-000000000001',
    p_path=>generation->>'object_path',p_sha=>repeat('a',64),p_rights_sha=>repeat('b',64),
    p_bytes=>2048,p_duration=>15000,p_attribution=>'Synthetic test rights receipt',
    p_expected_object_id=>(generation->>'object_id')::uuid,
    p_expected_object_updated_at=>(generation->>'object_updated_at')::timestamptz);
  if asset is null then raise exception 'FAIL: service verified registration'; end if;
  perform set_config('f7.asset',asset::text,true);
  receipt:=public.feature7_stage_verified_review(p_shop=>'f7000000-0000-4000-8000-000000000001',p_campaign=>'f7100000-0000-4000-8000-000000000001',p_actor=>'f7010000-0000-4000-8000-000000000001',p_draft=>repeat('c',64),p_candidate=>repeat('d',64),p_proposal=>proposal,p_ids=>array[asset]);
  if receipt is null or receipt->>'state'<>'PENDING' then raise exception 'FAIL: service stage'; end if;
  perform set_config('f7.review',receipt->>'review_id',true);
  perform set_config('f7.digest',receipt->>'proposal_sha256',true);
  if public.feature7_stage_verified_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',repeat('c',64),repeat('d',64),proposal,array[asset]) is not null then raise exception 'FAIL: duplicate staging'; end if;
  if public.feature7_stage_verified_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000003',repeat('c',64),repeat('e',64),proposal,array[asset]) is not null then raise exception 'FAIL: viewer stage'; end if;
  receipt:=public.feature7_stage_verified_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',repeat('c',64),repeat('e',64),proposal,array[asset]);
  if receipt is null then raise exception 'FAIL: second fixture stage'; end if;
  perform set_config('f7.second',receipt->>'review_id',true);
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  if exists(select 1 from public.feature7_private_reviews) then raise exception 'FAIL: foreign review visible'; end if;
  if public.feature7_decide_private_review(current_setting('f7.review')::uuid,0,repeat('d',64),current_setting('f7.digest'),'APPROVE',true) is not null then raise exception 'FAIL: foreign decision'; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ begin
  if exists(select 1 from public.feature7_private_reviews) then raise exception 'FAIL: viewer saw another actor review'; end if;
  if public.feature7_decide_private_review(current_setting('f7.review')::uuid,0,repeat('d',64),current_setting('f7.digest'),'APPROVE',true) is not null then raise exception 'FAIL: viewer decision'; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare receipt jsonb; denied boolean:=false;
begin
  if (select count(*) from public.feature7_private_reviews)<>2 then raise exception 'FAIL: own reviews missing'; end if;
  begin update public.feature7_private_reviews set state='APPROVED' where id=current_setting('f7.review')::uuid;
  exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: direct update allowed'; end if;
  if public.feature7_decide_private_review(current_setting('f7.review')::uuid,0,repeat('d',64),current_setting('f7.digest'),'APPROVE',false) is not null then raise exception 'FAIL: unconfirmed decision'; end if;
  if public.feature7_decide_private_review(current_setting('f7.review')::uuid,0,repeat('f',64),current_setting('f7.digest'),'APPROVE',true) is not null then raise exception 'FAIL: wrong candidate'; end if;
  receipt:=public.feature7_decide_private_review(p_id=>current_setting('f7.review')::uuid,p_revision=>0,p_candidate=>repeat('d',64),p_proposal=>current_setting('f7.digest'),p_action=>'APPROVE',p_confirmed=>true);
  if receipt is null or receipt->>'state'<>'APPROVED' or receipt->>'revision'<>'1' then raise exception 'FAIL: owner exact decision'; end if;
  if public.feature7_decide_private_review(current_setting('f7.review')::uuid,0,repeat('d',64),current_setting('f7.digest'),'APPROVE',true) is not null then raise exception 'FAIL: duplicate decision'; end if;
end $$;
reset role;
insert into retail_private.credit_controls(shop_id,enabled) values('f7000000-0000-4000-8000-000000000001',true);
insert into retail_private.feature57_controls(shop_id,enabled) values('f7000000-0000-4000-8000-000000000001',true);
do $credit$
declare s constant uuid:='f7000000-0000-4000-8000-000000000001'; a constant uuid:='f7010000-0000-4000-8000-000000000001';
 j constant uuid:='f7300000-0000-4000-8000-000000000001'; asset constant uuid:='f7300000-0000-4000-8000-000000000002';
 approval uuid:=current_setting('f7.review')::uuid; token uuid; claim jsonb; path text;
begin
 if has_function_privilege('authenticated','retail_private.feature7_credit_admit(uuid,uuid,uuid)','EXECUTE')
 or has_function_privilege('service_role','retail_private.feature7_credit_finish_private(uuid,uuid,uuid,uuid,bigint,text)','EXECUTE') then
 raise exception 'Direct credit dispatch or settlement accessible'; end if;
 if retail_private.feature7_credit_admit(s,current_setting('f7.second')::uuid,j) is not null
 or retail_private.feature7_credit_admit(gen_random_uuid(),approval,j) is not null then raise exception 'Unapproved or foreign review admitted'; end if;
 if retail_private.feature7_credit_admit(s,approval,j) is distinct from j
 or retail_private.feature7_credit_admit(s,approval,j) is distinct from j then raise exception 'Admission/replay failed'; end if;
 if (select count(*) from retail_private.credit_reservations where job_id=j and operation='intelligent_edit' and state='RESERVED')<>1 then raise exception 'Credit hold not unique'; end if;
 claim:=retail_private.feature7_credit_claim(s,j); token:=(claim->>'attempt_token')::uuid;
 if token is null or retail_private.feature7_credit_claim(s,j) is not null then raise exception 'Claim not fenced'; end if;
 update retail_private.credit_controls set enabled=false where shop_id=s;
 if retail_private.feature7_credit_record_dispatch(s,j,token) then raise exception 'Dispatch during opt-out'; end if;
 update retail_private.credit_controls set enabled=true where shop_id=s;
 if retail_private.feature7_credit_record_dispatch(s,j,gen_random_uuid())
 or not retail_private.feature7_credit_record_dispatch(s,j,token)
 or retail_private.feature7_credit_record_dispatch(s,j,token) then raise exception 'Dispatch not one-shot'; end if;
 if retail_private.feature7_credit_finish_private(s,j,token,asset,2048,repeat('a',64)) then raise exception 'Absent private output accepted'; end if;
 path:=s::text||'/renders/'||j::text||'/'||token::text||'.mp4';
 insert into storage.objects(bucket_id,name,metadata) values('retailgrowth-media',path,'{"mimetype":"video/mp4","size":2048}');
 insert into public.media_assets(id,shop_id,created_by,storage_bucket,object_path,mime_type,source)
 values(asset,s,a,'retailgrowth-media',path,'video/mp4','GENERATED');
 if not retail_private.feature7_credit_finish_private(s,j,token,asset,2048,repeat('a',64)) then raise exception 'F7 private settlement denied'; end if;
 if not exists(select 1 from retail_private.credit_reservations where job_id=j and state='CHARGED') then raise exception 'F7 credit not charged'; end if;
 if retail_private.feature7_credit_finish_private(s,j,token,asset,2048,repeat('a',64)) then raise exception 'Stale settlement accepted'; end if;
end $credit$;
update retail_private.feature7_video_sources set revoked_at=now(),rights_revision=rights_revision+1 where asset_id=current_setting('f7.asset')::uuid;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare receipt jsonb;
begin
  if public.feature7_decide_private_review(current_setting('f7.second')::uuid,0,repeat('e',64),current_setting('f7.digest'),'APPROVE',true) is not null then raise exception 'FAIL: revoked source approved'; end if;
  receipt:=public.feature7_decide_private_review(current_setting('f7.review')::uuid,1,repeat('d',64),current_setting('f7.digest'),'REVOKE',true);
  if receipt is null or receipt->>'state'<>'REVOKED' then raise exception 'FAIL: owner revoke'; end if;
end $$;
reset role;
rollback;
\echo FEATURE7_PRIVATE_VIDEO_REVIEW_DISPOSABLE_SQL=PASS
