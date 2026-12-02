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
\i supabase/candidates/feature7_final_output_registry_20261201.sql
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
declare asset uuid; receipt jsonb; generation jsonb; proposal jsonb:='{"shop_id":"f7000000-0000-4000-8000-000000000001","campaign_id":"f7100000-0000-4000-8000-000000000001","source_feature":"feature7","approved":false,"renderable":false,"scenes":[{"source_scene_index":0,"duration":15,"animation_preset":"none","transition":"cut","trim_start":5,"mute_source":false}]}';
 d text:='{"campaign_id":"f7100000-0000-4000-8000-000000000001","duration_seconds":15,"scenes":[],"shop_id":"f7000000-0000-4000-8000-000000000001"}';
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
  perform set_config('f7.draft',d,true);
  perform set_config('f7.draftsha',encode(extensions.digest(convert_to(d,'UTF8'),'sha256'),'hex'),true);
  receipt:=public.feature7_stage_verified_review(p_shop=>'f7000000-0000-4000-8000-000000000001',p_campaign=>'f7100000-0000-4000-8000-000000000001',p_actor=>'f7010000-0000-4000-8000-000000000001',p_draft=>current_setting('f7.draftsha'),p_candidate=>repeat('d',64),p_proposal=>proposal,p_ids=>array[asset]);
  if receipt is null or receipt->>'state'<>'PENDING' then raise exception 'FAIL: service stage'; end if;
  perform set_config('f7.review',receipt->>'review_id',true);
  perform set_config('f7.digest',receipt->>'proposal_sha256',true);
  if public.feature7_stage_verified_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',repeat('c',64),repeat('d',64),proposal,array[asset]) is not null then raise exception 'FAIL: duplicate staging'; end if;
  if public.feature7_stage_verified_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000003',repeat('c',64),repeat('e',64),proposal,array[asset]) is not null then raise exception 'FAIL: viewer stage'; end if;
  receipt:=public.feature7_stage_verified_review('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001','f7010000-0000-4000-8000-000000000001',repeat('c',64),repeat('e',64),proposal,array[asset]);
  if receipt is null then raise exception 'FAIL: second fixture stage'; end if;
  perform set_config('f7.second',receipt->>'review_id',true);
  -- Server-held F4 draft: exact digest, same tenant/campaign, PENDING only, write-once.
  if public.feature7_attach_review_draft('f7000000-0000-4000-8000-000000000001',current_setting('f7.review')::uuid,d||' ')
  or public.feature7_attach_review_draft(gen_random_uuid(),current_setting('f7.review')::uuid,d)
  or public.feature7_attach_review_draft('f7000000-0000-4000-8000-000000000001',current_setting('f7.second')::uuid,d)
  then raise exception 'FAIL: mismatched or foreign draft attached'; end if;
  if not public.feature7_attach_review_draft('f7000000-0000-4000-8000-000000000001',current_setting('f7.review')::uuid,d)
  or not public.feature7_attach_review_draft('f7000000-0000-4000-8000-000000000001',current_setting('f7.review')::uuid,d)
  then raise exception 'FAIL: exact draft not attached or replay refused'; end if;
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
 j constant uuid:='f7300000-0000-4000-8000-000000000001'; asset uuid;
 approval uuid:=current_setting('f7.review')::uuid; token uuid; claim jsonb; path text; edit jsonb;
