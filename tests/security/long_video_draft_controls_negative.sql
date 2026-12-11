\set ON_ERROR_STOP on
\i tests/security/long_video_progress_negative.sql
\i supabase/candidates/long_video_draft_controls_20261211.sql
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
 if has_table_privilege('authenticated','retail_private.long_video_versions','SELECT')
 or has_function_privilege('anon','public.long_video_discard(uuid)','EXECUTE')
 or has_function_privilege('anon','public.long_video_versions(uuid)','EXECUTE')
 then raise exception 'FAIL: draft ACL'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into lvs_ids select 1, public.long_video_draft('9e000000-0000-4000-8000-000000000001','{}'::uuid[],
 'A student learns honesty.','female',180,'{"video_type":"cartoon_story","cast":["sheru","mishti"],"language":"hindi"}');
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
insert into lvs_ids select 3,(public.long_video_claim()->>'lease_token')::uuid;
select public.long_video_save((select id from lvs_ids where n=1),(select id from lvs_ids where n=3),
 '{"kind":"story","parts":[{"title":"ईमानदारी","lines":[{"speaker":"sheru","say":"मैं अब सच बोलूँगा।"}]}]}'::jsonb,null);
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.long_video_edit((select id from lvs_ids where n=1),'[{"part":0,"line":0,"say":"अब मैं झूठ नहीं बोलूँगा।"}]'::jsonb);
do $$ declare h jsonb; begin
 h:=public.long_video_versions((select id from lvs_ids where n=1));
 if jsonb_array_length(h)<>1 or h #>> '{0,script,parts,0,lines,0,say}' is distinct from 'मैं अब सच बोलूँगा।'
 then raise exception 'FAIL: history snapshot'; end if;
end $$;
reset role;
-- Reproduce an old original creation date followed by a new rewrite.
update retail_private.long_videos set created_at=now()-interval '10 hours' where id=(select id from lvs_ids where n=1);
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.long_video_revise((select id from lvs_ids where n=1),'Improve Hindi.');
do $$ declare p jsonb; begin
 p:=public.long_video_progress('9e000000-0000-4000-8000-000000000001',(select id from lvs_ids where n=1));
 if (p->>'queued_at')::timestamptz < now()-interval '1 minute' or p->>'started_at' is not null then
 raise exception 'FAIL: rewrite clock'; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_discard((select id from lvs_ids where n=1));
 raise exception 'FAIL: foreign discard'; exception when insufficient_privilege then null; end;
 begin perform public.long_video_versions((select id from lvs_ids where n=1));
 raise exception 'FAIL: foreign history'; exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_discard((select id from lvs_ids where n=1));
 raise exception 'FAIL: viewer discard'; exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.long_video_discard((select id from lvs_ids where n=1));
do $$ begin
 if jsonb_array_length(public.long_videos('9e000000-0000-4000-8000-000000000001',5))<>0 then raise exception 'FAIL: discarded draft visible'; end if;
 begin perform public.long_video_revise((select id from lvs_ids where n=1),'Restart discarded draft');
 raise exception 'FAIL: discarded draft revived'; exception when sqlstate '55000' then null; end;
end $$;
reset role;
do $$ begin
 if not exists(select 1 from retail_private.long_videos where id=(select id from lvs_ids where n=1) and discarded_at is not null and status='FAILED')
 then raise exception 'FAIL: quota/audit row removed'; end if;
end $$;
rollback;
select 'LONG_VIDEO_DRAFT_CONTROLS_NEGATIVE_PASS';
