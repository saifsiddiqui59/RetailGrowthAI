-- Try-on on My model (owner request 2026-12-06: "Build in-app try-on now").
-- The shop OWNER picks a garment photo they uploaded and describes it; the
-- picture is made on a serverless T4 GPU with the shop's saved, consented
-- "My model" (retail_private.self_models, try_on use) as the person.
--
-- The browser only queues and lists requests. A protected GitHub workflow
-- claims one with the service role, downloads the model's photos and the
-- garment, runs ONE guarded GPU execution (always-deallocate) and uploads up
-- to 5 PNGs to <shop>/posters/<request>/<id>.png, which finish registers as
-- GENERATED media of the same shop (served by the private-media gateway to
-- current members only). A model revoked before the claim is never used.
-- Cost caps live here, not in the browser:
--   * one open request per shop, at most 5 per shop per UTC day;
--   * a claim is refused when this month's try-on GPU spend (finished
--     estimates + worst case of the claim) would exceed USD 3.00, or after 30
--     executions in the calendar month.
begin;

create table retail_private.self_tryons (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null references public.shops(id) on delete cascade,
  created_by uuid not null references auth.users(id),
  model_id uuid not null,
  garment_asset_id uuid not null,
  garment_text text not null check (length(garment_text) between 3 and 300),
  status text not null default 'QUEUED'
    check (status in ('QUEUED','RUNNING','SUCCEEDED','FAILED')),
  lease_token uuid,
  claimed_at timestamptz,
  finished_at timestamptz,
  worst_case_usd numeric(8,4),
  estimated_usd numeric(8,4),
  output_asset_ids uuid[] not null default '{}'::uuid[] check (cardinality(output_asset_ids) <= 5),
  error_code text check (error_code is null or error_code ~ '^[A-Z0-9_]{3,64}$'),
  created_at timestamptz not null default now(),
  foreign key (shop_id, model_id) references retail_private.self_models(shop_id, id) on delete cascade,
  foreign key (shop_id, garment_asset_id) references public.media_assets(shop_id, id) on delete cascade,
  check ((status = 'QUEUED') = (claimed_at is null)),
  check ((status in ('SUCCEEDED','FAILED')) = (finished_at is not null)),
  check (status = 'SUCCEEDED' or cardinality(output_asset_ids) = 0)
);
create index self_tryons_shop_recent on retail_private.self_tryons(shop_id, created_at desc);
create index self_tryons_queue on retail_private.self_tryons(created_at) where status = 'QUEUED';
create unique index self_tryons_one_open_per_shop on retail_private.self_tryons(shop_id)
  where status in ('QUEUED','RUNNING');
alter table retail_private.self_tryons enable row level security;
revoke all on retail_private.self_tryons from public, anon, authenticated, service_role;

