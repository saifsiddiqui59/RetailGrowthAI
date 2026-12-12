\set ON_ERROR_STOP on
\i tests/security/long_video_draft_controls_negative.sql
\i supabase/candidates/long_video_manual_plan_20261212.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9e010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lvs-owner@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lvs-viewer@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lvs-other@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001','Long video shop','rg-lvs-owner');
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9e000000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003','Other shop','rg-lvs-other');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active)
values('9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000002','VIEWER',true)
on conflict do nothing;
-- 1,2 the shop's uploads; 3 the other shop's upload.
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9e200000-0000-4000-8000-000000000001','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','owned'),
 ('9e200000-0000-4000-8000-000000000002','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000002.jpg','image/jpeg','UPLOAD','owned'),
 ('9e200000-0000-4000-8000-000000000003','9e000000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003',
  '9e000000-0000-4000-8000-000000000002/uploads/9e200000-0000-4000-8000-000000000003.png','image/png','UPLOAD','owned');
create temp table lvs_ids(n int, id uuid) on commit drop;
grant all on lvs_ids to authenticated, service_role;


do $$ begin
 if has_function_privilege('anon','public.long_video_plan_save(uuid,jsonb)','EXECUTE')
 or has_function_privilege('anon','public.long_video_write_dialogue(uuid)','EXECUTE')
 or has_function_privilege('anon','public.long_video_manual_available()','EXECUTE')
 or not has_function_privilege('authenticated','public.long_video_plan_save(uuid,jsonb)','EXECUTE')
 or not has_function_privilege('authenticated','public.long_video_write_dialogue(uuid)','EXECUTE')
 or has_function_privilege('authenticated','retail_private.long_video_options_ok(jsonb)','EXECUTE')
 then raise exception 'FAIL: manual plan ACL'; end if;
 if retail_private.long_video_options_ok('{"video_type":"product_showcase","control":"manual"}')
 or retail_private.long_video_options_ok('{"video_type":"cartoon_story","cast":["sheru","mishti"],"control":"x"}')
 or not retail_private.long_video_options_ok('{"video_type":"cartoon_story","cast":["sheru","mishti"],"control":"manual"}')
 then raise exception 'FAIL: control option'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into lvs_ids select 1, public.long_video_draft('9e000000-0000-4000-8000-000000000001','{}'::uuid[],
 'A student learns honesty.','female',180,'{"video_type":"cartoon_story","cast":["sheru","mishti"],"language":"hindi","control":"manual"}');
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
insert into lvs_ids select 3,(public.long_video_claim()->>'lease_token')::uuid;
select public.long_video_save((select id from lvs_ids where n=1),(select id from lvs_ids where n=3),
 '{"kind":"story","stage":"plan","parts":[{"title":"ईमानदारी","summary":"He lies.","lines":[]}]}'::jsonb,null);
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_approve((select id from lvs_ids where n=1));
 raise exception 'FAIL: plan approved as video'; exception when sqlstate '55000' then null; end;
 begin perform public.long_video_plan_save((select id from lvs_ids where n=1),'{"script":{}}'::jsonb);
 raise exception 'FAIL: unknown plan key'; exception when sqlstate '22023' then null; end;
end $$;
select public.long_video_plan_save((select id from lvs_ids where n=1),
 '{"characters":{"sheru":{"name":"आरव","sheet":{"speech":"fast, slangy"}}},"scenes":[{"summary":"He lies to friends."}]}'::jsonb);
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_write_dialogue((select id from lvs_ids where n=1));
 raise exception 'FAIL: viewer queued dialogue'; exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_plan_save((select id from lvs_ids where n=1),'{"scenes":[]}'::jsonb);
 raise exception 'FAIL: foreign plan edit'; exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.long_video_write_dialogue((select id from lvs_ids where n=1));
do $$ begin
 begin perform public.long_video_write_dialogue((select id from lvs_ids where n=1));
 raise exception 'FAIL: dialogue queued twice'; exception when sqlstate '55000' then null; end;
end $$;
reset role;
do $$ begin
 if not exists(select 1 from retail_private.long_videos where id=(select id from lvs_ids where n=1)
   and status='QUEUED' and feedback='DIALOGUE_FROM_PLAN' and rewrites=0 and edited
   and script #>> '{plan_edits,characters,sheru,sheet,speech}'='fast, slangy')
 then raise exception 'FAIL: dialogue queue state'; end if;
end $$;
rollback;
select 'LONG_VIDEO_MANUAL_PLAN_NEGATIVE_PASS';
