-- "My model": a shop owner's OWN face/body as a private try-on model
-- (owner 2026-12-06: "use these images of mine for creating model for
-- virtual try on and save model in app").
--
-- The Feature 3 model library only allows synthetic adults by design and is
-- left untouched. A real, consenting person gets a separate kind: a
-- consented self model, always private to one shop (there is no shared or
-- catalogue scope at all), created only by the shop OWNER from photos they
-- uploaded themselves to this shop as "owned", with a recorded consent
-- statement (its exact text hash, version, time and user). The owner can
-- revoke it at any time; a revoked model is never handed to a worker.
--
-- The newest saved model becomes the shop's default model for try-on (the
-- owner can switch the default); revoking the default clears it.
--
-- Browser (OWNER only to save/revoke/set default; OWNER/EDITOR may list labels and
-- photo roles, never object paths): self_model_consent, self_model_save,
-- self_models, self_model_revoke, self_model_set_default.
-- Worker (service role only): self_model_refs returns the private object
-- paths of an ACTIVE model (or the shop's default when no model is named)
-- for an allowed use (try_on, video_reference,
-- poster). It starts nothing; identity try-on on the GPU is a later step.
begin;

create table retail_private.self_models (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null references public.shops(id) on delete cascade,
  created_by uuid not null references auth.users(id),
  label text not null check (length(label) between 1 and 40),
  status text not null default 'ACTIVE' check (status in ('ACTIVE','REVOKED')),
  approved_uses text[] not null default array['try_on','video_reference','poster']::text[]
    check (approved_uses <@ array['try_on','video_reference','poster']::text[]
           and cardinality(approved_uses) between 1 and 3),
  consent_version text not null check (consent_version ~ '^v[0-9]{1,3}$'),
  consent_sha256 text not null check (consent_sha256 ~ '^[0-9a-f]{64}$'),
  consented_at timestamptz not null default now(),
  revoked_at timestamptz,
  revoked_by uuid references auth.users(id),
  is_default boolean not null default false,
  created_at timestamptz not null default now(),
  unique (shop_id, id),
  check ((status = 'REVOKED') = (revoked_at is not null)),
  check (status = 'ACTIVE' or not is_default)
);
create index self_models_shop on retail_private.self_models(shop_id, created_at desc);
-- At most one default model per shop: try-on uses it unless another is picked.
create unique index self_models_one_default on retail_private.self_models(shop_id) where is_default;
revoke all on retail_private.self_models from public, anon, authenticated, service_role;

create table retail_private.self_model_photos (
  shop_id uuid not null,
  model_id uuid not null,
  asset_id uuid not null,
  role text not null check (role in ('face','body','hand')),
  position smallint not null check (position between 1 and 10),
  primary key (model_id, asset_id),
  unique (model_id, position),
  foreign key (shop_id, model_id) references retail_private.self_models(shop_id, id) on delete cascade,
  foreign key (shop_id, asset_id) references public.media_assets(shop_id, id) on delete cascade
);
revoke all on retail_private.self_model_photos from public, anon, authenticated, service_role;

-- The exact statement the owner ticks. Its hash is stored with the model.
create function retail_private.self_model_consent_text()
returns text
language sql
immutable
set search_path to ''
as $fn$
  select 'I am 18 or older and every photo I add here is of me. I allow this business on '
      || 'RetailGrowthAI to use my face and body in AI try-on images, posters and videos for its own '
      || 'ads. The photos stay private to this business. I can revoke this model at any time.'
$fn$;
revoke all on function retail_private.self_model_consent_text() from public, anon, authenticated, service_role;

-- Browser: the consent statement and its version, shown next to the tick box.
create function public.self_model_consent()
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null then
    raise exception 'sign in again' using errcode = '42501';
  end if;
  return jsonb_build_object('version', 'v1', 'text', retail_private.self_model_consent_text());
end;
$fn$;

-- Browser: the shop OWNER saves their own model from photos they uploaded
-- to this shop as their own. p_photos = [{"asset": uuid, "role": face|body|hand}].
create function public.self_model_save(p_shop uuid, p_label text, p_photos jsonb,
                                       p_consent boolean, p_consent_version text)
returns uuid
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v_uid uuid := (select auth.uid());
  v_label text := btrim(regexp_replace(coalesce(p_label, ''), '[[:cntrl:]]+', ' ', 'g'));
  v_model uuid;
  v_item jsonb;
  v_asset uuid;
  v_role text;
  v_pos integer := 0;
begin
  if v_uid is null or p_shop is null or not retail_private.has_role(p_shop, array['OWNER']) then
    raise exception 'only the business owner can save their own model' using errcode = '42501';
  end if;
  if p_consent is distinct from true or p_consent_version is distinct from 'v1' then
    raise exception 'tick the consent box to save your model' using errcode = '22023';
  end if;
  if length(v_label) not between 1 and 40 then
    raise exception 'name your model in 1 to 40 characters' using errcode = '22023';
  end if;
  if p_photos is null or jsonb_typeof(p_photos) <> 'array'
     or jsonb_array_length(p_photos) not between 1 and 10 then
    raise exception 'add 1 to 10 photos of yourself' using errcode = '22023';
  end if;
  if (select count(*) from retail_private.self_models m
       where m.shop_id = p_shop and m.status = 'ACTIVE') >= 3 then
    raise exception 'this business already has 3 own models; revoke one first' using errcode = 'RG071';
  end if;
  insert into retail_private.self_models(shop_id, created_by, label, consent_version, consent_sha256)
  values (p_shop, v_uid, v_label, 'v1',
          encode(extensions.digest(convert_to(retail_private.self_model_consent_text(), 'UTF8'), 'sha256'), 'hex'))
  returning id into v_model;
  for v_item in select value from jsonb_array_elements(p_photos) loop
    v_pos := v_pos + 1;
    if jsonb_typeof(v_item) <> 'object' or jsonb_typeof(v_item->'asset') <> 'string'
       or (v_item->>'asset') !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
      raise exception 'choose your photos again' using errcode = '22023';
    end if;
    v_asset := (v_item->>'asset')::uuid;
    v_role := v_item->>'role';
    if v_role is null or v_role not in ('face','body','hand') then
      raise exception 'mark each photo as face, body or hand' using errcode = '22023';
    end if;
    -- Only this shop's own uploads, declared as owned, uploaded by this owner.
    if not exists (select 1 from public.media_assets a
                    where a.id = v_asset and a.shop_id = p_shop and a.source = 'UPLOAD'
                      and a.created_by = v_uid and a.license_name = 'owned'
                      and a.mime_type in ('image/png','image/jpeg','image/webp')
                      and a.object_path like p_shop::text || '/uploads/%') then
      raise exception 'use photos of yourself that you uploaded to this business' using errcode = '22023';
    end if;
    insert into retail_private.self_model_photos(shop_id, model_id, asset_id, role, position)
    values (p_shop, v_model, v_asset, v_role, v_pos);
  end loop;
  if not exists (select 1 from retail_private.self_model_photos p
                  where p.model_id = v_model and p.role = 'face') then
    raise exception 'add at least one clear face photo' using errcode = '22023';
  end if;
  -- The newest saved model becomes the default.
  update retail_private.self_models set is_default = false
   where shop_id = p_shop and is_default and id <> v_model;
  update retail_private.self_models set is_default = true where id = v_model;
  return v_model;
exception
  when unique_violation then
    raise exception 'each photo can be added only once' using errcode = '22023';
end;
$fn$;

-- Browser: this shop's own models (labels, status, photo roles; no paths).
create function public.self_models(p_shop uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'own models not allowed' using errcode = '42501';
  end if;
  return coalesce((
    select jsonb_agg(jsonb_build_object(
             'id', m.id, 'label', m.label, 'status', m.status, 'is_default', m.is_default,
             'approved_uses', to_jsonb(m.approved_uses),
             'consented_at', m.consented_at, 'revoked_at', m.revoked_at,
             'mine', m.created_by = (select auth.uid()),
             'photos', coalesce((select jsonb_agg(jsonb_build_object('asset', p.asset_id, 'role', p.role)
                                                  order by p.position)
                                   from retail_private.self_model_photos p where p.model_id = m.id), '[]'::jsonb))
           order by m.created_at desc)
      from (select * from retail_private.self_models x where x.shop_id = p_shop
             order by x.created_at desc limit 20) m), '[]'::jsonb);
end;
$fn$;

-- Browser: the owner revokes a model; its photo links are removed at once.
create function public.self_model_revoke(p_shop uuid, p_model uuid)
returns boolean
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null or p_model is null
     or not retail_private.has_role(p_shop, array['OWNER']) then
    raise exception 'only the business owner can revoke a model' using errcode = '42501';
  end if;
  update retail_private.self_models
     set status = 'REVOKED', revoked_at = now(), revoked_by = (select auth.uid()), is_default = false
   where shop_id = p_shop and id = p_model and status = 'ACTIVE';
  if not found then
    return false;
  end if;
  delete from retail_private.self_model_photos where shop_id = p_shop and model_id = p_model;
  return true;
end;
$fn$;

-- Browser: the owner picks which ACTIVE model is the shop's default.
create function public.self_model_set_default(p_shop uuid, p_model uuid)
returns boolean
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null or p_model is null
     or not retail_private.has_role(p_shop, array['OWNER']) then
    raise exception 'only the business owner can choose the default model' using errcode = '42501';
  end if;
  if not exists (select 1 from retail_private.self_models
                  where shop_id = p_shop and id = p_model and status = 'ACTIVE') then
    return false;
  end if;
  update retail_private.self_models set is_default = false
   where shop_id = p_shop and is_default and id <> p_model;
  update retail_private.self_models set is_default = true where shop_id = p_shop and id = p_model;
  return true;
end;
$fn$;

-- Worker: private references of an ACTIVE model for one allowed use;
-- p_model null means the shop's default model.
create function public.self_model_refs(p_shop uuid, p_model uuid, p_use text)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
declare
  m retail_private.self_models;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into m from retail_private.self_models
   where shop_id = p_shop and status = 'ACTIVE'
     and (id = p_model or (p_model is null and is_default));
  if not found or p_use is null or not (p_use = any(m.approved_uses)) then
    return jsonb_build_object('ok', false, 'reason', 'NOT_AVAILABLE');
  end if;
  return jsonb_build_object('ok', true, 'model_id', m.id, 'label', m.label, 'is_default', m.is_default,
    'consent_sha256', m.consent_sha256,
    'photos', coalesce((select jsonb_agg(jsonb_build_object('role', p.role, 'asset_id', a.id,
                                          'object_path', a.object_path, 'mime_type', a.mime_type)
                                         order by p.position)
                          from retail_private.self_model_photos p
                          join public.media_assets a on a.shop_id = p.shop_id and a.id = p.asset_id
                         where p.model_id = m.id), '[]'::jsonb));
end;
$fn$;

revoke all on function public.self_model_consent() from public, anon;
revoke all on function public.self_model_save(uuid,text,jsonb,boolean,text) from public, anon;
revoke all on function public.self_models(uuid) from public, anon;
revoke all on function public.self_model_revoke(uuid,uuid) from public, anon;
revoke all on function public.self_model_set_default(uuid,uuid) from public, anon;
revoke all on function public.self_model_refs(uuid,uuid,text) from public, anon, authenticated;
grant execute on function public.self_model_consent() to authenticated;
grant execute on function public.self_model_save(uuid,text,jsonb,boolean,text) to authenticated;
grant execute on function public.self_models(uuid) to authenticated;
grant execute on function public.self_model_revoke(uuid,uuid) to authenticated;
grant execute on function public.self_model_set_default(uuid,uuid) to authenticated;
grant execute on function public.self_model_refs(uuid,uuid,text) to service_role;

commit;
