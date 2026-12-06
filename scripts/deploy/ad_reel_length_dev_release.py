"""Protected, exact-main DEV release of ad reel lengths (30 s to 15 min).

Default is an offline plan only. ``--inspect`` reads fixed catalog facts in a
read-only transaction; ``--apply`` runs the exact reviewed candidate inside
one transaction with a history guard, ACL checks and a migration-ledger row.
The candidate adds a reel length and up to 19 extra photos to each ad reel,
a browser RPC that queues a reel of a chosen length (OWNER/EDITOR; every ad
reel cap applies; credits per 30-second part, topped up on the reservation
made in the same transaction), a service-only RPC that reads a claimed reel's
parts, and lets progress store a long reel's script. Lengths over 1 minute
are refused until long reels have their own storage.
It starts nothing. Normally dispatched by the automatic DEV release.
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

CANDIDATE = "supabase/candidates/ad_reel_length_20261206.sql"
VERSION = "20261206060000"
NAME = "ad_reel_length_release_bundle"
CONFIRM = "YES-AD-REEL-LENGTH-DEV-APPLY"
LEDGER_ROW = "20261206040000|ad_reel_motion_release_bundle"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
BROWSER = ("public.ad_reel_request_length(uuid,uuid[],text,text,integer,boolean)",)
WORKER = ("public.ad_reel_parts(uuid,uuid)", "public.ad_reel_progress(uuid,uuid,text,text[],jsonb)")
TABLE = "retail_private.ad_reels"
ASSETS = "public.media_assets"
CREDIT = ("retail_private.credit_reserve(uuid,uuid,text,uuid,integer)",
          "retail_private.credit_finish(uuid,text,uuid,boolean)")
BROWSER_GRANTS = tuple("grant execute on function " + f + " to authenticated;" for f in BROWSER)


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
    require(path.is_file() and not path.is_symlink(), "Reviewed ad reel candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 40_000, "Expected one exact atomic ad reel candidate")
    lowered = sql.lower()
    grants = [x.strip() for x in lowered.splitlines() if x.strip().startswith("grant ")]
    drops = [x.strip() for x in lowered.splitlines() if "drop " in x]
    require(drops == ["alter table retail_private.ad_reels drop constraint ad_reels_script_check;"]
            and "create table " not in lowered
            and "delete from " not in lowered and "to anon" not in lowered
            and "update public." not in lowered and "insert into " not in lowered
            and "insert into retail_private.credit" not in lowered
            and lowered.count("update retail_private.credit_wallets set balance = balance - v_cost") == 1
            and "and balance >= v_cost;" in lowered
            and lowered.count("alter table ") == 3
            and "check (length_seconds in (30, 60, 180, 300, 600, 900))" in lowered
            and "check (cardinality(photo_asset_ids) <= 19)" in lowered
            and "as $fn$ select 60 $fn$;" in lowered
            and lowered.count("create or replace function ") == 1
            and "create or replace function public.ad_reel_progress(" in lowered
            and lowered.count(" to authenticated;") == 1
            and all(g.endswith(" to service_role;") or g in BROWSER_GRANTS for g in grants)
            and all(g in grants for g in BROWSER_GRANTS) and len(grants) == 2
            and "public.ad_reel_request(p_shop, p_photos[1], p_line, p_voice)" in lowered
            and "public.ad_reel_request_motion(p_shop, p_photos[1], p_line, p_voice)" in lowered
            and lowered.count("security definer") == 4
            and lowered.count("set search_path to ''") == 5,
            "Ad reel length candidate must only add lengths, photos and per-part credits")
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
do $adl_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'Ad reel lengths already recorded'; end if;
 if to_regclass('{TABLE}') is null or to_regclass('retail_private.feature5_gpu_reels') is null
    or to_regprocedure('public.ad_reel_request_motion(uuid,uuid,text,text)') is null
    or to_regprocedure('public.ad_reel_request(uuid,uuid,text,text)') is null
    or to_regprocedure('{CREDIT[0]}') is null or to_regprocedure('{CREDIT[1]}') is null
    or exists (select 1 from pg_attribute where attrelid = '{TABLE}'::regclass and attname = 'length_seconds')
 then raise exception 'Ad reel lengths prerequisite absent'; end if;
end $adl_history$;
"""
    browser_ok = " or ".join(
        f"has_function_privilege('anon','{f}','EXECUTE') or not has_function_privilege('authenticated','{f}','EXECUTE')"
        for f in BROWSER)
    worker_ok = " or ".join(
        f"has_function_privilege('anon','{f}','EXECUTE') or has_function_privilege('authenticated','{f}','EXECUTE')"
        f" or not has_function_privilege('service_role','{f}','EXECUTE')" for f in WORKER)
    post = f"""
do $adl_acl$
begin
 if {browser_ok} or {worker_ok}
    or has_table_privilege('authenticated','{TABLE}','SELECT')
    or has_table_privilege('anon','{TABLE}','SELECT')
    or has_function_privilege('authenticated','retail_private.ad_reel_extend(uuid,uuid,text,integer)','EXECUTE')
    or has_function_privilege('service_role','retail_private.ad_reel_extend(uuid,uuid,text,integer)','EXECUTE')
 then raise exception 'Ad reel lengths ACL mismatch'; end if;
end $adl_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("ADL_COMMITTED:" + identity) + ";\n")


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
            and e.get("ADR_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("ADR_MAIN_SHA", ""))
            and e["ADR_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("ADR_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("ADR_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("ADR_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    base = psql(env, f"""begin read only;
select json_build_object(
 'ad_reels',to_regclass('{TABLE}') is not null,
 'f5',to_regclass('retail_private.feature5_gpu_reels') is not null,
 'credit',to_regprocedure('{CREDIT[0]}') is not null and to_regprocedure('{CREDIT[1]}') is not null,
 'motion_column',exists(select 1 from pg_attribute where attrelid = to_regclass('{TABLE}') and attname = 'motion_request_id'),
 'length_column',exists(select 1 from pg_attribute where attrelid = to_regclass('{TABLE}') and attname = 'length_seconds'));
commit;""").strip()
    catalog = json.loads(base)
    if args.inspect:
        print(json.dumps({"main_sha": e["ADR_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["ADR_HISTORY_SHA"], "Reviewed DEV history changed")
    require(LEDGER_ROW in rows and catalog["ad_reels"] and catalog["f5"] and catalog["credit"]
            and catalog["motion_column"] and not catalog["length_column"]
            and not any(r[:14] == VERSION for r in rows),
            "Ad reel lengths prerequisite absent or already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("ADL_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("DEV ad reel lengths committed; ACL and ledger verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("Ad reel lengths protected release blocked or uncertain; reconcile before retry") from None
