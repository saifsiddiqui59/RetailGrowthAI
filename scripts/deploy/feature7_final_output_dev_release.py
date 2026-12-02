"""Protected, exact-main F7 DEV release of the final-output registry candidate.

Default is an offline plan only. ``--inspect`` reads fixed catalog facts in a
read-only transaction; ``--apply`` runs the exact reviewed candidate inside
one transaction with a history guard, ACL checks and a migration-ledger row.
No automatic retry, arbitrary SQL, credential logging or feature activation.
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

CANDIDATE = "supabase/candidates/feature7_final_output_registry_20261201.sql"
VERSION = "20261201130000"
NAME = "feature7_final_output_registry_release_bundle"
CONFIRM = "YES-F7-FINAL-OUTPUT-DEV-APPLY"
CREDIT_ROW = "20261130160000|credit_pilot_feature57_release_bundle"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
FINISH = "retail_private.feature7_finish_with_output(uuid,uuid,uuid,uuid,bigint,text)"
READ = "public.feature7_final_output(uuid,uuid,uuid,uuid,uuid)"
WORKER = ("public.feature7_worker_claim(uuid,uuid)", "public.feature7_worker_review(uuid,uuid,uuid)",
          "public.feature7_worker_record_dispatch(uuid,uuid,uuid)",
          "public.feature7_worker_finish(uuid,uuid,uuid,uuid,bigint,text)",
          "public.feature7_worker_finish_error(uuid,uuid,uuid,text,text)",
          "public.feature7_worker_pending(integer)",
          "public.feature7_attach_review_draft(uuid,uuid,text)",
          "public.feature7_worker_approved_edit(uuid,uuid,uuid)",
          "public.feature7_worker_register_output(uuid,uuid,uuid,bigint,text)")
REQUEST = "public.feature7_request_edit_render(uuid)"
MINE = "public.feature7_my_final_output(uuid)"
CREDIT_FINISH = "retail_private.feature7_credit_finish_private(uuid,uuid,uuid,uuid,bigint,text)"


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
    require(path.is_file() and not path.is_symlink(), "Reviewed F7 final-output candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 64_000, "Expected one exact atomic F7 final-output candidate")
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
do $f7o_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'F7 final-output registry already recorded'; end if;
end $f7o_history$;
"""
    worker_acl = "\n".join(
        f"    or to_regprocedure('{w}') is null or not has_function_privilege('service_role','{w}','EXECUTE')\n"
        f"    or has_function_privilege('anon','{w}','EXECUTE') or has_function_privilege('authenticated','{w}','EXECUTE')"
        for w in WORKER)
    post = f"""
do $f7o_acl$
begin
 if to_regprocedure('{FINISH}') is null
    or to_regprocedure('{READ}') is null
    or has_function_privilege('anon','{FINISH}','EXECUTE')
    or has_function_privilege('authenticated','{FINISH}','EXECUTE')
    or has_function_privilege('service_role','{FINISH}','EXECUTE')
    or not has_function_privilege('service_role','{READ}','EXECUTE')
    or has_function_privilege('anon','{READ}','EXECUTE')
    or has_function_privilege('authenticated','{READ}','EXECUTE')
    or to_regprocedure('{REQUEST}') is null or not has_function_privilege('authenticated','{REQUEST}','EXECUTE')
    or has_function_privilege('anon','{REQUEST}','EXECUTE') or has_function_privilege('service_role','{REQUEST}','EXECUTE')
    or to_regprocedure('{MINE}') is null or not has_function_privilege('authenticated','{MINE}','EXECUTE')
    or has_function_privilege('anon','{MINE}','EXECUTE') or has_function_privilege('service_role','{MINE}','EXECUTE')
{worker_acl}
 then raise exception 'F7 final-output ACL mismatch'; end if;
end $f7o_acl$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("F7O_COMMITTED:" + identity) + ";\n")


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
            and e.get("F7O_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("F7O_MAIN_SHA", ""))
            and e["F7O_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("F7O_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("F7O_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("F7O_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    base = psql(env, f"""begin read only;
select json_build_object(
 'credit_finish',to_regprocedure('{CREDIT_FINISH}') is not null,
 'feature57_jobs',to_regclass('retail_private.feature57_jobs') is not null,
 'reviews',to_regclass('public.feature7_private_reviews') is not null,
 'registry',to_regclass('retail_private.feature7_final_outputs') is not null);
commit;""").strip()
    catalog = json.loads(base)
    if args.inspect:
        print(json.dumps({"main_sha": e["F7O_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["F7O_HISTORY_SHA"], "Reviewed DEV history changed")
    require(CREDIT_ROW in rows and catalog["credit_finish"] and catalog["feature57_jobs"]
            and catalog["reviews"] and not catalog["registry"]
            and not any(r[:14] == VERSION for r in rows),
            "F7 credit prerequisite absent or final-output registry already released")
    result = psql(env, release_sql(sql, rows, identity))
    require("F7O_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("F7 DEV final-output registry committed; ACL and ledger verified; no feature activation")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("F7 final-output protected release blocked or uncertain; reconcile before retry") from None
