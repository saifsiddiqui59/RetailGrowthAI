"""Protected, exact-main DEV release of the ad reel "AI motion shot" option.

Default is an offline plan only. ``--inspect`` reads fixed catalog facts in a
read-only transaction; ``--apply`` runs the exact reviewed candidate inside
one transaction with a history guard, ACL checks and a migration-ledger row.
The candidate lets a reel allow AI motion, links it to the Feature 5 premium
motion request its plan queues, widens the private refund helper to the
motion credits, and adds five RPCs: the browser may quote and queue
(OWNER/EDITOR); only the service role may queue the planned motion shot
(premium motion caps apply), read the clip and charge/refund its credits.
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

CANDIDATE = "supabase/candidates/ad_reel_motion_20261206.sql"
VERSION = "20261206040000"
NAME = "ad_reel_motion_release_bundle"
CONFIRM = "YES-AD-REEL-MOTION-DEV-APPLY"
LEDGER_ROW = "20261204220000|ad_reel_release_bundle"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
BROWSER = ("public.ad_reel_motion_quote(uuid)", "public.ad_reel_request_motion(uuid,uuid,text,text)")
WORKER = ("public.ad_reel_motion(uuid,uuid)", "public.ad_reel_motion_settle(uuid,uuid,boolean)",
          "public.ad_reel_motion_start(uuid,uuid,text)")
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
    require("drop " not in lowered and "create table " not in lowered
            and "delete from " not in lowered and "to anon" not in lowered
            and "update public." not in lowered and "insert into public." not in lowered
            and "update retail_private.credit" not in lowered
            and "insert into retail_private.credit" not in lowered
            and lowered.count("alter table ") == 1
            and "alter table retail_private.ad_reels\n  add column motion_request_id uuid references "
                "retail_private.feature5_gpu_reels(id) on delete set null,\n"
                "  add column motion_allowed boolean not null default false;" in lowered
            and lowered.count("create or replace function ") == 1
            and "create or replace function retail_private.ad_reel_refund_open(p_shop uuid, p_request uuid)" in lowered
            and lowered.count(" to authenticated;") == 2
            and all(g.endswith(" to service_role;") or g in BROWSER_GRANTS for g in grants)
            and all(g in grants for g in BROWSER_GRANTS) and len(grants) == 5
            and "public.ad_reel_request(p_shop, p_source_asset, p_line, p_voice)" in lowered
            and lowered.count("insert into retail_private.feature5_gpu_reels(") == 1
            and "f.shop_id = r.shop_id and f.status in ('queued','running')" in lowered
            and ">= 3 then" in lowered
            and lowered.count("security definer") == 6
            and lowered.count("set search_path to ''") == 6,
            "Ad reel motion candidate must only link the capped motion queue and its credits")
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
do $adm_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'Ad reel motion already recorded'; end if;
 if to_regclass('{TABLE}') is null or to_regclass('retail_private.feature5_gpu_reels') is null
    or to_regprocedure('public.feature5_gpu_reel_request(uuid,uuid,text)') is null
    or to_regprocedure('public.ad_reel_request(uuid,uuid,text,text)') is null
    or to_regprocedure('{CREDIT[0]}') is null or to_regprocedure('{CREDIT[1]}') is null
    or exists (select 1 from pg_attribute where attrelid = '{TABLE}'::regclass and attname = 'motion_request_id')
 then raise exception 'Ad reel motion prerequisite absent'; end if;
end $adm_history$;
"""
    browser_ok = " or ".join(
        f"has_function_privilege('anon','{f}','EXECUTE') or not has_function_privilege('authenticated','{f}','EXECUTE')"
        for f in BROWSER)
    worker_ok = " or ".join(
        f"has_function_privilege('anon','{f}','EXECUTE') or has_function_privilege('authenticated','{f}','EXECUTE')"
        f" or not has_function_privilege('service_role','{f}','EXECUTE')" for f in WORKER)
    post = f"""
do $adm_acl$
begin
 if {browser_ok} or {worker_ok}
    or has_table_privilege('authenticated','{TABLE}','SELECT')
    or has_table_privilege('anon','{TABLE}','SELECT')
    or has_function_privilege('authenticated','retail_private.ad_reel_refund_open(uuid,uuid)','EXECUTE')
    or has_function_privilege('service_role','retail_private.ad_reel_refund_open(uuid,uuid)','EXECUTE')
 then raise exception 'Ad reel motion ACL mismatch'; end if;
end $adm_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("ADM_COMMITTED:" + identity) + ";\n")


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
 'motion_column',exists(select 1 from pg_attribute where attrelid = to_regclass('{TABLE}') and attname = 'motion_request_id'));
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
            and not catalog["motion_column"]
            and not any(r[:14] == VERSION for r in rows),
            "Ad reel motion prerequisite absent or already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("ADM_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("DEV ad reel motion option committed; ACL and ledger verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("Ad reel motion protected release blocked or uncertain; reconcile before retry") from None
