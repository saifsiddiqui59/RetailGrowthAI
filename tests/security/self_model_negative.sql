-- Disposable local Supabase only. "My model" (a shop owner's own consented
-- try-on model): only the shop OWNER can save or revoke one, only from photos
-- they uploaded to this shop as owned, only with the consent box ticked and a
-- face photo; editors may list (no object paths), viewers, anon and other
-- shops get nothing; only the service role reads private references, and
-- never for a revoked model. The Feature 3 synthetic library is untouched.
\set ON_ERROR_STOP on
select (:'HOST'='127.0.0.1' and :'PORT'='54322' and :'DBNAME'='postgres') as disposable \gset
\if :disposable
\else
select 1/0;
\endif
\i supabase/candidates/self_model_20261206.sql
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

-- Tables are invisible to every API role.
do $$ begin
  if has_table_privilege('authenticated','retail_private.self_models','SELECT')
     or has_table_privilege('anon','retail_private.self_model_photos','SELECT')
     or has_table_privilege('service_role','retail_private.self_model_photos','SELECT') then
    raise exception 'FAIL: own model tables exposed'; end if;
end $$;

-- anon: nothing.
set local role anon;
select set_config('request.jwt.claims','{"role":"anon"}',true);
do $$ declare denied int:=0; begin
  begin perform public.self_model_consent(); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.self_models('9e000000-0000-4000-8000-000000000001'); exception when insufficient_privilege then denied:=denied+1; end;
  begin perform public.self_model_save('9e000000-0000-4000-8000-000000000001','Me','[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"}]',true,'v1');
  exception when insufficient_privilege then denied:=denied+1; end;
  if denied<>3 then raise exception 'FAIL: anon reached own model RPCs (%)',denied; end if;
end $$;
reset role;

-- Editor and viewer cannot save; viewer cannot list; other shop's owner cannot save or list here.
set local role authenticated;
do $$ declare denied int:=0; u text; begin
  foreach u in array array['9e010000-0000-4000-8000-000000000002','9e010000-0000-4000-8000-000000000003','9e010000-0000-4000-8000-000000000004'] loop
    perform set_config('request.jwt.claims','{"role":"authenticated","sub":"'||u||'","is_anonymous":false}',true);
    begin perform public.self_model_save('9e000000-0000-4000-8000-000000000001','Me',
      '[{"asset":"9e200000-0000-4000-8000-000000000004","role":"face"}]',true,'v1');
    exception when insufficient_privilege then denied:=denied+1; end;
  end loop;
  if denied<>3 then raise exception 'FAIL: non-owner saved a model (%)',denied; end if;
  denied:=0;
  foreach u in array array['9e010000-0000-4000-8000-000000000003','9e010000-0000-4000-8000-000000000004'] loop
    perform set_config('request.jwt.claims','{"role":"authenticated","sub":"'||u||'","is_anonymous":false}',true);
    begin perform public.self_models('9e000000-0000-4000-8000-000000000001');
    exception when insufficient_privilege then denied:=denied+1; end;
  end loop;
  if denied<>2 then raise exception 'FAIL: viewer or other shop listed models (%)',denied; end if;
end $$;

-- Owner: consent, photo source and face rules; no worker access.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ declare c jsonb; bad int:=0; p text; begin
  c:=public.self_model_consent();
  if c->>'version'<>'v1' or c->>'text' not like 'I am 18 or older%' then raise exception 'FAIL: consent %',c; end if;
  begin perform public.self_model_refs('9e000000-0000-4000-8000-000000000001',gen_random_uuid(),'try_on');
    raise exception 'FAIL: owner reached worker refs';
  exception when insufficient_privilege then null; end;
  -- No consent / wrong version.
  begin perform public.self_model_save('9e000000-0000-4000-8000-000000000001','Me','[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"}]',false,'v1');
  exception when invalid_parameter_value then bad:=bad+1; end;
  begin perform public.self_model_save('9e000000-0000-4000-8000-000000000001','Me','[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"}]',true,'v0');
  exception when invalid_parameter_value then bad:=bad+1; end;
  -- Not owned, not uploaded by the owner, other shop's photo, bad role, no face, duplicate, empty.
  foreach p in array array[
    '[{"asset":"9e200000-0000-4000-8000-000000000003","role":"face"}]',
    '[{"asset":"9e200000-0000-4000-8000-000000000004","role":"face"}]',
    '[{"asset":"9e200000-0000-4000-8000-000000000005","role":"face"}]',
    '[{"asset":"9e200000-0000-4000-8000-000000000001","role":"feet"}]',
    '[{"asset":"9e200000-0000-4000-8000-000000000001","role":"body"}]',
    '[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"},{"asset":"9e200000-0000-4000-8000-000000000001","role":"body"}]',
    '[]'] loop
    begin perform public.self_model_save('9e000000-0000-4000-8000-000000000001','Me',p::jsonb,true,'v1');
    exception when invalid_parameter_value then bad:=bad+1; end;
  end loop;
  if bad<>9 then raise exception 'FAIL: bad own model accepted (% of 9 refused)',bad; end if;
end $$;
create temp table s_ids(n int, id uuid) on commit drop;
grant all on s_ids to authenticated, service_role;
insert into s_ids select 1, public.self_model_save('9e000000-0000-4000-8000-000000000001',E'  Saif\n ',
  '[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"},{"asset":"9e200000-0000-4000-8000-000000000002","role":"body"}]',true,'v1');
