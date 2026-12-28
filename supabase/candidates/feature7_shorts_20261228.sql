-- Candidate: Feature7 "Shorts from my video" (OFF unless the worker flag is set).
-- While the F4 CPU worker runs an auto-edit request it may also render up to
-- three PRIVATE 9:16 preview Shorts from the same verified upload. Each preview
-- is uploaded at <shop>/renders/<short id>/<attempt token>.mp4, registered as a
-- GENERATED media asset of that shop (signed only by the private-media gateway)
-- and listed here. The retailer keeps or discards it. No credit, approval,
-- publishing or URL here. Additive only.
begin;
create table retail_private.feature7_shorts (
  id uuid primary key,
  shop_id uuid not null,
  request_id uuid not null references retail_private.feature7_auto_edit_requests(id),
  idx integer not null check (idx between 1 and 3),
  start_ms integer not null check (start_ms >= 0),
  end_ms integer not null check (end_ms > start_ms and end_ms - start_ms <= 60000),
  crop_mode text not null check (crop_mode in ('FACE_TRACK','CENTER','FIT')),
  captions_burned boolean not null,
  subtitles text not null check (length(subtitles) between 1 and 20000),
  asset_id uuid not null unique references public.media_assets(id),
  state text not null default 'PREVIEW' check (state in ('PREVIEW','KEPT','DISCARDED')),
  created_at timestamptz not null default now(),
  decided_at timestamptz,
  unique (request_id, idx)
);
create index feature7_shorts_shop_idx on retail_private.feature7_shorts(shop_id, created_at desc);
alter table retail_private.feature7_shorts enable row level security;
revoke all on retail_private.feature7_shorts from public, anon, authenticated, service_role;

-- Worker (service role): only while it holds the RUNNING attempt of that request,
-- only for an object it uploaded under that attempt token.
create function public.feature7_shorts_save(p_shop uuid, p_request uuid, p_token uuid, p_short uuid,
  p_index integer, p_start_ms integer, p_end_ms integer, p_crop text, p_burned boolean, p_subtitles text)
returns uuid language plpgsql volatile security definer set search_path to '' as $$
declare r retail_private.feature7_auto_edit_requests%rowtype; v_path text; v_asset uuid;
begin
  if (select auth.role()) is distinct from 'service_role'
     or p_shop is null or p_request is null or p_token is null or p_short is null
     or p_index is null or p_start_ms is null or p_end_ms is null or p_crop is null
     or p_burned is null or p_subtitles is null then return null; end if;
  select * into r from retail_private.feature7_auto_edit_requests
    where id = p_request and shop_id = p_shop and state = 'RUNNING' and attempt_token = p_token for update;
  if not found then return null; end if;
  v_path := p_shop::text || '/renders/' || p_short::text || '/' || p_token::text || '.mp4';
  perform 1 from storage.objects o where o.bucket_id = 'retailgrowth-media' and o.name = v_path
    and o.metadata->>'mimetype' = 'video/mp4';
  if not found then return null; end if;
  if exists(select 1 from retail_private.feature7_shorts s where s.request_id = p_request and s.idx = p_index)
  then return null; end if;
  insert into public.media_assets(shop_id, created_by, storage_bucket, object_path, mime_type, source,
                                  license_name, attribution)
  values (r.shop_id, r.actor_id, 'retailgrowth-media', v_path, 'video/mp4', 'GENERATED',
          'Made for this shop from its own uploaded video', 'Short: CPU highlight pick, framing and captions')
  returning id into v_asset;
  insert into retail_private.feature7_shorts(id, shop_id, request_id, idx, start_ms, end_ms, crop_mode,
                                             captions_burned, subtitles, asset_id)
  values (p_short, r.shop_id, r.id, p_index, p_start_ms, p_end_ms, p_crop, p_burned, p_subtitles, v_asset);
  return p_short;
end $$;
revoke all on function public.feature7_shorts_save(uuid, uuid, uuid, uuid, integer, integer, integer, text, boolean, text) from public, anon, authenticated, service_role;
grant execute on function public.feature7_shorts_save(uuid, uuid, uuid, uuid, integer, integer, integer, text, boolean, text) to service_role;

-- Retailer: own requests only, current active member. Discarded previews hide their asset id.
create function public.feature7_my_shorts(p_shop uuid)
returns jsonb language sql stable security definer set search_path to '' as $$
  select coalesce(jsonb_agg(jsonb_build_object('short_id', s.id, 'request_id', s.request_id, 'index', s.idx,
      'start_ms', s.start_ms, 'end_ms', s.end_ms, 'crop_mode', s.crop_mode,
      'captions_burned', s.captions_burned, 'state', s.state,
      'asset_id', case when s.state = 'DISCARDED' then null else s.asset_id end,
      'subtitles', case when s.state = 'DISCARDED' then null else s.subtitles end)
      order by s.created_at desc, s.idx), '[]'::jsonb)
  from (select s.* from retail_private.feature7_shorts s
        join retail_private.feature7_auto_edit_requests r on r.id = s.request_id
        where s.shop_id = p_shop and r.actor_id = (select auth.uid())
          and (select auth.role()) = 'authenticated'
          and coalesce((select auth.jwt())->>'is_anonymous', 'false') <> 'true'
          and exists(select 1 from public.shop_memberships m where m.shop_id = p_shop
                     and m.user_id = (select auth.uid()) and m.active)
        order by s.created_at desc limit 30) s
$$;
revoke all on function public.feature7_my_shorts(uuid) from public, anon, authenticated, service_role;
grant execute on function public.feature7_my_shorts(uuid) to authenticated;

create function public.feature7_shorts_decide(p_shop uuid, p_short uuid, p_keep boolean)
returns boolean language plpgsql volatile security definer set search_path to '' as $$
begin
  if (select auth.role()) is distinct from 'authenticated'
     or coalesce((select auth.jwt())->>'is_anonymous', 'false') = 'true'
     or p_shop is null or p_short is null or p_keep is null then return false; end if;
  update retail_private.feature7_shorts s set state = case when p_keep then 'KEPT' else 'DISCARDED' end,
         decided_at = now()
   where s.id = p_short and s.shop_id = p_shop and s.state = 'PREVIEW'
     and exists(select 1 from retail_private.feature7_auto_edit_requests r
                where r.id = s.request_id and r.actor_id = (select auth.uid()))
     and exists(select 1 from public.shop_memberships m where m.shop_id = p_shop
                and m.user_id = (select auth.uid()) and m.active);
  return found;
end $$;
revoke all on function public.feature7_shorts_decide(uuid, uuid, boolean) from public, anon, authenticated, service_role;
grant execute on function public.feature7_shorts_decide(uuid, uuid, boolean) to authenticated;
commit;
