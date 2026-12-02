"""Protected, exact-main DEV release of the Feature 2 hard global AI USD cap.

Default is an offline plan only. ``--inspect`` reads fixed catalog facts in a
read-only transaction; ``--apply`` runs the exact reviewed candidate inside
one transaction with a history guard, ACL checks and a migration-ledger row.
The candidate only ADDS a spend guard (owner-approved USD 5 total on DEV) on
the existing AI reservation ledger. No model call, budget grant or activation.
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

CANDIDATE = "supabase/candidates/feature2_ai_global_cap_20261202.sql"
VERSION = "20261202050000"
NAME = "feature2_ai_global_cap_release_bundle"
CONFIRM = "YES-F2-AI-CAP-DEV-APPLY"
LEDGER_ROW = "20261026194000|feature2_ai_cost_ledger"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
CAP = "retail_private.feature2_ai_global_cap"
GUARD = "retail_private.feature2_ai_enforce_global_cap()"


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
    require(path.is_file() and not path.is_symlink(), "Reviewed F2 AI cap candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 32_000, "Expected one exact atomic F2 AI cap candidate")
    lowered = sql.lower()
    require(" delete " not in lowered and "grant " not in lowered and "drop " not in lowered
            and "cap_usd <= 5" in lowered and "values (5, now())" in lowered,
            "F2 AI cap candidate must only add a USD 5 guard")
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
do $f2cap_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'F2 AI cap already recorded'; end if;
 if to_regclass('public.shop_ai_spend_reservations') is null
    or to_regclass('{CAP}') is not null
 then raise exception 'F2 AI ledger prerequisite absent or cap present'; end if;
end $f2cap_history$;
"""
    post = f"""
do $f2cap_acl$
begin
 if to_regprocedure('{GUARD}') is null
    or (select cap_usd from {CAP}) is distinct from 5
    or has_table_privilege('authenticated','{CAP}','SELECT')
    or has_table_privilege('service_role','{CAP}','UPDATE')
    or has_function_privilege('authenticated','{GUARD}','EXECUTE')
    or not exists(select 1 from pg_catalog.pg_trigger t where t.tgname='feature2_ai_global_cap_guard'
                  and t.tgrelid='public.shop_ai_spend_reservations'::regclass and t.tgenabled='O')
 then raise exception 'F2 AI cap ACL or trigger mismatch'; end if;
end $f2cap_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("F2CAP_COMMITTED:" + identity) + ";\n")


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
            and e.get("F2CAP_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("F2CAP_MAIN_SHA", ""))
            and e["F2CAP_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("F2CAP_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("F2CAP_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("F2CAP_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    base = psql(env, f"""begin read only;
select json_build_object(
 'ledger',to_regclass('public.shop_ai_spend_reservations') is not null,
 'cap',to_regclass('{CAP}') is not null);
commit;""").strip()
    catalog = json.loads(base)
    if args.inspect:
        print(json.dumps({"main_sha": e["F2CAP_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["F2CAP_HISTORY_SHA"], "Reviewed DEV history changed")
    require(LEDGER_ROW in rows and catalog["ledger"]
            and not catalog["cap"] and not any(r[:14] == VERSION for r in rows),
            "F2 AI ledger prerequisite absent or cap already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("F2CAP_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("F2 DEV AI global USD 5 cap committed; ACL, trigger and ledger verified; no model call")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("F2 AI cap protected release blocked or uncertain; reconcile before retry") from None