begin
 if has_function_privilege('authenticated','retail_private.feature7_credit_admit(uuid,uuid,uuid)','EXECUTE')
 or has_function_privilege('service_role','retail_private.feature7_credit_finish_private(uuid,uuid,uuid,uuid,bigint,text)','EXECUTE') then
 raise exception 'Direct credit dispatch or settlement accessible'; end if;
 if retail_private.feature7_credit_admit(s,current_setting('f7.second')::uuid,j) is not null
 or retail_private.feature7_credit_admit(gen_random_uuid(),approval,j) is not null then raise exception 'Unapproved or foreign review admitted'; end if;
 if retail_private.feature7_credit_admit(s,approval,j) is distinct from j
 or retail_private.feature7_credit_admit(s,approval,j) is distinct from j then raise exception 'Admission/replay failed'; end if;
 if (select count(*) from retail_private.credit_reservations where job_id=j and operation='intelligent_edit' and state='RESERVED')<>1 then raise exception 'Credit hold not unique'; end if;
 if public.feature7_worker_pending(10) <> jsonb_build_array(jsonb_build_object('shop_id',s,'job_id',j))
 then raise exception 'Queued edit not listed for dispatch: %',public.feature7_worker_pending(10); end if;
 if has_function_privilege('authenticated','public.feature7_worker_pending(integer)','EXECUTE')
 or has_function_privilege('anon','public.feature7_request_edit_render(uuid)','EXECUTE')
 or has_function_privilege('anon','public.feature7_my_final_output(uuid)','EXECUTE')
 or has_function_privilege('service_role','public.feature7_my_final_output(uuid)','EXECUTE')
 or not has_function_privilege('authenticated','public.feature7_my_final_output(uuid)','EXECUTE')
 or has_function_privilege('service_role','public.feature7_request_edit_render(uuid)','EXECUTE')
 or not has_function_privilege('authenticated','public.feature7_request_edit_render(uuid)','EXECUTE')
 then raise exception 'Edit render request privileges wrong'; end if;
 claim:=retail_private.feature7_credit_claim(s,j); token:=(claim->>'attempt_token')::uuid;
 if token is null or retail_private.feature7_credit_claim(s,j) is not null then raise exception 'Claim not fenced'; end if;
 if public.feature7_worker_review(s,j,token)->>'review_id' is distinct from approval::text
 or public.feature7_worker_review(s,j,token)->>'canonical_draft_sha256' is distinct from current_setting('f7.draftsha')
 or public.feature7_worker_review(s,j,gen_random_uuid()) is not null
 or public.feature7_worker_review(gen_random_uuid(),j,token) is not null
 or public.feature7_worker_claim(s,j) is not null then raise exception 'Worker review/claim not fenced'; end if;
 if exists(select 1 from unnest(array['public.feature7_worker_claim(uuid,uuid)','public.feature7_worker_review(uuid,uuid,uuid)',
   'public.feature7_worker_record_dispatch(uuid,uuid,uuid)','public.feature7_worker_finish(uuid,uuid,uuid,uuid,bigint,text)',
   'public.feature7_worker_finish_error(uuid,uuid,uuid,text,text)','public.feature7_attach_review_draft(uuid,uuid,text)',
   'public.feature7_worker_approved_edit(uuid,uuid,uuid)','public.feature7_worker_register_output(uuid,uuid,uuid,bigint,text)']) f
   where not has_function_privilege('service_role',f,'EXECUTE') or has_function_privilege('authenticated',f,'EXECUTE')
   or has_function_privilege('anon',f,'EXECUTE')) then raise exception 'Worker entry point privileges wrong'; end if;
 update retail_private.credit_controls set enabled=false where shop_id=s;
 if retail_private.feature7_credit_record_dispatch(s,j,token) then raise exception 'Dispatch during opt-out'; end if;
 update retail_private.credit_controls set enabled=true where shop_id=s;
 if retail_private.feature7_credit_record_dispatch(s,j,gen_random_uuid())
 or not retail_private.feature7_credit_record_dispatch(s,j,token)
 or retail_private.feature7_credit_record_dispatch(s,j,token) then raise exception 'Dispatch not one-shot'; end if;
 -- Approved edit for load_approved_edit: same shape as buildFeature4EditHandoff.
 edit:=public.feature7_worker_approved_edit(s,j,token);
 if edit is null or edit->>'draft_canonical' is distinct from current_setting('f7.draft')
 or edit->'edit_plan'<>jsonb_build_object('source_feature','feature7','approved',true,'approval_id',approval::text,'timeline_version','creative_reel_v1')
 or edit->'approved_edits'<>(edit->'edit_plan')||jsonb_build_object('shop_id',s::text,
   'campaign_id','f7100000-0000-4000-8000-000000000001','draft_sha256',current_setting('f7.draftsha'),
   'scenes','[{"source_scene_index":0,"duration":15,"animation_preset":"none","transition":"cut","trim_start":5,"mute_source":false}]'::jsonb)
 or jsonb_array_length(edit->'media_snapshot')<>1 or edit->'media_snapshot'->0->>'asset_id'<>current_setting('f7.asset')
 or edit->'media_snapshot'->0->>'mime_type'<>'video/mp4' or edit->'media_snapshot'->0->>'license_name'<>'owned'
 or public.feature7_worker_approved_edit(s,j,gen_random_uuid()) is not null
 or public.feature7_worker_approved_edit(gen_random_uuid(),j,token) is not null
 then raise exception 'Worker approved edit wrong: %',edit; end if;
 if retail_private.feature7_credit_finish_private(s,j,token,gen_random_uuid(),2048,repeat('a',64)) then raise exception 'Absent private output accepted'; end if;
 path:=s::text||'/renders/'||j::text||'/'||token::text||'.mp4';
 if public.feature7_worker_register_output(s,j,token,2048,repeat('a',64)) is not null then raise exception 'Absent object registered'; end if;
 insert into storage.objects(bucket_id,name,metadata) values('retailgrowth-media',path,'{"mimetype":"video/mp4","size":2048}');
 if public.feature7_worker_register_output(s,j,token,4096,repeat('a',64)) is not null
 or public.feature7_worker_register_output(s,j,gen_random_uuid(),2048,repeat('a',64)) is not null
 or public.feature7_worker_register_output(gen_random_uuid(),j,token,2048,repeat('a',64)) is not null
 then raise exception 'Mismatched output registered'; end if;
 asset:=public.feature7_worker_register_output(s,j,token,2048,repeat('a',64));
 if asset is null or public.feature7_worker_register_output(s,j,token,2048,repeat('a',64)) is distinct from asset
 or not exists(select 1 from public.media_assets where id=asset and created_by=a and source='GENERATED'
   and mime_type='video/mp4' and object_path=path and license_name='owned')
 then raise exception 'Output registration wrong or not idempotent'; end if;
 -- Final-output registry: SQL digest must equal the JS delivery verifier's digest.
 if retail_private.feature7_final_output_evidence('f7000000-0000-4000-8000-000000000001','f7100000-0000-4000-8000-000000000001',
  'f7010000-0000-4000-8000-000000000001','f7500000-0000-4000-8000-000000000001','f7300000-0000-4000-8000-000000000001',
  'f7300000-0000-4000-8000-000000000002','f7400000-0000-4000-8000-000000000001','f7600000-0000-4000-8000-000000000001',
  repeat('b',64),repeat('a',64),2048,
  'f7000000-0000-4000-8000-000000000001/renders/f7300000-0000-4000-8000-000000000001/f7400000-0000-4000-8000-000000000001.mp4')
  <>'b9f1835da6bd1fa6c7ff6468db188141f8e9b4d28611ff85f6b2a7d1cf297b85' then raise exception 'Final output digest differs from JS verifier'; end if;
 if has_function_privilege('service_role','retail_private.feature7_finish_with_output(uuid,uuid,uuid,uuid,bigint,text)','EXECUTE')
 or has_function_privilege('authenticated','public.feature7_final_output(uuid,uuid,uuid,uuid,uuid)','EXECUTE')
 or has_function_privilege('anon','public.feature7_final_output(uuid,uuid,uuid,uuid,uuid)','EXECUTE')
 or not has_function_privilege('service_role','public.feature7_final_output(uuid,uuid,uuid,uuid,uuid)','EXECUTE')
 then raise exception 'Final output registry privileges wrong'; end if;
 if retail_private.feature7_finish_with_output(s,j,gen_random_uuid(),asset,2048,repeat('a',64))
 or retail_private.feature7_finish_with_output(s,j,token,asset,2048,'not-a-digest')
 or retail_private.feature7_finish_with_output(gen_random_uuid(),j,token,asset,2048,repeat('a',64))
 or retail_private.feature7_finish_with_output(s,j,token,asset,4096,repeat('a',64))
 then raise exception 'Foreign, stale or mismatched final output accepted'; end if;
 if exists(select 1 from retail_private.feature7_final_outputs) then raise exception 'Denied finish left a registry row'; end if;
 if public.feature7_final_output(s,(select campaign_id from retail_private.feature57_jobs where id=j),a,approval,j) is not null
 then raise exception 'Running job exposed as final output'; end if;
 if not public.feature7_worker_finish(s,j,token,asset,2048,repeat('a',64)) then raise exception 'F7 private settlement denied'; end if;
 if not exists(select 1 from retail_private.credit_reservations where job_id=j and state='CHARGED') then raise exception 'F7 credit not charged'; end if;
 if retail_private.feature7_credit_finish_private(s,j,token,asset,2048,repeat('a',64))
 or retail_private.feature7_finish_with_output(s,j,token,asset,2048,repeat('a',64)) then raise exception 'Stale settlement accepted'; end if;
 perform set_config('f7.job',j::text,true);
