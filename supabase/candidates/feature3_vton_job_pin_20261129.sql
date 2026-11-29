-- Review candidate ONLY; not a canonical migration or deployment authorization.
-- Persist the server-prepared original reference atomically with the existing
-- paid reservation and outbox. No permission or GPU flag changes.
begin;
create table retail_private.feature3_vton_job_pins (
  shop_id uuid not null,
  job_id uuid not null,
  manifest jsonb not null check (pg_column_size(manifest)<=131072),
  primary key (shop_id,job_id),
  foreign key (shop_id,job_id) references public.feature3_gpu_jobs(shop_id,id) on delete cascade
);
alter table retail_private.feature3_vton_job_pins enable row level security;
revoke all on retail_private.feature3_vton_job_pins from public,anon,authenticated,service_role;

create function public.feature3_reserve_vton_job(
  p_shop_id uuid,p_actor_id uuid,p_design_id uuid,p_expected_revision integer,
  p_expected_sha256 text,p_request_id uuid,p_upper_cost_usd numeric,p_manifest jsonb
) returns jsonb language plpgsql security definer set search_path='' as $$
declare
  r jsonb;
  garment uuid;
  model uuid;
  ids uuid[];
  expected_ids uuid[];
  d public.feature3_poster_designs%rowtype;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service-only VTON pin' using errcode='42501';
  end if;
  if p_manifest is null or jsonb_typeof(p_manifest) is distinct from 'object'
    or pg_column_size(p_manifest)>131072
    or p_manifest->>'schema' is distinct from 'retailgrowth.fashion-reference-bundle.v1'
    or p_manifest->>'shop_id' is distinct from p_shop_id::text
    or p_manifest->>'purpose' is distinct from 'image_to_video'
    or p_manifest->'gpu_authorized' is distinct from 'false'::jsonb
    or p_manifest->'output_approved' is distinct from 'false'::jsonb
    or p_manifest->'try_on_review' is distinct from 'null'::jsonb
    or jsonb_typeof(p_manifest->'model') is distinct from 'object'
    or jsonb_typeof(p_manifest->'sources'->'garment') is distinct from 'object'
    or jsonb_typeof(p_manifest->'sources'->'model') is distinct from 'object'
    or p_manifest->'sources'->'first_frame' is distinct from p_manifest->'sources'->'garment'
    or coalesce(p_manifest->>'reference_fingerprint','') !~ '^[a-f0-9]{64}$' then
    raise exception 'invalid original VTON pin' using errcode='22023';
  end if;
  garment := (p_manifest->'sources'->'garment'->>'source_asset_id')::uuid;
  model := (p_manifest->'sources'->'model'->>'source_asset_id')::uuid;
  if garment is null or model is null or garment=model then
    raise exception 'distinct VTON source roles required' using errcode='22023';
  end if;
  expected_ids := array(select x from unnest(array[garment,model]) as x order by x);
  -- Existing RPC takes the subscription/budget and design locks, checks the
  -- author and exact version, reserves once and inserts the outbox atomically.
  -- Any subsequent pin failure rolls all of those writes back.
  r := public.feature3_reserve_gpu_job(p_shop_id,p_actor_id,p_design_id,
      p_expected_revision,p_expected_sha256,p_request_id,p_upper_cost_usd);
  select * into strict d from public.feature3_poster_designs
     where shop_id=p_shop_id and id=p_design_id;
  select array_agg(distinct (l->>'asset_id')::uuid order by (l->>'asset_id')::uuid)
    into ids from jsonb_array_elements(d.design->'layers') l where l->>'type'='image';
  if ids is distinct from expected_ids then
    raise exception 'VTON pin does not match versioned design sources' using errcode='42501';
  end if;
  if (select count(*) from public.media_assets a where a.shop_id=p_shop_id
       and a.id=any(expected_ids) and a.storage_bucket='retailgrowth-media'
       and a.object_path like p_shop_id::text||'/%')<>2 then
    raise exception 'VTON pin source is not registered private shop media' using errcode='42501';
  end if;
  insert into retail_private.feature3_vton_job_pins(shop_id,job_id,manifest)
    values(p_shop_id,(r->>'job_id')::uuid,p_manifest);
  return r;
end $$;
revoke all on function public.feature3_reserve_vton_job(uuid,uuid,uuid,integer,text,uuid,numeric,jsonb)
  from public,anon,authenticated;
grant execute on function public.feature3_reserve_vton_job(uuid,uuid,uuid,integer,text,uuid,numeric,jsonb)
  to service_role;

create function public.feature3_read_vton_pin(p_shop_id uuid,p_job_id uuid,p_claim_token uuid)
returns jsonb language plpgsql security definer set search_path='' as $$
declare result jsonb;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service-only VTON pin' using errcode='42501';
  end if;
  select jsonb_build_object('shop_id',j.shop_id,'job_id',j.id,'claim_token',j.claim_token,
    'attempt',j.attempts,'manifest',p.manifest) into result
    from public.feature3_gpu_jobs j
    join retail_private.feature3_vton_job_pins p on p.shop_id=j.shop_id and p.job_id=j.id
    join public.shop_ai_spend_reservations r on r.id=j.reservation_id and r.shop_id=j.shop_id
   where j.shop_id=p_shop_id and j.id=p_job_id and j.claim_token=p_claim_token
     and j.status='RUNNING' and j.attempts=1 and j.lease_until>clock_timestamp()
     and j.output_asset_id is null and r.state='RESERVED' and r.operation='image_generation';
  return result;
end $$;
revoke all on function public.feature3_read_vton_pin(uuid,uuid,uuid) from public,anon,authenticated;
grant execute on function public.feature3_read_vton_pin(uuid,uuid,uuid) to service_role;
commit;
