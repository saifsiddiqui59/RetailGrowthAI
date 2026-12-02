-- Candidate: Feature7 "Auto-edit this video" requests.
-- A retailer uploads a private MP4 (existing F7 uploads/ insert policy) and asks
-- for an automatic edit review. The F4 CPU worker claims the request, verifies
-- the bytes, transcribes them with the pinned CPU faster-whisper model and
-- stages a normal PENDING F7 review for the same retailer. Nothing here renders,
-- charges credits, approves or signs a URL. Additive only.
begin;
create table retail_private.feature7_auto_edit_requests (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null,
  campaign_id uuid not null,
  actor_id uuid not null references auth.users(id),
  object_path text not null unique,
  state text not null default 'QUEUED' check (state in ('QUEUED','RUNNING','STAGED','FAILED')),
  attempt_token uuid,
  attempts integer not null default 0 check (attempts between 0 and 3),
  claimed_at timestamptz,
  review_id uuid references public.feature7_private_reviews(id),
  failure text check (failure is null or failure ~ '^[a-z_]{1,40}$'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (shop_id,campaign_id) references public.campaigns(shop_id,id),
  check (object_path ~ ('^'||shop_id::text||'/uploads/[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}[.]mp4$')),
  check ((state='STAGED') = (review_id is not null)),
  check (state<>'FAILED' or failure is not null)
);
create index feature7_auto_edit_pending_idx on retail_private.feature7_auto_edit_requests(state,created_at);
create index feature7_auto_edit_shop_idx on retail_private.feature7_auto_edit_requests(shop_id,created_at desc);
alter table retail_private.feature7_auto_edit_requests enable row level security;
revoke all on retail_private.feature7_auto_edit_requests from public,anon,authenticated,service_role;

-- Retailer request: own fresh upload, current OWNER/EDITOR, campaign with an
-- approved F4 plan (the render needs its approved script), bounded per shop.
create function public.feature7_request_auto_edit(p_shop uuid,p_campaign uuid,p_path text)
returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare actor uuid:=(select auth.uid()); obj storage.objects%rowtype; req uuid;
begin
  if (select auth.jwt())->>'role' is distinct from 'authenticated'
     or coalesce((select auth.jwt())->>'is_anonymous','false')='true'
     or actor is null or p_shop is null or p_campaign is null or p_path is null
     or p_path !~ ('^'||p_shop::text||'/uploads/[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}[.]mp4$')
  then return null; end if;
  perform 1 from public.shop_memberships m where m.shop_id=p_shop and m.user_id=actor
    and m.active and m.role in ('OWNER','EDITOR') for share;
  if not found then return null; end if;
  perform 1 from public.campaigns c where c.shop_id=p_shop and c.id=p_campaign
    and c.status in ('DRAFT','READY') for share;
  if not found then return jsonb_build_object('error','campaign_unavailable'); end if;
  perform 1 from public.feature4_creative_plans p where p.shop_id=p_shop and p.campaign_id=p_campaign
    and p.state='APPROVED' and p.revoked_at is null;
  if not found then return jsonb_build_object('error','approve_video_plan_first'); end if;
  select * into obj from storage.objects o where o.bucket_id='retailgrowth-media'
    and o.name=p_path and o.owner_id=actor::text for share;
  if not found or obj.metadata->>'mimetype' is distinct from 'video/mp4'
     or coalesce(obj.metadata->>'size','') !~ '^[0-9]{1,10}$'
     or (obj.metadata->>'size')::bigint not between 100 and 26214400
  then return jsonb_build_object('error','video_not_uploaded'); end if;
  if exists(select 1 from public.media_assets a where a.storage_bucket='retailgrowth-media' and a.object_path=p_path)
     or exists(select 1 from retail_private.feature7_auto_edit_requests r where r.object_path=p_path)
  then return jsonb_build_object('error','video_already_used'); end if;
  -- Cost guard: at most 10 auto-edits per shop per day, 2 running at once.
  perform pg_advisory_xact_lock(hashtextextended('feature7_auto_edit:'||p_shop::text,0));
  if (select count(*) from retail_private.feature7_auto_edit_requests r
      where r.shop_id=p_shop and r.created_at>now()-interval '24 hours')>=10
     or (select count(*) from retail_private.feature7_auto_edit_requests r
      where r.shop_id=p_shop and r.state in ('QUEUED','RUNNING'))>=2
  then return jsonb_build_object('error','daily_limit_reached'); end if;
  insert into retail_private.feature7_auto_edit_requests(shop_id,campaign_id,actor_id,object_path)
    values(p_shop,p_campaign,actor,p_path) returning id into req;
  return jsonb_build_object('request_id',req,'state','QUEUED');
end $$;
revoke all on function public.feature7_request_auto_edit(uuid,uuid,text) from public,anon,authenticated,service_role;
grant execute on function public.feature7_request_auto_edit(uuid,uuid,text) to authenticated;

-- Retailer status: own requests in a shop they still belong to.
create function public.feature7_my_auto_edits(p_shop uuid)
returns jsonb language sql stable security definer set search_path='' as $$
  select coalesce(jsonb_agg(jsonb_build_object('request_id',r.id,'campaign_id',r.campaign_id,
      'state',r.state,'failure',r.failure,'review_id',r.review_id,'created_at',r.created_at)
      order by r.created_at desc),'[]'::jsonb)
  from (select * from retail_private.feature7_auto_edit_requests r
        where r.shop_id=p_shop and r.actor_id=(select auth.uid())
          and (select auth.jwt())->>'role'='authenticated'
          and coalesce((select auth.jwt())->>'is_anonymous','false')<>'true'
          and exists(select 1 from public.shop_memberships m where m.shop_id=p_shop
                     and m.user_id=(select auth.uid()) and m.active)
        order by r.created_at desc limit 20) r
$$;
revoke all on function public.feature7_my_auto_edits(uuid) from public,anon,authenticated,service_role;
grant execute on function public.feature7_my_auto_edits(uuid) to authenticated;

-- Worker side (service role only). A RUNNING claim older than 30 minutes is
-- reclaimable; the third failed attempt settles FAILED.
create function public.feature7_auto_edit_pending(p_limit integer)
returns jsonb language plpgsql volatile security definer set search_path='' as $$
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role' or p_limit is null
     or p_limit not between 1 and 50 then return null; end if;
  update retail_private.feature7_auto_edit_requests set state='FAILED',failure='attempts_exhausted',
    attempt_token=null,updated_at=now()
    where state='RUNNING' and attempts>=3 and claimed_at<now()-interval '30 minutes';
  return (select coalesce(jsonb_agg(jsonb_build_object('shop_id',r.shop_id,'request_id',r.id)),'[]'::jsonb)
    from (select shop_id,id from retail_private.feature7_auto_edit_requests
          where state='QUEUED' or (state='RUNNING' and claimed_at<now()-interval '30 minutes')
          order by created_at limit p_limit) r);
end $$;
revoke all on function public.feature7_auto_edit_pending(integer) from public,anon,authenticated,service_role;
grant execute on function public.feature7_auto_edit_pending(integer) to service_role;

create function public.feature7_auto_edit_claim(p_shop uuid,p_request uuid)
returns jsonb language plpgsql volatile security definer set search_path='' as $$
declare r retail_private.feature7_auto_edit_requests%rowtype; token uuid:=gen_random_uuid();
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role' or p_shop is null or p_request is null
  then return null; end if;
  update retail_private.feature7_auto_edit_requests set state='RUNNING',attempt_token=token,
    attempts=attempts+1,claimed_at=now(),updated_at=now()
    where id=p_request and shop_id=p_shop and attempts<3
      and (state='QUEUED' or (state='RUNNING' and claimed_at<now()-interval '30 minutes'))
    returning * into r;
  if not found then return null; end if;
  perform 1 from public.shop_memberships m where m.shop_id=r.shop_id and m.user_id=r.actor_id
    and m.active and m.role in ('OWNER','EDITOR');
  if not found then
    update retail_private.feature7_auto_edit_requests set state='FAILED',failure='membership_revoked',
      attempt_token=null,updated_at=now() where id=r.id;
    return null;
  end if;
  return jsonb_build_object('request_id',r.id,'shop_id',r.shop_id,'campaign_id',r.campaign_id,
    'actor_id',r.actor_id,'object_path',r.object_path,'attempt_token',token,'attempt',r.attempts);
end $$;
revoke all on function public.feature7_auto_edit_claim(uuid,uuid) from public,anon,authenticated,service_role;
grant execute on function public.feature7_auto_edit_claim(uuid,uuid) to service_role;

-- Link the staged review. Producer reviews are created asynchronously, so the
-- retailer gets 24 hours (not the interactive 10 minutes) to decide and render.
create function public.feature7_auto_edit_finish(p_shop uuid,p_request uuid,p_token uuid,p_review uuid)
returns boolean language plpgsql volatile security definer set search_path='' as $$
declare r retail_private.feature7_auto_edit_requests%rowtype;
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role'
     or p_shop is null or p_request is null or p_token is null or p_review is null then return false; end if;
  select * into r from retail_private.feature7_auto_edit_requests
    where id=p_request and shop_id=p_shop and state='RUNNING' and attempt_token=p_token for update;
  if not found then return false; end if;
  update public.feature7_private_reviews v set expires_at=now()+interval '24 hours'
    where v.id=p_review and v.shop_id=r.shop_id and v.campaign_id=r.campaign_id
      and v.reviewer_id=r.actor_id and v.state='PENDING' and v.revision=0 and v.expires_at>now();
  if not found then return false; end if;
  update retail_private.feature7_auto_edit_requests set state='STAGED',review_id=p_review,
    attempt_token=null,updated_at=now() where id=r.id;
  return true;
end $$;
revoke all on function public.feature7_auto_edit_finish(uuid,uuid,uuid,uuid) from public,anon,authenticated,service_role;
grant execute on function public.feature7_auto_edit_finish(uuid,uuid,uuid,uuid) to service_role;

create function public.feature7_auto_edit_fail(p_shop uuid,p_request uuid,p_token uuid,p_reason text)
returns boolean language plpgsql volatile security definer set search_path='' as $$
begin
  if (select auth.jwt())->>'role' is distinct from 'service_role'
     or p_shop is null or p_request is null or p_token is null
     or p_reason is null or p_reason !~ '^[a-z_]{1,40}$' then return false; end if;
  update retail_private.feature7_auto_edit_requests set state='FAILED',failure=p_reason,
    attempt_token=null,updated_at=now()
    where id=p_request and shop_id=p_shop and state='RUNNING' and attempt_token=p_token;
  return found;
end $$;
revoke all on function public.feature7_auto_edit_fail(uuid,uuid,uuid,text) from public,anon,authenticated,service_role;
grant execute on function public.feature7_auto_edit_fail(uuid,uuid,uuid,text) to service_role;
commit;
