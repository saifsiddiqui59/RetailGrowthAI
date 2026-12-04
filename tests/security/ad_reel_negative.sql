-- Disposable local Supabase only. "Make my ad reel" queue: only an
-- OWNER/EDITOR of the shop can queue a reel from the shop's own uploaded
-- photo; viewers/foreign users/anon cannot; the worker RPCs are service-role
-- only; caps and the lease are enforced; credits are reserved up front,
-- charged per finished step and refunded when the reel fails; success
-- registers exactly one GENERATED MP4 asset.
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
\i supabase/candidates/ad_reel_20261204.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9c010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adr-owner@example.invalid','!',now(),now()),
 ('9c010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adr-viewer@example.invalid','!',now(),now()),
 ('9c010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adr-foreign@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9c000000-0000-4000-8000-000000000001','9c010000-0000-4000-8000-000000000001','Ad reel shop','rg-adr-owner');
reset role;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
set local role authenticated;
insert into public.shops(id,owner_user_id,name,slug)
values('9c000000-0000-4000-8000-000000000002','9c010000-0000-4000-8000-000000000003','Ad reel foreign shop','rg-adr-foreign');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active)
values('9c000000-0000-4000-8000-000000000001','9c010000-0000-4000-8000-000000000002','VIEWER',true)
on conflict do nothing;
insert into retail_private.credit_controls(shop_id,enabled) values('9c000000-0000-4000-8000-000000000001',true);
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9c200000-0000-4000-8000-000000000001','9c000000-0000-4000-8000-000000000001','9c010000-0000-4000-8000-000000000001',
  '9c000000-0000-4000-8000-000000000001/uploads/9c200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','Owned'),
 ('9c200000-0000-4000-8000-000000000002','9c000000-0000-4000-8000-000000000002','9c010000-0000-4000-8000-000000000003',
  '9c000000-0000-4000-8000-000000000002/uploads/9c200000-0000-4000-8000-000000000002.png','image/png','UPLOAD','Owned'),
 ('9c200000-0000-4000-8000-000000000003','9c000000-0000-4000-8000-000000000001','9c010000-0000-4000-8000-000000000001',
  '9c000000-0000-4000-8000-000000000001/renders/9c200000-0000-4000-8000-000000000003.mp4','video/mp4','GENERATED','Owned');

-- Browser denials.
set local role anon;
select set_config('request.jwt.claims','{"role":"anon"}',true);
do $$ declare denied int:=0; begin
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','silk kurta sale');
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform * from public.ad_reels('9c000000-0000-4000-8000-000000000001',5);
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_quote('9c000000-0000-4000-8000-000000000001');
  exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>3 then raise exception 'FAIL: anon reached ad reel RPCs (%)',denied; end if;
end $$;
reset role;
set local role authenticated;
-- Viewer may read the list but cannot queue or quote.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ declare denied int:=0; begin
  perform * from public.ad_reels('9c000000-0000-4000-8000-000000000001',5);
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','silk kurta sale');
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_quote('9c000000-0000-4000-8000-000000000001');
  exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>2 then raise exception 'FAIL: viewer queued or quoted an ad reel'; end if;
end $$;
-- Foreign owner cannot queue or read in shop 1, nor use shop 1's photo.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ declare denied int:=0; begin
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','silk kurta sale');
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform * from public.ad_reels('9c000000-0000-4000-8000-000000000001',5);
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000002','9c200000-0000-4000-8000-000000000001','silk kurta sale');
  exception when invalid_parameter_value then denied:=denied+1; end;
  if denied<>3 then raise exception 'FAIL: foreign tenant crossed (%)',denied; end if;
end $$;
-- Owner: worker RPCs, helpers and the table are not reachable from the browser; bad input refused.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare denied int:=0; q jsonb; begin
  begin perform public.ad_reel_pending(); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_claim(); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_progress(gen_random_uuid(),gen_random_uuid(),'VOICE',array['voiceover']);
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_finish(gen_random_uuid(),gen_random_uuid(),true,0,null);
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform * from public.ad_reel_report(5); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform 1 from retail_private.ad_reels; exception when insufficient_privilege then denied:=denied+1; end;
  begin perform retail_private.ad_reel_refund_open('9c000000-0000-4000-8000-000000000001',gen_random_uuid());
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000003','silk kurta sale');
  exception when invalid_parameter_value then denied:=denied+1; end;
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','x');
  exception when invalid_parameter_value then denied:=denied+1; end;
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','silk kurta sale','robot');
  exception when invalid_parameter_value then denied:=denied+1; end;
  if denied<>10 then raise exception 'FAIL: owner reached worker path or bad input (%)',denied; end if;
  q:=public.ad_reel_quote('9c000000-0000-4000-8000-000000000001');
  if (q->>'metered')::boolean is not true or (q->>'total')::int<>39 or jsonb_array_length(q->'steps')<>4
     or (q->>'balance')::int<>100 then raise exception 'FAIL: quote %',q; end if;
