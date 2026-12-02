"""Protected, exact-main Feature 6 (social publishing) DEV database release.

The bundle is built from the 20 reviewed files in supabase/part2/pending/,
in filename order, as ONE atomic transaction. Default is an offline plan only.
``--emit`` prints the bundle for the disposable rehearsal. ``--inspect`` reads
fixed catalog facts in a read-only transaction. ``--apply`` runs the exact
bundle with a history guard, RLS/ACL checks and a migration-ledger row.
No social account, OAuth app, provider call or feature flag is touched:
the tables are created empty and every social route stays OFF.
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

SOURCE_DIR = "supabase/part2/pending"
SOURCE_COUNT = 20
# 20261201150000 is taken by the private-media backend-only release (#1299).
VERSION = "20261201170000"
NAME = "feature6_social_publishing_release_bundle"
CONFIRM = "YES-F6-SOCIAL-DEV-APPLY"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
# Retailer-visible tables: RLS on, never readable by anon.
PUBLIC_TABLES = ("public.social_accounts", "public.social_publish_jobs", "public.social_publish_audit")
# Server-only tables: never reachable by anon or authenticated.
PRIVATE_TABLES = (
    "retail_private.social_account_credentials", "retail_private.social_oauth_states",
    "retail_private.social_publish_attempts", "retail_private.social_publish_quota_ledger",
    "retail_private.social_publish_plan_limits", "retail_private.social_media_reviews",
    "retail_private.social_video_job_reviews", "retail_private.social_video_uploads",
    "retail_private.social_render_byte_receipts", "retail_private.social_video_rights_clearances",
)


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def quote(value):
    return "'" + value.replace("'", "''") + "'"


def array(values):
    return "array[" + ",".join(map(quote, values)) + "]::text[]"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def source_files():
    folder = ROOT / SOURCE_DIR
    files = sorted(folder.glob("*.sql"))
    require(len(files) == SOURCE_COUNT and all(
        f.is_file() and not f.is_symlink() and re.fullmatch(r"2026102319[0-9]{4}_p2_[a-z0-9_]+\.sql", f.name)
        for f in files), "Expected exactly the 20 reviewed Feature 6 SQL files")
    return files


def body(path):
    """The statements between a file's single top-level begin; and commit;."""
    lines = path.read_text(encoding="utf-8").splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == "begin;"]
    ends = [i for i, line in enumerate(lines) if line.strip() == "commit;"]
    require(len(starts) == 1 and len(ends) == 1 and starts[0] < ends[0]
            and not any(line.strip() for line in lines[ends[0] + 1:]),
            "Unexpected transaction shape in " + path.name)
    inner = "\n".join(lines[starts[0] + 1:ends[0]])
    require(not re.search(r"^\s*(begin|commit|rollback)\s*;", inner, re.I | re.M),
            "Nested transaction control in " + path.name)
    return inner


def build_bundle():
    parts = ["-- " + f.name + "\n" + body(f) for f in source_files()]
    sql = "-- Feature 6 social publishing DEV release bundle (generated, do not edit)\nbegin;\n" \
        + "\n\n".join(parts) + "\ncommit;\n"
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n")
            and len(sql.encode()) < 200_000, "Expected one exact atomic Feature 6 bundle")
    return sql, {"source_dir": SOURCE_DIR, "source_files": SOURCE_COUNT,
                 "bundle_sha256": digest(sql), "migration_version": VERSION,
                 "migration_name": NAME}


def parse_history(raw):
    rows = raw.strip().splitlines()
    require(0 < len(rows) <= 250 and all(ROW.fullmatch(x) for x in rows)
            and rows == sorted(rows) and len({x[:14] for x in rows}) == len(rows),
            "Unrecognized DEV history")
    return rows


def acl_check_sql():
    public = "\n".join(
        f"    or to_regclass('{t}') is null"
        f" or not (select relrowsecurity from pg_class where oid=to_regclass('{t}'))"
        f" or has_table_privilege('anon','{t}','SELECT')"
        f" or has_table_privilege('anon','{t}','INSERT,UPDATE,DELETE')"
        for t in PUBLIC_TABLES)
    private = "\n".join(
        f"    or to_regclass('{t}') is null"
        f" or has_table_privilege('anon','{t}','SELECT,INSERT,UPDATE,DELETE')"
        f" or has_table_privilege('authenticated','{t}','SELECT,INSERT,UPDATE,DELETE')"
        for t in PRIVATE_TABLES)
    return f"""
do $f6_acl$
begin
 if false
{public}
{private}
 then raise exception 'Feature 6 RLS/ACL mismatch'; end if;
end $f6_acl$;
"""


