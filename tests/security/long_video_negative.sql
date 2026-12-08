-- Disposable local Supabase only. Long video tab: only a shop OWNER/EDITOR
-- may ask for a script (whole minutes 1-15, known options only, the shop's
-- own uploads, one being written per shop); only the service role claims and
-- saves scripts (right lease, part count must fit the length); edits and
-- rewrites (3 at most) only on a READY script by OWNER/EDITOR; a VIEWER may
-- list but not change; another shop sees nothing; approving queues exactly
-- one ad reel of that length linked to the script, and the worker reads the
-- approved script only with that reel's lease.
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
\i supabase/candidates/long_video_20261208.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9d010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lv-owner@example.invalid','!',now(),now()),
 ('9d010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lv-viewer@example.invalid','!',now(),now()),
 ('9d010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lv-other@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9d000000-0000-4000-8000-000000000001','9d010000-0000-4000-8000-000000000001','Long video shop','rg-lv-owner');
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9d000000-0000-4000-8000-000000000002','9d010000-0000-4000-8000-000000000003','Other shop','rg-lv-other');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active)
values('9d000000-0000-4000-8000-000000000001','9d010000-0000-4000-8000-000000000002','VIEWER',true)
on conflict do nothing;
-- 1,2 the shop's uploads; 3 the other shop's upload.
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9d200000-0000-4000-8000-000000000001','9d000000-0000-4000-8000-000000000001','9d010000-0000-4000-8000-000000000001',
  '9d000000-0000-4000-8000-000000000001/uploads/9d200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','owned'),
 ('9d200000-0000-4000-8000-000000000002','9d000000-0000-4000-8000-000000000001','9d010000-0000-4000-8000-000000000001',
  '9d000000-0000-4000-8000-000000000001/uploads/9d200000-0000-4000-8000-000000000002.jpg','image/jpeg','UPLOAD','owned'),
 ('9d200000-0000-4000-8000-000000000003','9d000000-0000-4000-8000-000000000002','9d010000-0000-4000-8000-000000000003',
  '9d000000-0000-4000-8000-000000000002/uploads/9d200000-0000-4000-8000-000000000003.png','image/png','UPLOAD','owned');
create temp table lv_ids(n int, id uuid) on commit drop;
grant all on lv_ids to authenticated, service_role;

-- Owner: bad length, unknown option, other shop's photo refused; a 2-minute draft accepted.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare bad int:=0; begin
  begin perform public.long_video_draft('9d000000-0000-4000-8000-000000000001',array['9d200000-0000-4000-8000-000000000001']::uuid[],
    'silk saree festive video','female',90,'{}'::jsonb);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.long_video_draft('9d000000-0000-4000-8000-000000000001',array['9d200000-0000-4000-8000-000000000001']::uuid[],
    'silk saree festive video','female',960,'{}'::jsonb);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.long_video_draft('9d000000-0000-4000-8000-000000000001',array['9d200000-0000-4000-8000-000000000001']::uuid[],
    'silk saree festive video','female',120,'{"allow_gpu":true}'::jsonb);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.long_video_draft('9d000000-0000-4000-8000-000000000001',array['9d200000-0000-4000-8000-000000000001']::uuid[],
    'silk saree festive video','female',120,'{"style":"neon"}'::jsonb);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.long_video_draft('9d000000-0000-4000-8000-000000000001',array['9d200000-0000-4000-8000-000000000003']::uuid[],
    'silk saree festive video','female',120,'{}'::jsonb);
  exception when invalid_parameter_value then bad:=bad+1; end;
  if bad<>5 then raise exception 'FAIL: bad drafts accepted (% refused)',bad; end if;
end $$;
insert into lv_ids select 1, public.long_video_draft('9d000000-0000-4000-8000-000000000001',
  array['9d200000-0000-4000-8000-000000000001','9d200000-0000-4000-8000-000000000002']::uuid[],
  'silk saree festive video','female',120,
  '{"video_type":"festival_special","audience":["women","families"],"mood":"emotional","style":"festive_glow","language":"hinglish","captions":true,"music":false,"notes":"mention free alteration"}'::jsonb);
-- One script being written per shop.
do $$ begin
  begin perform public.long_video_draft('9d000000-0000-4000-8000-000000000001',array['9d200000-0000-4000-8000-000000000001']::uuid[],
    'second video','female',60,'{}'::jsonb);
    raise exception 'FAIL: second draft while writing';
  exception when sqlstate 'RG071' then null; end;
  -- Nothing to edit, rewrite or approve before the script is written.
  begin perform public.long_video_approve((select id from lv_ids where n=1));
    raise exception 'FAIL: approved before ready';
  exception when sqlstate '55000' then null; end;
  begin perform public.long_video_claim();
    raise exception 'FAIL: owner claimed';
  exception when insufficient_privilege then null; end;
end $$;
reset role;
-- Viewer lists but cannot ask for scripts; another shop's owner sees nothing; anon nothing.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  if jsonb_array_length(public.long_videos('9d000000-0000-4000-8000-000000000001',5))<>1 then raise exception 'FAIL: viewer list'; end if;
  begin perform public.long_video_draft('9d000000-0000-4000-8000-000000000001',array['9d200000-0000-4000-8000-000000000001']::uuid[],
    'viewer video','female',60,'{}'::jsonb);
    raise exception 'FAIL: viewer drafted';
  exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ begin
  begin perform public.long_videos('9d000000-0000-4000-8000-000000000001',5);
    raise exception 'FAIL: other shop listed';
  exception when insufficient_privilege then null; end;
  begin perform public.long_video_revise((select id from lv_ids where n=1),'make it funnier');
    raise exception 'FAIL: other shop revised';
  exception when insufficient_privilege then null; end;
