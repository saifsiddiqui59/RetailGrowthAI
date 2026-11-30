"""Explicit protected DEV-only Feature3 candidate release, one transaction.

Default prints exact reviewed bundle identity; never connects. Apply requires
main-only workflow dispatch, protected environment, independently reviewed
history/bundle/SHA and verified backup reference. No arbitrary SQL/target.
Existing canonical 31 migrations remain untouched; the approved bundle is
recorded atomically as one new migration ledger entry. No automatic retry.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit, unquote
from urllib.request import Request, build_opener, HTTPRedirectHandler

ROOT=Path(__file__).resolve().parents[2]
FILES=("supabase/proposals/feature3_current_model_review_20261029.sql",
       "supabase/proposals/feature3_operator_evidence_read_20261029.sql",
       "supabase/candidates/feature3_vton_job_pin_20261129.sql")
PROJECT="jeearzffnjbvghwjjjrf"
NAME="feature3_reviewed_private_gpu_candidate_bundle"
VERSION="20261130120000"
FUNCTIONS=("public.feature3_read_current_model_review(uuid,uuid,text)",
           "public.feature3_read_gpu_private_evidence(uuid,uuid,uuid)",
           "public.feature3_reserve_vton_job(uuid,uuid,uuid,integer,text,uuid,numeric,jsonb)",
           "public.feature3_read_vton_pin(uuid,uuid,uuid)")
HEX=re.compile(r"[a-f0-9]{64}")
ROW=re.compile(r"[0-9]{14}\|[a-z0-9_]+")
def sha(raw):return hashlib.sha256(raw).hexdigest()
def bundle(root=ROOT):
    items=[]
    for name in FILES:
        raw=(root/name).read_bytes()
        if not 0<len(raw)<=65536:raise ValueError("Unexpected candidate size")
        text=raw.decode("utf-8")
        m=re.fullmatch(r"(?is)(?:\s*--[^\n]*\n)*\s*begin\s*;\s*(.*?)\s*commit\s*;\s*",text)
        if m is None or re.search(r"(?im)^\s*\\|\b(?:drop\s+(?:table|schema|database)|truncate\s+table|alter\s+system)\b",m[1]):
            raise ValueError("Nontransactional or destructive candidate")
        items.append({"path":name,"sha256":sha(raw),"body":m[1]})
    identity=sha(json.dumps([{"path":x["path"],"sha256":x["sha256"]} for x in items],
        sort_keys=True,separators=(",",":")).encode())
    return identity,items
def pg_environment(uri):
    u=urlsplit(uri)
    allowed={"db."+PROJECT+".supabase.co":"postgres",
             "aws-0-ap-northeast-1.pooler.supabase.com":"postgres."+PROJECT}
    if (u.scheme not in ("postgres","postgresql") or u.hostname not in allowed
            or unquote(u.username or "")!=allowed[u.hostname] or u.port!=5432
            or u.path!="/postgres" or not u.password or u.fragment or u.query):
        raise ValueError("Exact RetailGrowthAI DEV direct/session connection required")
    env={k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","LC_ALL")}
    env.update(PGHOST=u.hostname,PGPORT="5432",PGDATABASE="postgres",PGUSER=allowed[u.hostname],
               PGPASSWORD=unquote(u.password),PGSSLMODE="verify-full",
               PGSSLROOTCERT="/etc/ssl/certs/ca-certificates.crt",PGCONNECT_TIMEOUT="15")
    return env
HISTORY_SQL="select version||'|'||name from supabase_migrations.schema_migrations order by version;"
def history_rows(raw):
    rows=raw.strip().splitlines()
    if (not rows or len(rows)>150 or not all(ROW.fullmatch(x) for x in rows)
            or len({x.split("|")[0] for x in rows})!=len(rows) or rows!=sorted(rows)):
        raise ValueError("Unrecognized DEV migration history")
    return rows
def literal(s):return "'"+s.replace("'","''")+"'"
def sql_for(items,rows,identity):
    expected="array["+(",".join(map(literal,rows)))+"]::text[]"
    functions="array["+(",".join(map(literal,FUNCTIONS)))+"]::text[]"
    bodies=[x["body"] for x in items]
    checks=f"""
