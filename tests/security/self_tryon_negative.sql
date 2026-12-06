-- Disposable local Supabase only. Try-on on My model: only the shop OWNER
-- may queue or list try-ons, only with an ACTIVE try_on model of the shop and
-- one of the shop's uploaded garment photos; one open request per shop and 5
-- per day; only the service role polls, claims and finishes; a model revoked
-- before the claim is never handed out; monthly GPU caps hold; finish
-- registers only uploaded PNGs at the fixed private path.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as disposable \gset
\if :disposable
\else
select 1/0;
\endif
\i supabase/candidates/self_model_20261206.sql
\i supabase/candidates/self_tryon_20261206.sql
begin;
insert into auth.users(id,instance_id,aud,role,email,encrypted_password,created_at,updated_at) values
 ('9e010000-0000-4000-8000-000000000001','00000000-0000-0000-0000-000000000000','authenticated','authenticated','slf-owner@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000002','00000000-0000-0000-0000-000000000000','authenticated','authenticated','slf-editor@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000003','00000000-0000-0000-0000-000000000000','authenticated','authenticated','slf-viewer@example.invalid','!',now(),now()),
 ('9e010000-0000-4000-8000-000000000004','00000000-0000-0000-0000-000000000000','authenticated','authenticated','slf-other@example.invalid','!',now(),now());
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001','Self shop','rg-slf-owner');
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000004","is_anonymous":false}',true);
insert into public.shops(id,owner_user_id,name,slug)
values('9e000000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000004','Other shop','rg-slf-other');
reset role;
insert into public.shop_memberships(shop_id,user_id,role,active) values
 ('9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000002','EDITOR',true),
 ('9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000003','VIEWER',true)
on conflict do nothing;
-- 1,2 owner's own owned uploads; 3 owner's cc0 upload; 4 editor's owned upload; 5 other shop's upload.
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9e200000-0000-4000-8000-000000000001','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000001.png','image/png','UPLOAD','owned'),
 ('9e200000-0000-4000-8000-000000000002','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000002.jpg','image/jpeg','UPLOAD','owned'),
 ('9e200000-0000-4000-8000-000000000003','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000003.png','image/png','UPLOAD','cc0'),
 ('9e200000-0000-4000-8000-000000000004','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000002',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000004.png','image/png','UPLOAD','owned'),
 ('9e200000-0000-4000-8000-000000000005','9e000000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000004',
  '9e000000-0000-4000-8000-000000000002/uploads/9e200000-0000-4000-8000-000000000005.png','image/png','UPLOAD','owned');


-- 6 garment (owner upload, cc0 is fine for garments) is a plain shop upload.
insert into public.media_assets(id,shop_id,created_by,object_path,mime_type,source,license_name) values
 ('9e200000-0000-4000-8000-000000000006','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
  '9e000000-0000-4000-8000-000000000001/uploads/9e200000-0000-4000-8000-000000000006.jpg','image/jpeg','UPLOAD','owned');

do $$ begin
  if has_table_privilege('authenticated','retail_private.self_tryons','SELECT')
     or has_table_privilege('anon','retail_private.self_tryons','SELECT')
     or has_table_privilege('service_role','retail_private.self_tryons','SELECT') then
    raise exception 'FAIL: try-on table exposed'; end if;
end $$;

-- anon: nothing.
set local role anon;
select set_config('request.jwt.claims','{"role":"anon"}',true);
do $$ declare denied int:=0; begin
  begin perform public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000006','navy polo',null);
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.self_tryons('9e000000-0000-4000-8000-000000000001',5);
  exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.self_tryon_pending(); exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>3 then raise exception 'FAIL: anon reached try-on RPCs (%)',denied; end if;
end $$;
reset role;

-- Owner without a saved model is told to save one first.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
  begin perform public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000006','navy polo',null);
    raise exception 'FAIL: try-on without a model';
  exception when sqlstate 'RG061' then null; end;
end $$;
create temp table t_ids(n int, id uuid) on commit drop;
grant all on t_ids to authenticated, service_role;
insert into t_ids select 1, public.self_model_save('9e000000-0000-4000-8000-000000000001','Me',
  '[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"},{"asset":"9e200000-0000-4000-8000-000000000002","role":"body"}]',true,'v1');
reset role;

-- Editor, viewer and the other shop's owner cannot queue or list.
set local role authenticated;
do $$ declare denied int:=0; u text; begin
  foreach u in array array['9e010000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003','9e010000-0000-4000-8000-000000000004'] loop
    perform set_config('request.jwt.claims','{"role":"authenticated","sub":"'||u||'","is_anonymous":false}',true);
    begin perform public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000006','navy polo',null);
    exception when insufficient_privilege then denied:=denied+1; end;
    begin perform public.self_tryons('9e000000-0000-4000-8000-000000000001',5);
    exception when insufficient_privilege then denied:=denied+1; end;
  end loop;
  if denied<>6 then raise exception 'FAIL: non-owner reached try-on (%)',denied; end if;
end $$;

-- Owner: garment must be this shop's upload; text 3..300; one open request; no worker access.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare bad int:=0; begin
  begin perform public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000005','navy polo',null);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000006','  ',null);
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000006','navy polo',gen_random_uuid());
  exception when sqlstate 'RG061' then bad:=bad+1; end;
  if bad<>3 then raise exception 'FAIL: bad try-on accepted (% of 3 refused)',bad; end if;
  begin perform public.self_tryon_claim(0.4); raise exception 'FAIL: owner claimed';
  exception when insufficient_privilege then null; end;
end $$;
insert into t_ids select 2, public.self_tryon_request('9e000000-0000-4000-8000-000000000001',
  '9e200000-0000-4000-8000-000000000006',E' navy polo,\n orange buttons ',null);
