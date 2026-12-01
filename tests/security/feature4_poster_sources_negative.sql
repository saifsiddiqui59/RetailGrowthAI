-- Real disposable Postgres test: Feature 3 CPU poster outputs may feed an F4
-- reel only when bound to a SUCCEEDED same-shop poster job. Always rolled
-- back. NEVER run on hosted DEV/PROD.
\set ON_ERROR_STOP on
select to_regclass('public.feature4_creative_plans') is null as feature4_plans_missing \gset
\if :feature4_plans_missing
\i supabase/candidates/feature4_reviewed_cpu_plans_20261121.sql
\endif
select to_regclass('public.feature4_cpu_render_jobs') is null as feature4_jobs_missing \gset
\if :feature4_jobs_missing
\i supabase/candidates/feature4_cpu_render_jobs_20261121.sql
\i supabase/candidates/feature4_cpu_worker_claim_20261122.sql
\i supabase/candidates/feature4_cpu_worker_outbox_20261122.sql
\i supabase/candidates/feature4_cpu_worker_finish_20261122.sql
\i supabase/candidates/feature4_cpu_worker_poison_20261122.sql
\endif
\i supabase/candidates/feature4_poster_sources_20261201.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values
 ('f6010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000',
  'authenticated','authenticated','f4-poster-a@example.invalid','!',now(),now()),
 ('f6010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000',
  'authenticated','authenticated','f4-poster-b@example.invalid','!',now(),now());

set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f6010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('f6000000-0000-4000-8000-000000000001',
       'f6010000-0000-4000-8000-000000000001','Poster Shop A','feature4-poster-a');
insert into public.campaigns(id,shop_id,created_by,brief,start_date)
values('f6100000-0000-4000-8000-000000000001',
       'f6000000-0000-4000-8000-000000000001',
       'f6010000-0000-4000-8000-000000000001','Poster reel fixture',current_date);
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f6010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('f6000000-0000-4000-8000-000000000002',
       'f6010000-0000-4000-8000-000000000002','Poster Shop B','feature4-poster-b');
reset role;

update public.campaigns set status='DRAFT'
 where id='f6100000-0000-4000-8000-000000000001';
insert into public.campaign_days(id,campaign_id,shop_id,day_index,scheduled_date,topic)
values('f6400000-0000-4000-8000-000000000001',
       'f6100000-0000-4000-8000-000000000001',
       'f6000000-0000-4000-8000-000000000001',1,current_date,'Poster day');
-- a1 upload (poster input), a2 real poster output, a3 GPU output relabelled
-- 'owned', a4 poster-path GENERATED without a job, a5 shop B poster output.
insert into public.media_assets(id,shop_id,created_by,storage_bucket,object_path,
  mime_type,source,license_name,attribution)
values
 ('f6200000-0000-4000-8000-000000000001','f6000000-0000-4000-8000-000000000001',
  'f6010000-0000-4000-8000-000000000001','retailgrowth-media',
  'f6000000-0000-4000-8000-000000000001/uploads/f6200000-0000-4000-8000-000000000001.png',
  'image/png','UPLOAD','owned','Retailer product photo'),
 ('f6200000-0000-4000-8000-000000000002','f6000000-0000-4000-8000-000000000001',
  'f6010000-0000-4000-8000-000000000001','retailgrowth-media',
  'f6000000-0000-4000-8000-000000000001/posters/f6500000-0000-4000-8000-000000000001/f6900000-0000-4000-8000-000000000001.png',
  'image/png','GENERATED','owned','Generated from retailer-licensed poster inputs'),
 ('f6200000-0000-4000-8000-000000000003','f6000000-0000-4000-8000-000000000001',
  'f6010000-0000-4000-8000-000000000001','retailgrowth-media',
  'f6000000-0000-4000-8000-000000000001/feature3/gpu/f6900000-0000-4000-8000-000000000003/'
    || repeat('a',64) || '.png',
  'image/png','GENERATED','owned','Relabelled unreviewed GPU output'),
 ('f6200000-0000-4000-8000-000000000004','f6000000-0000-4000-8000-000000000001',
  'f6010000-0000-4000-8000-000000000001','retailgrowth-media',
  'f6000000-0000-4000-8000-000000000001/posters/f6500000-0000-4000-8000-000000000001/f6900000-0000-4000-8000-000000000004.png',
  'image/png','GENERATED','owned','Poster path without a job'),
 ('f6200000-0000-4000-8000-000000000005','f6000000-0000-4000-8000-000000000002',
  'f6010000-0000-4000-8000-000000000002','retailgrowth-media',
  'f6000000-0000-4000-8000-000000000002/posters/f6500000-0000-4000-8000-000000000002/f6900000-0000-4000-8000-000000000005.png',
  'image/png','GENERATED','owned','Generated from retailer-licensed poster inputs');