do $guard$
declare f text; r text;
begin
 if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations) is distinct from {expected}
 then raise exception 'Reviewed migration history changed'; end if;
 if to_regclass('retail_private.feature3_vton_job_pins') is not null
 or exists(select 1 from supabase_migrations.schema_migrations where version='{VERSION}' or name='{NAME}')
 then raise exception 'Partial or already applied Feature3 bundle'; end if;
 foreach f in array {functions} loop
   if to_regprocedure(f) is not null then raise exception 'Partial Feature3 RPC installation'; end if;
 end loop;
end $guard$;
"""
    post=f"""
do $verify$
declare f text; r text;
begin
 if not exists(select 1 from pg_class where oid='retail_private.feature3_vton_job_pins'::regclass and relrowsecurity)
 then raise exception 'Missing pin RLS'; end if;
 foreach r in array array['anon','authenticated','service_role'] loop
   if has_table_privilege(r,'retail_private.feature3_vton_job_pins','SELECT,INSERT,UPDATE,DELETE')
   then raise exception 'Unexpected direct table access'; end if;
 end loop;
 foreach f in array {functions} loop
   if to_regprocedure(f) is null or not has_function_privilege('service_role',f,'EXECUTE')
      or has_function_privilege('anon',f,'EXECUTE') or has_function_privilege('authenticated',f,'EXECUTE')
   then raise exception 'Unexpected RPC grants'; end if;
 end loop;
