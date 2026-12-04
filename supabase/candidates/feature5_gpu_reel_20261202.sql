-- Feature 5 premium motion (GPU) for the standalone "Create a reel" page.
-- Owner request 2026-12-02: a GPU option for a standalone reel, downloadable.
--
-- The browser only queues a request (OWNER/EDITOR, own shop, own uploaded
-- image). A protected GitHub workflow claims it with the service role, runs
-- ONE Wan 2.2 T4 execution inside gpu_run_guard.py (always-deallocate) and
-- registers the MP4 as <shop>/renders/<request>.mp4, which the existing
-- private-media gateway serves to current shop members only.
-- Cost caps are enforced here, not in the browser:
--   * one open request per shop, at most 3 per shop per UTC day;
--   * a claim is refused when this month's GPU reel spend (finished actual
--     estimates + worst case of the claim) would exceed USD 6.00, or after
--     20 executions in the calendar month.
begin;

create table retail_private.feature5_gpu_reels (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null references public.shops(id) on delete cascade,
  created_by uuid not null references auth.users(id),
  source_asset_id uuid not null,
  prompt text not null check (length(prompt) between 3 and 300),
  status text not null default 'QUEUED'
    check (status in ('QUEUED','RUNNING','SUCCEEDED','FAILED')),
  lease_token uuid,
  claimed_at timestamptz,
  finished_at timestamptz,
  worst_case_usd numeric(8,4),
  estimated_usd numeric(8,4),
  output_asset_id uuid,
  error_code text check (error_code is null or error_code ~ '^[A-Z0-9_]{3,64}$'),
  created_at timestamptz not null default now(),
  foreign key (shop_id, source_asset_id) references public.media_assets(shop_id, id) on delete cascade,
  foreign key (shop_id, output_asset_id) references public.media_assets(shop_id, id) on delete set null (output_asset_id),
  check ((status = 'QUEUED') = (claimed_at is null)),
  check ((status in ('SUCCEEDED','FAILED')) = (finished_at is not null)),
  check (status = 'SUCCEEDED' or output_asset_id is null)
);
create index feature5_gpu_reels_shop_recent on retail_private.feature5_gpu_reels(shop_id, created_at desc);
create index feature5_gpu_reels_queue on retail_private.feature5_gpu_reels(created_at) where status = 'QUEUED';
create unique index feature5_gpu_reels_one_open_per_shop on retail_private.feature5_gpu_reels(shop_id)
  where status in ('QUEUED','RUNNING');
alter table retail_private.feature5_gpu_reels enable row level security;
revoke all on retail_private.feature5_gpu_reels from public, anon, authenticated, service_role;

-- Browser: queue one reel from an uploaded image in the caller's own shop.
create function public.feature5_gpu_reel_request(p_shop uuid, p_source_asset uuid, p_prompt text)
returns uuid
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v_id uuid;
  v_prompt text := btrim(regexp_replace(coalesce(p_prompt, ''), '[[:cntrl:]]+', ' ', 'g'));
begin
  if (select auth.uid()) is null or p_shop is null or p_source_asset is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'premium motion not allowed' using errcode = '42501';
  end if;
  if length(v_prompt) not between 3 and 300 then
    raise exception 'describe the motion in 3 to 300 characters' using errcode = '22023';
  end if;
  if not exists (select 1 from public.media_assets a
                 where a.id = p_source_asset and a.shop_id = p_shop and a.source = 'UPLOAD'
                   and a.mime_type in ('image/png','image/jpeg','image/webp')
                   and a.object_path like p_shop::text || '/uploads/%') then
    raise exception 'choose one of your uploaded images' using errcode = '22023';
  end if;
  if exists (select 1 from retail_private.feature5_gpu_reels r
             where r.shop_id = p_shop and r.status in ('QUEUED','RUNNING')) then
    raise exception 'a premium motion reel is already in progress' using errcode = 'RG051';
  end if;
  if (select count(*) from retail_private.feature5_gpu_reels r
      where r.shop_id = p_shop and r.created_at >= date_trunc('day', now() at time zone 'UTC') at time zone 'UTC') >= 3 then
    raise exception 'daily premium motion limit reached' using errcode = 'RG052';
  end if;
  insert into retail_private.feature5_gpu_reels(shop_id, created_by, source_asset_id, prompt)
  values (p_shop, (select auth.uid()), p_source_asset, v_prompt)
  returning id into v_id;
  return v_id;
