-- Disposable local Supabase only. Ad reel "AI motion shot": only an
-- OWNER/EDITOR can queue it (both queues' checks apply, any refusal aborts
-- both); the worker RPCs are service-role only and lease-bound; the motion
-- credits (2 x premium_motion_second) are reserved with the reel, charged
-- only when the clip is used and refunded otherwise, also on failure.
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
\i supabase/candidates/ad_reel_motion_20261206.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9d010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adm-owner@example.invalid','!',now(),now()),
 ('9d010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adm-viewer@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9d000000-0000-4000-8000-000000000001','9d010000-0000-4000-8000-000000000001','Motion shop','rg-adm-owner');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active)
values('9d000000-0000-4000-8000-000000000001','9d010000-0000-4000-8000-000000000002','VIEWER',true)
on conflict do nothing;
insert into retail_private.credit_controls(shop_id,enabled) values('9d000000-0000-4000-8000-000000000001',true);
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9d200000-0000-4000-8000-000000000001','9d000000-0000-4000-8000-000000000001','9d010000-0000-4000-8000-000000000001',
  '9d000000-0000-4000-8000-000000000001/uploads/9d200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','Owned');

-- Browser denials: anon and viewer cannot quote or queue; owner cannot reach worker RPCs.
set local role anon;
select set_config('request.jwt.claims','{"role":"anon"}',true);
do $$ declare denied int:=0; begin
  begin perform public.ad_reel_request_motion('9d000000-0000-4000-8000-000000000001','9d200000-0000-4000-8000-000000000001','silk kurta sale');
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_motion_quote('9d000000-0000-4000-8000-000000000001');
  exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>2 then raise exception 'FAIL: anon reached motion RPCs (%)',denied; end if;
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ declare denied int:=0; begin
  begin perform public.ad_reel_request_motion('9d000000-0000-4000-8000-000000000001','9d200000-0000-4000-8000-000000000001','silk kurta sale');
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_motion_quote('9d000000-0000-4000-8000-000000000001');
  exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>2 then raise exception 'FAIL: viewer queued or quoted motion (%)',denied; end if;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare denied int:=0; q jsonb; begin
  begin perform public.ad_reel_motion(gen_random_uuid(),gen_random_uuid()); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_motion_settle(gen_random_uuid(),gen_random_uuid(),true); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_motion_start(gen_random_uuid(),gen_random_uuid(),'x y z'); exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>3 then raise exception 'FAIL: owner reached motion worker RPCs (%)',denied; end if;
  q:=public.ad_reel_motion_quote('9d000000-0000-4000-8000-000000000001');
  if (q->>'credits')::int<>30 or (q->>'seconds')::int<>2 then raise exception 'FAIL: motion quote %',q; end if;
end $$;
-- Owner queues a reel that allows motion: 39 + 30 credits reserved, nothing on the GPU queue yet.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
create temp table m_ids(n int, id uuid) on commit drop;
grant all on m_ids to authenticated, service_role;
insert into m_ids select 1, public.ad_reel_request_motion('9d000000-0000-4000-8000-000000000001','9d200000-0000-4000-8000-000000000001','silk kurta festive sale');
do $$ declare r record; begin
  select * into r from public.ad_reels('9d000000-0000-4000-8000-000000000001',5) limit 1;
  if r.status<>'QUEUED' or r.credits_quoted<>69 then raise exception 'FAIL: motion list %',row_to_json(r); end if;
end $$;
reset role;
do $$ begin
  if not (select motion_allowed from retail_private.ad_reels where id=(select id from m_ids where n=1))
     or exists (select 1 from retail_private.feature5_gpu_reels where shop_id='9d000000-0000-4000-8000-000000000001') then
    raise exception 'FAIL: motion allowance or early GPU request'; end if;
  if (select balance from retail_private.credit_wallets where shop_id='9d000000-0000-4000-8000-000000000001')<>31 then
    raise exception 'FAIL: motion credits not reserved'; end if;
