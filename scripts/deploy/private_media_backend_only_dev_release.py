"""Protected, exact-main DEV release: registered private media becomes backend-only.

Drops the storage SELECT policy that let a member's browser read registered
retailgrowth-media objects directly (Smart CDN caches that decision, so a
revoked member kept getting bytes for up to ~60 s). Reads now go through the
private-media Edge Function or server-key signing after a membership check.
Unregistered (orphan) uploads stay readable by OWNER/EDITOR so cleanup works.

Default is an offline plan. ``--inspect`` is read-only. ``--apply`` runs the
exact reviewed candidate in one transaction with a history guard, an exact
before-state check, an after-state check and a migration-ledger row.
Policy-only change, no data touched; rollback SQL is printed in the plan.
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

CANDIDATE = "supabase/candidates/private_media_backend_only_20261201.sql"
VERSION = "20261201150000"
NAME = "private_media_backend_only_release_bundle"
CONFIRM = "YES-PRIVATE-MEDIA-BACKEND-ONLY-DEV-APPLY"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
OLD = "retailgrowth_media_read"
NEW = "retailgrowth_media_orphan_read"
KEEP = ("feature3_generated_private_delete_only_service", "feature3_generated_private_insert_only_service",
        "feature3_generated_private_update_only_service", "retailgrowth_media_delete",
        "retailgrowth_media_insert")
ROLLBACK = ("begin;\ndrop policy if exists " + NEW + " on storage.objects;\n"
            "create policy " + OLD + " on storage.objects for select to authenticated using "
            "(bucket_id = 'retailgrowth-media' and retail_private.has_role("
            "retail_private.media_path_shop(name), array['OWNER','EDITOR','VIEWER']));\ncommit;\n")
STATE = """select json_build_object(
 'old_read', exists(select 1 from pg_policies where schemaname='storage' and tablename='objects'
   and policyname='{old}' and cmd='SELECT' and permissive='PERMISSIVE'),
 'old_read_qual_ok', coalesce((select qual ~ 'has_role\\(retail_private\\.media_path_shop\\(name\\), ARRAY\\[''OWNER''::text, ''EDITOR''::text, ''VIEWER''::text\\]\\)'
   from pg_policies where schemaname='storage' and tablename='objects' and policyname='{old}'), false),
 'new_read', exists(select 1 from pg_policies where schemaname='storage' and tablename='objects'
   and policyname='{new}' and cmd='SELECT' and permissive='PERMISSIVE' and roles='{{authenticated}}'),
 'select_policies', (select count(*) from pg_policies where schemaname='storage' and tablename='objects'
   and cmd in ('SELECT','ALL') and permissive='PERMISSIVE'),
 'kept', (select count(*) from pg_policies where schemaname='storage' and tablename='objects'
   and policyname = any({keep})),
 'media_assets', to_regclass('public.media_assets') is not null,
 'has_role', to_regprocedure('retail_private.has_role(uuid,text[])') is not null,
 'media_path_shop', to_regprocedure('retail_private.media_path_shop(text)') is not null)"""


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def quote(value):
    return "'" + value.replace("'", "''") + "'"


def array(values):
    return "array[" + ",".join(map(quote, values)) + "]::text[]"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def state_sql():
    return STATE.format(old=OLD, new=NEW, keep=array(KEEP))


def build_bundle():
    path = ROOT / CANDIDATE
    require(path.is_file() and not path.is_symlink(), "Reviewed private-media candidate missing")
    sql = path.read_text(encoding="utf-8")
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 16_000, "Expected one exact atomic private-media candidate")
    lowered = sql.lower()
    require("drop policy if exists " + OLD in lowered and "create policy " + NEW in lowered
            and not re.search(r"\b(delete\s+from|update\s+\w|truncate|drop\s+table|grant|alter\s+table)\b", lowered),
            "Candidate must be policy-only")
    return sql, {"candidate": CANDIDATE, "bundle_sha256": digest(sql), "migration_version": VERSION,
                 "migration_name": NAME, "rollback_sql": ROLLBACK}


def parse_history(raw):
    rows = raw.strip().splitlines()
    require(0 < len(rows) <= 250 and all(ROW.fullmatch(x) for x in rows)
            and rows == sorted(rows) and len({x[:14] for x in rows}) == len(rows),
            "Unrecognized DEV history")
    return rows


def release_sql(sql, rows, identity):
    guard = f"""
set local lock_timeout='10s';
set local statement_timeout='60s';
lock table supabase_migrations.schema_migrations in share row exclusive mode;
do $pm_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'Private-media backend-only release already recorded'; end if;
end $pm_history$;
"""
    post = f"""
do $pm_after$
declare s json := ({state_sql()});
begin
 if (s->>'old_read')::boolean or not (s->>'new_read')::boolean
    or (s->>'select_policies')::int <> 1 or (s->>'kept')::int <> {len(KEEP)}
 then raise exception 'Private-media policy state mismatch after apply'; end if;
end $pm_after$;
"""
    body = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([body]) + ");")
    return (sql.split("\nbegin;\n", 1)[0] + "\nbegin;\n" + guard + body + "\n" + post + "\n" + ledger + "\ncommit;\nselect "
            + quote("PM_COMMITTED:" + identity) + ";\n")


def psql(env, sql):
    import dev_db_connection
    proc = subprocess.run(["psql", "-X", "-qAt", "-w", "-v", "ON_ERROR_STOP=1", "-f", "-"],
                          input=dev_db_connection.session_sql(env) + sql, text=True,
                          env=env, capture_output=True, timeout=180)
    if proc.returncode:
        print("DEV_DB_FAILURE_CATEGORY=" + dev_db_connection.failure_category(proc.stderr), flush=True)
        raise RuntimeError("Protected DEV SQL denied or uncertain; inspect before any retry")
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
            and e.get("PM_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("PM_MAIN_SHA", ""))
            and e["PM_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("PM_BUNDLE_SHA") == identity and HEX.fullmatch(e.get("PM_HISTORY_SHA", "")),
                "Reviewed bundle and history required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    state = json.loads(psql(env, "begin read only;\n" + state_sql() + ";\ncommit;").strip())
    if args.inspect:
        print(json.dumps({"main_sha": e["PM_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "state": state,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["PM_HISTORY_SHA"], "Reviewed DEV history changed")
    require(state["old_read"] and state["old_read_qual_ok"] and not state["new_read"]
            and state["select_policies"] == 1 and state["kept"] == len(KEEP)
            and state["media_assets"] and state["has_role"] and state["media_path_shop"]
            and not any(r[:14] == VERSION for r in rows),
            "Unexpected storage policy state or release already recorded")
    result = psql(env, release_sql(sql, rows, identity))
    require("PM_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("Private media is backend-only on DEV; policy state and ledger verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("Private-media protected release blocked or uncertain; reconcile before retry") from None