end $verify$;
"""
    # The ledger is written in the same transaction; never claim success on lost ACK.
    ledger="insert into supabase_migrations.schema_migrations(version,name,statements) values ("+literal(VERSION)+","+literal(NAME)+",array["+(",".join(map(literal,bodies)))+"]::text[]);"
    return "\n".join(["set local lock_timeout='10s'; set local statement_timeout='60s';",
        "lock table supabase_migrations.schema_migrations in share row exclusive mode;",
        checks,*bodies,post,ledger,"select 'FEATURE3_BUNDLE_COMMITTED_CANDIDATE:"+identity+"';"])
def psql(env,sql,*,transaction=False):
    args=["psql","-X","-qAt","-w","-v","ON_ERROR_STOP=1"]
    if transaction:args.append("--single-transaction")
    p=subprocess.run(args+["-f","-"],input=sql,text=True,env=env,capture_output=True,timeout=180)
    if p.returncode:raise RuntimeError("DEV SQL command failed; inspect protected DB audit before any retry")
    return p.stdout
# Managed backup metadata is evidence of a completed recovery point, not a
# restore drill. Do not download database contents or print management responses.
BACKUPS_URL = "https://api.supabase.com/v1/projects/" + PROJECT + "/database/backups"
BACKUP_MAX_AGE = timedelta(hours=24)
class NoBackupRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def validate_managed_backup(payload, reference, now):
    match = re.fullmatch(r"managed:([1-9][0-9]{0,15})", reference)
    if not match or int(match[1]) > 9007199254740991:
        raise ValueError("Exact reviewed managed backup ID required")
    if not isinstance(payload, dict) or not isinstance(payload.get("backups"), list):
        raise ValueError("Unrecognized managed backup inventory")
    rows = payload["backups"]
    if len(rows) > 10000 or any(not isinstance(r, dict) for r in rows):
        raise ValueError("Unrecognized managed backup inventory")
    selected = [r for r in rows if type(r.get("id")) is int and r["id"] == int(match[1])]
    if len(selected) != 1:
        raise ValueError("Reviewed managed backup is absent or ambiguous")
    row = selected[0]
    if row.get("status") != "COMPLETED" or type(row.get("is_physical_backup")) is not bool:
        raise ValueError("Reviewed managed backup is not completed")
    stamp = row.get("inserted_at")
    if not isinstance(stamp, str) or len(stamp) > 64:
        raise ValueError("Unrecognized backup timestamp")
    try:
        created = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if created.tzinfo is None:
            raise ValueError
        age = now - created
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Unrecognized backup timestamp") from None
    if not timedelta(0) <= age <= BACKUP_MAX_AGE:
        raise ValueError("Reviewed managed backup is stale or future-dated")
    return {"id": row["id"], "inserted_at": created.astimezone(timezone.utc).isoformat()}

def verify_managed_backup(reference, token):
    if not token or len(token) > 4096 or any(c.isspace() for c in token):
        raise ValueError("Protected project-scoped backup read token required")
    request = Request(BACKUPS_URL, headers={"Authorization": "Bearer " + token,
                      "Accept": "application/json"}, method="GET")
    try:
        with build_opener(NoBackupRedirect()).open(request, timeout=20) as response:
            if response.status != 200 or response.geturl() != BACKUPS_URL:
                raise ValueError
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError
            payload = json.loads(raw)
    except Exception:
        raise RuntimeError("Managed backup inventory unavailable; no SQL release attempted") from None
    return validate_managed_backup(payload, reference, datetime.now(timezone.utc))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    identity,items=bundle()
    if not args.apply:
        print(json.dumps({"project":PROJECT,"version":VERSION,"bundle_sha256":identity,
             "files":[{k:v for k,v in x.items() if k!="body"} for x in items],"authorized":False}))
        return
    e=os.environ
    if (e.get("GITHUB_REPOSITORY")!="saifsiddiqui59/RetailGrowthAI" or e.get("GITHUB_REF")!="refs/heads/main"
            or e.get("GITHUB_EVENT_NAME")!="workflow_dispatch" or e.get("F3_CONFIRM")!="YES-F3-DEV-APPLY"
            or not re.fullmatch("[a-f0-9]{40}",e.get("F3_MAIN_SHA",""))
            or e.get("F3_MAIN_SHA")!=e.get("GITHUB_SHA") or e.get("F3_BUNDLE_SHA")!=identity
            or not HEX.fullmatch(e.get("F3_HISTORY_SHA",""))
            or not re.fullmatch(r"managed:[1-9][0-9]{0,15}",e.get("F3_BACKUP_REF",""))):
        raise ValueError("Protected exact-main, reviewed bundle/history and verified backup gate required")
    env=pg_environment(e.get("RETAIL_SUPABASE_DB_URL",""))
    rows=history_rows(psql(env,HISTORY_SQL))
    if sha(("\n".join(rows)+"\n").encode())!=e["F3_HISTORY_SHA"]:
        raise ValueError("Hosted migration history does not match reviewed snapshot")
    required={p.name.split("_",1)[0] for p in (ROOT/"supabase/migrations").glob("*.sql")}
    if not required<={r.split("|")[0] for r in rows} or any(r.startswith(VERSION+"|") for r in rows):
        raise ValueError("Missing base migration or already released")
    backup=verify_managed_backup(e["F3_BACKUP_REF"],e.get("F3_BACKUP_READ_TOKEN",""))
    print("Feature3 reviewed managed backup metadata verified; restore not exercised", flush=True)
    result=psql(env,sql_for(items,rows,identity),transaction=True)
    if "FEATURE3_BUNDLE_COMMITTED_CANDIDATE:"+identity not in result:
        raise RuntimeError("Uncertain transaction result; do not replay")
    after=history_rows(psql(env,HISTORY_SQL))
    if after != sorted([*rows, VERSION+"|"+NAME]):
        raise RuntimeError("Unconfirmed migration ledger; do not replay")
    print("Feature3 DEV candidate bundle applied and ACL/ledger verified; GPU flags unchanged")
if __name__=="__main__":main()
