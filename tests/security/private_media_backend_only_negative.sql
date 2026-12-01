-- Real disposable Postgres test for the private-media backend-only candidate.
-- Always rolled back. NEVER run on hosted DEV/PROD.
\set ON_ERROR_STOP on
\i supabase/candidates/private_media_backend_only_20261201.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('a7010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000',
  'authenticated','authenticated','pm-owner-a@example.invalid','!',now(),now()),
 ('a7010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000',
  'authenticated','authenticated','pm-owner-b@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"a7010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug) values
 ('a7000000-0000-4000-8000-000000000001','a7010000-0000-4000-8000-000000000001','PM Shop A','pm-shop-a');
select set_config('request.jwt.claims','{"role":"authenticated","sub":"a7010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug) values
 ('a7000000-0000-4000-8000-000000000002','a7010000-0000-4000-8000-000000000002','PM Shop B','pm-shop-b');
reset role;
-- registered (A), orphan (A), registered (B)
insert into storage.objects(bucket_id,name,owner_id,metadata) values
 ('retailgrowth-media','a7000000-0000-4000-8000-000000000001/uploads/a7200000-0000-4000-8000-000000000001.png',
  'a7010000-0000-4000-8000-000000000001','{"mimetype":"image/png"}'),
 ('retailgrowth-media','a7000000-0000-4000-8000-000000000001/uploads/a7200000-0000-4000-8000-000000000002.png',
  'a7010000-0000-4000-8000-000000000001','{"mimetype":"image/png"}'),
 ('retailgrowth-media','a7000000-0000-4000-8000-000000000002/uploads/a7200000-0000-4000-8000-000000000003.png',
  'a7010000-0000-4000-8000-000000000002','{"mimetype":"image/png"}');
insert into public.media_assets(shop_id,created_by,object_path,mime_type,source,license_name) values
 ('a7000000-0000-4000-8000-000000000001','a7010000-0000-4000-8000-000000000001',
  'a7000000-0000-4000-8000-000000000001/uploads/a7200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','owned'),
 ('a7000000-0000-4000-8000-000000000002','a7010000-0000-4000-8000-000000000002',
  'a7000000-0000-4000-8000-000000000002/uploads/a7200000-0000-4000-8000-000000000003.png','image/png','UPLOAD','owned');
-- shop B owner is a VIEWER of shop A
insert into public.shop_memberships(shop_id,user_id,role,active) values
 ('a7000000-0000-4000-8000-000000000001','a7010000-0000-4000-8000-000000000002','VIEWER',true);

set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"a7010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $t$ begin
  if exists(select 1 from storage.objects where name like 'a7000000-0000-4000-8000-000000000001/uploads/a7200000-0000-4000-8000-000000000001.png')
  then raise exception 'FAIL: owner can read a REGISTERED object directly'; end if;
  if not exists(select 1 from storage.objects where name='a7000000-0000-4000-8000-000000000001/uploads/a7200000-0000-4000-8000-000000000002.png')
  then raise exception 'FAIL: owner lost orphan-upload visibility (cleanup would break)'; end if;
  if exists(select 1 from storage.objects where name like 'a7000000-0000-4000-8000-000000000002/%')
  then raise exception 'FAIL: foreign shop object visible'; end if;
  -- registered rows are still visible through media_assets RLS (gateway path)
  if (select count(*) from public.media_assets where shop_id='a7000000-0000-4000-8000-000000000001') <> 1
  then raise exception 'FAIL: media_assets RLS changed'; end if;
end $t$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"a7010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $t$ begin
  if exists(select 1 from storage.objects where name like 'a7000000-0000-4000-8000-000000000001/%')
  then raise exception 'FAIL: VIEWER can read shop A objects directly'; end if;
  if exists(select 1 from storage.objects where name like 'a7000000-0000-4000-8000-000000000002/%')
  then raise exception 'FAIL: owner B can read own REGISTERED object directly'; end if;
end $t$;
reset role;
select 'PRIVATE_MEDIA_BACKEND_ONLY_NEGATIVE=PASS' as result;
rollback;
