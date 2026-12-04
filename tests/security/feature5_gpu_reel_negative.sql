-- Disposable local Supabase only. Feature 5 GPU reel queue: only an
-- OWNER/EDITOR of the shop can queue a reel from the shop's own uploaded
-- image; viewers/foreign users/anon cannot; the worker RPCs are service-role
-- only; caps (one open per shop, 3 per day, monthly USD and run caps) and the
-- lease are enforced; success registers exactly one GENERATED MP4 asset.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as disposable \gset
\if :disposable
\else
select 1/0;
\endif
\i supabase/candidates/feature5_gpu_reel_20261202.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9b010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f5r-owner@example.invalid','!',now(),now()),
 ('9b010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f5r-viewer@example.invalid','!',now(),now()),
 ('9b010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','f5r-foreign@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9b000000-0000-4000-8000-000000000001','9b010000-0000-4000-8000-000000000001','F5 reel shop','rg-f5r-owner');
reset role;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
set local role authenticated;
insert into public.shops(id,owner_user_id,name,slug)
values('9b000000-0000-4000-8000-000000000002','9b010000-0000-4000-8000-000000000003','F5 foreign shop','rg-f5r-foreign');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active)
values('9b000000-0000-4000-8000-000000000001','9b010000-0000-4000-8000-000000000002','VIEWER',true)
on conflict do nothing;
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9b200000-0000-4000-8000-000000000001','9b000000-0000-4000-8000-000000000001','9b010000-0000-4000-8000-000000000001',
  '9b000000-0000-4000-8000-000000000001/uploads/9b200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','Owned'),
 ('9b200000-0000-4000-8000-000000000002','9b000000-0000-4000-8000-000000000002','9b010000-0000-4000-8000-000000000003',
  '9b000000-0000-4000-8000-000000000002/uploads/9b200000-0000-4000-8000-000000000002.png','image/png','UPLOAD','Owned'),
 ('9b200000-0000-4000-8000-000000000003','9b000000-0000-4000-8000-000000000001','9b010000-0000-4000-8000-000000000001',
  '9b000000-0000-4000-8000-000000000001/renders/9b200000-0000-4000-8000-000000000003.mp4','video/mp4','GENERATED','Owned');

-- Browser denials.
set local role anon;
select set_config('request.jwt.claims','{"role":"anon"}',true);
do $$ declare denied int:=0; begin
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','gentle shimmer');
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform * from public.feature5_gpu_reels('9b000000-0000-4000-8000-000000000001',5);
  exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>2 then raise exception 'FAIL: anon reached GPU reel RPCs (%)',denied; end if;
end $$;
reset role;
set local role authenticated;
-- Viewer may read the list but cannot queue.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ declare denied int:=0; begin
  perform * from public.feature5_gpu_reels('9b000000-0000-4000-8000-000000000001',5);
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','gentle shimmer');
  exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>1 then raise exception 'FAIL: viewer queued a GPU reel'; end if;
end $$;
-- Foreign owner cannot queue or read in shop 1.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
do $$ declare denied int:=0; begin
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','gentle shimmer');
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform * from public.feature5_gpu_reels('9b000000-0000-4000-8000-000000000001',5);
  exception when insufficient_privilege then denied:=denied+1; end;
  -- Own shop, but another shop's image.
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000002','9b200000-0000-4000-8000-000000000001','gentle shimmer');
  exception when invalid_parameter_value then denied:=denied+1; end;
  if denied<>3 then raise exception 'FAIL: foreign tenant crossed (%)',denied; end if;
end $$;
-- Owner: worker RPCs and the table are not reachable from the browser.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare denied int:=0; begin
  begin perform public.feature5_gpu_reel_pending(); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.feature5_gpu_reel_claim(1); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.feature5_gpu_reel_finish(gen_random_uuid(),gen_random_uuid(),true,0,null);
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform 1 from retail_private.feature5_gpu_reels; exception when insufficient_privilege then denied:=denied+1; end;
  -- A generated video is not an accepted source.
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000003','gentle shimmer');
  exception when invalid_parameter_value then denied:=denied+1; end;
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','x');
  exception when invalid_parameter_value then denied:=denied+1; end;
  if denied<>6 then raise exception 'FAIL: owner reached worker path or bad input (%)',denied; end if;
end $$;
create temp table reel_ids(n int, id uuid) on commit drop;
grant all on reel_ids to authenticated, service_role;
insert into reel_ids select 1, public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001',E'gentle shimmer\non the silk');
do $$ declare blocked boolean:=false; begin
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','second one');
  exception when sqlstate 'RG051' then blocked:=true; end;
  if not blocked then raise exception 'FAIL: two open reels in one shop'; end if;
  if (select status||'|'||prompt||'|'||queue_position from public.feature5_gpu_reels('9b000000-0000-4000-8000-000000000001',5))
     <>'QUEUED|gentle shimmer on the silk|1' then raise exception 'FAIL: list/normalized prompt'; end if;
end $$;
reset role;