end $credit$;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $request$ declare receipt jsonb; mine jsonb;
begin
 receipt:=public.feature7_request_edit_render(current_setting('f7.review')::uuid);
 if receipt->>'job_id' is distinct from current_setting('f7.job') or receipt->>'status'<>'SUCCEEDED'
 then raise exception 'Replay did not return the existing job: %',receipt; end if;
 if public.feature7_request_edit_render(current_setting('f7.second')::uuid) is not null
 or public.feature7_request_edit_render(gen_random_uuid()) is not null
 then raise exception 'Unapproved or unknown review admitted'; end if;
 mine:=public.feature7_my_final_output(current_setting('f7.review')::uuid);
 if mine->>'job_id' is distinct from current_setting('f7.job') or mine->>'output_bytes'<>'2048'
 or mine->>'output_sha256'<>repeat('a',64) or mine->'output_asset_id' is null
 or mine ? 'object_path' or mine ? 'url'
 or public.feature7_my_final_output(current_setting('f7.second')::uuid) is not null
 or public.feature7_my_final_output(gen_random_uuid()) is not null
 then raise exception 'Own final output read wrong: %',mine; end if;
end $request$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $foreign$ begin
 if public.feature7_request_edit_render(current_setting('f7.review')::uuid) is not null
 then raise exception 'Foreign user requested render'; end if;
 if public.feature7_my_final_output(current_setting('f7.review')::uuid) is not null
 then raise exception 'Foreign user read final output'; end if;