end;
$fn$;

-- Browser: this shop's recent premium motion reels (any active member).
create function public.feature5_gpu_reels(p_shop uuid, p_limit integer default 10)
returns table(id uuid, status text, prompt text, source_asset_id uuid, output_asset_id uuid,
              error_code text, created_at timestamptz, claimed_at timestamptz, finished_at timestamptz,
              queue_position integer)
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or p_shop is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR','VIEWER']) then
    raise exception 'premium motion not allowed' using errcode = '42501';
  end if;
  return query
    select r.id, r.status, r.prompt, r.source_asset_id, r.output_asset_id, r.error_code,
           r.created_at, r.claimed_at, r.finished_at,
           case when r.status = 'QUEUED' then
             (select count(*)::integer from retail_private.feature5_gpu_reels q
              where q.status = 'QUEUED' and q.created_at <= r.created_at) end
    from retail_private.feature5_gpu_reels r
    where r.shop_id = p_shop
    order by r.created_at desc
    limit least(greatest(coalesce(p_limit, 10), 1), 20);
end;
$fn$;

-- Worker (service role): how many requests wait. Cheap poll, no Azure.
create function public.feature5_gpu_reel_pending()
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
  return (select count(*)::integer from retail_private.feature5_gpu_reels where status = 'QUEUED');
end;
$fn$;

-- Worker: claim the oldest request under the monthly caps. Stale RUNNING rows
-- (worker died) fail first, so a shop is never stuck.
create function public.feature5_gpu_reel_claim(p_worst_case_usd numeric)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  monthly_usd constant numeric := 6.00;
  monthly_runs constant integer := 20;
  v_month timestamptz := date_trunc('month', now() at time zone 'UTC') at time zone 'UTC';
  v_spent numeric;
  v_runs integer;
  r retail_private.feature5_gpu_reels;
  a public.media_assets;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  if p_worst_case_usd is null or p_worst_case_usd <= 0 or p_worst_case_usd > 2.50 then
    raise exception 'worst case per execution must be within 0..2.50 USD' using errcode = '22023';
  end if;
  update retail_private.feature5_gpu_reels
     set status = 'FAILED', finished_at = now(), error_code = 'WORKER_LOST',
         estimated_usd = coalesce(estimated_usd, worst_case_usd), lease_token = null
   where status = 'RUNNING' and claimed_at < now() - interval '75 minutes';
  perform pg_advisory_xact_lock(hashtext('retailgrowth.feature5_gpu_reel_claim'));
  select coalesce(sum(case when status = 'RUNNING' then worst_case_usd
                           else coalesce(estimated_usd, worst_case_usd) end), 0),
         count(*)
    into v_spent, v_runs
    from retail_private.feature5_gpu_reels
   where claimed_at >= v_month;
  select * into r from retail_private.feature5_gpu_reels
   where status = 'QUEUED' order by created_at, id limit 1 for update skip locked;
  if not found then
    return jsonb_build_object('claimed', false, 'reason', 'EMPTY');
  end if;
  if v_runs >= monthly_runs or v_spent + p_worst_case_usd > monthly_usd then
    return jsonb_build_object('claimed', false, 'reason', 'MONTHLY_GPU_CAP',
                              'month_usd', v_spent, 'month_runs', v_runs);
  end if;
  select * into a from public.media_assets
   where id = r.source_asset_id and shop_id = r.shop_id and source = 'UPLOAD'
     and mime_type in ('image/png','image/jpeg','image/webp');
  if not found or not exists (select 1 from public.shop_memberships m
                              where m.shop_id = r.shop_id and m.user_id = r.created_by
                                and m.active and m.role in ('OWNER','EDITOR')) then
    update retail_private.feature5_gpu_reels
       set status = 'FAILED', claimed_at = now(), finished_at = now(), error_code = 'NOT_ALLOWED',
           estimated_usd = 0
     where id = r.id;
    return jsonb_build_object('claimed', false, 'reason', 'NOT_ALLOWED');
  end if;
  update retail_private.feature5_gpu_reels
     set status = 'RUNNING', claimed_at = now(), lease_token = gen_random_uuid(),
         worst_case_usd = p_worst_case_usd
   where id = r.id
   returning * into r;
  return jsonb_build_object('claimed', true, 'request_id', r.id, 'shop_id', r.shop_id,
    'lease_token', r.lease_token, 'prompt', r.prompt, 'source_object_path', a.object_path,
    'source_mime_type', a.mime_type,
    'output_object_path', r.shop_id::text || '/renders/' || r.id::text || '.mp4');
