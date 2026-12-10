-- Disposable local Supabase only. Long video "Cartoon story" type: a story
-- needs a cast from the fixed character library and is Hindi only; Hindi and a
-- cast are refused for product videos; the worker saves 1-16 scenes for a story
-- and a story script never on a product video; edits and approval work as
-- before (one reel of the chosen length linked to the story).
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


-- Owner: a cartoon story needs a cast from the library (2-9, no repeats), its
-- language can only be Hindi, Hindi and a cast are refused for other types.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare bad int:=0; o jsonb; begin
  foreach o in array array[
    '{"video_type":"cartoon_story"}',
    '{"video_type":"cartoon_story","cast":["sheru"]}',
    '{"video_type":"cartoon_story","cast":["sheru","sheru"]}',
    '{"video_type":"cartoon_story","cast":["sheru","dragon"]}',
    '{"video_type":"cartoon_story","cast":["sheru","mishti"],"language":"english"}',
    '{"video_type":"cartoon_story","cast":["sheru","mishti"],"allow_gpu":true}',
    '{"video_type":"offer_sale","language":"hindi"}',
    '{"video_type":"offer_sale","cast":["sheru","mishti"]}']::jsonb[] loop
    begin perform public.long_video_draft('9e000000-0000-4000-8000-000000000001',array['9e200000-0000-4000-8000-000000000001']::uuid[],
      'cats fall in love at our shop','female',180,o);
    exception when invalid_parameter_value then bad:=bad+1; end;
  end loop;
  if bad<>8 then raise exception 'FAIL: bad story options accepted (% refused)',bad; end if;
end $$;
insert into lvs_ids select 1, public.long_video_draft('9e000000-0000-4000-8000-000000000001',
  array['9e200000-0000-4000-8000-000000000001']::uuid[], 'cats fall in love at our shop','female',180,
  '{"video_type":"cartoon_story","cast":["sheru","mishti","chiku"],"language":"hindi","mood":"fun","music":true,"notes":"happy ending"}'::jsonb);
reset role;

-- Worker: a product-shaped script is refused for a story, 0 or 17 scenes refused, 2 scenes saved.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; part jsonb; bad int:=0; begin
  c:=public.long_video_claim();
  if (c->>'video_id')::uuid<>(select id from lvs_ids where n=1) or c->'options'->>'video_type'<>'cartoon_story' then
    raise exception 'FAIL: story claim %',c; end if;
  part:=jsonb_build_object('title','दुकान पर मुलाकात','lines',jsonb_build_array(
        jsonb_build_object('speaker','sheru','say','अरे मिष्टी, कैसी हो?'),
        jsonb_build_object('speaker','mishti','say','बहुत अच्छी, शेरू!')));
  begin perform public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,
     jsonb_build_object('parts',jsonb_build_array(part,part,part,part,part,part)),null);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,
     jsonb_build_object('kind','story','parts','[]'::jsonb),null);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,
     jsonb_build_object('kind','story','parts',(select jsonb_agg(part) from generate_series(1,17))),null);
  exception when invalid_parameter_value then bad:=bad+1; end;
  if bad<>3 then raise exception 'FAIL: bad story scripts saved (% refused)',bad; end if;
  if public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,
       jsonb_build_object('kind','story','parts',jsonb_build_array(part,part)),null)->>'status'<>'READY' then
    raise exception 'FAIL: story save'; end if;
end $$;
reset role;

-- Owner edits a line of the story and approves: one 3-minute reel linked to it.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.long_video_edit((select id from lvs_ids where n=1),'[{"part":1,"line":0,"say":"अरे मिष्टी, आज बहुत सुंदर लग रही हो!"}]'::jsonb);
insert into lvs_ids select 2, public.long_video_approve((select id from lvs_ids where n=1));
-- A product draft can no longer be saved as a story.
insert into lvs_ids select 3, public.long_video_draft('9e000000-0000-4000-8000-000000000001',
  array['9e200000-0000-4000-8000-000000000001']::uuid[], 'silk saree sale','female',60,'{"video_type":"offer_sale"}'::jsonb);
reset role;
do $$ begin
  if (select length_seconds from retail_private.ad_reels where id=(select id from lvs_ids where n=2))<>180
     or (select long_video_id from retail_private.ad_reels where id=(select id from lvs_ids where n=2))<>(select id from lvs_ids where n=1)
     or (select script#>>'{parts,1,lines,0,say}' from retail_private.long_videos where id=(select id from lvs_ids where n=1))
        <>'अरे मिष्टी, आज बहुत सुंदर लग रही हो!' then
    raise exception 'FAIL: approved story shape'; end if;
end $$;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.long_video_claim();
  if (c->>'video_id')::uuid<>(select id from lvs_ids where n=3) then raise exception 'FAIL: product claim'; end if;
  begin perform public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,
     jsonb_build_object('kind','story','parts',jsonb_build_array(jsonb_build_object('lines','[]'::jsonb),jsonb_build_object('lines','[]'::jsonb))),null);
    raise exception 'FAIL: story saved on a product video';
  exception when invalid_parameter_value then null; end;
  begin perform public.long_video_save((c->>'video_id')::uuid,(c->>'lease_token')::uuid,
     jsonb_build_object('kind','story','parts','[]'::jsonb),null);
    raise exception 'FAIL: empty story saved';
  exception when invalid_parameter_value then null; end;
end $$;
reset role;
rollback;
select 'LONG_VIDEO_STORY_NEGATIVE_PASS';

-- Exercise the follow-up candidate after the legacy regression transaction rolls back.
-- Both scripts independently require the disposable local database.
\i tests/security/long_video_standalone_negative.sql
