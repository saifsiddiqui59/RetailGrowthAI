-- Source-only durable F5/F7 coordinator. No HTTP registration, provider calls,
-- queue consumer, or hosted deployment. Depends on feature1 credit candidate.
begin;
-- Trusted feature admission owns the approval and budget evidence. Do not
-- grant writes or expose a browser approval issuer. The distinct release
-- switch defaults OFF, including for shops with existing credits enabled.
create table retail_private.feature57_controls (
 shop_id uuid primary key references public.shop_subscriptions(shop_id),
 enabled boolean not null default false
);
create table retail_private.feature57_jobs (
 id uuid primary key,
 shop_id uuid not null references public.shops(id),
 campaign_id uuid not null,
 actor_id uuid not null references auth.users(id),
 operation text not null check(operation in ('premium_motion_second','intelligent_edit')),
 approval_id uuid not null,
 binding_sha256 text not null check(binding_sha256 ~ '^[a-f0-9]{64}$'),
 credit_receipt uuid not null unique references retail_private.credit_reservations(reservation_id),
 status text not null default 'QUEUED' check(status in ('QUEUED','RUNNING','UNKNOWN','SUCCEEDED','FAILED','CANCELED')),
 attempt_token uuid,
 lease_until timestamptz,
 attempts integer not null default 0 check(attempts between 0 and 3),
 terminal_evidence text check(terminal_evidence ~ '^[a-f0-9]{64}$'),
 created_at timestamptz not null default now(),
 unique(shop_id,operation,approval_id),
 foreign key(shop_id,campaign_id) references public.campaigns(shop_id,id),
 check((status='RUNNING')=(attempt_token is not null and lease_until is not null)),
 check((status in ('SUCCEEDED','FAILED','CANCELED'))=(terminal_evidence is not null))
);
alter table retail_private.feature57_controls enable row level security;
alter table retail_private.feature57_jobs enable row level security;
revoke all on retail_private.feature57_controls,retail_private.feature57_jobs from public,anon,authenticated,service_role;
create index feature57_jobs_ready on retail_private.feature57_jobs(shop_id,status,created_at);

-- Durable attempt history keeps the exact last attempt identity after UNKNOWN.
-- It is not an external provider receipt and cannot prove a result by itself.
create table retail_private.feature57_attempt_history (
 job_id uuid not null references retail_private.feature57_jobs(id),
 attempt_token uuid not null,
 attempt_no integer not null check(attempt_no between 1 and 3),
 lease_until timestamptz not null,
 ended_at timestamptz,
 outcome text check(outcome in ('RETRYABLE','UNKNOWN','SUCCEEDED','FAILED')),
 evidence_sha256 text check(evidence_sha256 ~ '^[a-f0-9]{64}$'),
 resolution text check(resolution in ('SUCCEEDED','FAILED')),
 resolution_evidence text check(resolution_evidence ~ '^[a-f0-9]{64}$'),
 resolved_at timestamptz,
 primary key(job_id,attempt_token),
 unique(job_id,attempt_no),
 check((ended_at is null)=(outcome is null)),
 check((resolution is null)=(resolution_evidence is null) and (resolution is null)=(resolved_at is null)),
 check(resolution is null or outcome='UNKNOWN')
);
alter table retail_private.feature57_attempt_history enable row level security;
revoke all on retail_private.feature57_attempt_history from public,anon,authenticated,service_role;
create function retail_private.feature57_attempt_audit()
returns trigger language plpgsql security definer set search_path='' as $audit$
begin
 if new.status='RUNNING' and old.status<>'RUNNING' then
  insert into retail_private.feature57_attempt_history(job_id,attempt_token,attempt_no,lease_until)
  values(new.id,new.attempt_token,new.attempts,new.lease_until);
 elsif old.status='RUNNING' and new.status<>'RUNNING' then
  update retail_private.feature57_attempt_history set ended_at=clock_timestamp(),
   outcome=case when new.status='QUEUED' then 'RETRYABLE' else new.status end,
   evidence_sha256=coalesce(new.terminal_evidence,evidence_sha256)
   where job_id=old.id and attempt_token=old.attempt_token and ended_at is null;
  if not found then raise exception 'Attempt audit missing'; end if;
 end if;
 return new;
