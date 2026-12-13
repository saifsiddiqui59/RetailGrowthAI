\set ON_ERROR_STOP on
\i tests/security/long_video_manual_plan_negative.sql
\i supabase/candidates/long_video_cancel_20261213.sql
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
 if has_function_privilege('anon','public.long_video_cancel(uuid)','EXECUTE')
 or not has_function_privilege('authenticated','public.long_video_cancel(uuid)','EXECUTE')
 or has_function_privilege('anon','public.long_video_cancel_available()','EXECUTE')
 or has_function_privilege('anon','public.long_video_job_cancelled(uuid,text)','EXECUTE')
 or has_function_privilege('authenticated','public.long_video_job_cancelled(uuid,text)','EXECUTE')
 or not has_function_privilege('service_role','public.long_video_job_cancelled(uuid,text)','EXECUTE')
 then raise exception 'FAIL: cancel ACL'; end if;
end $$;
-- 1: a first script being written is dropped; viewers and other shops cannot cancel.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into lvs_ids select 1, public.long_video_draft('9e000000-0000-4000-8000-000000000001','{}'::uuid[],
 'A student learns honesty.','female',180,'{"video_type":"cartoon_story","cast":["sheru","mishti"],"language":"hindi"}');
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
insert into lvs_ids select 3,(public.long_video_claim()->>'lease_token')::uuid;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_cancel((select id from lvs_ids where n=1));
 raise exception 'FAIL: viewer cancelled'; exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ begin
 begin perform public.long_video_cancel((select id from lvs_ids where n=1));
 raise exception 'FAIL: other shop cancelled'; exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
 if (public.long_video_cancel((select id from lvs_ids where n=1))->>'kept_script')::boolean then raise exception 'FAIL: first draft kept'; end if;
 begin perform public.long_video_cancel((select id from lvs_ids where n=1));
 raise exception 'FAIL: cancelled twice'; exception when insufficient_privilege then null; end;
end $$;
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ begin
 if not public.long_video_job_cancelled((select id from lvs_ids where n=1),'script') then raise exception 'FAIL: worker not told'; end if;
 begin perform public.long_video_save((select id from lvs_ids where n=1),(select id from lvs_ids where n=3),'{"kind":"story","parts":[{"title":"ईमानदारी","lines":[{"speaker":"sheru","say":"मैं सच बोलूँगा।"}]}]}'::jsonb,null);
 raise exception 'FAIL: cancelled script saved'; exception when sqlstate '55000' then null; end;
end $$;
reset role;
do $$ begin
 if not exists(select 1 from retail_private.long_videos where id=(select id from lvs_ids where n=1) and status='FAILED'
   and discarded_at is not null and error_code='CANCELLED_BY_USER' and lease_token is null)
 then raise exception 'FAIL: first draft cancel state'; end if;
end $$;
-- 2: a cancelled rewrite keeps the earlier script and gives the rewrite back.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into lvs_ids select 2, public.long_video_draft('9e000000-0000-4000-8000-000000000001','{}'::uuid[],
 'A student learns honesty.','female',180,'{"video_type":"cartoon_story","cast":["sheru","mishti"],"language":"hindi"}');
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
insert into lvs_ids select 4,(public.long_video_claim()->>'lease_token')::uuid;
select public.long_video_save((select id from lvs_ids where n=2),(select id from lvs_ids where n=4),'{"kind":"story","parts":[{"title":"ईमानदारी","lines":[{"speaker":"sheru","say":"मैं सच बोलूँगा।"}]}]}'::jsonb,null);
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.long_video_revise((select id from lvs_ids where n=2),'Make it funnier');
do $$ begin
 begin perform public.long_video_cancel(gen_random_uuid());
 raise exception 'FAIL: unknown id'; exception when insufficient_privilege then null; end;
end $$;
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
select public.long_video_claim();
do $$ begin
 if public.long_video_job_cancelled((select id from lvs_ids where n=2),'script') then raise exception 'FAIL: running job reported cancelled'; end if;
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
 if not (public.long_video_cancel((select id from lvs_ids where n=2))->>'kept_script')::boolean then raise exception 'FAIL: rewrite lost script'; end if;
 begin perform public.long_video_cancel((select id from lvs_ids where n=2));
 raise exception 'FAIL: nothing to cancel'; exception when sqlstate '55000' then null; end;
end $$;
reset role;
do $$ begin
 if not exists(select 1 from retail_private.long_videos where id=(select id from lvs_ids where n=2) and status='READY' and rewrites=0
   and feedback is null and lease_token is null and script->>'kind'='story' and discarded_at is null)
 then raise exception 'FAIL: rewrite cancel state'; end if;
end $$;
-- 3: a video being made stops, its script comes back for approval.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into lvs_ids select 5, public.long_video_approve((select id from lvs_ids where n=2));
reset role;
-- Cancelled while still queued (no worker yet).
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
 if not (public.long_video_cancel((select id from lvs_ids where n=2))->>'video')::boolean then raise exception 'FAIL: video not cancelled'; end if;
end $$;
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ begin
 if not public.long_video_job_cancelled((select id from lvs_ids where n=5),'render') then raise exception 'FAIL: render not told'; end if;
 if public.long_video_job_cancelled((select id from lvs_ids where n=5),'other') then raise exception 'FAIL: bad phase'; end if;
end $$;
reset role;
do $$ begin
 if not exists(select 1 from retail_private.ad_reels where id=(select id from lvs_ids where n=5) and status='FAILED' and finished_at is not null
   and lease_token is null and error_code='CANCELLED_BY_USER')
 or not exists(select 1 from retail_private.long_videos where id=(select id from lvs_ids where n=2) and status='READY' and reel_id is null)
 or exists(select 1 from retail_private.credit_reservations where job_id=(select id from lvs_ids where n=5) and state='RESERVED')
 then raise exception 'FAIL: video cancel state'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.long_video_approve((select id from lvs_ids where n=2)) is not null;
reset role;
rollback;
select 'LONG_VIDEO_CANCEL_NEGATIVE_PASS';