insert into public.campaigns(id,shop_id,created_by,brief,start_date,status)
values('f6100000-0000-4000-8000-000000000002',
       'f6000000-0000-4000-8000-000000000002',
       'f6010000-0000-4000-8000-000000000002','Shop B fixture',current_date,'DRAFT');
insert into public.campaign_days(id,campaign_id,shop_id,day_index,scheduled_date,topic)
values('f6400000-0000-4000-8000-000000000002',
       'f6100000-0000-4000-8000-000000000002',
       'f6000000-0000-4000-8000-000000000002',1,current_date,'Shop B day');
insert into public.poster_drafts(id,shop_id,campaign_id,day_id,created_by,source_asset_id,
  template,format,business_name,accent_color,background_color,idempotency_key,status,output_asset_id)
values
 ('f6500000-0000-4000-8000-000000000001','f6000000-0000-4000-8000-000000000001',
  'f6100000-0000-4000-8000-000000000001','f6400000-0000-4000-8000-000000000001',
  'f6010000-0000-4000-8000-000000000001','f6200000-0000-4000-8000-000000000001',
  'bold','portrait','Poster Shop A','#112233','#ffffff',repeat('1',64),'READY',
  'f6200000-0000-4000-8000-000000000002'),
 ('f6500000-0000-4000-8000-000000000002','f6000000-0000-4000-8000-000000000002',
  'f6100000-0000-4000-8000-000000000002','f6400000-0000-4000-8000-000000000002',
  'f6010000-0000-4000-8000-000000000002','f6200000-0000-4000-8000-000000000005',
  'bold','portrait','Poster Shop B','#112233','#ffffff',repeat('2',64),'READY',
  'f6200000-0000-4000-8000-000000000005');
insert into public.poster_jobs(id,shop_id,poster_id,requested_by,revision,snapshot,status,output_asset_id)
values
 ('f6600000-0000-4000-8000-000000000001','f6000000-0000-4000-8000-000000000001',
  'f6500000-0000-4000-8000-000000000001','f6010000-0000-4000-8000-000000000001',
  1,'{}'::jsonb,'SUCCEEDED','f6200000-0000-4000-8000-000000000002'),
 ('f6600000-0000-4000-8000-000000000002','f6000000-0000-4000-8000-000000000002',
  'f6500000-0000-4000-8000-000000000002','f6010000-0000-4000-8000-000000000002',
  1,'{}'::jsonb,'SUCCEEDED','f6200000-0000-4000-8000-000000000005');

do $$
declare a uuid := 'f6000000-0000-4000-8000-000000000001';
begin
  if retail_private.feature4_source_still_eligible(a,'f6200000-0000-4000-8000-000000000001') is not true
    then raise exception 'FAIL: owned upload no longer eligible'; end if;
  if retail_private.feature4_source_still_eligible(a,'f6200000-0000-4000-8000-000000000002') is not true
    then raise exception 'FAIL: SUCCEEDED same-shop poster output rejected'; end if;
  if retail_private.feature4_source_still_eligible(a,'f6200000-0000-4000-8000-000000000003') is not false
    then raise exception 'FAIL: relabelled GPU output accepted'; end if;
  if retail_private.feature4_source_still_eligible(a,'f6200000-0000-4000-8000-000000000004') is not false
    then raise exception 'FAIL: poster path without SUCCEEDED job accepted'; end if;
  if retail_private.feature4_source_still_eligible(a,'f6200000-0000-4000-8000-000000000005') is not false
    then raise exception 'FAIL: foreign shop poster accepted'; end if;
  if retail_private.feature4_source_still_eligible(a,'f6200000-0000-4000-8000-000000000099') is not false
    then raise exception 'FAIL: missing asset accepted'; end if;
