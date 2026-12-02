-- Disposable local Supabase only. feature7_attach_review_draft accepts a real
-- F4 draft (no campaign_id), still binds shop, exact bytes and PENDING state,
-- and stays service-only.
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
select to_regclass('retail_private.feature57_jobs') is null as coordinator_missing \gset
\if :coordinator_missing
\i supabase/candidates/feature57_credit_coordinator_20261129.sql
\endif
select to_regclass('public.feature7_private_reviews') is null as f7_missing \gset
\if :f7_missing
\i supabase/candidates/feature7_private_video_review_20261130.sql
\endif
select to_regclass('retail_private.feature7_review_drafts') is null as fo_missing \gset
\if :fo_missing
\i supabase/candidates/feature7_credit_integration_20261130.sql
\i supabase/candidates/feature7_final_output_registry_20261201.sql
\endif
\i supabase/candidates/feature7_attach_draft_fix_20261202.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('fc010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','fc-owner@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fc010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('fc000000-0000-4000-8000-000000000001','fc010000-0000-4000-8000-000000000001','F7 attach shop','rg-fc-owner');
insert into public.campaigns(id,shop_id,created_by,brief,start_date) values
 ('fc100000-0000-4000-8000-000000000001','fc000000-0000-4000-8000-000000000001','fc010000-0000-4000-8000-000000000001','F7 attach campaign',current_date),
 ('fc100000-0000-4000-8000-000000000002','fc000000-0000-4000-8000-000000000001','fc010000-0000-4000-8000-000000000001','F7 attach campaign 2',current_date);
reset role;
-- Real F4 rg_video_v2 draft shape: shop_id but no campaign_id.
select '{"cta":"Visit today","duration_seconds":15,"mode":"media","music_asset_id":null,"output":{"fps":24,"height":1920,"width":1080},"scenes":[],"shop_id":"fc000000-0000-4000-8000-000000000001","template":"cinematic","version":"rg_video_v2"}' as d1 \gset
select '{"campaign_id":"fc100000-0000-4000-8000-000000000001","shop_id":"fc000000-0000-4000-8000-000000000001","v":2}' as d2 \gset
select '{"shop_id":"fc000000-0000-4000-8000-000000000001","v":3}' as d3 \gset
insert into public.feature7_private_reviews(id,shop_id,campaign_id,reviewer_id,canonical_draft_sha256,candidate_sha256,proposal,proposal_sha256,source_ids,media_snapshot,media_snapshot_sha256,expires_at)
select v.id,'fc000000-0000-4000-8000-000000000001',v.cid,'fc010000-0000-4000-8000-000000000001',
  encode(extensions.digest(convert_to(v.d,'UTF8'),'sha256'),'hex'),repeat(v.c,64),'{}',repeat('a',64),array[gen_random_uuid()],'[]',repeat('b',64),now()+interval '1 hour'
from (values
 ('fc300000-0000-4000-8000-000000000001'::uuid,'fc100000-0000-4000-8000-000000000001'::uuid,:'d1','1'),
 ('fc300000-0000-4000-8000-000000000002'::uuid,'fc100000-0000-4000-8000-000000000002'::uuid,:'d2','2'),
 ('fc300000-0000-4000-8000-000000000003'::uuid,'fc100000-0000-4000-8000-000000000001'::uuid,:'d3','3')) v(id,cid,d,c);

-- Browser cannot attach.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"fc010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare denied boolean:=false; begin
  begin perform public.feature7_attach_review_draft('fc000000-0000-4000-8000-000000000001','fc300000-0000-4000-8000-000000000001','{}');
  exception when insufficient_privilege then denied:=true; end;
  if not denied then raise exception 'FAIL: browser attached a draft'; end if;
end $$;
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
select set_config('fc.d1',:'d1',true), set_config('fc.d2',:'d2',true), set_config('fc.d3',:'d3',true);
do $$ begin
  -- The real F4 draft (no campaign_id) now attaches; retry is idempotent.
  if public.feature7_attach_review_draft('fc000000-0000-4000-8000-000000000001','fc300000-0000-4000-8000-000000000001',current_setting('fc.d1')) is not true
  then raise exception 'FAIL: real F4 draft refused'; end if;
  if public.feature7_attach_review_draft('fc000000-0000-4000-8000-000000000001','fc300000-0000-4000-8000-000000000001',current_setting('fc.d1')) is not true
  then raise exception 'FAIL: idempotent attach'; end if;
  -- Other bytes for the same review, wrong shop: refused.
  if public.feature7_attach_review_draft('fc000000-0000-4000-8000-000000000001','fc300000-0000-4000-8000-000000000001',current_setting('fc.d3'))
  then raise exception 'FAIL: other bytes attached'; end if;
  if public.feature7_attach_review_draft('fc000000-0000-4000-8000-000000000002','fc300000-0000-4000-8000-000000000001',current_setting('fc.d1'))
  then raise exception 'FAIL: wrong shop attached'; end if;
  -- A draft that names a different campaign than its review is still refused.
  if public.feature7_attach_review_draft('fc000000-0000-4000-8000-000000000001','fc300000-0000-4000-8000-000000000002',current_setting('fc.d2'))
  then raise exception 'FAIL: campaign mismatch attached'; end if;
end $$;
reset role;
update public.feature7_private_reviews set state='REJECTED',revision=1,decided_at=now(),decided_by=reviewer_id
  where id='fc300000-0000-4000-8000-000000000003';
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ begin
  if public.feature7_attach_review_draft('fc000000-0000-4000-8000-000000000001','fc300000-0000-4000-8000-000000000003',current_setting('fc.d3'))
  then raise exception 'FAIL: decided review attached'; end if;
end $$;
rollback;
select 'PASS: F7 attach-draft fix boundaries' as result;
