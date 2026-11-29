-- Disposable local Postgres only. Never apply this candidate to hosted DEV.
\set ON_ERROR_STOP on
\ir ../../supabase/candidates/feature3_vton_job_pin_20261129.sql
begin;
do $acl$
declare role_name text;
declare reserve_fn text:='public.feature3_reserve_vton_job(uuid,uuid,uuid,integer,text,uuid,numeric,jsonb)';
declare read_fn text:='public.feature3_read_vton_pin(uuid,uuid,uuid)';
begin
  if not (select relrowsecurity from pg_class where oid='retail_private.feature3_vton_job_pins'::regclass) then
    raise exception 'FAIL: VTON pin RLS absent';
  end if;
  foreach role_name in array array['anon','authenticated','service_role'] loop
    if has_table_privilege(role_name,'retail_private.feature3_vton_job_pins','SELECT,INSERT,UPDATE,DELETE') then
      raise exception 'FAIL: direct pin access: %',role_name;
    end if;
    if role_name<>'service_role' and (has_function_privilege(role_name,reserve_fn,'EXECUTE')
       or has_function_privilege(role_name,read_fn,'EXECUTE')) then
      raise exception 'FAIL: browser can reserve or read VTON pin';
    end if;
  end loop;
  if not has_function_privilege('service_role',reserve_fn,'EXECUTE')
    or not has_function_privilege('service_role',read_fn,'EXECUTE') then
    raise exception 'FAIL: missing service RPC grant';
  end if;
end $acl$;

insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at)
values ('f3800000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000',
 'authenticated','authenticated','f3-vton-pin@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claim.role','authenticated',true);
select set_config('request.jwt.claim.sub','f3800000-0000-4000-8000-000000000001',true);
insert into public.shops(id,owner_user_id,name,slug)
values('f3800000-0000-4000-8000-000000000011','f3800000-0000-4000-8000-000000000001',
 'Fictional VTON pin test','f3-vton-pin-fixture');
reset role;
set local role service_role;
select set_config('request.jwt.claim.role','service_role',true);
insert into public.campaigns(id,shop_id,created_by,brief,start_date)
values('f3800000-0000-4000-8000-000000000021','f3800000-0000-4000-8000-000000000011',
 'f3800000-0000-4000-8000-000000000001','Synthetic garment test only',current_date);
insert into public.campaign_days(id,campaign_id,shop_id,day_index,scheduled_date,topic)
values('f3800000-0000-4000-8000-000000000022','f3800000-0000-4000-8000-000000000021',
 'f3800000-0000-4000-8000-000000000011',1,current_date,'Synthetic poster');
insert into public.feature3_poster_designs
 (id,shop_id,campaign_id,day_id,created_by,revision,status,design,server_document_sha256)
values('f3800000-0000-4000-8000-000000000023','f3800000-0000-4000-8000-000000000011',
 'f3800000-0000-4000-8000-000000000021','f3800000-0000-4000-8000-000000000022',
 'f3800000-0000-4000-8000-000000000001',1,'DRAFT',
 jsonb_build_object('schema','retailgrowth.poster.v2','shop_id','f3800000-0000-4000-8000-000000000011',
 'layers',jsonb_build_array(
 jsonb_build_object('type','image','asset_id','f3800000-0000-4000-8000-000000000041'),
 jsonb_build_object('type','image','asset_id','f3800000-0000-4000-8000-000000000042'))),repeat('a',64));
update public.shop_subscriptions set status='TRIAL',valid_from=now()-interval '1 hour',
 valid_until=now()+interval '1 day',period_start=now()-interval '1 day',period_end=now()+interval '1 day'
 where shop_id='f3800000-0000-4000-8000-000000000011';
insert into public.shop_ai_budget_controls(shop_id,enabled,period_cap_usd,approved_until,
 feature3_gpu_enabled,feature3_gpu_max_job_usd)
values('f3800000-0000-4000-8000-000000000011',true,1,now()+interval '1 hour',true,0.50)
on conflict(shop_id) do update set enabled=true,period_cap_usd=1,approved_until=now()+interval '1 hour',
 feature3_gpu_enabled=true,feature3_gpu_max_job_usd=0.50;
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name,attribution)
select x,'f3800000-0000-4000-8000-000000000011','f3800000-0000-4000-8000-000000000001',
 'f3800000-0000-4000-8000-000000000011/uploads/'||x::text||'.png','image/png','UPLOAD','owned','Synthetic fixture only'