do $$ declare l record; begin
  begin perform public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000006','navy polo',null);
    raise exception 'FAIL: second open try-on';
  exception when sqlstate 'RG062' then null; end;
  select * into l from public.self_tryons('9e000000-0000-4000-8000-000000000001',5) limit 1;
  if l.status<>'QUEUED' or l.garment_text<>'navy polo, orange buttons' or l.queue_position<>1 then
    raise exception 'FAIL: owner list %',l; end if;
end $$;
reset role;

-- Worker: poll, claim (paths only for the ACTIVE model), finish rules.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; f jsonb; out uuid := gen_random_uuid(); begin
  if public.self_tryon_pending()<>1 then raise exception 'FAIL: pending'; end if;
  begin perform public.self_tryon_claim(3.0); raise exception 'FAIL: worst case above 2.50';
  exception when invalid_parameter_value then null; end;
  c:=public.self_tryon_claim(0.4);
  if not (c->>'claimed')::boolean or c->>'request_id'<>(select id::text from t_ids where n=2)
     or c->>'garment_object_path' not like '9e000000-0000-4000-8000-000000000001/uploads/%'
     or jsonb_array_length(c->'model_photos')<>2 or c->'model_photos'->0->>'role'<>'face'
     or c->>'output_prefix'<>'9e000000-0000-4000-8000-000000000001/posters/'||(c->>'request_id')||'/' then
    raise exception 'FAIL: claim %',c; end if;
  -- No uploaded object -> finish refuses success.
  begin perform public.self_tryon_finish((c->>'request_id')::uuid,(c->>'lease_token')::uuid,true,0.12,array[out],null);
    raise exception 'FAIL: finish without upload';
  exception when object_not_in_prerequisite_state then null; end;
  begin perform public.self_tryon_finish((c->>'request_id')::uuid,gen_random_uuid(),false,0.12,null,'GPU_EXECUTION_FAILED');
    raise exception 'FAIL: finish with a wrong lease';
  exception when object_not_in_prerequisite_state then null; end;
  perform set_config('rg.test.claim',c::text,true);
  perform set_config('rg.test.out',out::text,true);
end $$;
reset role;
insert into storage.objects(bucket_id,name)
select 'retailgrowth-media','9e000000-0000-4000-8000-000000000001/posters/'||(select id::text from t_ids where n=2)||'/'||current_setting('rg.test.out')||'.png';
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb:=current_setting('rg.test.claim')::jsonb; f jsonb; begin
  f:=public.self_tryon_finish((c->>'request_id')::uuid,(c->>'lease_token')::uuid,true,0.12,
                              array[current_setting('rg.test.out')::uuid],null);
  if f->>'status'<>'SUCCEEDED' then raise exception 'FAIL: finish %',f; end if;
end $$;
reset role;
do $$ begin
  if not exists (select 1 from public.media_assets where id=current_setting('rg.test.out')::uuid
                 and source='GENERATED' and mime_type='image/png'
                 and shop_id='9e000000-0000-4000-8000-000000000001') then
    raise exception 'FAIL: output not registered'; end if;
end $$;

-- A model revoked before the claim is never handed to the worker.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
insert into t_ids select 3, public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000006','navy polo',null);
select public.self_model_revoke('9e000000-0000-4000-8000-000000000001',(select id from t_ids where n=1));
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.self_tryon_claim(0.4);
  if (c->>'claimed')::boolean or c->>'reason'<>'NOT_ALLOWED' or c::text like '%uploads%' then
    raise exception 'FAIL: revoked model claimed %',c; end if;
end $$;
reset role;

-- Monthly cap: an expensive finished run blocks the next claim.
update retail_private.self_tryons set estimated_usd=2.90 where id=(select id from t_ids where n=2);
insert into retail_private.self_models(id,shop_id,created_by,label,consent_version,consent_sha256,is_default)
values ('9e300000-0000-4000-8000-000000000001','9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001',
        'Again','v1',repeat('a',64),true);
insert into retail_private.self_model_photos(shop_id,model_id,asset_id,role,position)
values ('9e000000-0000-4000-8000-000000000001','9e300000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000001','face',1);
insert into retail_private.self_tryons(shop_id,created_by,model_id,garment_asset_id,garment_text)
values ('9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001','9e300000-0000-4000-8000-000000000001',
        '9e200000-0000-4000-8000-000000000006','navy polo');
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare c jsonb; begin
  c:=public.self_tryon_claim(0.4);
  if (c->>'claimed')::boolean or c->>'reason'<>'MONTHLY_GPU_CAP' then raise exception 'FAIL: monthly cap %',c; end if;
end $$;
reset role;

-- Daily limit: 5 per shop per UTC day.
update retail_private.self_tryons set status='FAILED', claimed_at=now(), finished_at=now(), error_code='TEST'
 where status='QUEUED';
insert into retail_private.self_tryons(shop_id,created_by,model_id,garment_asset_id,garment_text,status,claimed_at,finished_at,error_code)
select '9e000000-0000-4000-8000-000000000001','9e010000-0000-4000-8000-000000000001','9e300000-0000-4000-8000-000000000001',
       '9e200000-0000-4000-8000-000000000006','navy polo','FAILED',now(),now(),'TEST' from generate_series(1,2);
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
  begin perform public.self_tryon_request('9e000000-0000-4000-8000-000000000001','9e200000-0000-4000-8000-000000000006','navy polo',null);
    raise exception 'FAIL: sixth try-on today';
  exception when sqlstate 'RG063' then null; end;
end $$;
reset role;
rollback;
select 'SELF_TRYON_NEGATIVE_PASS';
