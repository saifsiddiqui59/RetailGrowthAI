"""Protected, exact-main DEV release of the Feature 7 "I own this video" owner-rights record.

Default is an offline plan only. ``--inspect`` reads fixed catalog facts in a
read-only transaction; ``--apply`` runs the exact reviewed candidate inside
one transaction with a history guard, ACL checks and a migration-ledger row.
The candidate only ADDS a private declaration table, the declared request RPC
for browsers and one service-only worker RPC that records the owner-rights row.
It closes the undeclared request RPC to browsers. No render, credit or model call.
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

CANDIDATE = "supabase/candidates/feature7_owner_rights_20261202.sql"
VERSION = "20261202140000"
NAME = "feature7_owner_rights_release_bundle"
CONFIRM = "YES-F7-OWNER-RIGHTS-DEV-APPLY"
LEDGER_ROW = "20261202100000|feature7_auto_edit_requests_release_bundle"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
TABLE = "retail_private.feature7_owner_rights_declarations"
REQUESTS = "retail_private.feature7_auto_edit_requests"
RIGHTS = "retail_private.feature7_upload_rights"
OLD_REQUEST = "public.feature7_request_auto_edit(uuid,uuid,text)"
REQUEST = "public.feature7_request_owned_auto_edit(uuid,uuid,text,boolean)"
WORKER = ("public.feature7_auto_edit_provision_rights(uuid,uuid,uuid,text,text)",)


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
    require(path.is_file() and not path.is_symlink(), "Reviewed F7 owner-rights candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 32_000, "Expected one exact atomic F7 owner-rights candidate")
    lowered = sql.lower()
    require(" delete " not in lowered and "drop " not in lowered and "alter table public." not in lowered
            and "grant execute on function public.feature7_request_owned_auto_edit(uuid,uuid,text,boolean) to authenticated;" in lowered
            and "revoke execute on function public.feature7_request_auto_edit(uuid,uuid,text) from authenticated;" in lowered
            and lowered.count(" to authenticated;") == 1
            and "to anon" not in lowered,
            "F7 owner-rights candidate must stay additive and service-only except the declared request")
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
do $f7own_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'F7 owner-rights already recorded'; end if;
 if to_regclass('{REQUESTS}') is null
    or to_regclass('{RIGHTS}') is null
    or to_regclass('{TABLE}') is not null
 then raise exception 'F7 auto-edit prerequisite absent or owner-rights present'; end if;
end $f7own_history$;
"""
    worker = " or ".join(f"has_function_privilege('authenticated','{w}','EXECUTE') or not has_function_privilege('service_role','{w}','EXECUTE')"
                         for w in WORKER)
    post = f"""
do $f7own_acl$
begin
 if has_table_privilege('authenticated','{TABLE}','SELECT')
    or has_table_privilege('service_role','{TABLE}','SELECT')
    or has_function_privilege('anon','{REQUEST}','EXECUTE')
    or not has_function_privilege('authenticated','{REQUEST}','EXECUTE')
    or has_function_privilege('authenticated','{OLD_REQUEST}','EXECUTE')
    or has_table_privilege('service_role','{RIGHTS}','INSERT')
    or {worker}
 then raise exception 'F7 owner-rights ACL mismatch'; end if;
end $f7own_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("F7OWN_COMMITTED:" + identity) + ";\n")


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
            and e.get("F7OWN_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("F7OWN_MAIN_SHA", ""))
            and e["F7OWN_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("F7OWN_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("F7OWN_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("F7OWN_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    base = psql(env, f"""begin read only;
select json_build_object(
 'requests',to_regclass('{REQUESTS}') is not null,
 'rights',to_regclass('{RIGHTS}') is not null,
 'declarations',to_regclass('{TABLE}') is not null);
commit;""").strip()
    catalog = json.loads(base)
    if args.inspect:
        print(json.dumps({"main_sha": e["F7OWN_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["F7OWN_HISTORY_SHA"], "Reviewed DEV history changed")
    require(LEDGER_ROW in rows and catalog["requests"] and catalog["rights"]
            and not catalog["declarations"] and not any(r[:14] == VERSION for r in rows),
            "F7 auto-edit prerequisite absent or owner-rights already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("F7OWN_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("F7 DEV owner-rights record committed; ACL and ledger verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("F7 owner-rights protected release blocked or uncertain; reconcile before retry") from None