end $audit$;
revoke all on function retail_private.feature57_attempt_audit() from public,anon,authenticated,service_role;
create trigger feature57_attempt_audit after update of status on retail_private.feature57_jobs
 for each row execute function retail_private.feature57_attempt_audit();

-- Internal only. Caller MUST independently verify actual current approval,
-- source bytes/rights, budget, and provider/compute authorization in this
-- transaction, holding the relevant authoritative rows. This routine is not
-- an approval or cost-budget issuer. No service-role RPC is exposed.
create function retail_private.feature57_admit(
 p_id uuid,p_shop uuid,p_campaign uuid,p_actor uuid,p_operation text,
 p_approval uuid,p_binding text)
returns uuid language plpgsql security definer set search_path=''
as $$
declare j retail_private.feature57_jobs%rowtype; receipt uuid; units integer;
begin
 if p_id is null or p_shop is null or p_campaign is null or p_actor is null
  or p_approval is null or p_binding is null or p_binding !~ '^[a-f0-9]{64}$'
  or p_operation is null or p_operation not in ('premium_motion_second','intelligent_edit')
 then raise exception 'Invalid feature job' using errcode='22023'; end if;
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 if not found or not exists(select 1 from retail_private.feature57_controls where shop_id=p_shop and enabled)
 or not exists(select 1 from retail_private.credit_controls where shop_id=p_shop and enabled)
 then raise exception 'Feature coordinator disabled' using errcode='RG001'; end if;
 if not exists(select 1 from public.shop_memberships where shop_id=p_shop and user_id=p_actor and active and role in ('OWNER','EDITOR'))
 or not exists(select 1 from public.campaigns where shop_id=p_shop and id=p_campaign and status in ('DRAFT','READY'))
 then raise exception 'Feature tenant denied' using errcode='42501'; end if;
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and operation=p_operation and approval_id=p_approval;
 if found then
  if j.id<>p_id or j.campaign_id<>p_campaign or j.actor_id<>p_actor or j.binding_sha256<>p_binding
   then raise exception 'Feature job identity conflict' using errcode='23505'; end if;
  return j.id;
 end if;
 units:=case when p_operation='premium_motion_second' then 5 else 1 end;
 receipt:=retail_private.credit_feature_admit(p_shop,p_actor,p_operation,p_id,units,p_binding);
 insert into retail_private.feature57_jobs(id,shop_id,campaign_id,actor_id,operation,approval_id,binding_sha256,credit_receipt)
 values(p_id,p_shop,p_campaign,p_actor,p_operation,p_approval,p_binding,receipt);
 return p_id;
end $$;

-- Never reclaim an expired external attempt blindly. UNKNOWN holds credits.
-- The authoritative worker coordinator must recheck approval/rights/budget
-- before invoking claim. No claim is made when the shop gate is disabled.
create function retail_private.feature57_claim(p_shop uuid,p_id uuid)
returns jsonb language plpgsql security definer set search_path=''
as $$
declare j retail_private.feature57_jobs%rowtype;
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where id=p_id and shop_id=p_shop for update;
 if not found then return null; end if;
 if j.status='RUNNING' and j.lease_until<=clock_timestamp() then
  update retail_private.feature57_jobs set status='UNKNOWN',attempt_token=null,lease_until=null where id=p_id;
  return null;
 end if;
 if j.status<>'QUEUED' or j.attempts>=3
 or not exists(select 1 from retail_private.feature57_controls where shop_id=p_shop and enabled)
 or not exists(select 1 from retail_private.credit_controls where shop_id=p_shop and enabled)
 or not exists(select 1 from public.shop_memberships where shop_id=p_shop and user_id=j.actor_id and active and role in ('OWNER','EDITOR'))
 or not exists(select 1 from public.campaigns where id=j.campaign_id and shop_id=p_shop and status in ('DRAFT','READY'))
 or not exists(select 1 from public.shop_subscriptions where shop_id=p_shop and status in ('TRIAL','ACTIVE') and now()>=valid_from and now()<valid_until and now()>=period_start and now()<period_end)
 or not retail_private.credit_feature_current(p_shop,j.operation,j.id,j.credit_receipt,j.binding_sha256)
 then return null; end if;
 update retail_private.feature57_jobs set status='RUNNING',attempts=attempts+1,attempt_token=gen_random_uuid(),lease_until=clock_timestamp()+interval '25 minutes'
 where id=p_id returning * into j;
 return jsonb_build_object('job_id',j.id,'shop_id',j.shop_id,'campaign_id',j.campaign_id,
 'operation',j.operation,'credit_reservation_id',j.credit_receipt,'binding_sha256',j.binding_sha256,
 'attempt_token',j.attempt_token,'lease_until',j.lease_until);
