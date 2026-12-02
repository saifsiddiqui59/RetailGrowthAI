"""Protected, exact-main DEV release of the automatic Trial quota refund.

Default is an offline plan only. ``--inspect`` reads fixed catalog facts in a
read-only transaction; ``--apply`` runs the exact reviewed candidate inside
one transaction with a history guard, ACL checks and a migration-ledger row.
The candidate adds an audited, idempotent refund of the subscription quota
slot when a campaign or render job FAILS for a system reason, a capped
per-period limit, a restart guard and a service-role-only operator refund.
No render, credit, AI or model call. Normally dispatched by the automatic DEV
release (dev_auto_release.py).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts/ops") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts/ops"))

CANDIDATE = "supabase/candidates/trial_quota_auto_refund_20261202.sql"
VERSION = "20261202170000"
NAME = "trial_quota_auto_refund_release_bundle"
CONFIRM = "YES-QUOTA-REFUND-DEV-APPLY"
LEDGER_ROW = "20261023134701|p1_subscription_quota"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
REFUND = "public.retail_quota_refund_failed_job(text,uuid)"
DECIDE = "retail_private.quota_refund_decide(text,uuid,uuid,text,text)"
AUDIT = "retail_private.quota_refunds"
RESERVATIONS = "public.shop_usage_reservations"
CPU_JOBS = "public.feature4_cpu_render_jobs"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def quote(value):
    return "'" + value.replace("'", "''") + "'"


def array(values):
    return "array[" + ",".join(map(quote, values)) + "]::text[]"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def build_bundle():
    path = ROOT / CANDIDATE
    require(path.is_file() and not path.is_symlink(), "Reviewed quota refund candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 32_000, "Expected one exact atomic quota refund candidate")
    lowered = sql.lower()
    require("drop " not in lowered and "alter table public." not in lowered
            and "create or replace" not in lowered
            and " to authenticated;" not in lowered and "to anon" not in lowered
            and lowered.count("delete from ") == 1
            and "delete from public.shop_usage_reservations\n        where shop_id=p_shop and operation=kind and job_id=p_job;" in lowered
            and "grant execute on function public.retail_quota_refund_failed_job(text,uuid) to service_role;" in lowered
            and lowered.count("create table ") == 2
            and "create table retail_private.quota_refunds (" in lowered
            and "create table retail_private.quota_refund_user_error_codes (" in lowered,
            "Quota refund candidate must only add the audited refund path")
    return sql, {"candidate": CANDIDATE, "bundle_sha256": digest(sql),
                 "migration_version": VERSION, "migration_name": NAME}


def parse_history(raw):
    rows = raw.strip().splitlines()
    require(0 < len(rows) <= 250 and all(ROW.fullmatch(x) for x in rows)
            and rows == sorted(rows) and len({x[:14] for x in rows}) == len(rows),
            "Unrecognized DEV history")
    return rows


def release_sql(sql, rows, identity):
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n"),
            "Expected exact atomic bundle")
    guard = f"""
set local lock_timeout='10s';
set local statement_timeout='60s';
lock table supabase_migrations.schema_migrations in share row exclusive mode;
do $qref_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'Quota refund already recorded'; end if;
 if to_regclass('{RESERVATIONS}') is null or to_regclass('{CPU_JOBS}') is null
    or to_regclass('{AUDIT}') is not null
 then raise exception 'Quota refund prerequisite absent'; end if;
end $qref_history$;
"""
    post = f"""
do $qref_acl$
begin
 if has_function_privilege('anon','{REFUND}','EXECUTE')
    or has_function_privilege('authenticated','{REFUND}','EXECUTE')
    or not has_function_privilege('service_role','{REFUND}','EXECUTE')
    or has_function_privilege('service_role','{DECIDE}','EXECUTE')
    or has_function_privilege('authenticated','{DECIDE}','EXECUTE')
    or has_table_privilege('authenticated','{AUDIT}','SELECT')
    or has_table_privilege('service_role','{AUDIT}','INSERT')
    or has_table_privilege('service_role','{AUDIT}','DELETE')
    or (select count(*) from pg_trigger where not tgisinternal and tgenabled in ('O','A')
        and tgname in ('quota_refund_campaign','quota_refund_render','quota_refund_cpu_render'))<>3
 then raise exception 'Quota refund ACL mismatch'; end if;
end $qref_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("QREF_COMMITTED:" + identity) + ";\n")


def psql(env, sql):
    import dev_db_connection
    proc = subprocess.run(["psql", "-X", "-qAt", "-w", "-v", "ON_ERROR_STOP=1", "-f", "-"],
                          input=dev_db_connection.session_sql(env) + sql, text=True,
                          env=env, capture_output=True, timeout=180)
    if proc.returncode:
        print("DEV_DB_FAILURE_CATEGORY=" + dev_db_connection.failure_category(proc.stderr), flush=True)
        raise RuntimeError("Protected DEV SQL denied or uncertain; inspect audit before any retry")
    return proc.stdout


def main(argv=None):
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--inspect", action="store_true")
    args = p.parse_args(argv)
    sql, plan = build_bundle()
    identity = plan["bundle_sha256"]
    if not args.apply and not args.inspect:
        print(json.dumps(plan, sort_keys=True))
        return
    e = os.environ
    require(e.get("GITHUB_REPOSITORY") == "saifsiddiqui59/RetailGrowthAI"
            and e.get("GITHUB_REF") == "refs/heads/main"
            and e.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and e.get("QREF_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("QREF_MAIN_SHA", ""))
            and e["QREF_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("QREF_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("QREF_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("QREF_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    base = psql(env, f"""begin read only;
select json_build_object(
 'reservations',to_regclass('{RESERVATIONS}') is not null,
 'cpu_jobs',to_regclass('{CPU_JOBS}') is not null,
 'audit',to_regclass('{AUDIT}') is not null);
commit;""").strip()
    catalog = json.loads(base)
    if args.inspect:
        print(json.dumps({"main_sha": e["QREF_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["QREF_HISTORY_SHA"], "Reviewed DEV history changed")
    require(LEDGER_ROW in rows and catalog["reservations"] and catalog["cpu_jobs"]
            and not catalog["audit"]
            and not any(r[:14] == VERSION for r in rows),
            "Quota prerequisite absent or quota refund already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("QREF_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("DEV Trial quota refund committed; ACL, triggers and ledger verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("Quota refund protected release blocked or uncertain; reconcile before retry") from None
