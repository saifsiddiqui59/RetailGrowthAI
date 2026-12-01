"""One selected DEV test shop, 1000 initial-period credits, no provider calls.
Uses existing wallet and control tables; does not impersonate a ROOT user.
Requires protected release receipt and independently verified runtime readiness.
"""
import argparse
import json
import os
import re
import uuid
from credit_dev_release_readiness import pg_environment,query,lit,local_env
from credit_dev_protected_release import manifest_and_entries,receipt,VERSION,NAME,F7_VERSION,F7_NAME
SEED=1000

def ident(v):
    parsed=str(uuid.UUID(v))
    if parsed!=v: raise ValueError("Canonical UUID required")
    return lit(v)+"::uuid"

def scope(e):
    if e.get("GITHUB_REPOSITORY")!="saifsiddiqui59/RetailGrowthAI" or e.get("GITHUB_REF")!="refs/heads/main" or e.get("GITHUB_EVENT_NAME")!="workflow_dispatch":
        raise ValueError("Protected DEV main only")
    s=e.get("CREDIT_PILOT_SHOP",""); a=e.get("CREDIT_PILOT_OWNER","")
    ident(s);ident(a)
    if s!=e.get("CREDIT_APPROVED_SHOP") or a!=e.get("CREDIT_APPROVED_OWNER"):
        raise ValueError("Selected test shop/owner must match protected allowlist")
    return s,a

def activation_gate(e):
    if (e.get("CREDIT_PILOT_CONFIRM")!="YES-CREDIT-DEV-PILOT" or
        e.get("CREDIT_REVIEWED_SHA")!=e.get("GITHUB_SHA") or
        not re.fullmatch("[a-f0-9]{40}",e.get("GITHUB_SHA","")) or
        e.get("CREDIT_VERIFIED_RUNTIME_SHA")!=e["GITHUB_SHA"] or
        not re.fullmatch("[A-Za-z0-9_.:/-]{8,200}",e.get("CREDIT_RUNTIME_RECEIPT",""))):
        raise ValueError("Exact protected runtime verification and approval required")