end $$;

-- Worker coordinator has already verified exact private byte-readback or
-- definitive failure/cancellation evidence. Stale leases cannot settle.
-- Retry is allowed ONLY with independently proven no external side effect.
-- At exhaustion or ambiguous submission keep UNKNOWN; do not auto-refund.
create function retail_private.feature57_finish(
 p_shop uuid,p_id uuid,p_token uuid,p_outcome text,p_evidence text)
returns boolean language plpgsql security definer set search_path=''
as $$
declare j retail_private.feature57_jobs%rowtype; target text;
begin
 if p_token is null or p_outcome is null or p_outcome not in ('SUCCEEDED','FAILED','UNKNOWN','RETRYABLE') then return false; end if;
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_id for update;
 if not found or j.status<>'RUNNING' or j.attempt_token is distinct from p_token or j.lease_until<=clock_timestamp()
 then return false; end if;
 if p_outcome in ('UNKNOWN','RETRYABLE') then
  if p_outcome='RETRYABLE' and (p_evidence is null or p_evidence !~ '^[a-f0-9]{64}$') then return false; end if;
  target:=case when p_outcome='RETRYABLE' and j.attempts<3 then 'QUEUED' else 'UNKNOWN' end;
  if p_evidence is not null and p_evidence !~ '^[a-f0-9]{64}$' then return false; end if;
  update retail_private.feature57_attempt_history set evidence_sha256=p_evidence
   where job_id=p_id and attempt_token=p_token and ended_at is null;
  update retail_private.feature57_jobs set status=target,attempt_token=null,lease_until=null where id=p_id;
  return true;
 end if;
 if not retail_private.credit_feature_finish(p_shop,j.operation,j.id,j.credit_receipt,j.binding_sha256,p_outcome,p_evidence)
 then raise exception 'Feature credit settlement failed'; end if;
 update retail_private.feature57_jobs set status=p_outcome,terminal_evidence=p_evidence,attempt_token=null,lease_until=null where id=p_id;
 return true;
end $$;

-- Only never-claimed jobs can be canceled here. UNKNOWN jobs require a
-- separate authoritative reconciliation path, never a timeout refund.
create function retail_private.feature57_cancel_unstarted(p_shop uuid,p_id uuid,p_evidence text)
returns boolean language plpgsql security definer set search_path=''
as $$
declare j retail_private.feature57_jobs%rowtype;
begin
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where shop_id=p_shop and id=p_id for update;
 if not found or j.status<>'QUEUED' or j.attempts<>0 then return false; end if;
 if not retail_private.credit_feature_finish(p_shop,j.operation,j.id,j.credit_receipt,j.binding_sha256,'CANCELED',p_evidence)
 then raise exception 'Feature credit cancellation failed'; end if;
 update retail_private.feature57_jobs set status='CANCELED',terminal_evidence=p_evidence where id=p_id;
 return true;
end $$;
-- Private reconciliation primitive, never a browser/service RPC. The trusted
-- coordinator MUST independently verify provider terminal/never-executed proof
-- or private output byte readback; an arbitrary digest is not authorization.
-- No timeout, missing ACK, absent file or admin click is evidence of failure.
create function retail_private.feature57_reconcile_unknown(
 p_shop uuid,p_id uuid,p_token uuid,p_receipt uuid,p_binding text,p_outcome text,p_evidence text)
