-- Source-only companion to feature57_credit_coordinator and
-- feature5_native_intents candidates. Not a deployed migration.
-- Retailer-facing READ of premium motion job status. The caller's identity is
-- the verified Supabase JWT (auth.uid()); no service role, no write, no
-- provider call. Internal identifiers (actor, approval, binding hash, attempt
-- token, lease, credit receipt, evidence, object path, media hash) are never
-- returned. Any active member of the shop may read; revoked or foreign users
-- are denied.
begin;
create function public.feature5_motion_jobs(p_shop uuid,p_limit integer default 20)
returns jsonb language plpgsql stable security definer set search_path='' as $$
declare actor uuid:=(select auth.uid());
begin
 if actor is null then raise exception 'Authentication required' using errcode='42501'; end if;
 if p_shop is null or p_limit is null or p_limit<1 or p_limit>50 then
  raise exception 'Invalid motion status request' using errcode='22023'; end if;
 if not exists(select 1 from public.shop_memberships m
   where m.shop_id=p_shop and m.user_id=actor and m.active) then
  raise exception 'Motion status denied' using errcode='42501'; end if;
 return coalesce((
  select jsonb_agg(jsonb_build_object(
    'job_id',x.id,
    'campaign_id',x.campaign_id,
    'status',x.status,
    'created_at',x.created_at,
    'output_ready',x.ready,
    'output_asset_id',case when x.ready then x.output_asset_id end)
   order by x.created_at desc,x.id)
  from (
   select j.id,j.campaign_id,j.status,j.created_at,i.output_asset_id,
    (j.status='SUCCEEDED' and i.phase='SETTLED' and i.output_asset_id is not null) as ready
   from retail_private.feature57_jobs j
   left join retail_private.feature5_native_intents i on i.job_id=j.id and i.shop_id=j.shop_id
   where j.shop_id=p_shop and j.operation='premium_motion_second'
   order by j.created_at desc,j.id
   limit p_limit) x),'[]'::jsonb);
end $$;
revoke all on function public.feature5_motion_jobs(uuid,integer) from public,anon,authenticated,service_role;
grant execute on function public.feature5_motion_jobs(uuid,integer) to authenticated;
commit;