end $$;
reset role;
set local role anon;
select set_config('request.jwt.claims','{"role":"anon"}',true);
do $$ begin
  begin perform public.long_videos('9d000000-0000-4000-8000-000000000001',5);
    raise exception 'FAIL: anon listed';
  exception when insufficient_privilege then null; end;
end $$;
reset role;

-- Worker: claim gives photo paths in order; wrong lease and wrong part count refused; save READY.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; s jsonb; begin
  if public.ad_reel_pending()<>1 then raise exception 'FAIL: pending counts drafts'; end if;
  c:=public.long_video_claim();
  if (c->>'video_id')::uuid<>(select id from lv_ids where n=1) or c->'photo_object_paths'->>1 not like '%.jpg'
     or c->'options'->>'language'<>'hinglish' then raise exception 'FAIL: claim %',c; end if;
  s:=jsonb_build_object('parts',(select jsonb_agg(jsonb_build_object('hook','Part','cta','Next',
       'lines',jsonb_build_array(jsonb_build_object('say','Hello there friends','caption','Hello'),
                                 jsonb_build_object('say','Look at this border','caption','Border'),
                                 jsonb_build_object('say','Come visit us soon','caption','Visit'))))
     from generate_series(1,4)));
  begin perform public.long_video_save((c->>'video_id')::uuid,gen_random_uuid(),s,null);
    raise exception 'FAIL: wrong lease saved';
  exception when sqlstate '55000' then null; end;
  begin perform public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,
                                       jsonb_build_object('parts',jsonb_build_array(s->'parts'->0)),null);
    raise exception 'FAIL: wrong part count saved';
  exception when invalid_parameter_value then null; end;
  if public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,s,null)->>'status'<>'READY' then
    raise exception 'FAIL: save'; end if;
end $$;
reset role;

-- Owner edits one line (bad index / too long refused), asks for a rewrite; the worker fails it and the old script stays READY.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare bad int:=0; begin
  begin perform public.long_video_edit((select id from lv_ids where n=1),'[{"part":9,"line":0,"say":"New words here"}]'::jsonb);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.long_video_edit((select id from lv_ids where n=1),
    jsonb_build_array(jsonb_build_object('part',0,'line',0,'say',repeat('x',181))));
  exception when invalid_parameter_value then bad:=bad+1; end;
  if bad<>2 then raise exception 'FAIL: bad edits accepted'; end if;
  perform public.long_video_edit((select id from lv_ids where n=1),'[{"part":1,"line":2,"say":"Free alteration this week only","caption":"Free alteration"}]'::jsonb);
  perform public.long_video_revise((select id from lv_ids where n=1),'Make part 2 funnier please');
end $$;
reset role;
do $$ begin
  if (select script#>>'{parts,1,lines,2,say}' from retail_private.long_videos where id=(select id from lv_ids where n=1))
     <>'Free alteration this week only' then raise exception 'FAIL: edit not saved'; end if;
end $$;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.long_video_claim();
  if c->>'feedback'<>'Make part 2 funnier please' or c->'previous_script' is null then raise exception 'FAIL: rewrite claim'; end if;
  if public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,null,'SCRIPT_FAILED')->>'status'<>'READY' then
    raise exception 'FAIL: failed rewrite lost the script'; end if;
end $$;
reset role;
-- Rewrites stop after 3.
update retail_private.long_videos set rewrites=3 where id=(select id from lv_ids where n=1);
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
  begin perform public.long_video_revise((select id from lv_ids where n=1),'again please');
    raise exception 'FAIL: fourth rewrite';
  exception when sqlstate 'RG074' then null; end;
end $$;
-- Viewer cannot approve; owner approves: one 2-minute ad reel linked to the script.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  begin perform public.long_video_approve((select id from lv_ids where n=1));
    raise exception 'FAIL: viewer approved';
  exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into lv_ids select 2, public.long_video_approve((select id from lv_ids where n=1));
do $$ begin
  begin perform public.long_video_approve((select id from lv_ids where n=1));
    raise exception 'FAIL: approved twice';
  exception when sqlstate '55000' then null; end;
  if (public.long_videos('9d000000-0000-4000-8000-000000000001',5)->0->'reel'->>'status')<>'QUEUED' then
    raise exception 'FAIL: reel not listed'; end if;
end $$;
reset role;
do $$ begin
  if (select length_seconds from retail_private.ad_reels where id=(select id from lv_ids where n=2))<>120
     or (select long_video_id from retail_private.ad_reels where id=(select id from lv_ids where n=2))<>(select id from lv_ids where n=1)
     or (select cardinality(photo_asset_ids) from retail_private.ad_reels where id=(select id from lv_ids where n=2))<>1 then
    raise exception 'FAIL: approved reel shape'; end if;
end $$;
-- Worker: the approved script only with that reel's lease.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; s jsonb; begin
  c:=public.ad_reel_claim();
  if (c->>'request_id')::uuid<>(select id from lv_ids where n=2) then raise exception 'FAIL: reel claim'; end if;
  begin perform public.long_video_for_reel((c->>'request_id')::uuid,gen_random_uuid());
    raise exception 'FAIL: wrong lease read the script';
  exception when sqlstate '55000' then null; end;
  s:=public.long_video_for_reel((c->>'request_id')::uuid,(c->>'lease_token')::uuid);
  if s#>>'{script,parts,1,lines,2,say}'<>'Free alteration this week only' or (s->>'edited')::boolean is not true
     or s->'options'->>'music'<>'false' then raise exception 'FAIL: approved script %',s; end if;
end $$;
reset role;
rollback;
select 'LONG_VIDEO_NEGATIVE_PASS';