returns boolean language plpgsql security definer set search_path='' as $reconcile$
declare j retail_private.feature57_jobs%rowtype; h retail_private.feature57_attempt_history%rowtype;
begin
 if p_token is null or p_receipt is null or p_binding is null or p_binding !~ '^[a-f0-9]{64}$'
 or p_outcome is null or p_outcome not in ('SUCCEEDED','FAILED')
 or p_evidence is null or p_evidence !~ '^[a-f0-9]{64}$' then return false; end if;
 perform 1 from public.shop_subscriptions where shop_id=p_shop for update;
 select * into j from retail_private.feature57_jobs where id=p_id and shop_id=p_shop for update;
 if not found or j.credit_receipt is distinct from p_receipt or j.binding_sha256 is distinct from p_binding then return false; end if;
 select * into h from retail_private.feature57_attempt_history where job_id=p_id and attempt_token=p_token
 and attempt_no=j.attempts and outcome='UNKNOWN' for update;
 if not found then return false; end if;
 if h.resolution is not null then
  return h.resolution=p_outcome and h.resolution_evidence=p_evidence and j.status=p_outcome
   and j.terminal_evidence=p_evidence;
 end if;
 if j.status<>'UNKNOWN' then return false; end if;
 if retail_private.credit_feature_finish(p_shop,j.operation,j.id,j.credit_receipt,j.binding_sha256,p_outcome,p_evidence) is distinct from true
 then raise exception 'Reconciled settlement missing'; end if;
 update retail_private.feature57_attempt_history set resolution=p_outcome,resolution_evidence=p_evidence,resolved_at=clock_timestamp()
 where job_id=p_id and attempt_token=p_token;
 update retail_private.feature57_jobs set status=p_outcome,terminal_evidence=p_evidence where id=p_id;
 return true;
end $reconcile$;
revoke all on function retail_private.feature57_reconcile_unknown(uuid,uuid,uuid,uuid,text,text,text)
 from public,anon,authenticated,service_role;

-- ROOT-only readback of unresolved holds, including original periods.
-- No lease token, provider credentials, private media path, or mutation.
create function public.retail_credit_admin_pending(p_shop uuid)
returns jsonb language plpgsql stable security definer set search_path='' as $pending$
declare items jsonb; n bigint;
begin
 perform retail_private.assert_platform_admin();
 if p_shop is null or not exists(select 1 from public.shop_subscriptions where shop_id=p_shop)
 then raise exception 'Unknown subscription' using errcode='42501'; end if;
 select count(*) into n from retail_private.credit_reservations where shop_id=p_shop and state='RESERVED';
 select coalesce(jsonb_agg(to_jsonb(v) order by v.created_at,v.job_id),'[]'::jsonb) into items
 from (select r.operation,r.job_id,r.reservation_id,r.period_start,r.created_at,r.amount,
  j.status as coordinator_status,j.attempts
  from retail_private.credit_reservations r left join retail_private.feature57_jobs j
   on j.id=r.job_id and j.shop_id=r.shop_id and j.operation=r.operation
  where r.shop_id=p_shop and r.state='RESERVED' order by r.created_at,r.job_id limit 100) v;
 return jsonb_build_object('shop_id',p_shop,'pending_count',n,'items',items,'truncated',n>100);
end $pending$;
revoke all on function public.retail_credit_admin_pending(uuid) from public,anon,authenticated,service_role;
grant execute on function public.retail_credit_admin_pending(uuid) to authenticated;

revoke all on function retail_private.feature57_admit(uuid,uuid,uuid,uuid,text,uuid,text),
 retail_private.feature57_claim(uuid,uuid),retail_private.feature57_finish(uuid,uuid,uuid,text,text),
 retail_private.feature57_cancel_unstarted(uuid,uuid,text) from public,anon,authenticated,service_role;
commit;
