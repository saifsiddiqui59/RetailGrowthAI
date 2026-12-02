-- Disposable local Supabase only. F7 auto-edit request/claim/finish/fail boundaries.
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
\i supabase/candidates/feature7_auto_edit_requests_20261202.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('fa010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fa-owner@example.invalid','!',now(),now()),
 ('fa010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fa-foreign@example.invalid','!',now(),now()),
 ('fa010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fa-viewer@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fa010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('fa000000-0000-4000-8000-000000000001','fa010000-0000-4000-8000-000000000001','F7 auto-edit shop','rg-fa-owner');
insert into public.shop_memberships(shop_id,user_id,role)
values('fa000000-0000-4000-8000-000000000001','fa010000-0000-4000-8000-000000000003','VIEWER');
insert into public.campaigns(id,shop_id,created_by,brief,start_date)
values('fa100000-0000-4000-8000-000000000001','fa000000-0000-4000-8000-000000000001','fa010000-0000-4000-8000-000000000001','F7 auto-edit campaign',current_date);
reset role;
update public.campaigns set status='DRAFT' where id='fa100000-0000-4000-8000-000000000001';
insert into storage.objects(bucket_id,name,owner_id,metadata) values
 ('retailgrowth-media','fa000000-0000-4000-8000-000000000001/uploads/fa200000-0000-4000-8000-000000000001.mp4','fa010000-0000-4000-8000-000000000001','{"mimetype":"video/mp4","size":4096}'),
 ('retailgrowth-media','fa000000-0000-4000-8000-000000000001/uploads/fa200000-0000-4000-8000-000000000002.mp4','fa010000-0000-4000-8000-000000000002','{"mimetype":"video/mp4","size":4096}');

-- Browser cannot read or write the request table, nor call worker RPCs.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fa010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare denied boolean:=false; begin
  begin perform 1 from retail_private.feature7_auto_edit_requests; exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: browser read request table'; end if;
  denied:=false;
  begin perform public.feature7_auto_edit_pending(10); exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: browser listed worker queue'; end if;
  denied:=false;
  begin perform public.feature7_auto_edit_claim('fa000000-0000-4000-8000-000000000001',gen_random_uuid()); exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: browser claimed'; end if;
end $$;

-- No approved F4 plan yet: a clear, non-secret reason.
do $$ begin
  if public.feature7_request_auto_edit('fa000000-0000-4000-8000-000000000001','fa100000-0000-4000-8000-000000000001',
     'fa000000-0000-4000-8000-000000000001/uploads/fa200000-0000-4000-8000-000000000001.mp4')->>'error'
     is distinct from 'approve_video_plan_first' then raise exception 'FAIL: request without approved plan'; end if;
end $$;
reset role;
insert into public.feature4_creative_plans(shop_id,campaign_id,issued_by,proposal,proposal_sha256,media_asset_ids,state,approved_direction,media_snapshot,review_sha256,reviewed_by,reviewed_at)
select 'fa000000-0000-4000-8000-000000000001','fa100000-0000-4000-8000-000000000001','fa010000-0000-4000-8000-000000000001',
 '{"version":"creative_direction_v1","source_feature":"feature2","approved":false,"script":{"approved":false}}',
 repeat('a',64),array[gen_random_uuid()],'APPROVED','{"script":{"approved":true}}','[]',repeat('b',64),'fa010000-0000-4000-8000-000000000001',now();

set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fa010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare r jsonb; begin
  -- Foreign upload, wrong path shape and anonymous sessions are refused.
  if public.feature7_request_auto_edit('fa000000-0000-4000-8000-000000000001','fa100000-0000-4000-8000-000000000001',
     'fa000000-0000-4000-8000-000000000001/uploads/fa200000-0000-4000-8000-000000000002.mp4')->>'error'
     is distinct from 'video_not_uploaded' then raise exception 'FAIL: another user upload accepted'; end if;
  if public.feature7_request_auto_edit('fa000000-0000-4000-8000-000000000001','fa100000-0000-4000-8000-000000000001',
     'fa000000-0000-4000-8000-000000000001/uploads/../x.mp4') is not null then raise exception 'FAIL: path traversal'; end if;
  r:=public.feature7_request_auto_edit('fa000000-0000-4000-8000-000000000001','fa100000-0000-4000-8000-000000000001',
     'fa000000-0000-4000-8000-000000000001/uploads/fa200000-0000-4000-8000-000000000001.mp4');
  if r->>'state' is distinct from 'QUEUED' then raise exception 'FAIL: owner request %',r; end if;
  perform set_config('fa.req',r->>'request_id',true);
  if public.feature7_request_auto_edit('fa000000-0000-4000-8000-000000000001','fa100000-0000-4000-8000-000000000001',
     'fa000000-0000-4000-8000-000000000001/uploads/fa200000-0000-4000-8000-000000000001.mp4')->>'error'
     is distinct from 'video_already_used' then raise exception 'FAIL: duplicate request'; end if;
  if jsonb_array_length(public.feature7_my_auto_edits('fa000000-0000-4000-8000-000000000001'))<>1 then raise exception 'FAIL: own status'; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fa010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ begin
  if public.feature7_request_auto_edit('fa000000-0000-4000-8000-000000000001','fa100000-0000-4000-8000-000000000001',
     'fa000000-0000-4000-8000-000000000001/uploads/fa200000-0000-4000-8000-000000000001.mp4') is not null then raise exception 'FAIL: viewer request'; end if;
  if jsonb_array_length(public.feature7_my_auto_edits('fa000000-0000-4000-8000-000000000001'))<>0 then raise exception 'FAIL: viewer sees other requests'; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fa010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  if jsonb_array_length(public.feature7_my_auto_edits('fa000000-0000-4000-8000-000000000001'))<>0 then raise exception 'FAIL: foreign status read'; end if;
end $$;

-- Worker: pending -> claim (once) -> wrong-token settle refused -> fail.
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare p jsonb; c jsonb; begin
  p:=public.feature7_auto_edit_pending(10);
  if jsonb_array_length(p)<>1 or p->0->>'request_id'<>current_setting('fa.req') then raise exception 'FAIL: pending %',p; end if;
  c:=public.feature7_auto_edit_claim('fa000000-0000-4000-8000-000000000001',current_setting('fa.req')::uuid);
  if c is null or c->>'actor_id'<>'fa010000-0000-4000-8000-000000000001' then raise exception 'FAIL: claim'; end if;
  if public.feature7_auto_edit_claim('fa000000-0000-4000-8000-000000000001',current_setting('fa.req')::uuid) is not null then raise exception 'FAIL: double claim'; end if;
  if public.feature7_auto_edit_claim('fa000000-0000-4000-8000-000000000002',current_setting('fa.req')::uuid) is not null then raise exception 'FAIL: cross-shop claim'; end if;
  if public.feature7_auto_edit_fail('fa000000-0000-4000-8000-000000000001',current_setting('fa.req')::uuid,gen_random_uuid(),'asr_failed') then raise exception 'FAIL: wrong token'; end if;
  if public.feature7_auto_edit_finish('fa000000-0000-4000-8000-000000000001',current_setting('fa.req')::uuid,(c->>'attempt_token')::uuid,gen_random_uuid()) then raise exception 'FAIL: finish with unknown review'; end if;
  if public.feature7_auto_edit_fail('fa000000-0000-4000-8000-000000000001',current_setting('fa.req')::uuid,(c->>'attempt_token')::uuid,'Bad Reason!') then raise exception 'FAIL: unbounded reason'; end if;
  if not public.feature7_auto_edit_fail('fa000000-0000-4000-8000-000000000001',current_setting('fa.req')::uuid,(c->>'attempt_token')::uuid,'no_speech_found') then raise exception 'FAIL: fail settle'; end if;
  if jsonb_array_length(public.feature7_auto_edit_pending(10))<>0 then raise exception 'FAIL: failed request still pending'; end if;
end $$;
rollback;
select 'PASS: F7 auto-edit request boundaries' as result;