end $foreign$;
reset role;
do $final$
declare s constant uuid:='f7000000-0000-4000-8000-000000000001'; a constant uuid:='f7010000-0000-4000-8000-000000000001';
 j uuid:=current_setting('f7.job')::uuid; approval uuid:=current_setting('f7.review')::uuid;
 c uuid; row jsonb; f retail_private.feature7_final_outputs%rowtype; jb retail_private.feature57_jobs%rowtype;
begin
 select * into jb from retail_private.feature57_jobs where id=j; c:=jb.campaign_id;
 select * into f from retail_private.feature7_final_outputs where job_id=j;
 row:=public.feature7_final_output(s,c,a,approval,j);
 if row is null or row->>'status'<>'SUCCEEDED' or row->>'operation'<>'intelligent_edit'
 or (row->>'review_revision')::int<>1 or row->>'output_bytes'<>'2048' or row->>'mime_type'<>'video/mp4'
 or row->>'terminal_evidence_sha256'<>f.evidence_sha256 or row->>'attempt_evidence_sha256'<>f.evidence_sha256
 or row->>'binding_sha256'<>jb.binding_sha256 or row->>'object_path'<>f.object_path
 or f.evidence_sha256<>retail_private.feature7_final_output_evidence(s,c,a,approval,j,f.output_asset_id,
   f.attempt_token,f.object_id,jb.binding_sha256,f.output_sha256,f.output_bytes,f.object_path)
 then raise exception 'Final output read wrong: %',row; end if;
 if public.feature7_final_output(gen_random_uuid(),c,a,approval,j) is not null
 or public.feature7_final_output(s,gen_random_uuid(),a,approval,j) is not null
 or public.feature7_final_output(s,c,'f7010000-0000-4000-8000-000000000003',approval,j) is not null
 or public.feature7_final_output(s,c,a,current_setting('f7.second')::uuid,j) is not null
 then raise exception 'Foreign final output scope exposed'; end if;
 update storage.objects set metadata='{"mimetype":"video/mp4","size":4096}' where name=f.object_path;
 if public.feature7_final_output(s,c,a,approval,j) is not null then raise exception 'Changed object still delivered'; end if;
 update storage.objects set metadata='{"mimetype":"video/mp4","size":2048}' where name=f.object_path;
 update public.shop_memberships set active=false where shop_id=s and user_id=a;
 if public.feature7_final_output(s,c,a,approval,j) is not null then raise exception 'Inactive member delivered'; end if;
 update public.shop_memberships set active=true where shop_id=s and user_id=a;
 if public.feature7_final_output(s,c,a,approval,j) is null then raise exception 'Restored output not readable'; end if;
end $final$;
update retail_private.feature7_video_sources set revoked_at=now(),rights_revision=rights_revision+1 where asset_id=current_setting('f7.asset')::uuid;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f7010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare receipt jsonb;
begin
  if public.feature7_decide_private_review(current_setting('f7.second')::uuid,0,repeat('e',64),current_setting('f7.digest'),'APPROVE',true) is not null then raise exception 'FAIL: revoked source approved'; end if;
  if public.feature7_my_final_output(current_setting('f7.review')::uuid) is not null then raise exception 'FAIL: revoked rights still readable by owner'; end if;
  receipt:=public.feature7_decide_private_review(current_setting('f7.review')::uuid,1,repeat('d',64),current_setting('f7.digest'),'REVOKE',true);
  if receipt is null or receipt->>'state'<>'REVOKED' then raise exception 'FAIL: owner revoke'; end if;
end $$;
reset role;
do $$ begin
 if public.feature7_final_output('f7000000-0000-4000-8000-000000000001',
   (select campaign_id from retail_private.feature57_jobs where id=current_setting('f7.job')::uuid),
   'f7010000-0000-4000-8000-000000000001',current_setting('f7.review')::uuid,current_setting('f7.job')::uuid) is not null
 then raise exception 'Revoked rights still delivered'; end if;
end $$;
rollback;
\echo FEATURE7_PRIVATE_VIDEO_REVIEW_DISPOSABLE_SQL=PASS