-- Browser (OWNER only: it is the owner's own likeness): queue one try-on.
-- p_model null = the shop's default model.
create function public.self_tryon_request(p_shop uuid, p_garment_asset uuid, p_garment_text text, p_model uuid)
returns uuid
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v_id uuid;
  v_model uuid;
  v_text text := btrim(regexp_replace(coalesce(p_garment_text, ''), '[[:space:][:cntrl:]]+', ' ', 'g'));
begin
  if (select auth.uid()) is null or p_shop is null or p_garment_asset is null
     or not retail_private.has_role(p_shop, array['OWNER']) then
    raise exception 'try-on not allowed' using errcode = '42501';
  end if;
  if length(v_text) not between 3 and 300 then
    raise exception 'describe the garment in 3 to 300 characters' using errcode = '22023';
  end if;
  select m.id into v_model from retail_private.self_models m
   where m.shop_id = p_shop and m.status = 'ACTIVE' and 'try_on' = any(m.approved_uses)
     and (m.id = p_model or (p_model is null and m.is_default));
  if v_model is null then
    raise exception 'save your model on My model first' using errcode = 'RG061';
  end if;
  if not exists (select 1 from public.media_assets a
                 where a.id = p_garment_asset and a.shop_id = p_shop and a.source = 'UPLOAD'
                   and a.mime_type in ('image/png','image/jpeg','image/webp')
                   and a.object_path like p_shop::text || '/uploads/%') then
    raise exception 'choose one of your uploaded garment photos' using errcode = '22023';
  end if;
  if exists (select 1 from retail_private.self_tryons r
             where r.shop_id = p_shop and r.status in ('QUEUED','RUNNING')) then
    raise exception 'a try-on is already in progress' using errcode = 'RG062';
  end if;
  if (select count(*) from retail_private.self_tryons r
      where r.shop_id = p_shop and r.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 5 then
    raise exception 'daily try-on limit reached' using errcode = 'RG063';
  end if;
  insert into retail_private.self_tryons(shop_id, created_by, model_id, garment_asset_id, garment_text)
  values (p_shop, (select auth.uid()), v_model, p_garment_asset, v_text)
  returning id into v_id;
  return v_id;
end;
$fn$;

-- Browser: this shop's recent try-ons (OWNER only).
create function public.self_tryons(p_shop uuid, p_limit integer)
returns table(id uuid, status text, garment_text text, garment_asset_id uuid, output_asset_ids uuid[],
              error_code text, created_at timestamptz, claimed_at timestamptz, finished_at timestamptz,
              queue_position integer)
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER']) then
    raise exception 'try-on not allowed' using errcode = '42501';
  end if;
  return query
    select r.id, r.status, r.garment_text, r.garment_asset_id, r.output_asset_ids, r.error_code,
           r.created_at, r.claimed_at, r.finished_at,
           case when r.status = 'QUEUED' then
             (select count(*)::integer from retail_private.self_tryons q
              where q.status = 'QUEUED' and q.created_at <= r.created_at) end
    from retail_private.self_tryons r
    where r.shop_id = p_shop
    order by r.created_at desc
    limit least(greatest(coalesce(p_limit, 10), 1), 20);
end;
$fn$;

-- Worker (service role): how many requests wait. Cheap poll, no Azure.
create function public.self_tryon_pending()
returns integer
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  return (select count(*)::integer from retail_private.self_tryons where status = 'QUEUED');
end;
$fn$;

-- Worker: claim the oldest request under the monthly caps and return the
-- model's photo paths (ACTIVE model only) and the garment path.
create function public.self_tryon_claim(p_worst_case_usd numeric)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  monthly_usd constant numeric := 3.00;
  monthly_runs constant integer := 30;
  v_month timestamptz := date_trunc('month', now() at time zone 'UTC') at time zone 'UTC';
  v_spent numeric;
  v_runs integer;
  v_photos jsonb;
  r retail_private.self_tryons;
  g public.media_assets;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  if p_worst_case_usd is null or p_worst_case_usd <= 0 or p_worst_case_usd > 2.50 then
    raise exception 'worst case per execution must be within 0..2.50 USD' using errcode = '22023';
  end if;
  update retail_private.self_tryons
     set status = 'FAILED', finished_at = now(), error_code = 'WORKER_LOST',
         estimated_usd = coalesce(estimated_usd, worst_case_usd), lease_token = null
   where status = 'RUNNING' and claimed_at < now() - interval '75 minutes';
  perform pg_advisory_xact_lock(hashtext('retailgrowth.self_tryon_claim'));
  select coalesce(sum(case when status = 'RUNNING' then worst_case_usd
                           else coalesce(estimated_usd, worst_case_usd) end), 0),
         count(*)
    into v_spent, v_runs
    from retail_private.self_tryons
   where claimed_at >= v_month;
  select * into r from retail_private.self_tryons
   where status = 'QUEUED' order by created_at, id limit 1 for update skip locked;
  if not found then
    return jsonb_build_object('claimed', false, 'reason', 'EMPTY');
  end if;
  if v_runs >= monthly_runs or v_spent + p_worst_case_usd > monthly_usd then
    return jsonb_build_object('claimed', false, 'reason', 'MONTHLY_GPU_CAP',
                              'month_usd', v_spent, 'month_runs', v_runs);
  end if;
  select * into g from public.media_assets
   where id = r.garment_asset_id and shop_id = r.shop_id and source = 'UPLOAD'
     and mime_type in ('image/png','image/jpeg','image/webp');
  select jsonb_agg(jsonb_build_object('role', p.role, 'object_path', a.object_path, 'mime_type', a.mime_type)
                   order by p.position)
    into v_photos
    from retail_private.self_models m
    join retail_private.self_model_photos p on p.model_id = m.id and p.shop_id = m.shop_id
    join public.media_assets a on a.shop_id = p.shop_id and a.id = p.asset_id
   where m.id = r.model_id and m.shop_id = r.shop_id and m.status = 'ACTIVE'
     and 'try_on' = any(m.approved_uses);
  if g.id is null or v_photos is null
     or not exists (select 1 from jsonb_array_elements(v_photos) e where e->>'role' = 'face')
     or not exists (select 1 from public.shop_memberships s
                    where s.shop_id = r.shop_id and s.user_id = r.created_by
                      and s.active and s.role = 'OWNER') then
    update retail_private.self_tryons
       set status = 'FAILED', claimed_at = now(), finished_at = now(), error_code = 'NOT_ALLOWED',
           estimated_usd = 0
     where id = r.id;
    return jsonb_build_object('claimed', false, 'reason', 'NOT_ALLOWED');
  end if;
  update retail_private.self_tryons
     set status = 'RUNNING', claimed_at = now(), lease_token = gen_random_uuid(),
         worst_case_usd = p_worst_case_usd
   where id = r.id
   returning * into r;
  return jsonb_build_object('claimed', true, 'request_id', r.id, 'shop_id', r.shop_id,
    'lease_token', r.lease_token, 'garment_text', r.garment_text,
    'garment_object_path', g.object_path, 'garment_mime_type', g.mime_type,
    'model_photos', v_photos,
    'output_prefix', r.shop_id::text || '/posters/' || r.id::text || '/');
end;
$fn$;

-- Worker: finish a claimed request. Success registers each uploaded PNG
-- <shop>/posters/<request>/<id>.png as a GENERATED media asset with that id.
create function public.self_tryon_finish(p_request uuid, p_lease uuid, p_ok boolean,
                                         p_estimated_usd numeric, p_outputs uuid[], p_error_code text)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.self_tryons;
  v_id uuid;
  v_path text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.self_tryons where id = p_request for update;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  if p_estimated_usd is null or p_estimated_usd < 0 or p_estimated_usd > 2.50 then
    raise exception 'estimated cost out of range' using errcode = '22023';
  end if;
  if p_ok then
    if p_outputs is null or cardinality(p_outputs) not between 1 and 5
       or cardinality(p_outputs) <> (select count(distinct x) from unnest(p_outputs) x) then
      raise exception '1 to 5 distinct outputs required' using errcode = '22023';
    end if;
    foreach v_id in array p_outputs loop
      v_path := r.shop_id::text || '/posters/' || r.id::text || '/' || v_id::text || '.png';
      if not exists (select 1 from storage.objects o where o.bucket_id = 'retailgrowth-media' and o.name = v_path) then
        raise exception 'try-on output not uploaded' using errcode = '55000';
      end if;
      insert into public.media_assets(id, shop_id, created_by, storage_bucket, object_path, mime_type, source,
                                      license_name, attribution)
      values (v_id, r.shop_id, r.created_by, 'retailgrowth-media', v_path, 'image/png', 'GENERATED',
              'AI generated for this shop (FLUX.2 Klein 4B)', 'Try-on on My model');
    end loop;
    update retail_private.self_tryons
       set status = 'SUCCEEDED', finished_at = now(), output_asset_ids = p_outputs,
           estimated_usd = p_estimated_usd, lease_token = null, error_code = null
     where id = r.id;
    return jsonb_build_object('status', 'SUCCEEDED', 'outputs', cardinality(p_outputs));
  end if;
  if p_error_code is null or p_error_code !~ '^[A-Z0-9_]{3,64}$' then
    raise exception 'error code required' using errcode = '22023';
  end if;
  update retail_private.self_tryons
     set status = 'FAILED', finished_at = now(), estimated_usd = p_estimated_usd,
         lease_token = null, error_code = p_error_code
   where id = r.id;
  return jsonb_build_object('status', 'FAILED');
end;
$fn$;

revoke all on function public.self_tryon_request(uuid,uuid,text,uuid) from public, anon;
revoke all on function public.self_tryons(uuid,integer) from public, anon;
revoke all on function public.self_tryon_pending() from public, anon, authenticated;
revoke all on function public.self_tryon_claim(numeric) from public, anon, authenticated;
revoke all on function public.self_tryon_finish(uuid,uuid,boolean,numeric,uuid[],text) from public, anon, authenticated;
grant execute on function public.self_tryon_request(uuid,uuid,text,uuid) to authenticated;
grant execute on function public.self_tryons(uuid,integer) to authenticated;
grant execute on function public.self_tryon_pending() to service_role;
grant execute on function public.self_tryon_claim(numeric) to service_role;
grant execute on function public.self_tryon_finish(uuid,uuid,boolean,numeric,uuid[],text) to service_role;

commit;
