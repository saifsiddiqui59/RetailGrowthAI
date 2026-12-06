-- Long ad reels (owner 2026-12-06: reels over 1 minute are stored in Azure
-- Blob). A 3 to 15 minute reel is too large for the media bucket (50 MB per
-- file on the free plan), so the worker uploads it to a private, reels-only
-- Azure storage container at <shop>/renders/<reel>.mp4 and finishes it with
-- ad_reel_finish_blob. The browser gets a short-lived, single-file read link
-- only through the ad-reel-link function, after its live-session check and
-- ad_reel_link() (OWNER/EDITOR/VIEWER of that shop).
--
-- Also: a long reel runs up to ~2.5 hours, so the lost-worker sweep waits
-- 75 minutes + 12 s per second of reel; and lengths up to 15 minutes open.
begin;

alter table retail_private.ad_reels
  add column output_blob text
    check (output_blob is null or output_blob ~ '^[0-9a-f-]{36}/renders/[0-9a-f-]{36}[.]mp4$');

-- All lengths are live now that long reels have their own storage.
create or replace function retail_private.ad_reel_live_max_seconds()
returns integer
language sql
immutable
set search_path to ''
as $fn$ select 900 $fn$;
revoke all on function retail_private.ad_reel_live_max_seconds() from public, anon, authenticated, service_role;

create or replace function public.ad_reel_claim()
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  a public.media_assets;
  v_shop_name text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  for r in select * from retail_private.ad_reels
            where status = 'RUNNING'
              and claimed_at < now() - interval '75 minutes' - make_interval(secs => length_seconds * 12)
            for update loop
    perform retail_private.ad_reel_refund_open(r.shop_id, r.id);
    update retail_private.ad_reels
       set status = 'FAILED', finished_at = now(), error_code = 'WORKER_LOST', lease_token = null
     where id = r.id;
  end loop;
  select * into r from retail_private.ad_reels
   where status = 'QUEUED' order by created_at, id limit 1 for update skip locked;
  if not found then
    return jsonb_build_object('claimed', false, 'reason', 'EMPTY');
  end if;
  select * into a from public.media_assets
   where id = r.source_asset_id and shop_id = r.shop_id and source = 'UPLOAD'
     and mime_type in ('image/png','image/jpeg','image/webp');
  if not found or not exists (select 1 from public.shop_memberships m
                              where m.shop_id = r.shop_id and m.user_id = r.created_by
                                and m.active and m.role in ('OWNER','EDITOR')) then
    perform retail_private.ad_reel_refund_open(r.shop_id, r.id);
    update retail_private.ad_reels
       set status = 'FAILED', claimed_at = now(), finished_at = now(), error_code = 'NOT_ALLOWED'
     where id = r.id;
    return jsonb_build_object('claimed', false, 'reason', 'NOT_ALLOWED');
  end if;
  select s.name into v_shop_name from public.shops s where s.id = r.shop_id;
  update retail_private.ad_reels
     set status = 'RUNNING', step = 'SCRIPT', claimed_at = now(), lease_token = gen_random_uuid()
   where id = r.id
   returning * into r;
  return jsonb_build_object('claimed', true, 'request_id', r.id, 'shop_id', r.shop_id,
    'lease_token', r.lease_token, 'line', r.line, 'voice', r.voice,
    'shop_name', left(coalesce(v_shop_name, ''), 80),
    'source_object_path', a.object_path, 'source_mime_type', a.mime_type,
    'output_object_path', r.shop_id::text || '/renders/' || r.id::text || '.mp4');
end;
$fn$;


-- Worker: finish a long reel stored in Azure Blob. Same credit settlement
-- as ad_reel_finish; the path is fixed by the database, never by the caller.
create function public.ad_reel_finish_blob(p_request uuid, p_lease uuid, p_cost_inr numeric)
returns jsonb
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  r retail_private.ad_reels;
  op text;
begin
  if (select auth.role()) is distinct from 'service_role' then
    raise exception 'service role only' using errcode = '42501';
  end if;
  select * into r from retail_private.ad_reels where id = p_request for update;
  if not found or r.status <> 'RUNNING' or r.lease_token is distinct from p_lease or p_lease is null then
    raise exception 'request is not running under this lease' using errcode = '55000';
  end if;
  if r.length_seconds <= 60 then
    raise exception 'short reels are stored in the media bucket' using errcode = '22023';
  end if;
  if p_cost_inr is null or p_cost_inr < 0 or p_cost_inr > 500 then
    raise exception 'cost out of range' using errcode = '22023';
  end if;
  for op in select c.operation from retail_private.credit_reservations c
             where c.shop_id = r.shop_id and c.job_id = r.id and c.state = 'RESERVED'
               and c.operation in (select s.operation from retail_private.ad_reel_steps() s) loop
    perform retail_private.credit_finish(r.shop_id, op, r.id, true);
  end loop;
  update retail_private.ad_reels
     set status = 'SUCCEEDED', step = 'DONE', finished_at = now(),
         output_blob = r.shop_id::text || '/renders/' || r.id::text || '.mp4',
         cost_inr = p_cost_inr, lease_token = null, error_code = null
   where id = r.id;
  return jsonb_build_object('status', 'SUCCEEDED', 'stored', 'blob');
end;
$fn$;

-- Browser (through the ad-reel-link function, with the caller's own JWT):
-- the blob path of a finished long reel, only for a member of its shop.
create function public.ad_reel_link(p_shop uuid, p_reel uuid)
returns text
language plpgsql
stable
security definer
set search_path to ''
as $fn$
declare
  v_blob text;
begin
  if (select auth.uid()) is null or p_shop is null or p_reel is null
     or not retail_private.has_role(p_shop, array['OWNER','EDITOR','VIEWER']) then
    raise exception 'ad reel not allowed' using errcode = '42501';
  end if;
  select r.output_blob into v_blob from retail_private.ad_reels r
   where r.id = p_reel and r.shop_id = p_shop and r.status = 'SUCCEEDED' and r.output_blob is not null;
  if v_blob is null then
    raise exception 'ad reel not found' using errcode = 'P0002';
  end if;
  return v_blob;
end;
$fn$;

revoke all on function public.ad_reel_finish_blob(uuid,uuid,numeric) from public, anon, authenticated;
revoke all on function public.ad_reel_link(uuid,uuid) from public, anon;
grant execute on function public.ad_reel_finish_blob(uuid,uuid,numeric) to service_role;
grant execute on function public.ad_reel_link(uuid,uuid) to authenticated;

commit;
