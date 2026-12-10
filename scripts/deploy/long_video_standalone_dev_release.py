"""Protected standalone story DEV release, using the reviewed atomic candidate."""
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

CANDIDATE = "supabase/candidates/long_video_standalone_20261211.sql"
VERSION = "20261211080000"
NAME = "long_video_standalone_release_bundle"
CONFIRM = "YES-LONG-VIDEO-STANDALONE-DEV-APPLY"
LEDGER_ROW = "20261208150000|long_video_story_release_bundle"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
WORKER = ("public.long_video_claim()", "public.ad_reel_claim()", "public.long_video_save(uuid,uuid,jsonb,text)")
BROWSER = ("public.long_video_draft(uuid,uuid[],text,text,integer,jsonb)", "public.long_video_approve(uuid)", "public.long_video_standalone_available()")
TABLE = "retail_private.long_videos"
REELS = "retail_private.ad_reels"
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
    require(path.is_file() and not path.is_symlink(), "Reviewed long video story candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 20_000, "Expected one exact atomic long video story candidate")
    lowered = sql.lower()
    grants = [x.strip() for x in lowered.splitlines() if x.strip().startswith("grant ")]
    expected = {"grant execute on function " + f + " to authenticated;" for f in BROWSER}
    expected |= {"grant execute on function " + f + " to service_role;" for f in WORKER[:2]}
    names = re.findall(r"(?im)^create (?:or replace )?function ([a-z_.]+)\(", sql)
    require(set(names) == {"public.ad_reel_claim", "public.long_video_claim",
                          "public.long_video_draft", "public.long_video_approve",
                          "public.long_video_standalone_available"}
            and len(names) == 5 and set(grants) == expected and len(grants) == 5
            and lowered.count("security definer") == 4 and lowered.count("set search_path to ''") == 5
            and lowered.count("alter table ") == 6
            and "drop table" not in lowered and "create table" not in lowered
            and "delete from " not in lowered and "update public." not in lowered
            and "v_source_ok := v_standalone" in lowered and "and not motion_allowed" in lowered
            and "credit_reserve" in lowered and "ad_reel_extend" in lowered
            and "v.reel_id = r.id" in lowered
            and "create or replace function public.ad_reel_request(" not in lowered
            and "to anon;" not in lowered, "Standalone candidate scope or authorization mismatch")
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
do $lvs_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'Standalone story already recorded'; end if;
 if to_regclass('{ASSETS}') is null or to_regclass('{REELS}') is null
    or to_regclass('{TABLE}') is null
    or to_regprocedure('retail_private.has_role(uuid,text[])') is null
 then raise exception 'Standalone story prerequisite absent'; end if;
end $lvs_history$;
"""
    worker_ok = " or ".join(
        f"has_function_privilege('anon','{f}','EXECUTE') or has_function_privilege('authenticated','{f}','EXECUTE')"
        f" or not has_function_privilege('service_role','{f}','EXECUTE')" for f in WORKER)
    browser_ok = " or ".join(f"has_function_privilege('anon','{f}','EXECUTE') or not has_function_privilege('authenticated','{f}','EXECUTE')" for f in BROWSER)
    post = f"""
do $lvs_acl$
begin
 if {worker_ok} or {browser_ok}
    or has_table_privilege('authenticated','{REELS}','INSERT')
    or has_table_privilege('anon','{REELS}','INSERT')
    or has_table_privilege('authenticated','{TABLE}','SELECT')
    or has_table_privilege('anon','{TABLE}','SELECT')
    or has_table_privilege('service_role','{TABLE}','SELECT')
 then raise exception 'Standalone story ACL mismatch'; end if;
end $lvs_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("LVST_COMMITTED:" + identity) + ";\n")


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
            and e.get("LVST_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("LVST_MAIN_SHA", ""))
            and e["LVST_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("LVST_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("LVST_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("LVST_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    base = psql(env, f"""begin read only;
select json_build_object(
 'assets',to_regclass('{ASSETS}') is not null,
 'has_role',to_regprocedure('retail_private.has_role(uuid,text[])') is not null,
 'ad_reels',to_regclass('{REELS}') is not null,
 'long_videos',to_regclass('{TABLE}') is not null);
commit;""").strip()
    catalog = json.loads(base)
    if args.inspect:
        print(json.dumps({"main_sha": e["LVST_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["LVST_HISTORY_SHA"], "Reviewed DEV history changed")
    require(LEDGER_ROW in rows and catalog["assets"] and catalog["has_role"]
            and catalog["ad_reels"] and catalog["long_videos"]
            and not any(r[:14] == VERSION for r in rows),
            "Standalone story prerequisite absent or already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("LVST_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    require(psql(env, "select public.long_video_standalone_available();").strip() == "t", "Capability RPC not verified")
    print("DEV standalone story committed; ACL, capability and ledger verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("Standalone story protected release blocked or uncertain; reconcile before retry") from None
