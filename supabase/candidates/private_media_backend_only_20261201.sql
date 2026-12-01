-- Private media: no direct browser reads of REGISTERED objects.
-- Supabase Smart CDN caches the per-JWT Storage authorization decision, so a
-- member removed from a shop could keep reading /object/authenticated bytes
-- (or user-JWT signed links) for ~60 s (Y1 run 46637771988). Registered media
-- is now served only by the private-media Edge Function and by backend links
-- signed with the server key after a fresh JWT/RLS check.
-- OWNER/EDITOR keep SELECT on UNREGISTERED objects in their own shop only, so
-- the existing orphan-upload cleanup (retailgrowth_media_delete) still works.
-- Apply ONLY after the backend server-key signer is live in DEV.
begin;
drop policy if exists retailgrowth_media_read on storage.objects;
create policy retailgrowth_media_orphan_read on storage.objects
  for select to authenticated
  using (
    bucket_id = 'retailgrowth-media'
    and retail_private.has_role(retail_private.media_path_shop(name), array['OWNER','EDITOR'])
    and not exists (
      select 1 from public.media_assets a
      where a.storage_bucket = 'retailgrowth-media' and a.object_path = objects.name)
  );
commit;