end $$;

-- License downgrade and job rollback both revoke eligibility.
update public.media_assets set license_name='cc0'
 where id='f6200000-0000-4000-8000-000000000002';
do $$ begin
  if retail_private.feature4_source_still_eligible('f6000000-0000-4000-8000-000000000001',
     'f6200000-0000-4000-8000-000000000002') is not false
    then raise exception 'FAIL: non-owned poster output accepted'; end if;
end $$;
update public.media_assets set license_name='owned'
 where id='f6200000-0000-4000-8000-000000000002';

-- Browsers cannot call the helper.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f6010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$
declare refused boolean := false;
begin
  begin
    perform retail_private.feature4_source_still_eligible(
      'f6000000-0000-4000-8000-000000000001','f6200000-0000-4000-8000-000000000002');
  exception when insufficient_privilege then refused := true; end;
  if not refused then raise exception 'FAIL: authenticated called eligibility helper'; end if;
end $$;
reset role;

-- End to end: a service-issued plan using the poster output can be reviewed
-- by the shop owner; the same plan over the relabelled GPU output cannot.
with proposals(id,asset) as (values
  ('f6300000-0000-4000-8000-000000000001'::uuid,'f6200000-0000-4000-8000-000000000002'),
  ('f6300000-0000-4000-8000-000000000002'::uuid,'f6200000-0000-4000-8000-000000000003')
), docs as (
  select id,asset,('{
   "version":"creative_direction_v1","source_feature":"feature2",
   "approved":false,"shop_id":"f6000000-0000-4000-8000-000000000001",
   "campaign_id":"f6100000-0000-4000-8000-000000000001",
   "duration_seconds":30,"template":"cinematic","cta":"Visit our shop",
   "script":{"source_feature":"feature2","approved":false,
      "approved_text":["Our new poster","Visit our shop"],"cta":"Visit our shop"},
   "scenes":[
     {"duration":15,"headline":"Our new poster","asset_id":"'||asset||'",
       "animation_preset":"subtle_zoom","transition":"cut"},
     {"duration":15,"headline":"Visit our shop","asset_id":"'||asset||'",
       "animation_preset":"subtle_zoom","transition":"fade"}]
  }')::jsonb as data from proposals
)
insert into public.feature4_creative_plans(
 id,shop_id,campaign_id,issued_by,proposal,proposal_sha256,media_asset_ids)
select id,'f6000000-0000-4000-8000-000000000001',
  'f6100000-0000-4000-8000-000000000001',
  'f6010000-0000-4000-8000-000000000001',data,
  pg_catalog.encode(extensions.digest(pg_catalog.convert_to(
    retail_private.python_json_v1(data),'UTF8'),'sha256'),'hex'),
  array[asset::uuid]
from docs;
select proposal_sha256 as poster_sha from public.feature4_creative_plans
 where id='f6300000-0000-4000-8000-000000000001' \gset
select proposal_sha256 as gpu_sha from public.feature4_creative_plans
 where id='f6300000-0000-4000-8000-000000000002' \gset
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"f6010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.feature4_review_cpu_plan('f6300000-0000-4000-8000-000000000002',:'gpu_sha') is null as gpu_refused \gset
select public.feature4_review_cpu_plan('f6300000-0000-4000-8000-000000000001',:'poster_sha') is not null as poster_approved \gset
reset role;
\if :gpu_refused
\else
do $$ begin raise exception 'FAIL: relabelled GPU output plan was approved'; end $$;
\endif
\if :poster_approved
\else
do $$ begin raise exception 'FAIL: poster output plan could not be approved'; end $$;
\endif
do $$ begin
  if (select media_snapshot->0->>'source' from public.feature4_creative_plans
       where id='f6300000-0000-4000-8000-000000000001') is distinct from 'GENERATED'
    then raise exception 'FAIL: approved snapshot lost poster provenance'; end if;
end $$;
rollback;
\echo 'F4_POSTER_SOURCES_SQL=PASS'
