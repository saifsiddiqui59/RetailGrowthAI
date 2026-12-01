-- Disposable local Supabase only. No hosted writes. Storage rows and source
-- digests are synthetic DB fixtures, not actual verified media.
\set ON_ERROR_STOP on
\if :{?F7_ALREADY_APPLIED}
\else
\i supabase/candidates/feature7_private_release_fences_20261130.sql
\endif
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
insert into retail_private.feature7_upload_rights(object_id,shop_id,actor_id,object_path,object_updated_at,source_sha256,rights_evidence_sha256,rights_revision,attribution,expires_at)
select id,'f7000000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',name,updated_at,repeat('a',64),repeat('b',64),1,'Synthetic test rights receipt',now()+interval '1 hour'
from storage.objects where name='f7000000-0000-4000-8000-000000000001/uploads/f7200000-0000-4000-8000-000000000001.mp4';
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
  if public.feature7_read_upload_rights('f7000000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',generation->>'object_path',(generation->>'object_id')::uuid,(generation->>'object_updated_at')::timestamptz) is null then raise exception 'FAIL: rights read'; end if;
  if public.feature7_register_verified_video(
    'f7000000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',
    generation->>'object_path',repeat('a',64),repeat('f',64),2048,15000,'Synthetic test rights receipt',
    (generation->>'object_id')::uuid,(generation->>'object_updated_at')::timestamptz) is not null then raise exception 'FAIL: forged rights digest'; end if;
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
  if public.feature7_review_source(current_setting('f7.review')::uuid,current_setting('f7.asset')::uuid,0,repeat('c',64),repeat('d',64)) is not null then raise exception 'FAIL: foreign preview source'; end if;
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
  if public.feature7_review_source(current_setting('f7.review')::uuid,current_setting('f7.asset')::uuid,0,repeat('c',64),repeat('d',64)) is null then raise exception 'FAIL: own pending preview'; end if;
  if public.feature7_review_source(current_setting('f7.review')::uuid,current_setting('f7.asset')::uuid,1,repeat('c',64),repeat('d',64)) is not null then raise exception 'FAIL: stale preview revision'; end if;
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
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ begin
 if public.feature7_current_approved_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',current_setting('f7.review')::uuid,repeat('c',64),repeat('d',64)) is null then raise exception 'FAIL: current approved snapshot'; end if;
 if public.feature7_current_approved_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',current_setting('f7.review')::uuid,repeat('f',64),repeat('d',64)) is not null then raise exception 'FAIL: stale draft'; end if;
end $$;
reset role;
update retail_private.feature7_upload_rights set revoked_at=now() where shop_id='f7000000-0000-4000-8000-000000000001';
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ begin
 if public.feature7_current_approved_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',current_setting('f7.review')::uuid,repeat('c',64),repeat('d',64)) is not null then raise exception 'FAIL: revoked attestation snapshot'; end if;
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare receipt jsonb;
begin
  if public.feature7_review_source(current_setting('f7.review')::uuid,current_setting('f7.asset')::uuid,1,repeat('c',64),repeat('d',64)) is not null then raise exception 'FAIL: revoked preview source'; end if;
  if public.feature7_decide_private_review(current_setting('f7.second')::uuid,0,repeat('e',64),current_setting('f7.digest'),'APPROVE',true) is not null then raise exception 'FAIL: revoked source approved'; end if;
  receipt:=public.feature7_decide_private_review(current_setting('f7.review')::uuid,1,repeat('d',64),current_setting('f7.digest'),'REVOKE',true);
  if receipt is null or receipt->>'state'<>'REVOKED' then raise exception 'FAIL: owner revoke'; end if;
end $$;
reset role;
rollback;
\echo FEATURE7_PRIVATE_RELEASE_FENCES_DISPOSABLE_SQL=PASS