from unnest(array['f3800000-0000-4000-8000-000000000041'::uuid,'f3800000-0000-4000-8000-000000000042'::uuid]) x;
do $checks$
declare
 s uuid:='f3800000-0000-4000-8000-000000000011';
 a uuid:='f3800000-0000-4000-8000-000000000001';
 d uuid:='f3800000-0000-4000-8000-000000000023';
 req uuid:='f3800000-0000-4000-8000-000000000031';
 token uuid:='f3800000-0000-4000-8000-000000000034';
 garment jsonb:=jsonb_build_object('source_asset_id','f3800000-0000-4000-8000-000000000041');
 model jsonb:=jsonb_build_object('source_asset_id','f3800000-0000-4000-8000-000000000042');
 manifest jsonb;
 bad jsonb;
 r jsonb;
 j uuid;
 dispatch jsonb;
begin
 manifest:=jsonb_build_object('schema','retailgrowth.fashion-reference-bundle.v1','shop_id',s,
  'purpose','image_to_video','gpu_authorized',false,'output_approved',false,'try_on_review',null,
  'model',jsonb_build_object('synthetic_fixture',true),
  'sources',jsonb_build_object('garment',garment,'model',model,'first_frame',garment),
  'reference_fingerprint',repeat('b',64));
 -- Fixture SHA is an intentionally dummy SQL metadata value. Python binder
 -- separately verifies the real canonical digest and current reviewed rights.
 bad:=jsonb_set(manifest,'{sources,model,source_asset_id}','"f3800000-0000-4000-8000-000000000049"');
 begin
   perform public.feature3_reserve_vton_job(s,a,d,1,repeat('a',64),req,0.05,bad);
   raise exception 'FAIL: mismatched design reference reserved';
 exception when sqlstate '42501' then null;
 end;
 if exists(select 1 from public.feature3_gpu_jobs where shop_id=s)
   or exists(select 1 from public.shop_ai_spend_reservations where shop_id=s) then
   raise exception 'FAIL: invalid pin did not roll back job and reservation';
 end if;
 r:=public.feature3_reserve_vton_job(s,a,d,1,repeat('a',64),req,0.05,manifest);
 j:=(r->>'job_id')::uuid;
 if j is null or r->>'status'<>'QUEUED' then raise exception 'FAIL: valid pin reserve denied'; end if;
 if public.feature3_read_vton_pin(s,j,token) is not null then
   raise exception 'FAIL: unclaimed pin visible';
 end if;
 -- Real local SQL outbox/claim RPCs only. No queue message or cloud GPU.
 dispatch:=public.feature3_claim_gpu_dispatch(1);
 if jsonb_array_length(dispatch)<>1 or dispatch->0->>'job_id'<>j::text
   or not public.feature3_confirm_gpu_dispatch(j,(dispatch->0->>'dispatch_token')::uuid,true) then
   raise exception 'FAIL: outbox was not atomic with pin';
 end if;
 if public.feature3_claim_gpu_job(j,token) is null then raise exception 'FAIL: claim unavailable'; end if;
 r:=public.feature3_read_vton_pin(s,j,token);
 if r is null or r->'manifest' is distinct from manifest or r->>'claim_token'<>token::text then
   raise exception 'FAIL: pinned immutable receipt unavailable';
 end if;
 if public.feature3_read_vton_pin('f3800000-0000-4000-8000-000000000099',j,token) is not null
    or public.feature3_read_vton_pin(s,j,'f3800000-0000-4000-8000-000000000098') is not null then
   raise exception 'FAIL: foreign shop or wrong claim can read pin';
 end if;
 update public.feature3_gpu_jobs set lease_until=now()-interval '1 second' where id=j;
 if public.feature3_read_vton_pin(s,j,token) is not null then
   raise exception 'FAIL: expired claim can read pin';
 end if;
end $checks$;
reset role;
rollback;
drop function public.feature3_read_vton_pin(uuid,uuid,uuid);
drop function public.feature3_reserve_vton_job(uuid,uuid,uuid,integer,text,uuid,numeric,jsonb);
drop table retail_private.feature3_vton_job_pins;
\echo 'PASS: disposable VTON pin ACL, atomic reserve rollback, one-shot lease and foreign denial'
