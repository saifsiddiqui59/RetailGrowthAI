-- Long video "Look" (owner 2026-12-29): a finished cartoon story script can be
-- drawn as the 2D cartoon (as before) or as the 3D cartoon. The choice is saved
-- with the video just before it is approved; the CPU worker reads it from the
-- options it already receives. Test shop A only until the owner widens it.
begin;
create function public.long_video_looks(p_shop uuid)
returns jsonb
language plpgsql
stable
security definer
set search_path to ''
as $fn$
begin
  if (select auth.uid()) is null or not retail_private.has_role(p_shop, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  return case when p_shop = '88ae93a2-96b8-5165-afda-cd05cfe52add'::uuid
              then '["3d","2d"]'::jsonb else '["2d"]'::jsonb end;
end;
$fn$;
revoke all on function public.long_video_looks(uuid) from public, anon, authenticated, service_role;
grant execute on function public.long_video_looks(uuid) to authenticated;

create function public.long_video_set_look(p_video uuid, p_look text)
returns text
language plpgsql
volatile
security definer
set search_path to ''
as $fn$
declare
  v retail_private.long_videos;
begin
  if (select auth.uid()) is null then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  select * into v from retail_private.long_videos where id = p_video for update;
  if not found or v.discarded_at is not null
     or not retail_private.has_role(v.shop_id, array['OWNER','EDITOR']) then
    raise exception 'long video not allowed' using errcode = '42501';
  end if;
  if p_look is null or not public.long_video_looks(v.shop_id) ? p_look then
    raise exception 'this look is not available' using errcode = '22023';
  end if;
  if v.status <> 'READY' or coalesce(v.script->>'kind', '') <> 'story' then
    raise exception 'the look can be chosen only for a finished story script' using errcode = '55000';
  end if;
  update retail_private.long_videos
     set options = options || jsonb_build_object('look', p_look), updated_at = now()
   where id = v.id;
  return p_look;
end;
$fn$;
revoke all on function public.long_video_set_look(uuid, text) from public, anon, authenticated, service_role;
grant execute on function public.long_video_set_look(uuid, text) to authenticated;
commit;
