-- DEV candidate extension. Apply only AFTER the original F7 candidate, atomically
-- under a separately reviewed release. No automatic approval or deployment.
begin;
create table retail_private.feature7_upload_rights (
  object_id uuid primary key,
  shop_id uuid not null references public.shops(id),
  actor_id uuid not null references auth.users(id),
  object_path text not null,
  object_updated_at timestamptz not null,
  source_sha256 text not null check(source_sha256 ~ '^[0-9a-f]{64}$'),
  rights_evidence_sha256 text not null check(rights_evidence_sha256 ~ '^[0-9a-f]{64}$'),
  rights_revision bigint not null check(rights_revision between 1 and 9007199254740991),
  attribution text not null check(length(trim(attribution)) between 10 and 500),
  expires_at timestamptz not null,
  revoked_at timestamptz
);
alter table retail_private.feature7_upload_rights enable row level security;
-- Neither the registration worker nor a retailer may issue its own approval.
-- An authorized separate rights reviewer must provision audited rows.
revoke all on retail_private.feature7_upload_rights from public,anon,authenticated,service_role;

create function retail_private.feature7_read_upload_rights_internal(
 p_shop uuid,p_actor uuid,p_path text,p_object uuid,p_updated timestamptz
) returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare a retail_private.feature7_upload_rights%rowtype; member_role text;
begin
 if (select auth.jwt())->>'role' is distinct from 'service_role' then return null; end if;
 select m.role into member_role from public.shop_memberships m where m.shop_id=p_shop
 and m.user_id=p_actor and m.active and m.role in ('OWNER','EDITOR') for share;
 if not found then return null; end if;
 perform 1 from storage.objects o where o.id=p_object and o.bucket_id='retailgrowth-media'
 and o.name=p_path and o.owner_id=p_actor::text and o.updated_at=p_updated for share;
 if not found then return null; end if;
 select * into a from retail_private.feature7_upload_rights x
 where x.object_id=p_object and x.shop_id=p_shop and x.actor_id=p_actor
 and x.object_path=p_path and x.object_updated_at=p_updated
 and x.revoked_at is null and x.expires_at>now() for share;
 if not found then return null; end if;
 return jsonb_build_object('shop_id',a.shop_id,'actor_id',a.actor_id,'object_path',a.object_path,
 'object_id',a.object_id,'object_updated_at',a.object_updated_at,'active_membership',true,
 'role',member_role,'rights_status','APPROVED','source_sha256',a.source_sha256,
 'rights_evidence_sha256',a.rights_evidence_sha256,'rights_revision',a.rights_revision,
 'attribution',trim(a.attribution));
end $$;
revoke all on function retail_private.feature7_read_upload_rights_internal(uuid,uuid,text,uuid,timestamptz) from public,anon,authenticated,service_role;
grant execute on function retail_private.feature7_read_upload_rights_internal(uuid,uuid,text,uuid,timestamptz) to service_role;
create function public.feature7_read_upload_rights(p_shop uuid,p_actor uuid,p_path text,p_object uuid,p_updated timestamptz)
returns jsonb language sql volatile security invoker set search_path='' as $$
 select retail_private.feature7_read_upload_rights_internal($1,$2,$3,$4,$5)
$$;
revoke all on function public.feature7_read_upload_rights(uuid,uuid,text,uuid,timestamptz) from public,anon,authenticated,service_role;
grant execute on function public.feature7_read_upload_rights(uuid,uuid,text,uuid,timestamptz) to service_role;

