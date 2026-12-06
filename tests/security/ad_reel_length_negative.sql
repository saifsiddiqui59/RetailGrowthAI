-- Disposable local Supabase only. Ad reel lengths: only an OWNER/EDITOR can
-- queue a reel of a chosen length from 1 to 20 of the shop's OWN uploads;
-- lengths over 1 minute are refused for now; credits are the 30 s price
-- with script, voice and render once per 30-second part, reserved up front
-- and fully refunded on failure; the worker's parts RPC is service-only and
-- lease-bound.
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
\i supabase/candidates/ad_reel_length_20261206.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9e010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adl-owner@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adl-viewer@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','adl-other@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001','Length shop','rg-adl-owner');
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000003","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9e000000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003','Other shop','rg-adl-other');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active)
values('9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000002','VIEWER',true)
on conflict do nothing;
insert into retail_private.credit_controls(shop_id,enabled) values('9e000000-0000-4000-8000-000000000001',true);
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9e200000-0000-4000-8000-000000000001','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','Owned'),
 ('9e200000-0000-4000-8000-000000000002','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000002.jpg','image/jpeg','UPLOAD','Owned'),
 ('9e200000-0000-4000-8000-000000000009','9e000000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003',
  '9e000000-0000-4000-8000-000000000002/uploads/9e200000-0000-4000-8000-000000000009.png','image/png','UPLOAD','Owned');

-- Browser denials: anon and viewer cannot queue; the owner cannot read parts.
set local role anon;
select set_config('request.jwt.claims','{"role":"anon"}',true);
do $$ begin
  begin perform public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001',
          array['9e200000-0000-4000-8000-000000000001']::uuid[],'silk kurta sale','female',60,false);
    raise exception 'FAIL: anon queued a reel';
  exception when insufficient_privilege then null; end;
end $$;
reset role;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ begin
  begin perform public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001',
          array['9e200000-0000-4000-8000-000000000001']::uuid[],'silk kurta sale','female',60,false);
    raise exception 'FAIL: viewer queued a reel';
  exception when insufficient_privilege then null; end;
end $$;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare bad int:=0; begin
  begin perform public.ad_reel_parts(gen_random_uuid(),gen_random_uuid()); exception when insufficient_privilege then bad:=bad+1; end;
  -- Another shop's photo, a duplicate, an empty list, a bad length and a long reel are refused.
  begin perform public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001',
          array['9e200000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000009']::uuid[],'silk kurta sale','female',60,false);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001',
          array['9e200000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000001']::uuid[],'silk kurta sale','female',60,false);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001','{}'::uuid[],'silk kurta sale','female',60,false);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001',
          array['9e200000-0000-4000-8000-000000000001']::uuid[],'silk kurta sale','female',45,false);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001',
          array['9e200000-0000-4000-8000-000000000001']::uuid[],'silk kurta sale','female',900,false);
  exception when invalid_parameter_value then bad:=bad+1; end;
  if bad<>6 then raise exception 'FAIL: % of 6 refusals',bad; end if;
  if exists (select 1 from public.ad_reels('9e000000-0000-4000-8000-000000000001',5)) then
    raise exception 'FAIL: a refused request left a reel'; end if;
end $$;
-- A 1-minute reel from two photos: 2 + 2 x (2 + 5 + 30) = 76 credits.
create temp table l_ids(n int, id uuid) on commit drop;
grant all on l_ids to authenticated, service_role;
insert into l_ids select 1, public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001',
  array['9e200000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000002']::uuid[],'silk kurta festive sale','male',60,false);
do $$ declare r record; begin
  select * into r from public.ad_reels('9e000000-0000-4000-8000-000000000001',5) limit 1;
  if r.status<>'QUEUED' or r.credits_quoted<>76 or r.voice<>'male' then raise exception 'FAIL: length list %',row_to_json(r); end if;
end $$;
reset role;
do $$ begin
  if (select balance from retail_private.credit_wallets where shop_id='9e000000-0000-4000-8000-000000000001')<>24 then
    raise exception 'FAIL: 1-minute credits not reserved'; end if;
  if (select string_agg(operation||':'||quantity, ',' order by operation) from retail_private.credit_reservations
      where job_id=(select id from l_ids where n=1))
     <>'campaign_copy:2,feature4_cpu_render:2,prompt:1,voiceover:2' then
    raise exception 'FAIL: per-part reservations'; end if;
  if (select length_seconds from retail_private.ad_reels where id=(select id from l_ids where n=1))<>60
     or (select photo_asset_ids from retail_private.ad_reels where id=(select id from l_ids where n=1))
        <>array['9e200000-0000-4000-8000-000000000002']::uuid[] then
    raise exception 'FAIL: length or photos not stored'; end if;
end $$;
-- Worker: parts are lease-bound; a long script fits; failure refunds every part.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; p jsonb; big jsonb; begin
  c:=public.ad_reel_claim();
  begin perform public.ad_reel_parts((c->>'request_id')::uuid,gen_random_uuid());
    raise exception 'FAIL: wrong lease read parts';
  exception when sqlstate '55000' then null; end;
  p:=public.ad_reel_parts((c->>'request_id')::uuid,(c->>'lease_token')::uuid);
  if (p->>'parts')::int<>2 or (p->>'length_seconds')::int<>60
     or p->'photo_object_paths'<>'["9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000002.jpg"]'::jsonb then
    raise exception 'FAIL: parts %',p; end if;
  big:=jsonb_build_object('lines',(select jsonb_agg(jsonb_build_object('say',repeat('word ',40))) from generate_series(1,150)));
  perform public.ad_reel_progress((c->>'request_id')::uuid,(c->>'lease_token')::uuid,'VOICE',array['prompt','campaign_copy'],big);
  perform public.ad_reel_finish((c->>'request_id')::uuid,(c->>'lease_token')::uuid,false,0.4,'VOICE_FAILED');
end $$;
reset role;
do $$ begin
  if (select string_agg(operation||':'||state, ',' order by operation) from retail_private.credit_reservations
      where job_id=(select id from l_ids where n=1))
     <>'campaign_copy:CHARGED,feature4_cpu_render:REFUNDED,prompt:CHARGED,voiceover:REFUNDED' then
    raise exception 'FAIL: per-part charge/refund'; end if;
  if (select balance from retail_private.credit_wallets where shop_id='9e000000-0000-4000-8000-000000000001')<>94 then
    raise exception 'FAIL: wallet after partial refund'; end if;
end $$;
-- Not enough credits for a 1-minute reel: nothing is queued or reserved.
update retail_private.credit_wallets set balance=50 where shop_id='9e000000-0000-4000-8000-000000000001';
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
  begin perform public.ad_reel_request_length('9e000000-0000-4000-8000-000000000001',
          array['9e200000-0000-4000-8000-000000000001']::uuid[],'silk kurta sale','female',60,false);
    raise exception 'FAIL: queued without credits';
  exception when sqlstate 'RG002' then null; end;
end $$;
reset role;
do $$ begin
  if (select balance from retail_private.credit_wallets where shop_id='9e000000-0000-4000-8000-000000000001')<>50
     or (select count(*) from retail_private.ad_reels where shop_id='9e000000-0000-4000-8000-000000000001')<>1 then
    raise exception 'FAIL: partial request survived'; end if;
end $$;
rollback;
select 'AD_REEL_LENGTH_NEGATIVE_PASS';