end $$;
-- Worker: lease-bound status; settle used charges, a failed reel refunds the rest.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; s jsonb; st jsonb; begin
  c:=public.ad_reel_claim();
  begin perform public.ad_reel_motion((c->>'request_id')::uuid,gen_random_uuid());
    raise exception 'FAIL: wrong lease read motion';
  exception when sqlstate '55000' then null; end;
  begin perform public.ad_reel_motion_start((c->>'request_id')::uuid,gen_random_uuid(),'fabric sways');
    raise exception 'FAIL: wrong lease started motion';
  exception when sqlstate '55000' then null; end;
  s:=public.ad_reel_motion((c->>'request_id')::uuid,(c->>'lease_token')::uuid);
  if (s->>'motion')::boolean or not (s->>'allowed')::boolean then raise exception 'FAIL: allowed status %',s; end if;
  -- The plan's motion shot goes on the GPU queue with the plan's prompt; a second start is a no-op.
  st:=public.ad_reel_motion_start((c->>'request_id')::uuid,(c->>'lease_token')::uuid,'the silk drape sways gently');
  if not (st->>'started')::boolean then raise exception 'FAIL: motion start %',st; end if;
  st:=public.ad_reel_motion_start((c->>'request_id')::uuid,(c->>'lease_token')::uuid,'again');
  if st->>'reason'<>'ALREADY' then raise exception 'FAIL: double start %',st; end if;
  if (select count(*) from retail_private.feature5_gpu_reels
      where shop_id='9d000000-0000-4000-8000-000000000001' and prompt='the silk drape sways gently'
        and source_asset_id='9d200000-0000-4000-8000-000000000001' and status='QUEUED')<>1 then
    raise exception 'FAIL: GPU request not queued'; end if;
  s:=public.ad_reel_motion((c->>'request_id')::uuid,(c->>'lease_token')::uuid);
  if not (s->>'motion')::boolean or s->>'status'<>'QUEUED' or s->>'object_path' is not null then
    raise exception 'FAIL: motion status %',s; end if;
  perform public.ad_reel_motion_settle((c->>'request_id')::uuid,(c->>'lease_token')::uuid,false);
  perform public.ad_reel_finish((c->>'request_id')::uuid,(c->>'lease_token')::uuid,false,0.2,'VOICE_FAILED');
end $$;
reset role;
do $$ begin
  if (select string_agg(operation||':'||state, ',' order by operation) from retail_private.credit_reservations
      where job_id=(select id from m_ids where n=1))
     <>'campaign_copy:REFUNDED,feature4_cpu_render:REFUNDED,premium_motion_second:REFUNDED,prompt:REFUNDED,voiceover:REFUNDED'
  then raise exception 'FAIL: motion refund'; end if;
  if (select balance from retail_private.credit_wallets where shop_id='9d000000-0000-4000-8000-000000000001')<>100 then
    raise exception 'FAIL: wallet after refund'; end if;
end $$;
-- A lost worker's motion credits come back through ad_reel_refund_open too;
-- while the shop's GPU queue is busy the planned shot is refused, not queued.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9d010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into m_ids select 2, public.ad_reel_request_motion('9d000000-0000-4000-8000-000000000001','9d200000-0000-4000-8000-000000000001','second motion reel');
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; st jsonb; begin
  c:=public.ad_reel_claim();
  if (c->>'request_id')::uuid<>(select id from m_ids where n=2) then raise exception 'FAIL: claim 2'; end if;
  st:=public.ad_reel_motion_start((c->>'request_id')::uuid,(c->>'lease_token')::uuid,'fabric sways');
  if (st->>'started')::boolean or st->>'reason'<>'GPU_BUSY' then raise exception 'FAIL: busy GPU accepted %',st; end if;
end $$;
reset role;
update retail_private.ad_reels set claimed_at=now()-interval '2 hours' where id=(select id from m_ids where n=2);
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
select public.ad_reel_claim() is not null as swept \gset
reset role;
do $$ begin
  if (select string_agg(operation||':'||state, ',' order by operation) from retail_private.credit_reservations
      where job_id=(select id from m_ids where n=2) and operation='premium_motion_second')<>'premium_motion_second:REFUNDED'
  then raise exception 'FAIL: lost worker kept motion credits'; end if;
end $$;
rollback;
select 'AD_REEL_MOTION_NEGATIVE_PASS';