create or replace function retail_private.feature7_register_video_internal(
  p_shop uuid,p_actor uuid,p_path text,p_sha text,p_rights_sha text,
  p_bytes bigint,p_duration integer,p_attribution text,
  p_expected_object_id uuid,p_expected_object_updated_at timestamptz
) returns uuid language plpgsql volatile security definer set search_path='' as $$
declare obj storage.objects%rowtype; asset uuid; a retail_private.feature7_upload_rights%rowtype;
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role'
     or p_shop is null or p_actor is null or p_sha is null or p_sha !~ '^[0-9a-f]{64}$'
     or p_rights_sha is null or p_rights_sha !~ '^[0-9a-f]{64}$'
     or p_bytes is null or p_bytes not between 100 and 26214400
     or p_duration is null or p_duration not between 500 and 600000
     or p_expected_object_id is null or p_expected_object_updated_at is null
     or p_attribution is null or length(trim(p_attribution)) not between 10 and 500
     or p_path is null or p_path !~ ('^'||p_shop::text||'/uploads/[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}[.]mp4$')
  then return null; end if;
  perform 1 from public.shop_memberships m where m.shop_id=p_shop and m.user_id=p_actor
    and m.active and m.role in ('OWNER','EDITOR') for share;
  if not found then return null; end if;
  select * into obj from storage.objects o where o.bucket_id='retailgrowth-media'
    and o.name=p_path and o.owner_id=p_actor::text for share;
  if not found or obj.id is distinct from p_expected_object_id
     or obj.updated_at is distinct from p_expected_object_updated_at
     or obj.metadata->>'mimetype' is distinct from 'video/mp4'
     or coalesce(obj.metadata->>'size','') !~ '^[0-9]{1,10}$'
  then return null; end if;
  if (obj.metadata->>'size')::bigint<>p_bytes then return null; end if;
  -- Lock the separately approved exact rights row in the SAME transaction.
  select * into a from retail_private.feature7_upload_rights x
    where x.object_id=obj.id and x.shop_id=p_shop and x.actor_id=p_actor
    and x.object_path=p_path and x.object_updated_at=obj.updated_at
    and x.source_sha256=p_sha and x.rights_evidence_sha256=p_rights_sha
    and trim(x.attribution)=trim(p_attribution) and x.revoked_at is null
    and x.expires_at>now() for share;
  if not found then return null; end if;
  -- Existing uniqueness and storage DELETE policy protect the registered object.
  insert into public.media_assets(shop_id,created_by,storage_bucket,object_path,mime_type,source,license_name,attribution)
    values(p_shop,p_actor,'retailgrowth-media',p_path,'video/mp4','UPLOAD','owned',trim(p_attribution))
    on conflict(storage_bucket,object_path) do nothing returning id into asset;
  if asset is null then return null; end if;
  insert into retail_private.feature7_video_sources(asset_id,shop_id,storage_object_id,object_updated_at,
      source_sha256,rights_evidence_sha256,rights_revision,source_bytes,duration_ms)
    values(asset,p_shop,obj.id,obj.updated_at,p_sha,p_rights_sha,a.rights_revision,p_bytes,p_duration);
  return asset;
end $$;

create or replace function retail_private.feature7_current_video_snapshot(p_shop uuid,p_ids uuid[])
returns jsonb language plpgsql volatile security invoker set search_path='' as $$
declare asset uuid; item record; snap jsonb:='[]'::jsonb;
begin
  if p_ids is null or cardinality(p_ids) not between 1 and 12
     or (select count(distinct v) from unnest(p_ids) v)<>cardinality(p_ids)
  then return null; end if;
  for asset in select v from unnest(p_ids) v order by v loop
    select s.source_sha256,s.rights_evidence_sha256,s.rights_revision,s.source_bytes,s.duration_ms,
      m.object_path,m.created_by,m.license_name,m.license_url,m.attribution,
      o.id object_id,o.updated_at object_updated_at
      into item from retail_private.feature7_video_sources s
      join public.media_assets m on m.shop_id=s.shop_id and m.id=s.asset_id
      join storage.objects o on o.id=s.storage_object_id and o.bucket_id=m.storage_bucket and o.name=m.object_path
      join retail_private.feature7_upload_rights a on a.object_id=s.storage_object_id
       and a.shop_id=s.shop_id and a.actor_id=m.created_by and a.object_path=m.object_path
       and a.object_updated_at=s.object_updated_at and a.source_sha256=s.source_sha256
       and a.rights_evidence_sha256=s.rights_evidence_sha256 and a.rights_revision=s.rights_revision
       and trim(a.attribution)=m.attribution and a.revoked_at is null and a.expires_at>now()
      where s.shop_id=p_shop and s.asset_id=asset and s.revoked_at is null
       and m.source='UPLOAD' and m.mime_type='video/mp4' and m.license_name='owned'
       and o.owner_id=m.created_by::text and o.updated_at=s.object_updated_at
       and o.metadata->>'mimetype'='video/mp4'
       and o.metadata->>'size'=s.source_bytes::text
      for share of s,m,o,a;
    if not found then return null; end if;
    snap:=snap||jsonb_build_array(to_jsonb(item)||jsonb_build_object('asset_id',asset));
  end loop;
  return snap;
end $$;

-- Recheck an exact approved decision immediately before any downstream use.
-- Caller supplies CURRENT server-computed canonical draft hash, not browser data.
-- This is a current rights snapshot only, not a job lease or render grant.
create function retail_private.feature7_current_approved_review_internal(
 p_shop uuid,p_campaign uuid,p_actor uuid,p_id uuid,p_draft text,p_candidate text
) returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare r public.feature7_private_reviews%rowtype; snap jsonb;
begin
 if (select auth.jwt())->>'role' is distinct from 'service_role' then return null; end if;
 select * into r from public.feature7_private_reviews v where v.id=p_id and v.shop_id=p_shop
 and v.campaign_id=p_campaign and v.reviewer_id=p_actor and v.canonical_draft_sha256=p_draft
 and v.candidate_sha256=p_candidate and v.state='APPROVED' and v.revision=1 for share;
 if not found then return null; end if;
 perform 1 from public.shop_memberships m where m.shop_id=p_shop and m.user_id=p_actor
 and m.active and m.role in ('OWNER','EDITOR') for share;
 if not found then return null; end if;
 perform 1 from public.campaigns c where c.shop_id=p_shop and c.id=p_campaign
 and c.status in ('DRAFT','READY') for share;
 if not found then return null; end if;
 snap:=retail_private.feature7_current_video_snapshot(p_shop,r.source_ids);
 if snap is null or snap is distinct from r.media_snapshot then return null; end if;
 return jsonb_build_object('review_id',r.id,'shop_id',r.shop_id,'campaign_id',r.campaign_id,
 'actor_id',r.reviewer_id,'canonical_draft_sha256',r.canonical_draft_sha256,
 'candidate_sha256',r.candidate_sha256,'revision',r.revision,'state',r.state,
 'media_snapshot',snap,'renderable',false);