end;
$fn$;

-- Worker: finish a claimed request. Success registers the uploaded MP4 as a
-- GENERATED media asset of the same shop at the one fixed path.
create function public.feature5_gpu_reel_finish(p_request uuid, p_lease uuid, p_ok boolean,
                                                p_estimated_usd numeric, p_error_code text)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.feature5_gpu_reels;
  v_path text;
  v_asset uuid;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.feature5_gpu_reels where id = p_request for update;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  if p_estimated_usd is null or p_estimated_usd < 0 or p_estimated_usd > 2.50 then
    raise exception 'estimated cost out of range' using errcode = '22023';
  end if;
  if p_ok then
    v_path := r.shop_id::text || '/renders/' || r.id::text || '.mp4';
    if not exists (select 1 from storage.objects o where o.bucket_id = 'retailgrowth-media' and o.name = v_path) then
      raise exception 'reel output not uploaded' using errcode = '55000';
    end if;
    insert into public.media_assets(shop_id, created_by, storage_bucket, object_path, mime_type, source,
                                    license_name, attribution)
    values (r.shop_id, r.created_by, 'retailgrowth-media', v_path, 'video/mp4', 'GENERATED',
            'AI generated for this shop (Wan 2.2 TI2V 5B)', 'Premium motion (GPU) from your photo')
    returning id into v_asset;
    update retail_private.feature5_gpu_reels
       set status = 'SUCCEEDED', finished_at = now(), output_asset_id = v_asset,
           estimated_usd = p_estimated_usd, lease_token = null, error_code = null
     where id = r.id;
    return jsonb_build_object('status', 'SUCCEEDED', 'output_asset_id', v_asset);
  end if;
  if p_error_code is null or p_error_code !~ '^[A-Z0-9_]{3,64}$' then
    raise exception 'error code required' using errcode = '22023';
  end if;
  update retail_private.feature5_gpu_reels
     set status = 'FAILED', finished_at = now(), estimated_usd = p_estimated_usd,
         lease_token = null, error_code = p_error_code
   where id = r.id;
  return jsonb_build_object('status', 'FAILED');
end;
$fn$;

revoke all on function public.feature5_gpu_reel_request(uuid,uuid,text) from public, anon;
revoke all on function public.feature5_gpu_reels(uuid,integer) from public, anon;
revoke all on function public.feature5_gpu_reel_pending() from public, anon, authenticated;
revoke all on function public.feature5_gpu_reel_claim(numeric) from public, anon, authenticated;
revoke all on function public.feature5_gpu_reel_finish(uuid,uuid,boolean,numeric,text) from public, anon, authenticated;
grant execute on function public.feature5_gpu_reel_request(uuid,uuid,text) to authenticated;
grant execute on function public.feature5_gpu_reels(uuid,integer) to authenticated;
grant execute on function public.feature5_gpu_reel_pending() to service_role;
grant execute on function public.feature5_gpu_reel_claim(numeric) to service_role;
grant execute on function public.feature5_gpu_reel_finish(uuid,uuid,boolean,numeric,text) to service_role;

commit;