def pilot_sql(shop,actor,mode,release_checks=""):
    s,a=ident(shop),ident(actor)
    if mode not in ("enable","disable","status"): raise ValueError("Unknown mode")
    scope_check=f"""if not exists(select 1 from public.shops sh join auth.users u on u.id=sh.owner_user_id
        join public.shop_memberships m on m.shop_id=sh.id and m.user_id=u.id
        where sh.id={s} and u.id={a} and u.deleted_at is null
        and lower(u.email) like '%@retailgrowth.test' and m.active and m.role='OWNER')
      then raise exception 'Test shop owner mismatch'; end if;"""
    if mode=="status":
        return f"""do $scope$ begin {scope_check} end $scope$;
        select jsonb_build_object('enabled',coalesce(c.enabled,false),'allowance',w.allowance,
          'balance',w.balance,'period_start',w.period_start,'period_end',w.period_end,
          'charged',coalesce(r.charged,0),'held',coalesce(r.held,0),'refunded',coalesce(r.refunded,0),
          'grants',coalesce(g.total,0),'reconciles',case when w.balance is null then null else
           w.balance=w.allowance+coalesce(g.total,0)-coalesce(r.held,0)-coalesce(r.charged,0) end)
        from public.shop_subscriptions sub
        left join retail_private.credit_controls c on c.shop_id=sub.shop_id
        left join retail_private.credit_wallets w on w.shop_id=sub.shop_id and w.period_start=sub.period_start
        left join lateral (select sum(amount) filter(where state='CHARGED') charged,
          sum(amount) filter(where state='RESERVED') held,sum(amount) filter(where state='REFUNDED') refunded
          from retail_private.credit_reservations where shop_id=sub.shop_id and period_start=sub.period_start) r on true
        left join lateral (select sum(amount) total from retail_private.credit_grants where shop_id=sub.shop_id and period_start=sub.period_start) g on true
        where sub.shop_id={s};"""
    common=f"""set local lock_timeout='10s'; set local statement_timeout='30s';
    lock table supabase_migrations.schema_migrations in share row exclusive mode;
    do $pilot$ declare sub public.shop_subscriptions%rowtype; w retail_private.credit_wallets%rowtype; begin
    {release_checks}
    select * into strict sub from public.shop_subscriptions where shop_id={s} for update;
    {scope_check}
    """
    if mode=="disable":
        return common+f"""
        update retail_private.credit_controls set enabled=false where shop_id={s};
        update retail_private.feature57_controls set enabled=false where shop_id={s};
        end $pilot$;"""
    return common+f"""
    if sub.status not in ('TRIAL','ACTIVE') or now()<sub.valid_from or now()>=sub.valid_until
     or now()<sub.period_start or now()>=sub.period_end then raise exception 'Subscription inactive'; end if;
    if exists(select 1 from retail_private.feature57_controls where shop_id={s} and enabled)
      then raise exception 'Native motion/edit must remain off'; end if;
    select * into w from retail_private.credit_wallets where shop_id={s} and period_start=sub.period_start;
    if found then
      if w.allowance={SEED} and exists(select 1 from retail_private.credit_controls where shop_id={s} and enabled)
      then return; end if;
      raise exception 'Existing wallet or disabled pilot: no reset or reactivation';
    end if;
    if exists(select 1 from retail_private.credit_wallets where shop_id={s})
     or exists(select 1 from retail_private.credit_controls where shop_id={s})
     or exists(select 1 from public.campaigns where shop_id={s} and status='PLANNING')
     or exists(select 1 from public.render_jobs where shop_id={s} and status in ('QUEUED','RUNNING'))
     or exists(select 1 from public.poster_jobs where shop_id={s} and status in ('QUEUED','RUNNING'))
     or exists(select 1 from public.feature3_gpu_jobs where shop_id={s} and status in ('QUEUED','RUNNING'))
     or exists(select 1 from public.feature4_cpu_render_jobs where shop_id={s} and status in ('QUEUED','RUNNING'))
     or exists(select 1 from public.shop_ai_spend_reservations where shop_id={s} and state='RESERVED')
     then raise exception 'Existing wallet/control or undrained job'; end if;
    insert into retail_private.credit_wallets(shop_id,period_start,period_end,allowance,balance)
      values({s},sub.period_start,sub.period_end,{SEED},{SEED});
    insert into retail_private.credit_controls(shop_id,enabled) values({s},true);
    end $pilot$;"""

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("enable","disable","status"))
    mode=parser.parse_args().mode
    e=os.environ
    shop,actor=scope(e)
    if mode=="enable": activation_gate(e)
    manifest,entries,f7_body=manifest_and_entries()
    f7=receipt(F7_VERSION,F7_NAME,[f7_body])
    credit=receipt(VERSION,NAME,[i["body"] for i in entries])
    guard="if not "+f7+" or not "+credit+" then raise exception 'Reviewed migration receipts missing'; end if;"
    env=pg_environment(e.get("RETAIL_SUPABASE_DB_URL",""))
    ro=dict(env,PGOPTIONS=(env.get("PGOPTIONS","")+" -c default_transaction_read_only=on -c statement_timeout=15000").strip())
    if query(ro,"select "+f7+" and "+credit+";")!="t":
        raise ValueError("Reviewed migration receipts missing")
    if mode!="status":
        query(env,pilot_sql(shop,actor,mode,guard),transaction=True)
    print(json.dumps(json.loads(query(ro,pilot_sql(shop,actor,"status"))),sort_keys=True))
if __name__=="__main__":
    try: main()
    except (ValueError,RuntimeError,OSError,ImportError):
        raise SystemExit("Protected pilot blocked or uncertain; inspect read-only status, never reset wallet") from None