end $$;
create temp table reel_ids(n int, id uuid) on commit drop;
grant all on reel_ids to authenticated, service_role;
insert into reel_ids select 1, public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001',E'silk kurta\nfestive sale','male');
do $$ declare blocked boolean:=false; r record; begin
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','second one');
  exception when sqlstate 'RG061' then blocked:=true; end;
  if not blocked then raise exception 'FAIL: two open ad reels in one shop'; end if;
  select * into r from public.ad_reels('9c000000-0000-4000-8000-000000000001',5) limit 1;
  if r.status<>'QUEUED' or r.line<>'silk kurta festive sale' or r.voice<>'male' or r.queue_position<>1
     or r.credits_quoted<>39 or r.credits_charged<>0 then raise exception 'FAIL: list %',row_to_json(r); end if;
  if (public.ad_reel_quote('9c000000-0000-4000-8000-000000000001')->>'balance')::int<>61 then
    raise exception 'FAIL: credits not reserved up front'; end if;
end $$;
reset role;

-- Worker path as service role.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; rid uuid:=(select id from reel_ids where n=1); begin
  if public.ad_reel_pending()<>1 then raise exception 'FAIL: pending count'; end if;
  c:=public.ad_reel_claim();
  if not (c->>'claimed')::boolean or (c->>'request_id')::uuid<>rid
     or c->>'source_object_path'<>'9c000000-0000-4000-8000-000000000001/uploads/9c200000-0000-4000-8000-000000000001.png'
     or c->>'output_object_path'<>'9c000000-0000-4000-8000-000000000001/renders/'||rid::text||'.mp4'
     or c->>'line'<>'silk kurta festive sale' or c->>'voice'<>'male' or c->>'shop_name'<>'Ad reel shop'
  then raise exception 'FAIL: claim %',c; end if;
  if (public.ad_reel_claim()->>'reason')<>'EMPTY' then raise exception 'FAIL: double claim'; end if;
  begin perform public.ad_reel_progress(rid,gen_random_uuid(),'VOICE',array['prompt']);
    raise exception 'FAIL: wrong lease accepted';
  exception when sqlstate '55000' then null; end;
  begin perform public.ad_reel_progress(rid,(c->>'lease_token')::uuid,'VOICE',array['poster']);
    raise exception 'FAIL: foreign credit step accepted';
  exception when invalid_parameter_value then null; end;
  perform public.ad_reel_progress(rid,(c->>'lease_token')::uuid,'VOICE',array['prompt','campaign_copy'],
                                  '{"hook":"Festive silk","lines":["a","b"]}'::jsonb);
  -- Success needs the uploaded object first.
  begin perform public.ad_reel_finish(rid,(c->>'lease_token')::uuid,true,1.5,null);
    raise exception 'FAIL: success without object';
  exception when sqlstate '55000' then null; end;
end $$;
reset role;
do $$ begin
  if (select string_agg(operation||':'||state, ',' order by operation) from retail_private.credit_reservations
      where job_id=(select id from reel_ids where n=1))
     <>'campaign_copy:CHARGED,feature4_cpu_render:RESERVED,prompt:CHARGED,voiceover:RESERVED'
  then raise exception 'FAIL: per-step charge'; end if;
end $$;
insert into storage.objects(bucket_id,name,owner)
select 'retailgrowth-media', '9c000000-0000-4000-8000-000000000001/renders/'||id::text||'.mp4', null from reel_ids where n=1;
create temp table lease_hold on commit drop as
  select lease_token from retail_private.ad_reels where id=(select id from reel_ids where n=1);
