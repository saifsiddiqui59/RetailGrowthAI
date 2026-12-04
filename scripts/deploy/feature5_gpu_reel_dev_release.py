"""Protected, exact-main DEV release of the Feature 5 GPU reel queue.

Default is an offline plan only. ``--inspect`` reads fixed catalog facts in a
read-only transaction; ``--apply`` runs the exact reviewed candidate inside
one transaction with a history guard, ACL checks and a migration-ledger row.
The candidate adds the private request table and five RPCs: the browser may
queue (OWNER/EDITOR, own uploaded image, capped) and list; only the service
role may poll, claim (monthly USD and run caps) and finish. It starts nothing:
GPU work only runs in retail-dev-f5-gpu-reel.yml inside gpu_run_guard.py.
Normally dispatched by the automatic DEV release (dev_auto_release.py).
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

CANDIDATE = "supabase/candidates/feature5_gpu_reel_20261202.sql"
VERSION = "20261202180000"
NAME = "feature5_gpu_reel_release_bundle"
CONFIRM = "YES-F5-GPU-REEL-DEV-APPLY"
LEDGER_ROW = "20261022085132|p1_private_media"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
REQUEST = "public.feature5_gpu_reel_request(uuid,uuid,text)"
LIST = "public.feature5_gpu_reels(uuid,integer)"
WORKER = ("public.feature5_gpu_reel_pending()", "public.feature5_gpu_reel_claim(numeric)",
          "public.feature5_gpu_reel_finish(uuid,uuid,boolean,numeric,text)")
TABLE = "retail_private.feature5_gpu_reels"
ASSETS = "public.media_assets"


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
    require(path.is_file() and not path.is_symlink(), "Reviewed F5 GPU reel candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 32_000, "Expected one exact atomic F5 GPU reel candidate")
    lowered = sql.lower()
    require("drop " not in lowered and "alter table public." not in lowered
            and "create or replace" not in lowered and "delete from " not in lowered
            and "to anon" not in lowered and "update public." not in lowered
            and lowered.count("create table ") == 1
            and "create table retail_private.feature5_gpu_reels (" in lowered
            and lowered.count(" to authenticated;") == 2
            and all(g.endswith(" to service_role;") or g in (
                "grant execute on function public.feature5_gpu_reel_request(uuid,uuid,text) to authenticated;",
                "grant execute on function public.feature5_gpu_reels(uuid,integer) to authenticated;")
                for g in (x.strip() for x in lowered.splitlines()) if g.startswith("grant "))
            and "grant execute on function public.feature5_gpu_reel_request(uuid,uuid,text) to authenticated;" in lowered
            and "grant execute on function public.feature5_gpu_reels(uuid,integer) to authenticated;" in lowered
            and lowered.count("insert into public.") == 1
            and "insert into public.media_assets(" in lowered
            and "monthly_usd constant numeric := 6.00;" in lowered
            and "monthly_runs constant integer := 20;" in lowered
            and lowered.count("security definer") == 5
            and lowered.count("set search_path to ''") == 5,
            "F5 GPU reel candidate must only add the capped reel queue")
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
do $f5r_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'F5 GPU reel already recorded'; end if;
 if to_regclass('{ASSETS}') is null or to_regclass('{TABLE}') is not null
    or to_regprocedure('retail_private.has_role(uuid,text[])') is null
 then raise exception 'F5 GPU reel prerequisite absent'; end if;
end $f5r_history$;
"""
    post = f"""
do $f5r_acl$
begin
 if has_function_privilege('anon','{REQUEST}','EXECUTE')
    or has_function_privilege('anon','{LIST}','EXECUTE')
    or not has_function_privilege('authenticated','{REQUEST}','EXECUTE')
    or not has_function_privilege('authenticated','{LIST}','EXECUTE')
    or has_function_privilege('authenticated','{WORKER[0]}','EXECUTE')
    or has_function_privilege('authenticated','{WORKER[1]}','EXECUTE')
    or has_function_privilege('authenticated','{WORKER[2]}','EXECUTE')
    or has_function_privilege('anon','{WORKER[1]}','EXECUTE')
    or not has_function_privilege('service_role','{WORKER[1]}','EXECUTE')
    or not has_function_privilege('service_role','{WORKER[2]}','EXECUTE')
    or has_table_privilege('authenticated','{TABLE}','SELECT')
    or has_table_privilege('anon','{TABLE}','SELECT')
    or has_table_privilege('service_role','{TABLE}','SELECT')
 then raise exception 'F5 GPU reel ACL mismatch'; end if;
end $f5r_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("F5R_COMMITTED:" + identity) + ";\n")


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
            and e.get("F5R_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("F5R_MAIN_SHA", ""))
            and e["F5R_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("F5R_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("F5R_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("F5R_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    base = psql(env, f"""begin read only;
select json_build_object(
 'assets',to_regclass('{ASSETS}') is not null,
 'has_role',to_regprocedure('retail_private.has_role(uuid,text[])') is not null,
 'reels',to_regclass('{TABLE}') is not null);
commit;""").strip()
    catalog = json.loads(base)
    if args.inspect:
        print(json.dumps({"main_sha": e["F5R_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["F5R_HISTORY_SHA"], "Reviewed DEV history changed")
    require(LEDGER_ROW in rows and catalog["assets"] and catalog["has_role"]
            and not catalog["reels"]
            and not any(r[:14] == VERSION for r in rows),
            "F5 GPU reel prerequisite absent or already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("F5R_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("DEV F5 GPU reel queue committed; ACL and ledger verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("F5 GPU reel protected release blocked or uncertain; reconcile before retry") from None
