"""Protected, exact-main F7 DEV release. Default is an offline plan only.
The protected environment reviewer must independently verify backup and history.
No automatic retry, arbitrary SQL, credential logging, or hosted feature enablement.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import subprocess
from urllib.parse import urlsplit, unquote
from feature7_private_release_bundle import ROOT, DEV_PROJECT, build_bundle

VERSION = "20261130150000"
NAME = "feature7_private_video_review_release_bundle"
HEX = re.compile(r"[a-f0-9]{64}")
ROW = re.compile(r"[0-9]{14}\|[a-z0-9_]+")
HISTORY = "select version||'|'||name from supabase_migrations.schema_migrations order by version;"
SERVICE = (
    "public.feature7_read_upload_generation(uuid,uuid,text)",
    "public.feature7_read_upload_rights(uuid,uuid,text,uuid,timestamptz)",
    "public.feature7_register_verified_video(uuid,uuid,text,text,text,bigint,integer,text,uuid,timestamptz)",
    "public.feature7_stage_verified_review(uuid,uuid,uuid,text,text,jsonb,uuid[])",
    "public.feature7_current_approved_review(uuid,uuid,uuid,uuid,text,text)",
)
ACTOR = (
    "public.feature7_decide_private_review(uuid,integer,text,text,text,boolean)",
    "public.feature7_review_source(uuid,uuid,integer,text,text)",
)
def require(ok, msg):
    if not ok:
        raise ValueError(msg)
def quote(v):
    return "'" + v.replace("'", "''") + "'"
def array(values):
    return "array[" + ",".join(map(quote, values)) + "]::text[]"
def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()
def parse_history(raw):
    rows = raw.strip().splitlines()
    require(0 < len(rows) <= 250 and all(ROW.fullmatch(x) for x in rows)
            and rows == sorted(rows) and len({x[:14] for x in rows}) == len(rows),
            "Unrecognized DEV history")
    return rows
def pg_environment(uri):
    u = urlsplit(uri)
    allowed = {"db."+DEV_PROJECT+".supabase.co": "postgres",
               "aws-0-ap-northeast-1.pooler.supabase.com": "postgres."+DEV_PROJECT}
    require(u.scheme in ("postgres", "postgresql") and u.hostname in allowed
            and unquote(u.username or "") == allowed[u.hostname] and u.port == 5432
            and u.path == "/postgres" and bool(u.password) and not u.fragment and not u.query,
            "Exact DEV direct/session connection required")
    env = {k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","LC_ALL")}
    env.update(PGHOST=u.hostname, PGPORT="5432", PGDATABASE="postgres",
        PGUSER=allowed[u.hostname], PGPASSWORD=unquote(u.password),
        PGSSLMODE="verify-full", PGSSLROOTCERT="/etc/ssl/certs/ca-certificates.crt",
        PGCONNECT_TIMEOUT="15")
    return env
def psql(env, sql):
    proc = subprocess.run(["psql","-X","-qAt","-w","-v","ON_ERROR_STOP=1","-f","-"],
        input=sql, text=True, env=env, capture_output=True, timeout=180)
    if proc.returncode:
        raise RuntimeError("Protected DEV SQL denied or uncertain; inspect audit before any retry")
    return proc.stdout
def release_sql(sql, rows, identity):
    require(sql.count("\nbegin;\n") == 1 and sql.endswith("\ncommit;\n"),
            "Expected exact atomic bundle")
    guard = f"""
set local lock_timeout='10s';
set local statement_timeout='60s';
lock table supabase_migrations.schema_migrations in share row exclusive mode;
do $f7_history$
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations)
     is distinct from {array(rows)} then raise exception 'Reviewed history changed'; end if;
 if exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'F7 release already recorded'; end if;
end $f7_history$;
"""
    post = f"""
