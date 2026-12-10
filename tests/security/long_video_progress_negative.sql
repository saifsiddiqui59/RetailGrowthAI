-- Disposable local Supabase only: standalone photo-free story and tenant fences.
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
select to_regclass('retail_private.feature5_gpu_reels') is null as f5_missing \gset
\if :f5_missing
\i supabase/candidates/feature5_gpu_reel_20261202.sql
\endif
select to_regclass('retail_private.ad_reels') is null as adr_missing \gset
\if :adr_missing
\i supabase/candidates/ad_reel_20261204.sql
\endif
select to_regprocedure('public.ad_reel_motion_quote(uuid)') is null as adm_missing \gset
\if :adm_missing
\i supabase/candidates/ad_reel_motion_20261206.sql
\endif
select to_regprocedure('public.ad_reel_parts(uuid,uuid)') is null as adl_missing \gset
\if :adl_missing
\i supabase/candidates/ad_reel_length_20261206.sql
\endif
select to_regprocedure('public.ad_reel_link(uuid,uuid)') is null as adb_missing \gset
\if :adb_missing
\i supabase/candidates/ad_reel_long_20261206.sql
\endif
select to_regclass('retail_private.long_videos') is null as lv_missing \gset
\if :lv_missing
\i supabase/candidates/long_video_20261208.sql
\endif
\i supabase/candidates/long_video_story_20261208.sql
\i supabase/candidates/long_video_standalone_20261211.sql
\i supabase/candidates/long_video_progress_20261211.sql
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
 if has_table_privilege('authenticated','retail_private.long_video_progress','SELECT')
 or has_table_privilege('service_role','retail_private.long_video_progress','INSERT')
 or has_function_privilege('authenticated','public.long_video_report_progress(uuid,uuid,text,text,integer,integer,integer,integer)','EXECUTE')
 or has_function_privilege('anon','public.long_video_progress(uuid,uuid)','EXECUTE')
 then raise exception 'FAIL: progress ACL'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into lvs_ids select 1, public.long_video_draft('9e000000-0000-4000-8000-000000000001','{}'::uuid[],
 'A student learns honesty.','female',180,'{"video_type":"cartoon_story","cast":["sheru","mishti"],"language":"hindi"}');
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
 c:=public.long_video_claim();
 if public.long_video_report_progress((c->>'video_id')::uuid,gen_random_uuid(),'script','writing',1,3,0,0)
 then raise exception 'FAIL: wrong lease'; end if;
 if not public.long_video_report_progress((c->>'video_id')::uuid,(c->>'lease_token')::uuid,'script','writing',1,3,0,0)
 then raise exception 'FAIL: valid progress rejected'; end if;
 insert into lvs_ids values(3,(c->>'lease_token')::uuid);
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare p jsonb; begin
 p:=public.long_video_progress('9e000000-0000-4000-8000-000000000001',(select id from lvs_ids where n=1));
 if p->>'stage' is distinct from 'writing' or p->>'completed' is distinct from '1' or p ? 'lease_token'
 then raise exception 'FAIL: progress response'; end if;
 begin perform public.long_video_report_progress((select id from lvs_ids where n=1),(select id from lvs_ids where n=3),'script','writing',2,3,0,0);
 raise exception 'FAIL: browser wrote progress'; exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_progress('9e000000-0000-4000-8000-000000000001',(select id from lvs_ids where n=1));
 raise exception 'FAIL: foreign progress'; exception when insufficient_privilege then null; end;
 if public.long_video_progress('9e000000-0000-4000-8000-000000000002',(select id from lvs_ids where n=1)) is not null
 then raise exception 'FAIL: cross tenant ID'; end if;
end $$;
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
select public.long_video_save((select id from lvs_ids where n=1),(select id from lvs_ids where n=3),
 '{"kind":"story","parts":[{"title":"ईमानदारी","lines":[{"speaker":"sheru","say":"मैं अब सच बोलूँगा।"}]}]}'::jsonb,null);
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
 if public.long_video_recent_events('9e000000-0000-4000-8000-000000000001')->0->>'event' is distinct from 'SCRIPT_READY'
 then raise exception 'FAIL: completion event'; end if;
end $$;
insert into lvs_ids select 2, public.long_video_approve((select id from lvs_ids where n=1));
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
 c:=public.ad_reel_claim();
 if not public.long_video_report_progress((c->>'request_id')::uuid,(c->>'lease_token')::uuid,'render','animating',2700,5400,90,180)
 then raise exception 'FAIL: render progress'; end if;
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare p jsonb; begin
 p:=public.long_video_progress('9e000000-0000-4000-8000-000000000001',(select id from lvs_ids where n=1));
 if p->>'phase' is distinct from 'render' or p->>'seconds_done' is distinct from '90' then raise exception 'FAIL: render view'; end if;
end $$;
reset role;
rollback;
select 'LONG_VIDEO_PROGRESS_NEGATIVE_PASS';
