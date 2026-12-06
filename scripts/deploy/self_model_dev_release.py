"""Protected, exact-main DEV release of "My model" (a shop owner's own consented try-on model).

Default is an offline plan only. ``--inspect`` reads fixed catalog facts in a
read-only transaction; ``--apply`` runs the exact reviewed candidate inside
one transaction with a history guard, ACL checks and a migration-ledger row.
The candidate adds two private tables (models with a consent record, and
their photo links), a private consent-text helper and five RPCs: the browser
may read the consent text, save, revoke and pick the default (OWNER only, own "owned" uploads,
consent ticked) and list (OWNER/EDITOR, no object paths); only the service
role may read an ACTIVE model's private references. Feature 3's synthetic
model library is untouched. It starts nothing. Normally dispatched by the
automatic DEV release.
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

CANDIDATE = "supabase/candidates/self_model_20261206.sql"
VERSION = "20261206050000"
NAME = "self_model_release_bundle"
CONFIRM = "YES-SELF-MODEL-DEV-APPLY"
LEDGER_ROW = "20261206040000|ad_reel_motion_release_bundle"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
BROWSER = ("public.self_model_consent()", "public.self_model_save(uuid,text,jsonb,boolean,text)",
           "public.self_models(uuid)", "public.self_model_revoke(uuid,uuid)",
           "public.self_model_set_default(uuid,uuid)")
WORKER = ("public.self_model_refs(uuid,uuid,text)",)
TABLES = ("retail_private.self_models", "retail_private.self_model_photos")
HELPER = "retail_private.self_model_consent_text()"
ASSETS = "public.media_assets"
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
    require(path.is_file() and not path.is_symlink(), "Reviewed own-model candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 40_000, "Expected one exact atomic own-model candidate")
    lowered = sql.lower()
    grants = [x.strip() for x in lowered.splitlines() if x.strip().startswith("grant ")]
    require("drop " not in lowered and "alter table " not in lowered
            and "create or replace" not in lowered and "to anon" not in lowered
            and "update public." not in lowered and "insert into public." not in lowered
            and "delete from public." not in lowered
            and "feature3_models" not in lowered and "platform" not in lowered
            and "retail_private.credit" not in lowered
            and lowered.count("create table ") == 2
            and all("create table " + t + " (" in lowered for t in TABLES)
            and all("revoke all on " + t + " from public, anon, authenticated, service_role;" in lowered
                    for t in TABLES)
            and "revoke all on function " + HELPER + " from public, anon, authenticated, service_role;" in lowered
            and lowered.count(" to authenticated;") == 5
            and all(g.endswith(" to service_role;") or g in BROWSER_GRANTS for g in grants)
            and all(g in grants for g in BROWSER_GRANTS) and len(grants) == 6
            and "has_role(p_shop, array['owner'])" in lowered
            and "a.created_by = v_uid and a.license_name = 'owned'" in lowered
            and lowered.count("security definer") == 6
            and lowered.count("set search_path to ''") == 7,
            "Own-model candidate must stay shop-private, owner-consented and service-role read only")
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
do $slf_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'Own model already recorded'; end if;
 if to_regclass('{ASSETS}') is null or to_regclass('{TABLES[0]}') is not null
    or to_regclass('{TABLES[1]}') is not null
    or to_regprocedure('retail_private.has_role(uuid,text[])') is null
    or to_regprocedure('extensions.digest(bytea,text)') is null
 then raise exception 'Own model prerequisite absent'; end if;
end $slf_history$;
"""
    browser_ok = " or ".join(
        f"has_function_privilege('anon','{f}','EXECUTE') or not has_function_privilege('authenticated','{f}','EXECUTE')"
        for f in BROWSER)
    worker_ok = " or ".join(
        f"has_function_privilege('anon','{f}','EXECUTE') or has_function_privilege('authenticated','{f}','EXECUTE')"
        f" or not has_function_privilege('service_role','{f}','EXECUTE')" for f in WORKER)
    post = f"""
do $slf_acl$
begin
 if {browser_ok} or {worker_ok}
    or has_table_privilege('authenticated','{TABLES[0]}','SELECT')
    or has_table_privilege('anon','{TABLES[0]}','SELECT')
    or has_table_privilege('service_role','{TABLES[0]}','SELECT')
    or has_table_privilege('authenticated','{TABLES[1]}','SELECT')
    or has_table_privilege('anon','{TABLES[1]}','SELECT')
    or has_table_privilege('service_role','{TABLES[1]}','SELECT')
    or has_function_privilege('authenticated','{HELPER}','EXECUTE')
    or has_function_privilege('service_role','{HELPER}','EXECUTE')
 then raise exception 'Own model ACL mismatch'; end if;
end $slf_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("SLF_COMMITTED:" + identity) + ";\n")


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
            and e.get("SLF_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("SLF_MAIN_SHA", ""))
            and e["SLF_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("SLF_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("SLF_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("SLF_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    base = psql(env, f"""begin read only;
select json_build_object(
 'assets',to_regclass('{ASSETS}') is not null,
 'has_role',to_regprocedure('retail_private.has_role(uuid,text[])') is not null,
 'self_models',to_regclass('{TABLES[0]}') is not null);
commit;""").strip()
    catalog = json.loads(base)
    if args.inspect:
        print(json.dumps({"main_sha": e["SLF_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["SLF_HISTORY_SHA"], "Reviewed DEV history changed")
    require(LEDGER_ROW in rows and catalog["assets"] and catalog["has_role"]
            and not catalog["self_models"]
            and not any(r[:14] == VERSION for r in rows),
            "Own model prerequisite absent or already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("SLF_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("DEV own model (My model) committed; ACL and ledger verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("Own model protected release blocked or uncertain; reconcile before retry") from None