grant select on lease_hold to service_role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare f jsonb; rid uuid:=(select id from reel_ids where n=1); lease uuid; begin
  select lease_token into lease from lease_hold;
  f:=public.ad_reel_finish(rid,lease,true,1.5,null);
  if f->>'status'<>'SUCCEEDED' or not exists(select 1 from public.media_assets
      where id=(f->>'output_asset_id')::uuid and shop_id='9c000000-0000-4000-8000-000000000001'
        and mime_type='video/mp4' and source='GENERATED'
        and object_path='9c000000-0000-4000-8000-000000000001/renders/'||rid::text||'.mp4')
  then raise exception 'FAIL: success registration %',f; end if;
  begin perform public.ad_reel_finish(rid,lease,true,1.5,null); raise exception 'FAIL: finished twice';
  exception when sqlstate '55000' then null; end;
  if (select cost_inr from public.ad_reel_report(5) limit 1)<>1.5 then raise exception 'FAIL: report'; end if;
end $$;
reset role;
-- Viewer sees the finished reel: all 39 credits charged, script visible.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ declare r record; begin
  select * into r from public.ad_reels('9c000000-0000-4000-8000-000000000001',5) limit 1;
  if r.status<>'SUCCEEDED' or r.step<>'DONE' or r.output_asset_id is null or r.credits_charged<>39
     or r.script->>'hook'<>'Festive silk' then raise exception 'FAIL: viewer list %',row_to_json(r); end if;
end $$;
-- A failed reel refunds every step not yet charged.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into reel_ids select 2, public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','second reel');
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.ad_reel_claim();
  perform public.ad_reel_progress((c->>'request_id')::uuid,(c->>'lease_token')::uuid,'VOICE',array['prompt','campaign_copy']);
  perform public.ad_reel_finish((c->>'request_id')::uuid,(c->>'lease_token')::uuid,false,0.2,'VOICE_FAILED');
end $$;
reset role;
do $$ begin
  if (select string_agg(operation||':'||state, ',' order by operation) from retail_private.credit_reservations
      where job_id=(select id from reel_ids where n=2))
     <>'campaign_copy:CHARGED,feature4_cpu_render:REFUNDED,prompt:CHARGED,voiceover:REFUNDED'
  then raise exception 'FAIL: failure refund'; end if;
  -- 100 - 39 (reel 1) - 4 (reel 2 script only)
  if (select balance from retail_private.credit_wallets where shop_id='9c000000-0000-4000-8000-000000000001')<>57 then
    raise exception 'FAIL: wallet balance'; end if;
end $$;
-- Stale RUNNING rows fail as WORKER_LOST at the next claim and get credits back.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into reel_ids select 3, public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','third reel');
reset role;
update retail_private.ad_reels set status='RUNNING', claimed_at=now()-interval '2 hours', lease_token=gen_random_uuid()
 where id=(select id from reel_ids where n=3);
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ begin perform public.ad_reel_claim(); end $$;
reset role;
do $$ begin
  if (select error_code from retail_private.ad_reels where id=(select id from reel_ids where n=3))<>'WORKER_LOST'
     or exists(select 1 from retail_private.credit_reservations where job_id=(select id from reel_ids where n=3) and state<>'REFUNDED')
     or (select balance from retail_private.credit_wallets where shop_id='9c000000-0000-4000-8000-000000000001')<>57
  then raise exception 'FAIL: stale RUNNING not reaped and refunded'; end if;
end $$;
-- Daily cap: 5 per shop per day (unmetered shop: no credits reserved).
update retail_private.credit_controls set enabled=false where shop_id='9c000000-0000-4000-8000-000000000001';
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into reel_ids select 4, public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','fourth reel');
reset role;
update retail_private.ad_reels set status='FAILED', claimed_at=now(), finished_at=now(), error_code='TEST_ONLY'
 where id=(select id from reel_ids where n=4);
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into reel_ids select 5, public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','fifth reel');
reset role;
update retail_private.ad_reels set status='FAILED', claimed_at=now(), finished_at=now(), error_code='TEST_ONLY'
 where id=(select id from reel_ids where n=5);
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9c010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare blocked boolean:=false; begin
  begin perform public.ad_reel_request('9c000000-0000-4000-8000-000000000001','9c200000-0000-4000-8000-000000000001','sixth reel');
  exception when sqlstate 'RG062' then blocked:=true; end;
  if not blocked then raise exception 'FAIL: daily cap of 5 not enforced'; end if;
end $$;
reset role;
rollback;
select 'PASS: ad reel queue boundaries and per-step credits' as result;
