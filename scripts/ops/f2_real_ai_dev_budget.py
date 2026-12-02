"""Protected DEV per-shop AI budget grant/revoke for Feature 2 real AI (issue #403).

Owner approved 2026-12-02: real GPT-4.1 Mini campaign text on DEV with a hard
USD 5 total cap. The hard cap itself lives in SQL (feature2_ai_global_cap
migration, a BEFORE INSERT guard on every paid reservation). This script only:

* ``plan`` (default): offline argument check, no connection;
* ``enable``: requires the USD 5 cap row and trigger, then grants an operator
  budget (cap <= remaining global headroom, 30-day expiry) to the listed
  existing shops in one transaction;
* ``disable``: turns every shop's AI budget off in one transaction.

Never calls a model, prints a secret, creates a shop or raises the global cap.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts/ops") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts/ops"))

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
CONFIRM = "YES-F2-REAL-AI-DEV-ENABLE"
DISABLE_CONFIRM = "YES-F2-REAL-AI-DEV-DISABLE"
GLOBAL_CAP = Decimal("5")
MAX_SHOPS = 10


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def parse_shops(raw):
    shops = [s.strip().lower() for s in (raw or "").split(",") if s.strip()]
    require(0 < len(shops) <= MAX_SHOPS and len(set(shops)) == len(shops)
            and all(UUID.fullmatch(s) for s in shops), "One to ten exact shop UUIDs required")
    return shops


def parse_cap(raw):
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise ValueError("Invalid per-shop cap") from None
    require(value.is_finite() and Decimal("0.05") <= value <= GLOBAL_CAP,
            "Per-shop cap must be between USD 0.05 and USD 5")
    return value.quantize(Decimal("0.000001"))


def enable_sql(shops, cap):
    ids = "array[" + ",".join("'" + s + "'::uuid" for s in shops) + "]"
    return f"""begin;
set local lock_timeout='10s';
set local statement_timeout='60s';
do $f2ai$
declare
  g retail_private.feature2_ai_global_cap%rowtype;
  used numeric;
  headroom numeric;
  missing integer;
begin
  if to_regclass('retail_private.feature2_ai_global_cap') is null
     or not exists(select 1 from pg_catalog.pg_trigger t where t.tgname='feature2_ai_global_cap_guard'
                   and t.tgrelid='public.shop_ai_spend_reservations'::regclass and t.tgenabled='O') then
    raise exception 'F2_GLOBAL_CAP_NOT_RELEASED';
  end if;
  select * into g from retail_private.feature2_ai_global_cap where singleton for update;
  if not found or g.cap_usd > {GLOBAL_CAP} then raise exception 'F2_GLOBAL_CAP_INVALID'; end if;
  select coalesce(sum(case when r.state='SETTLED' then r.actual_usd else r.reserved_usd end),0)
    into used from public.shop_ai_spend_reservations r where r.created_at >= g.counted_since;
  headroom := g.cap_usd - used;
  if headroom <= 0 then raise exception 'F2_GLOBAL_CAP_SPENT'; end if;
  select count(*) into missing from pg_catalog.unnest({ids}) as x(id)
   where not exists(select 1 from public.shops s where s.id=x.id);
  if missing > 0 then raise exception 'F2_UNKNOWN_SHOP'; end if;
  insert into public.shop_ai_budget_controls(shop_id,enabled,period_cap_usd,approved_until,approved_at)
  select x.id, true, least({cap}, headroom), now() + interval '30 days', now()
    from pg_catalog.unnest({ids}) as x(id)
  on conflict (shop_id) do update set enabled=true, period_cap_usd=excluded.period_cap_usd,
    approved_until=excluded.approved_until, approved_at=excluded.approved_at;
end $f2ai$;
select json_build_object(
  'global_cap_usd',(select cap_usd from retail_private.feature2_ai_global_cap),
  'global_used_usd',(select coalesce(sum(case when r.state='SETTLED' then r.actual_usd else r.reserved_usd end),0)
     from public.shop_ai_spend_reservations r, retail_private.feature2_ai_global_cap g
     where r.created_at >= g.counted_since),
  'enabled_shops',(select count(*) from public.shop_ai_budget_controls where enabled and approved_until>now()));
commit;
"""


DISABLE_SQL = """begin;
set local lock_timeout='10s';
update public.shop_ai_budget_controls set enabled=false where enabled;
select json_build_object('enabled_shops',(select count(*) from public.shop_ai_budget_controls where enabled));
commit;
"""


def psql(env, sql):
    import dev_db_connection
    proc = subprocess.run(["psql", "-X", "-qAt", "-w", "-v", "ON_ERROR_STOP=1", "-f", "-"],
                          input=dev_db_connection.session_sql(env) + sql, text=True,
                          env=env, capture_output=True, timeout=120)
    if proc.returncode:
        print("DEV_DB_FAILURE_CATEGORY=" + dev_db_connection.failure_category(proc.stderr), flush=True)
        for code in ("F2_GLOBAL_CAP_NOT_RELEASED", "F2_GLOBAL_CAP_INVALID",
                     "F2_GLOBAL_CAP_SPENT", "F2_UNKNOWN_SHOP"):
            if code in proc.stderr:
                print("F2_REAL_AI_BUDGET_BLOCKED=" + code, flush=True)
        raise RuntimeError("Protected DEV SQL denied or uncertain")
    return proc.stdout


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("plan", "enable", "disable"), nargs="?", default="plan")
    p.add_argument("--shops", default="")
    p.add_argument("--per-shop-cap", default="1.00")
    args = p.parse_args(argv)
    if args.mode == "disable":
        sql = DISABLE_SQL
    else:
        sql = enable_sql(parse_shops(args.shops), parse_cap(args.per_shop_cap))
    if args.mode == "plan":
        print(json.dumps({"mode": "plan", "statements_sha_len": len(sql), "hosted_mutated": False}))
        return
    e = os.environ
    require(e.get("GITHUB_REPOSITORY") == "saifsiddiqui59/RetailGrowthAI"
            and e.get("GITHUB_REF") == "refs/heads/main"
            and e.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and e.get("F2AI_CONFIRM") == (CONFIRM if args.mode == "enable" else DISABLE_CONFIRM),
            "Protected exact-main DEV workflow required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    out = psql(env, sql).strip().splitlines()
    summary = json.loads(out[-1])
    if args.mode == "enable":
        require(Decimal(str(summary["global_cap_usd"])) <= GLOBAL_CAP
                and summary["enabled_shops"] >= 1, "Budget grant not confirmed")
    else:
        require(summary["enabled_shops"] == 0, "Budget revoke not confirmed")
    print("F2_REAL_AI_BUDGET=" + json.dumps(summary, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        raise SystemExit("F2 real AI budget step blocked: " + type(exc).__name__) from None
