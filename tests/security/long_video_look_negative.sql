\set ON_ERROR_STOP on
\i tests/security/long_video_cancel_negative.sql
\i supabase/candidates/long_video_look_20261229.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9e010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lvk-owner@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lvk-viewer@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','lvk-other@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('88ae93a2-96b8-5165-afda-cd05cfe52add','9e010000-0000-4000-8000-000000000001','Look test shop','rg-lvk-owner');
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9e000000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003','Other shop','rg-lvk-other');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active)
values('88ae93a2-96b8-5165-afda-cd05cfe52add','9e010000-0000-4000-8000-000000000002','VIEWER',true)
on conflict do nothing;
insert into retail_private.long_videos(id,shop_id,created_by,photo_asset_ids,line,voice,length_seconds,options,status,script) values
 ('9e300000-0000-4000-8000-000000000001','88ae93a2-96b8-5165-afda-cd05cfe52add','9e010000-0000-4000-8000-000000000001','{}','A student learns honesty.','female',180,
  '{"video_type":"cartoon_story","cast":["sheru","mishti"]}','READY','{"kind":"story","parts":[]}'),
 ('9e300000-0000-4000-8000-000000000002','88ae93a2-96b8-5165-afda-cd05cfe52add','9e010000-0000-4000-8000-000000000001','{}','A student learns honesty.','female',180,
  '{"video_type":"cartoon_story","cast":["sheru","mishti"]}','QUEUED',null),
 ('9e300000-0000-4000-8000-000000000003','9e000000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003','{}','A student learns honesty.','female',180,
  '{"video_type":"cartoon_story","cast":["sheru","mishti"]}','READY','{"kind":"story","parts":[]}');
do $$ begin
 if has_function_privilege('anon','public.long_video_set_look(uuid,text)','EXECUTE')
  or has_function_privilege('anon','public.long_video_looks(uuid)','EXECUTE')
 then raise exception 'FAIL: look ACL'; end if;
end $$;
set local role authenticated;
-- A viewer and another shop's owner cannot see or choose the test shop's looks.
do $$ declare who text; begin
 foreach who in array array['9e010000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003'] loop
  perform set_config('request.jwt.claims','{"role":"authenticated","sub":"'||who||'","is_anonymous":false}',true);
  begin perform public.long_video_looks('88ae93a2-96b8-5165-afda-cd05cfe52add');
  raise exception 'FAIL: looks shown to %', who; exception when insufficient_privilege then null; end;
  begin perform public.long_video_set_look('9e300000-0000-4000-8000-000000000001','3d');
  raise exception 'FAIL: look set by %', who; exception when insufficient_privilege then null; end;
 end loop;
 -- Any other shop has the 2D look only (still signed in as its owner).
 if public.long_video_looks('9e000000-0000-4000-8000-000000000002') <> '["2d"]'::jsonb then raise exception 'FAIL: 3D outside the test shop'; end if;
 begin perform public.long_video_set_look('9e300000-0000-4000-8000-000000000003','3d');
 raise exception 'FAIL: 3D saved outside the test shop'; exception when sqlstate '22023' then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
 if public.long_video_looks('88ae93a2-96b8-5165-afda-cd05cfe52add') <> '["3d","2d"]'::jsonb then raise exception 'FAIL: looks'; end if;
 if public.long_video_set_look('9e300000-0000-4000-8000-000000000001','3d') <> '3d' then raise exception 'FAIL: set look'; end if;
 begin perform public.long_video_set_look('9e300000-0000-4000-8000-000000000001','4d');
 raise exception 'FAIL: unknown look'; exception when sqlstate '22023' then null; end;
 begin perform public.long_video_set_look('9e300000-0000-4000-8000-000000000001',null);
 raise exception 'FAIL: null look'; exception when sqlstate '22023' then null; end;
 begin perform public.long_video_set_look('9e300000-0000-4000-8000-000000000002','3d');
 raise exception 'FAIL: look before the script'; exception when sqlstate '55000' then null; end;
end $$;
reset role;
do $$ begin
 if (select options from retail_private.long_videos where id='9e300000-0000-4000-8000-000000000001')
   <> '{"video_type":"cartoon_story","cast":["sheru","mishti"],"look":"3d"}'::jsonb
 or exists(select 1 from retail_private.long_videos where id<>'9e300000-0000-4000-8000-000000000001' and options ? 'look')
 then raise exception 'FAIL: saved look'; end if;
end $$;
rollback;
select 'LONG_VIDEO_LOOK_NEGATIVE_PASS';
