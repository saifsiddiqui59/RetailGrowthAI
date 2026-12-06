-- Disposable local Supabase only. Long ad reels in Azure Blob: 3-15 minute
-- reels can be queued; only the worker (service role, right lease) can
-- finish one into the fixed blob path, never a <= 1 minute reel; only a member
-- of the reel's shop gets its path (for a short signed link); the lost-worker
-- sweep waits longer for a long reel.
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
\i supabase/candidates/ad_reel_long_20261206.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9f010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adb-owner@example.invalid','!',now(),now()),
 ('9f010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adb-viewer@example.invalid','!',now(),now()),
 ('9f010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adb-other@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9f010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9f000000-0000-4000-8000-000000000001','9f010000-0000-4000-8000-000000000001','Long shop','rg-adb-owner');
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9f010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9f000000-0000-4000-8000-000000000002','9f010000-0000-4000-8000-000000000003','Other shop','rg-adb-other');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active)
values('9f000000-0000-4000-8000-000000000001','9f010000-0000-4000-8000-000000000002','VIEWER',true)
on conflict do nothing;
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9f200000-0000-4000-8000-000000000001','9f000000-0000-4000-8000-000000000001','9f010000-0000-4000-8000-000000000001',
  '9f000000-0000-4000-8000-000000000001/uploads/9f200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','Owned');
create temp table b_ids(n int, id uuid) on commit drop;
grant all on b_ids to authenticated, service_role;
-- A 3-minute reel is accepted now (unmetered shop: no credits needed).
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9f010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into b_ids select 1, public.ad_reel_request_length('9f000000-0000-4000-8000-000000000001',
  array['9f200000-0000-4000-8000-000000000001']::uuid[],'silk kurta festive sale','female',180,false);
do $$ begin
  begin perform public.ad_reel_finish_blob((select id from b_ids where n=1),gen_random_uuid(),1);
    raise exception 'FAIL: owner reached the blob finish';
  exception when insufficient_privilege then null; end;
  begin perform public.ad_reel_link('9f000000-0000-4000-8000-000000000001',(select id from b_ids where n=1));
    raise exception 'FAIL: unfinished reel linked';
  exception when sqlstate 'P0002' then null; end;
end $$;
reset role;
-- Worker: wrong lease refused; the path is fixed; a 1-minute reel cannot use blob.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; f jsonb; begin
  c:=public.ad_reel_claim();
  if (c->>'request_id')::uuid<>(select id from b_ids where n=1) then raise exception 'FAIL: claim'; end if;
  begin perform public.ad_reel_finish_blob((c->>'request_id')::uuid,gen_random_uuid(),1);
    raise exception 'FAIL: wrong lease finished';
  exception when sqlstate '55000' then null; end;
  f:=public.ad_reel_finish_blob((c->>'request_id')::uuid,(c->>'lease_token')::uuid,42.5);
  if f->>'status'<>'SUCCEEDED' then raise exception 'FAIL: finish %',f; end if;
end $$;
reset role;
do $$ begin
  if (select output_blob from retail_private.ad_reels where id=(select id from b_ids where n=1))
     <> '9f000000-0000-4000-8000-000000000001/renders/'||(select id from b_ids where n=1)::text||'.mp4'
     or (select output_asset_id from retail_private.ad_reels where id=(select id from b_ids where n=1)) is not null then
    raise exception 'FAIL: blob path'; end if;
end $$;
-- Members of the shop (owner, viewer) get the path; another shop's owner and anon do not.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9f010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  if public.ad_reel_link('9f000000-0000-4000-8000-000000000001',(select id from b_ids where n=1)) not like '9f000000-%/renders/%.mp4' then
    raise exception 'FAIL: viewer link'; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9f010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ declare denied int:=0; begin
  begin perform public.ad_reel_link('9f000000-0000-4000-8000-000000000001',(select id from b_ids where n=1));
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_link('9f000000-0000-4000-8000-000000000002',(select id from b_ids where n=1));
  exception when sqlstate 'P0002' then denied:=denied+1; end;
  if denied<>2 then raise exception 'FAIL: other shop linked (%)',denied; end if;
end $$;
reset role;
set local role anon;
select set_config('request.jwt.claims','{"role":"anon"}',true);
do $$ begin
  begin perform public.ad_reel_link('9f000000-0000-4000-8000-000000000001',(select id from b_ids where n=1));
    raise exception 'FAIL: anon linked';
  exception when insufficient_privilege then null; end;
end $$;
reset role;
-- A 1-minute reel cannot be finished into blob; a long reel is not swept as lost after 80 minutes.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9f010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into b_ids select 2, public.ad_reel_request_length('9f000000-0000-4000-8000-000000000001',
  array['9f200000-0000-4000-8000-000000000001']::uuid[],'silk kurta second','female',60,false);
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.ad_reel_claim();
  begin perform public.ad_reel_finish_blob((c->>'request_id')::uuid,(c->>'lease_token')::uuid,1);
    raise exception 'FAIL: short reel finished into blob';
  exception when invalid_parameter_value then null; end;
end $$;
reset role;
update retail_private.ad_reels set length_seconds=900, claimed_at=now()-interval '80 minutes' where id=(select id from b_ids where n=2);
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
select public.ad_reel_claim() is not null as swept1 \gset
reset role;
do $$ begin
  if (select status from retail_private.ad_reels where id=(select id from b_ids where n=2))<>'RUNNING' then
    raise exception 'FAIL: long reel swept too early'; end if;
end $$;
update retail_private.ad_reels set claimed_at=now()-interval '5 hours' where id=(select id from b_ids where n=2);
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
select public.ad_reel_claim() is not null as swept2 \gset
reset role;
do $$ begin
  if (select error_code from retail_private.ad_reels where id=(select id from b_ids where n=2)) is distinct from 'WORKER_LOST' then
    raise exception 'FAIL: lost long reel not swept'; end if;
end $$;
rollback;
select 'AD_REEL_LONG_NEGATIVE_PASS';