do $$ declare l jsonb; begin
  l:=public.self_models('9e000000-0000-4000-8000-000000000001');
  if jsonb_array_length(l)<>1 or l->0->>'label'<>'Saif' or l->0->>'status'<>'ACTIVE'
     or jsonb_array_length(l->0->'photos')<>2 or l->0->'photos'->0->>'role'<>'face'
     or l::text like '%object_path%' or l::text like '%/uploads/%' then
    raise exception 'FAIL: owner list %',l; end if;
end $$;
-- Editor may list (labels and roles only) but not revoke.
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000002","is_anonymous":false}',true);
do $$ declare l jsonb; begin
  l:=public.self_models('9e000000-0000-4000-8000-000000000001');
  if jsonb_array_length(l)<>1 or (l->0->>'mine')::boolean then raise exception 'FAIL: editor list %',l; end if;
  begin perform public.self_model_revoke('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1));
    raise exception 'FAIL: editor revoked';
  exception when insufficient_privilege then null; end;
  begin perform public.self_model_set_default('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1));
    raise exception 'FAIL: editor set default';
  exception when insufficient_privilege then null; end;
end $$;
reset role;
do $$ begin
  if (select consent_sha256 from retail_private.self_models where id=(select id from s_ids where n=1))
     <> encode(extensions.digest(convert_to(retail_private.self_model_consent_text(),'UTF8'),'sha256'),'hex') then
    raise exception 'FAIL: consent hash not recorded'; end if;
end $$;

-- Worker: refs for an allowed use only, never another shop's model.
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare r jsonb; begin
  r:=public.self_model_refs('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1),'try_on');
  if not (r->>'ok')::boolean or jsonb_array_length(r->'photos')<>2
     or r->'photos'->0->>'object_path' not like '9e000000-0000-4000-8000-000000000001/uploads/%' then
    raise exception 'FAIL: worker refs %',r; end if;
  r:=public.self_model_refs('9e000000-0000-4000-8000-000000000002',(select id from s_ids where n=1),'try_on');
  if (r->>'ok')::boolean then raise exception 'FAIL: cross-shop refs'; end if;
  r:=public.self_model_refs('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1),'training');
  if (r->>'ok')::boolean then raise exception 'FAIL: unapproved use'; end if;
  -- The first saved model is the default; no model named means the default.
  r:=public.self_model_refs('9e000000-0000-4000-8000-000000000001',null,'try_on');
  if not (r->>'ok')::boolean or (r->>'model_id')::uuid<>(select id from s_ids where n=1) or not (r->>'is_default')::boolean then
    raise exception 'FAIL: default refs %',r; end if;
  begin perform public.self_model_set_default('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1));
    raise exception 'FAIL: worker set default';
  exception when insufficient_privilege then null; end;
end $$;
reset role;

-- Owner revokes: photo links go, the worker gets nothing; 3 active models max.
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin
  if not public.self_model_revoke('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1)) then
    raise exception 'FAIL: revoke'; end if;
  if public.self_model_revoke('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1)) then
    raise exception 'FAIL: double revoke'; end if;
  if (public.self_models('9e000000-0000-4000-8000-000000000001')->0->>'is_default')::boolean then
    raise exception 'FAIL: revoked model kept default'; end if;
  if public.self_model_set_default('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1)) then
    raise exception 'FAIL: revoked model made default'; end if;
  insert into s_ids select 2, public.self_model_save('9e000000-0000-4000-8000-000000000001','A','[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"}]',true,'v1');
  perform public.self_model_save('9e000000-0000-4000-8000-000000000001','B','[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"}]',true,'v1');
  perform public.self_model_save('9e000000-0000-4000-8000-000000000001','C','[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"}]',true,'v1');
  begin perform public.self_model_save('9e000000-0000-4000-8000-000000000001','D','[{"asset":"9e200000-0000-4000-8000-000000000001","role":"face"}]',true,'v1');
    raise exception 'FAIL: fourth active model';
  exception when sqlstate 'RG071' then null; end;
  -- Newest (C) is default; the owner switches it back to A; only one default.
  if not public.self_model_set_default('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=2)) then
    raise exception 'FAIL: set default'; end if;
end $$;
reset role;
do $$ begin
  if (select count(*) from retail_private.self_models where shop_id='9e000000-0000-4000-8000-000000000001' and is_default)<>1
     or (select label from retail_private.self_models where shop_id='9e000000-0000-4000-8000-000000000001' and is_default)<>'A' then
    raise exception 'FAIL: one default'; end if;
end $$;
set local role authenticated;
select set_config('request.jwt.claims','{"role":"authenticated","sub":"9e010000-0000-4000-8000-000000000001","is_anonymous":false}',true);
do $$ begin null; end $$;
reset role;
set local role service_role;
select set_config('request.jwt.claims','{"role":"service_role"}',true);
do $$ declare r jsonb; begin
  r:=public.self_model_refs('9e000000-0000-4000-8000-000000000001',(select id from s_ids where n=1),'try_on');
  if (r->>'ok')::boolean then raise exception 'FAIL: revoked model handed to worker'; end if;
end $$;
reset role;
do $$ begin
  if exists (select 1 from retail_private.self_model_photos where model_id=(select id from s_ids where n=1)) then
    raise exception 'FAIL: revoked photo links kept'; end if;
end $$;
rollback;
select 'SELF_MODEL_NEGATIVE_PASS';
