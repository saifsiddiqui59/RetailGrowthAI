-- Disposable local Supabase only. F7 "I own this video" owner-rights boundaries:
-- no declaration -> no request and no rights row; declared upload -> the worker
-- records the rights row and registration succeeds; changed bytes, wrong token,
-- foreign shop and browsers are refused.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as disposable \gset
\if :disposable
\else
select 1/0;
\endif
select to_regclass('public.feature4_creative_plans') is null as f4_missing \gset
\if :f4_missing
\i supabase/candidates/feature4_reviewed_cpu_plans_20261121.sql
\endif
select to_regclass('public.feature7_private_reviews') is null as f7_missing \gset
\if :f7_missing
\i supabase/candidates/feature7_private_video_review_20261130.sql
\endif
select to_regclass('retail_private.feature7_upload_rights') is null as fences_missing \gset
\if :fences_missing
\i supabase/candidates/feature7_private_release_fences_20261130.sql
\endif
select to_regclass('retail_private.feature7_auto_edit_requests') is null as auto_missing \gset
\if :auto_missing
\i supabase/candidates/feature7_auto_edit_requests_20261202.sql
\endif
\i supabase/candidates/feature7_owner_rights_20261202.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('fb010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fb-owner@example.invalid','!',now(),now()),
 ('fb010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fb-foreign@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fb010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('fb000000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001','F7 owner-rights shop','rg-fb-owner');
insert into public.campaigns(id,shop_id,created_by,brief,start_date)
values('fb100000-0000-4000-8000-000000000001','fb000000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001','F7 owner-rights campaign',current_date);
reset role;
update public.campaigns set status='DRAFT' where id='fb100000-0000-4000-8000-000000000001';
insert into public.feature4_creative_plans(shop_id,campaign_id,issued_by,proposal,proposal_sha256,media_asset_ids,state,approved_direction,media_snapshot,review_sha256,reviewed_by,reviewed_at)
select 'fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001',
 '{"version":"creative_direction_v1","source_feature":"feature2","approved":false,"script":{"approved":false}}',
 repeat('a',64),array[gen_random_uuid()],'APPROVED','{"script":{"approved":true}}','[]',repeat('b',64),'fb010000-0000-4000-8000-000000000001',now();
insert into storage.objects(bucket_id,name,owner_id,metadata) values
 ('retailgrowth-media','fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4','fb010000-0000-4000-8000-000000000001','{"mimetype":"video/mp4","size":4096}'),
 ('retailgrowth-media','fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000002.mp4','fb010000-0000-4000-8000-000000000001','{"mimetype":"video/mp4","size":4096}');

-- Browser: no declaration table access, no worker RPC, no undeclared request.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fb010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare denied boolean:=false; r jsonb; begin
  begin perform 1 from retail_private.feature7_owner_rights_declarations; exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: browser read declarations'; end if;
  denied:=false;
  begin perform public.feature7_auto_edit_provision_rights(gen_random_uuid(),gen_random_uuid(),gen_random_uuid(),repeat('a',64),repeat('b',64));
  exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: browser provisioned rights'; end if;
  denied:=false;
  begin perform public.feature7_request_auto_edit('fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4');
  exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: undeclared request still open to browsers'; end if;
  -- Unticked box: clear reason, nothing queued.
  if public.feature7_request_owned_auto_edit('fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4',false)->>'error'
     is distinct from 'confirm_video_ownership' then raise exception 'FAIL: unconfirmed request'; end if;
  if public.feature7_request_owned_auto_edit('fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4',null)->>'error'
     is distinct from 'confirm_video_ownership' then raise exception 'FAIL: null confirmation'; end if;
  if jsonb_array_length(public.feature7_my_auto_edits('fb000000-0000-4000-8000-000000000001'))<>0 then raise exception 'FAIL: unconfirmed queued'; end if;
  -- Ticked box: queued with a declaration.
  r:=public.feature7_request_owned_auto_edit('fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4',true);
  if r->>'state' is distinct from 'QUEUED' then raise exception 'FAIL: declared request %',r; end if;
  perform set_config('fb.req',r->>'request_id',true);
  r:=public.feature7_request_owned_auto_edit('fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000002.mp4',true);
  if r->>'state' is distinct from 'QUEUED' then raise exception 'FAIL: second declared request %',r; end if;
  perform set_config('fb.req2',r->>'request_id',true);
end $$;
-- Another user cannot declare for this shop.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fb010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  if public.feature7_request_owned_auto_edit('fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4',true) is not null
  then raise exception 'FAIL: foreign declaration'; end if;
end $$;
reset role;
do $$ begin
  if (select count(*) from retail_private.feature7_owner_rights_declarations
      where shop_id='fb000000-0000-4000-8000-000000000001')<>2 then raise exception 'FAIL: declarations not recorded'; end if;
  if exists(select 1 from retail_private.feature7_upload_rights where shop_id='fb000000-0000-4000-8000-000000000001')
  then raise exception 'FAIL: rights row before worker verification'; end if;
end $$;

-- Worker: claim, then provision only for the current attempt and unchanged bytes.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; c2 jsonb; g jsonb; asset uuid; tok uuid; begin
  c:=public.feature7_auto_edit_claim('fb000000-0000-4000-8000-000000000001',current_setting('fb.req')::uuid);
  if c is null then raise exception 'FAIL: claim'; end if;
  tok:=(c->>'attempt_token')::uuid;
  if public.feature7_auto_edit_provision_rights('fb000000-0000-4000-8000-000000000001',current_setting('fb.req')::uuid,gen_random_uuid(),repeat('c',64),repeat('d',64))
  then raise exception 'FAIL: wrong token provisioned'; end if;
  if public.feature7_auto_edit_provision_rights('fb000000-0000-4000-8000-000000000002',current_setting('fb.req')::uuid,tok,repeat('c',64),repeat('d',64))
  then raise exception 'FAIL: cross-shop provisioned'; end if;
  if public.feature7_auto_edit_provision_rights('fb000000-0000-4000-8000-000000000001',current_setting('fb.req')::uuid,tok,'not-a-hash',repeat('d',64))
  then raise exception 'FAIL: bad hash provisioned'; end if;
  if not public.feature7_auto_edit_provision_rights('fb000000-0000-4000-8000-000000000001',current_setting('fb.req')::uuid,tok,repeat('c',64),repeat('d',64))
  then raise exception 'FAIL: declared upload not provisioned'; end if;
  -- Retried attempt with the same evidence is idempotent; different evidence is not accepted.
  if not public.feature7_auto_edit_provision_rights('fb000000-0000-4000-8000-000000000001',current_setting('fb.req')::uuid,tok,repeat('c',64),repeat('d',64))
  then raise exception 'FAIL: idempotent provision'; end if;
  if public.feature7_auto_edit_provision_rights('fb000000-0000-4000-8000-000000000001',current_setting('fb.req')::uuid,tok,repeat('e',64),repeat('d',64))
  then raise exception 'FAIL: different bytes accepted'; end if;
  -- The registration the auto-edit worker calls now succeeds.
  g:=public.feature7_read_upload_generation('fb000000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4');
  if g is null then raise exception 'FAIL: generation'; end if;
  asset:=public.feature7_register_verified_video('fb000000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4',repeat('c',64),repeat('d',64),
     4096,20000,'Retailer-declared ownership of this private upload',(g->>'object_id')::uuid,(g->>'object_updated_at')::timestamptz);
  if asset is null then raise exception 'FAIL: registration still refused after declared rights'; end if;
  -- Second request: the upload changes after the declaration -> refused.
  c2:=public.feature7_auto_edit_claim('fb000000-0000-4000-8000-000000000001',current_setting('fb.req2')::uuid);
  if c2 is null then raise exception 'FAIL: claim 2'; end if;
  -- (storage's updated_at trigger pins now() inside this transaction, so the
  -- replaced generation is simulated on the declared side.)
  perform set_config('fb.tok2',c2->>'attempt_token',true);
end $$;
reset role;
update retail_private.feature7_owner_rights_declarations set object_updated_at=object_updated_at-interval '1 second'
  where request_id=current_setting('fb.req2')::uuid;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ begin
  if public.feature7_auto_edit_provision_rights('fb000000-0000-4000-8000-000000000001',current_setting('fb.req2')::uuid,current_setting('fb.tok2')::uuid,repeat('c',64),repeat('f',64))
  then raise exception 'FAIL: replaced upload provisioned'; end if;
end $$;
-- Service role still cannot write the rights table directly.
do $$ declare denied boolean:=false; begin
  begin insert into retail_private.feature7_upload_rights(object_id,shop_id,actor_id,object_path,object_updated_at,source_sha256,rights_evidence_sha256,rights_revision,attribution,expires_at)
    values(gen_random_uuid(),'fb000000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001','x',now(),repeat('a',64),repeat('a',64),1,'direct insert attempt',now()+interval '1 day');
  exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: service role wrote rights directly'; end if;
end $$;
rollback;
select 'PASS: F7 owner-rights declaration boundaries' as result;
