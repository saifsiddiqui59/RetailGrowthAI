-- Disposable local Supabase only. F7 "Shorts from my video" boundaries:
-- only the worker holding the RUNNING attempt can save a preview it uploaded;
-- only the requesting retailer sees and decides it; discarded previews hide
-- their asset; browsers never touch the table or the worker RPC.
\set ON_ERROR_STOP on
\i tests/security/feature7_auto_edit_negative.sql
\i supabase/candidates/feature7_shorts_20261228.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('fb010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fb-owner@example.invalid','!',now(),now()),
 ('fb010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fb-foreign@example.invalid','!',now(),now()),
 ('fb010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fb-viewer@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fb010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('fb000000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001','F7 shorts shop','rg-fb-owner');
insert into public.shop_memberships(shop_id,user_id,role)
values('fb000000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000003','VIEWER');
insert into public.campaigns(id,shop_id,created_by,brief,start_date)
values('fb100000-0000-4000-8000-000000000001','fb000000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001','F7 shorts campaign',current_date);
reset role;
update public.campaigns set status='DRAFT' where id='fb100000-0000-4000-8000-000000000001';
insert into public.feature4_creative_plans(shop_id,campaign_id,issued_by,proposal,proposal_sha256,media_asset_ids,state,approved_direction,media_snapshot,review_sha256,reviewed_by,reviewed_at)
select 'fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001','fb010000-0000-4000-8000-000000000001',
 '{"version":"creative_direction_v1","source_feature":"feature2","approved":false,"script":{"approved":false}}',
 repeat('a',64),array[gen_random_uuid()],'APPROVED','{"script":{"approved":true}}','[]',repeat('b',64),'fb010000-0000-4000-8000-000000000001',now();
insert into storage.objects(bucket_id,name,owner_id,metadata) values
 ('retailgrowth-media','fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4','fb010000-0000-4000-8000-000000000001','{"mimetype":"video/mp4","size":4096}');

do $$ begin
  if has_function_privilege('anon','public.feature7_shorts_save(uuid,uuid,uuid,uuid,integer,integer,integer,text,boolean,text)','EXECUTE')
  or has_function_privilege('authenticated','public.feature7_shorts_save(uuid,uuid,uuid,uuid,integer,integer,integer,text,boolean,text)','EXECUTE')
  or not has_function_privilege('service_role','public.feature7_shorts_save(uuid,uuid,uuid,uuid,integer,integer,integer,text,boolean,text)','EXECUTE')
  or has_function_privilege('anon','public.feature7_my_shorts(uuid)','EXECUTE')
  or not has_function_privilege('authenticated','public.feature7_my_shorts(uuid)','EXECUTE')
  or has_function_privilege('anon','public.feature7_shorts_decide(uuid,uuid,boolean)','EXECUTE')
  or has_table_privilege('authenticated','retail_private.feature7_shorts','SELECT')
  or has_table_privilege('service_role','retail_private.feature7_shorts','SELECT')
  then raise exception 'FAIL: shorts ACL'; end if;
end $$;

-- Owner requests an auto-edit; the worker claims it.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fb010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare r jsonb; begin
  r:=public.feature7_request_auto_edit('fb000000-0000-4000-8000-000000000001','fb100000-0000-4000-8000-000000000001',
     'fb000000-0000-4000-8000-000000000001/uploads/fb200000-0000-4000-8000-000000000001.mp4');
  if r->>'state' is distinct from 'QUEUED' then raise exception 'FAIL: request %',r; end if;
  perform set_config('fb.req',r->>'request_id',true);
end $$;
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.feature7_auto_edit_claim('fb000000-0000-4000-8000-000000000001',current_setting('fb.req')::uuid);
  if c is null then raise exception 'FAIL: claim'; end if;
  perform set_config('fb.tok',c->>'attempt_token',true);
end $$;
reset role;
-- The worker's upload at the attempt-scoped path.
insert into storage.objects(bucket_id,name,owner_id,metadata) values
 ('retailgrowth-media','fb000000-0000-4000-8000-000000000001/renders/fb300000-0000-4000-8000-000000000001/'||current_setting('fb.tok')||'.mp4',null,'{"mimetype":"video/mp4","size":9000}');

set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare s text:=E'1\n00:00:00,000 --> 00:00:01,000\nSale\n'; t uuid:=current_setting('fb.tok')::uuid; q uuid:=current_setting('fb.req')::uuid; begin
  if public.feature7_shorts_save('fb000000-0000-4000-8000-000000000001',q,gen_random_uuid(),'fb300000-0000-4000-8000-000000000001',1,0,9000,'CENTER',true,s) is not null
  then raise exception 'FAIL: wrong attempt token saved'; end if;
  if public.feature7_shorts_save('fb000000-0000-4000-8000-000000000001',q,t,'fb300000-0000-4000-8000-000000000002',1,0,9000,'CENTER',true,s) is not null
  then raise exception 'FAIL: saved without an uploaded object'; end if;
  if public.feature7_shorts_save('fa000000-0000-4000-8000-000000000001',q,t,'fb300000-0000-4000-8000-000000000001',1,0,9000,'CENTER',true,s) is not null
  then raise exception 'FAIL: cross-shop save'; end if;
  begin
    perform public.feature7_shorts_save('fb000000-0000-4000-8000-000000000001',q,t,'fb300000-0000-4000-8000-000000000001',1,0,9000,'SIDEWAYS',true,s);
    raise exception 'FAIL: unknown crop mode';
  exception when check_violation then null; end;
  if public.feature7_shorts_save('fb000000-0000-4000-8000-000000000001',q,t,'fb300000-0000-4000-8000-000000000001',1,0,9000,'FACE_TRACK',true,s)
     is distinct from 'fb300000-0000-4000-8000-000000000001' then raise exception 'FAIL: worker save'; end if;
  if public.feature7_shorts_save('fb000000-0000-4000-8000-000000000001',q,t,'fb300000-0000-4000-8000-000000000001',1,0,9000,'FACE_TRACK',true,s) is not null
  then raise exception 'FAIL: duplicate index saved'; end if;
end $$;
reset role;
do $$ begin
  if (select count(*) from public.media_assets a join retail_private.feature7_shorts s on s.asset_id=a.id
      where a.source='GENERATED' and a.shop_id='fb000000-0000-4000-8000-000000000001') <> 1
  then raise exception 'FAIL: generated asset not registered'; end if;
end $$;

-- Retailer view and decision.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fb010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ declare denied boolean:=false; begin
  begin perform 1 from retail_private.feature7_shorts; exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: browser read shorts table'; end if;
  if jsonb_array_length(public.feature7_my_shorts('fb000000-0000-4000-8000-000000000001'))<>0 then raise exception 'FAIL: viewer sees owner shorts'; end if;
  if public.feature7_shorts_decide('fb000000-0000-4000-8000-000000000001','fb300000-0000-4000-8000-000000000001',false) then raise exception 'FAIL: viewer decided'; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fb010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  if jsonb_array_length(public.feature7_my_shorts('fb000000-0000-4000-8000-000000000001'))<>0 then raise exception 'FAIL: foreign read'; end if;
  if public.feature7_shorts_decide('fb000000-0000-4000-8000-000000000001','fb300000-0000-4000-8000-000000000001',true) then raise exception 'FAIL: foreign decided'; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fb010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare l jsonb; begin
  l:=public.feature7_my_shorts('fb000000-0000-4000-8000-000000000001');
  if jsonb_array_length(l)<>1 or l->0->>'asset_id' is null or l->0->>'state'<>'PREVIEW' or l->0->>'crop_mode'<>'FACE_TRACK'
  then raise exception 'FAIL: owner list %',l; end if;
  if not public.feature7_shorts_decide('fb000000-0000-4000-8000-000000000001','fb300000-0000-4000-8000-000000000001',false) then raise exception 'FAIL: owner discard'; end if;
  if public.feature7_shorts_decide('fb000000-0000-4000-8000-000000000001','fb300000-0000-4000-8000-000000000001',true) then raise exception 'FAIL: second decision'; end if;
  l:=public.feature7_my_shorts('fb000000-0000-4000-8000-000000000001');
  if l->0->>'state'<>'DISCARDED' or l->0->'asset_id'<>'null'::jsonb or l->0->'subtitles'<>'null'::jsonb then raise exception 'FAIL: discarded still exposed %',l; end if;
end $$;
rollback;
select 'PASS: F7 shorts boundaries' as result;