end $$;
revoke all on function retail_private.feature7_current_approved_review_internal(uuid,uuid,uuid,uuid,text,text) from public,anon,authenticated,service_role;
grant execute on function retail_private.feature7_current_approved_review_internal(uuid,uuid,uuid,uuid,text,text) to service_role;
create function public.feature7_current_approved_review(p_shop uuid,p_campaign uuid,p_actor uuid,p_id uuid,p_draft text,p_candidate text)
returns jsonb language sql volatile security invoker set search_path='' as $$
 select retail_private.feature7_current_approved_review_internal($1,$2,$3,$4,$5,$6)
$$;
revoke all on function public.feature7_current_approved_review(uuid,uuid,uuid,uuid,text,text) from public,anon,authenticated,service_role;
grant execute on function public.feature7_current_approved_review(uuid,uuid,uuid,uuid,text,text) to service_role;

-- Signed reviewer preview authority: current membership, persisted review
-- revision, exact approved source snapshot and expiry. No caller-chosen path.
create function retail_private.feature7_review_source_internal(
 p_id uuid,p_asset uuid,p_revision integer,p_draft text,p_candidate text
) returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare actor uuid:=(select auth.uid()); r public.feature7_private_reviews%rowtype; snap jsonb; item jsonb;
begin
 if actor is null or (select auth.jwt())->>'role' is distinct from 'authenticated'
 or actor::text is distinct from (select auth.jwt())->>'sub'
 or coalesce((select auth.jwt())->>'is_anonymous','false')='true'
 or p_asset is null or p_revision is null or p_draft is null or p_candidate is null
 then return null; end if;
 select * into r from public.feature7_private_reviews v where v.id=p_id and v.reviewer_id=actor
 and v.revision=p_revision and v.canonical_draft_sha256=p_draft and v.candidate_sha256=p_candidate
 and (v.state='APPROVED' or (v.state='PENDING' and v.expires_at>now())) for share;
 if not found then return null; end if;
 perform 1 from public.shop_memberships m where m.shop_id=r.shop_id and m.user_id=actor
 and m.active and m.role in ('OWNER','EDITOR') for share;
 if not found then return null; end if;
 perform 1 from public.campaigns c where c.shop_id=r.shop_id and c.id=r.campaign_id
 and c.status in ('DRAFT','READY') for share;
 if not found then return null; end if;
 snap:=retail_private.feature7_current_video_snapshot(r.shop_id,r.source_ids);
 if snap is null or snap is distinct from r.media_snapshot then return null; end if;
 select v into item from jsonb_array_elements(snap) v where v->>'asset_id'=p_asset::text;
 if not found then return null; end if;
 return jsonb_build_object('review_id',r.id,'shop_id',r.shop_id,'campaign_id',r.campaign_id,
 'actor_id',actor,'asset_id',p_asset,'revision',r.revision,'canonical_draft_sha256',r.canonical_draft_sha256,
 'candidate_sha256',r.candidate_sha256,'object_path',item->>'object_path',
 'source_sha256',item->>'source_sha256','source_bytes',item->'source_bytes',
 'rights_revision',item->'rights_revision','object_id',item->>'object_id',
 'object_updated_at',item->>'object_updated_at');
end $$;
revoke all on function retail_private.feature7_review_source_internal(uuid,uuid,integer,text,text) from public,anon,authenticated,service_role;
grant execute on function retail_private.feature7_review_source_internal(uuid,uuid,integer,text,text) to authenticated;
create function public.feature7_review_source(p_id uuid,p_asset uuid,p_revision integer,p_draft text,p_candidate text)
returns jsonb language sql volatile security invoker set search_path='' as $$
 select retail_private.feature7_review_source_internal($1,$2,$3,$4,$5)
$$;
revoke all on function public.feature7_review_source(uuid,uuid,integer,text,text) from public,anon,authenticated,service_role;
grant execute on function public.feature7_review_source(uuid,uuid,integer,text,text) to authenticated;

commit;