-- Worker path as service role.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; f jsonb; rid uuid:=(select id from reel_ids where n=1); begin
  if public.feature5_gpu_reel_pending()<>1 then raise exception 'FAIL: pending count'; end if;
  begin perform public.feature5_gpu_reel_claim(3); raise exception 'FAIL: claim above 2.50 worst case';
  exception when invalid_parameter_value then null; end;
  c:=public.feature5_gpu_reel_claim(1.2);
  if not (c->>'claimed')::boolean or (c->>'request_id')::uuid<>rid
     or c->>'source_object_path'<>'9b000000-0000-4000-8000-000000000001/uploads/9b200000-0000-4000-8000-000000000001.png'
     or c->>'output_object_path'<>'9b000000-0000-4000-8000-000000000001/renders/'||rid::text||'.mp4'
     or c->>'prompt'<>'gentle shimmer on the silk' then raise exception 'FAIL: claim %',c; end if;
  if (public.feature5_gpu_reel_claim(1.2)->>'reason')<>'EMPTY' then raise exception 'FAIL: double claim'; end if;
  -- Wrong lease refused.
  begin perform public.feature5_gpu_reel_finish(rid,gen_random_uuid(),false,0.1,'X_FAIL');
    raise exception 'FAIL: wrong lease accepted';
  exception when sqlstate '55000' then null; end;
  -- Success needs the uploaded object first.
  begin perform public.feature5_gpu_reel_finish(rid,(c->>'lease_token')::uuid,true,0.4,null);
    raise exception 'FAIL: success without object';
  exception when sqlstate '55000' then null; end;
end $$;
reset role;
insert into storage.objects(bucket_id,name,owner)
select 'retailgrowth-media', '9b000000-0000-4000-8000-000000000001/renders/'||id::text||'.mp4', null from reel_ids where n=1;
create temp table lease_hold on commit drop as
  select lease_token from retail_private.feature5_gpu_reels where id=(select id from reel_ids where n=1);
grant select on lease_hold to service_role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare f jsonb; rid uuid:=(select id from reel_ids where n=1); lease uuid; begin
  select lease_token into lease from lease_hold;
  f:=public.feature5_gpu_reel_finish(rid,lease,true,0.4,null);
  if f->>'status'<>'SUCCEEDED' or not exists(select 1 from public.media_assets
      where id=(f->>'output_asset_id')::uuid and shop_id='9b000000-0000-4000-8000-000000000001'
        and mime_type='video/mp4' and source='GENERATED'
        and object_path='9b000000-0000-4000-8000-000000000001/renders/'||rid::text||'.mp4')
  then raise exception 'FAIL: success registration %',f; end if;
  begin perform public.feature5_gpu_reel_finish(rid,lease,true,0.4,null); raise exception 'FAIL: finished twice';
  exception when sqlstate '55000' then null; end;
end $$;
reset role;

-- Viewer sees the finished reel's asset id (download goes through the gateway).
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  if (select status from public.feature5_gpu_reels('9b000000-0000-4000-8000-000000000001',5) limit 1)<>'SUCCEEDED'
     or (select output_asset_id from public.feature5_gpu_reels('9b000000-0000-4000-8000-000000000001',5) limit 1) is null
  then raise exception 'FAIL: viewer list'; end if;
end $$;
-- Daily cap: 2 more today, then refused.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into reel_ids select 2, public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','second reel');
reset role;
-- Monthly USD cap: 0.4 spent; a 5.70 worst case would exceed 6.00 -> refused; request stays queued.
update retail_private.feature5_gpu_reels set estimated_usd=5.5 where id=(select id from reel_ids where n=1);
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.feature5_gpu_reel_claim(1);
  if c->>'reason'<>'MONTHLY_GPU_CAP' then raise exception 'FAIL: monthly USD cap %',c; end if;
end $$;
reset role;
update retail_private.feature5_gpu_reels set estimated_usd=0.4 where id=(select id from reel_ids where n=1);
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.feature5_gpu_reel_claim(1);
  if not (c->>'claimed')::boolean then raise exception 'FAIL: claim 2 %',c; end if;
  perform public.feature5_gpu_reel_finish((c->>'request_id')::uuid,(c->>'lease_token')::uuid,false,0.9,'GPU_EXECUTION_FAILED');
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
select public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','third reel') is not null as third_ok \gset
do $$ declare blocked boolean:=false; begin
  -- third is open, so the fourth is blocked by the open-reel rule or the daily cap.
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','fourth reel');
  exception when sqlstate 'RG051' or sqlstate 'RG052' then blocked:=true; end;
  if not blocked then raise exception 'FAIL: fourth reel allowed'; end if;
end $$;
reset role;
-- Stale RUNNING rows fail as WORKER_LOST at the next claim, unblocking the shop.
update retail_private.feature5_gpu_reels set status='RUNNING', claimed_at=now()-interval '2 hours',
  lease_token=gen_random_uuid(), worst_case_usd=1 where status='QUEUED';
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ begin
  perform public.feature5_gpu_reel_claim(1);
end $$;
reset role;
do $$ begin
  if (select count(*) from retail_private.feature5_gpu_reels where error_code='WORKER_LOST')<>1 then
    raise exception 'FAIL: stale RUNNING not reaped'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9b010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare blocked boolean:=false; begin
  begin perform public.feature5_gpu_reel_request('9b000000-0000-4000-8000-000000000001','9b200000-0000-4000-8000-000000000001','fourth reel');
  exception when sqlstate 'RG052' then blocked:=true; end;
  if not blocked then raise exception 'FAIL: daily cap of 3 not enforced'; end if;
end $$;
reset role;
rollback;
select 'PASS: Feature 5 GPU reel queue boundaries' as result;
