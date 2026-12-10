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



-- Verify no public or anonymous claim access and no direct private table access.
do $$ begin
 if has_function_privilege('anon','public.long_video_standalone_available()','EXECUTE')
 or has_function_privilege('authenticated','public.ad_reel_claim()','EXECUTE')
 or has_function_privilege('authenticated','public.long_video_claim()','EXECUTE')
 or has_table_privilege('authenticated','retail_private.ad_reels','INSERT')
 then raise exception 'FAIL: standalone ACL'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
 if not public.long_video_standalone_available() then raise exception 'FAIL: discovery'; end if;
 begin
  perform public.long_video_draft('9e000000-0000-4000-8000-000000000001','{}'::uuid[],
     'photo required for products','female',60,'{"video_type":"offer_sale"}');
  raise exception 'FAIL: photo-free product accepted';
 exception when invalid_parameter_value then null; end;
 begin
  perform public.ad_reel_request('9e000000-0000-4000-8000-000000000001',null,'missing photo','female');
  raise exception 'FAIL: direct photo-free ad accepted';
 exception when insufficient_privilege then null; end;
 begin
  perform public.long_video_draft('9e000000-0000-4000-8000-000000000002','{}'::uuid[],
    'foreign tenant story','female',60,'{"video_type":"cartoon_story","cast":["sheru","mishti"]}');
  raise exception 'FAIL: cross-tenant story';
 exception when insufficient_privilege then null; end;
 begin
  perform public.long_video_draft('9e000000-0000-4000-8000-000000000001',
    array['9e200000-0000-4000-8000-000000000003']::uuid[],
    'foreign photo story','female',60,'{"video_type":"cartoon_story","cast":["sheru","mishti"]}');
  raise exception 'FAIL: cross-tenant photo';
 exception when invalid_parameter_value then null; end;
end $$;
insert into lvs_ids select 1, public.long_video_draft('9e000000-0000-4000-8000-000000000001','{}'::uuid[],
 repeat('A student learns honesty. ',25)||'The end.','female',180,
 '{"video_type":"cartoon_story","cast":["sheru","mishti","chiku","grey","black","tux","fluffy","aunty","host"],"language":"hindi"}');
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
 c:=public.long_video_claim();
 if c->>'claimed' <> 'true' or c->'photo_object_paths' is distinct from '[]'::jsonb
 or length(c->>'line')<=300 or (c->>'video_id')::uuid is distinct from (select id from lvs_ids where n=1)
 then raise exception 'FAIL: standalone draft claim'; end if;
 perform public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,
 '{"kind":"story","parts":[{"title":"ईमानदारी","lines":[{"speaker":"sheru","say":"मैं अब सच बोलूँगा।"}]}]}'::jsonb,null);
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_approve((select id from lvs_ids where n=1));
 raise exception 'FAIL: viewer approval'; exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into lvs_ids select 2, public.long_video_approve((select id from lvs_ids where n=1));
reset role;
do $$ begin
 if not exists(select 1 from retail_private.ad_reels where id=(select id from lvs_ids where n=2)
   and source_asset_id is null and cardinality(photo_asset_ids)=0 and not motion_allowed
   and motion_request_id is null and length_seconds=180 and long_video_id=(select id from lvs_ids where n=1))
 then raise exception 'FAIL: approved standalone reel'; end if;
end $$;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; a jsonb; begin
 c:=public.ad_reel_claim();
 if c->>'standalone_story' is distinct from 'true' or c->'source_object_path' is distinct from 'null'::jsonb
 or (c->>'request_id')::uuid is distinct from (select id from lvs_ids where n=2)
 then raise exception 'FAIL: standalone reel claim'; end if;
 a:=public.long_video_for_reel((c->>'request_id')::uuid,(c->>'lease_token')::uuid);
 if a->'script'->>'kind' is distinct from 'story' then raise exception 'FAIL: approved script unavailable'; end if;
 if public.ad_reel_motion_start((c->>'request_id')::uuid,(c->>'lease_token')::uuid,'unused')->>'reason' is distinct from 'NOT_ALLOWED'
 then raise exception 'FAIL: standalone motion allowed'; end if;
 begin perform public.long_video_for_reel((c->>'request_id')::uuid,gen_random_uuid());
 raise exception 'FAIL: wrong lease accepted'; exception when object_not_in_prerequisite_state then null; end;
end $$;
reset role;
rollback;
select 'LONG_VIDEO_STANDALONE_NEGATIVE_PASS';