do $f7_acl$
declare f text; t text;
begin
 foreach t in array array['public.feature7_private_reviews','retail_private.feature7_video_sources','retail_private.feature7_upload_rights'] loop
   if not exists(select 1 from pg_class where oid=to_regclass(t) and relrowsecurity)
     or has_table_privilege('anon',t,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
     or has_table_privilege('authenticated',t,'INSERT,UPDATE,DELETE,TRUNCATE')
   then raise exception 'F7 table RLS or ACL mismatch'; end if;
 end loop;
 if not has_table_privilege('authenticated','public.feature7_private_reviews','SELECT')
    or has_table_privilege('authenticated','retail_private.feature7_video_sources','SELECT')
    or has_table_privilege('authenticated','retail_private.feature7_upload_rights','SELECT')
    or has_table_privilege('service_role','retail_private.feature7_upload_rights','SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
    or not exists(select 1 from storage.buckets where id='retailgrowth-media' and not public)
 then raise exception 'F7 private data ACL mismatch'; end if;
 foreach f in array {array(SERVICE)} loop
   if to_regprocedure(f) is null or not has_function_privilege('service_role',f,'EXECUTE')
      or has_function_privilege('anon',f,'EXECUTE') or has_function_privilege('authenticated',f,'EXECUTE')
   then raise exception 'F7 service RPC ACL mismatch'; end if;
 end loop;
 foreach f in array {array(ACTOR)} loop
   if to_regprocedure(f) is null or not has_function_privilege('authenticated',f,'EXECUTE')
      or has_function_privilege('anon',f,'EXECUTE') or has_function_privilege('service_role',f,'EXECUTE')
   then raise exception 'F7 actor RPC ACL mismatch'; end if;
 end loop;
end $f7_acl$;
"""
    # Keep the exact reviewed source statements in the same migration-history
    # transaction; the outer guard/ledger is not a second independent mutation.
    body = sql.split("\nbegin;\n",1)[1].removesuffix("\ncommit;\n")
    ledger = ("insert into supabase_migrations.schema_migrations(version,name,statements) values ("
        +quote(VERSION)+","+quote(NAME)+","+array([body])+");")
    return sql.replace("\nbegin;\n","\nbegin;\n"+guard,1).removesuffix("\ncommit;\n") + "\n" + post + "\n" + ledger + "\ncommit;\nselect " + quote("F7_COMMITTED:"+identity) + ";\n"
def main(argv=None):
    p=argparse.ArgumentParser()
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--apply",action="store_true")
    mode.add_argument("--inspect",action="store_true")
    args=p.parse_args(argv)
    sql, plan = build_bundle()
    identity=plan["bundle_sha256"]
    if not args.apply and not args.inspect:
        print(json.dumps({**plan,"migration_version":VERSION,"migration_name":NAME},sort_keys=True))
        return
    e=os.environ
    require(e.get("GITHUB_REPOSITORY")=="saifsiddiqui59/RetailGrowthAI"
        and e.get("GITHUB_REF")=="refs/heads/main"
        and e.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
        and e.get("F7_CONFIRM")==("verify" if args.inspect else "YES-F7-DEV-APPLY")
        and re.fullmatch("[a-f0-9]{40}",e.get("F7_MAIN_SHA",""))
        and e["F7_MAIN_SHA"]==e.get("GITHUB_SHA"),
        "Protected exact-main DEV workflow required")
    if args.apply:
        require(e.get("F7_BUNDLE_SHA")==identity
            and HEX.fullmatch(e.get("F7_HISTORY_SHA",""))
            and re.fullmatch("[A-Za-z0-9_.:/-]{8,200}",e.get("F7_BACKUP_REF","")),
            "Reviewed bundle, history and independently verified backup required")
    env=pg_environment(e.get("RETAIL_SUPABASE_DB_URL",""))
    rows=parse_history(psql(env,HISTORY))
    history_sha=digest("\n".join(rows)+"\n")
    required={p.name.split("_",1)[0] for p in (ROOT/"supabase/migrations").glob("*.sql")}
    if args.inspect:
        # Only fixed, non-secret catalog facts. One read-only transaction.
        status=psql(env, """begin read only;
select json_build_object('reviews',to_regclass('public.feature7_private_reviews') is not null,
 'sources',to_regclass('retail_private.feature7_video_sources') is not null,
 'rights',to_regclass('retail_private.feature7_upload_rights') is not null,
 'private_bucket',exists(select 1 from storage.buckets where id='retailgrowth-media' and not public));
commit;""").strip()
        print(json.dumps({"main_sha":e["F7_MAIN_SHA"],"bundle_sha256":identity,
            "history_sha256":history_sha,"migration_count":len(rows),
            "base_migrations_present":required<={r[:14] for r in rows},
            "release_recorded":VERSION+"|"+NAME in rows,"catalog":json.loads(status),
            "backup_verified":False,"hosted_mutated":False},sort_keys=True))
        return
    require(history_sha==e["F7_HISTORY_SHA"],"Reviewed DEV history changed")
    require(required<={r[:14] for r in rows} and not any(r[:14]==VERSION for r in rows),
            "Missing base migration or existing F7 release")
    result=psql(env,release_sql(sql,rows,identity))
    require("F7_COMMITTED:"+identity in result,"Uncertain commit acknowledgement; do not replay")
    after=parse_history(psql(env,HISTORY))
    require(VERSION+"|"+NAME in after,"Unconfirmed migration ledger; do not replay")
    print("F7 DEV private review migration committed; ACL and ledger verified; no feature activation")
if __name__=="__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        raise SystemExit("F7 protected release blocked or uncertain; reconcile before retry") from None
