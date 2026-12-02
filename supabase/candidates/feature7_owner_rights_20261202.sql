-- Candidate: Feature7 "I own this video" owner-rights record for auto-edit.
-- The retailer ticks "I own this video and may use it for my business." when
-- uploading. The new request RPC stores that declaration, bound to the exact
-- uploaded object generation, beside the auto-edit request. The worker later
-- turns the declaration into the retail_private.feature7_upload_rights row that
-- feature7_register_video_internal requires, binding the bytes hash it
-- verified. Without a declaration no rights row can ever be created, and the
-- old request RPC (no declaration) is closed to browsers. Additive only.
begin;
create table retail_private.feature7_owner_rights_declarations (
  request_id uuid primary key references retail_private.feature7_auto_edit_requests(id),
  shop_id uuid not null,
  actor_id uuid not null references auth.users(id),
  object_path text not null unique,
  object_id uuid not null unique,
  object_updated_at timestamptz not null,
  statement text not null check (statement = 'I own this video and may use it for my business.'),
  declared_at timestamptz not null default now()
);
alter table retail_private.feature7_owner_rights_declarations enable row level security;
revoke all on retail_private.feature7_owner_rights_declarations from public,anon,authenticated,service_role;

-- Retailer request with the ownership declaration. All request checks
-- (membership, approved plan, exact upload, limits) stay in the reviewed
-- feature7_request_auto_edit; this adds the mandatory declaration.
create function public.feature7_request_owned_auto_edit(p_shop uuid,p_campaign uuid,p_path text,p_owner_confirmed boolean)
returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare actor uuid:=(select auth.uid()); res jsonb; obj storage.objects%rowtype;
begin
  if (select auth.jwt())->>'role' is distinct from 'authenticated'
     or coalesce((select auth.jwt())->>'is_anonymous','false')='true'
     or actor is null then return null; end if;
  if p_owner_confirmed is distinct from true then
    return jsonb_build_object('error','confirm_video_ownership');
  end if;
  res:=public.feature7_request_auto_edit(p_shop,p_campaign,p_path);
  if res is null or res->>'request_id' is null then return res; end if;
  select * into obj from storage.objects o where o.bucket_id='retailgrowth-media'
    and o.name=p_path and o.owner_id=actor::text for share;
  if not found then raise exception 'F7 upload vanished during request'; end if;
  insert into retail_private.feature7_owner_rights_declarations(request_id,shop_id,actor_id,
      object_path,object_id,object_updated_at,statement)
    values((res->>'request_id')::uuid,p_shop,actor,p_path,obj.id,obj.updated_at,
      'I own this video and may use it for my business.');
  return res;
end $$;
revoke all on function public.feature7_request_owned_auto_edit(uuid,uuid,text,boolean) from public,anon,authenticated,service_role;
grant execute on function public.feature7_request_owned_auto_edit(uuid,uuid,text,boolean) to authenticated;
-- Every new browser request must carry the declaration.
revoke execute on function public.feature7_request_auto_edit(uuid,uuid,text) from authenticated;

-- Worker (service role): after downloading and hashing the exact declared
-- upload, record the owner-rights row the registration requires. Only for
-- the current RUNNING attempt, an active OWNER/EDITOR, and the unchanged
-- object the retailer declared. Idempotent for a retried attempt.
create function public.feature7_auto_edit_provision_rights(p_shop uuid,p_request uuid,p_token uuid,p_sha text,p_rights_sha text)
returns boolean language plpgsql volatile security definer set search_path='' as $$
declare r retail_private.feature7_auto_edit_requests%rowtype;
  d retail_private.feature7_owner_rights_declarations%rowtype; obj storage.objects%rowtype;
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role'
     or p_shop is null or p_request is null or p_token is null
     or p_sha is null or p_sha !~ '^[0-9a-f]{64}$'
     or p_rights_sha is null or p_rights_sha !~ '^[0-9a-f]{64}$' then return false; end if;
  select * into r from retail_private.feature7_auto_edit_requests x
    where x.id=p_request and x.shop_id=p_shop and x.state='RUNNING' and x.attempt_token=p_token for share;
  if not found then return false; end if;
  select * into d from retail_private.feature7_owner_rights_declarations x
    where x.request_id=r.id and x.shop_id=r.shop_id and x.actor_id=r.actor_id
      and x.object_path=r.object_path for share;
  if not found then return false; end if;
  perform 1 from public.shop_memberships m where m.shop_id=r.shop_id and m.user_id=r.actor_id
    and m.active and m.role in ('OWNER','EDITOR') for share;
  if not found then return false; end if;
  select * into obj from storage.objects o where o.bucket_id='retailgrowth-media'
    and o.name=r.object_path and o.owner_id=r.actor_id::text for share;
  if not found or obj.id is distinct from d.object_id
     or obj.updated_at is distinct from d.object_updated_at then return false; end if;
  insert into retail_private.feature7_upload_rights(object_id,shop_id,actor_id,object_path,
      object_updated_at,source_sha256,rights_evidence_sha256,rights_revision,attribution,expires_at)
    values(obj.id,r.shop_id,r.actor_id,r.object_path,obj.updated_at,p_sha,p_rights_sha,1,
      'Retailer-declared ownership of this private upload',now()+interval '365 days')
    on conflict (object_id) do nothing;
  return exists(select 1 from retail_private.feature7_upload_rights a where a.object_id=obj.id
    and a.shop_id=r.shop_id and a.actor_id=r.actor_id and a.object_path=r.object_path
    and a.object_updated_at=obj.updated_at and a.source_sha256=p_sha
    and a.rights_evidence_sha256=p_rights_sha and a.revoked_at is null and a.expires_at>now());
end $$;
revoke all on function public.feature7_auto_edit_provision_rights(uuid,uuid,uuid,text,text) from public,anon,authenticated,service_role;
grant execute on function public.feature7_auto_edit_provision_rights(uuid,uuid,uuid,text,text) to service_role;
commit;