def release_sql(sql, rows, identity):
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n"),
            "Expected exact atomic bundle")
    guard = f"""
set local lock_timeout='10s';
set local statement_timeout='120s';
lock table supabase_migrations.schema_migrations in share row exclusive mode;
do $f6_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'Feature 6 social bundle already recorded'; end if;
end $f6_history$;
"""
    inner = sql.split("\nbegin;\n", 1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
              + quote(VERSION) + "," + quote(NAME) + "," + array([inner]) + ");")
    return (sql.replace("\nbegin;\n", "\nbegin;\n" + guard, 1).removesuffix("\ncommit;\n")
            + "\n" + acl_check_sql() + "\n" + ledger + "\ncommit;\nselect "
            + quote("F6_COMMITTED:" + identity) + ";\n")


def psql(env, sql):
    import dev_db_connection
    proc = subprocess.run(["psql", "-X", "-qAt", "-w", "-v", "ON_ERROR_STOP=1", "-f", "-"],
                          input=dev_db_connection.session_sql(env) + sql, text=True,
                          env=env, capture_output=True, timeout=240)
    if proc.returncode:
        print("DEV_DB_FAILURE_CATEGORY=" + dev_db_connection.failure_category(proc.stderr), flush=True)
        raise RuntimeError("Protected DEV SQL denied or uncertain; inspect audit before any retry")
    return proc.stdout


CATALOG = """begin read only;
select json_build_object(
 'shops',to_regclass('public.shops') is not null,
 'media_assets',to_regclass('public.media_assets') is not null,
 'render_jobs',to_regclass('public.render_jobs') is not null,
 'campaign_days',to_regclass('public.campaign_days') is not null,
 'private_schema',to_regnamespace('retail_private') is not null,
 'private_bucket',exists(select 1 from storage.buckets where id='retailgrowth-media' and not public),
 'social_accounts',to_regclass('public.social_accounts') is not null,
 'social_jobs',to_regclass('public.social_publish_jobs') is not null);
commit;"""


def main(argv=None):
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--inspect", action="store_true")
    mode.add_argument("--emit", action="store_true", help="print the bundle for disposable rehearsal")
    args = p.parse_args(argv)
    sql, plan = build_bundle()
    identity = plan["bundle_sha256"]
    if args.emit:
        sys.stdout.write(sql)
        return
    if not args.apply and not args.inspect:
        print(json.dumps(plan, sort_keys=True))
        return
    e = os.environ
    require(e.get("GITHUB_REPOSITORY") == "saifsiddiqui59/RetailGrowthAI"
            and e.get("GITHUB_REF") == "refs/heads/main"
            and e.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and e.get("F6_CONFIRM") == ("verify" if args.inspect else CONFIRM)
            and re.fullmatch("[a-f0-9]{40}", e.get("F6_MAIN_SHA", ""))
            and e["F6_MAIN_SHA"] == e.get("GITHUB_SHA"),
            "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("F6_BUNDLE_SHA") == identity
                and HEX.fullmatch(e.get("F6_HISTORY_SHA", ""))
                and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}", e.get("F6_BACKUP_REF", "")),
                "Reviewed bundle, history and verified backup required")
    import dev_db_connection
    env = dev_db_connection.pg_environment(e.get("RETAIL_SUPABASE_DB_URL", ""))
    rows = parse_history(psql(env, HISTORY))
    history_sha = digest("\n".join(rows) + "\n")
    catalog = json.loads(psql(env, CATALOG).strip())
    if args.inspect:
        print(json.dumps({"main_sha": e["F6_MAIN_SHA"], "bundle_sha256": identity,
                          "history_sha256": history_sha, "migration_count": len(rows),
                          "release_recorded": VERSION + "|" + NAME in rows, "catalog": catalog,
                          "hosted_mutated": False}, sort_keys=True))
        return
    require(history_sha == e["F6_HISTORY_SHA"], "Reviewed DEV history changed")
    require(all(catalog[k] for k in ("shops", "media_assets", "render_jobs", "campaign_days",
                                     "private_schema", "private_bucket"))
            and not catalog["social_accounts"] and not catalog["social_jobs"]
            and not any(r[:14] == VERSION for r in rows),
            "Feature 6 prerequisites absent or social tables already present")
    result = psql(env, release_sql(sql, rows, identity))
    require("F6_COMMITTED:" + identity in result, "Uncertain commit acknowledgement; do not replay")
    require(VERSION + "|" + NAME in parse_history(psql(env, HISTORY)),
            "Unconfirmed migration ledger; do not replay")
    print("Feature 6 DEV social tables committed; RLS/ACL and ledger verified; no feature activation")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("Feature 6 protected release blocked or uncertain; reconcile before retry") from None
