"""Protected credit schema release; no tenant opt-in, GPU, provider calls or deletion.

Reuse the F7 owner's exact existing release receipt. Main-only apply requires
completed CI, reviewed hashes/history and a protected verified backup reference.
Never retry an uncertain database commit; run postdeploy read-only instead.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from credit_dev_release_readiness import (
    ROOT, bundle, checks, verify_sql, query, lit, local_env, assert_precheck,
    pg_environment, sha, history_rows, HISTORY_SQL,
)
VERSION="20261130160000"
NAME="credit_pilot_feature57_release_bundle"
F7_VERSION="20261130150000"
F7_NAME="feature7_private_video_review_release_bundle"
F7_SOURCE="supabase/candidates/feature7_private_video_review_20261130.sql"

def arr(values):
    return "array["+",".join(map(lit,values))+"]::text[]"

def receipt(version,name,bodies):
    return "exists(select 1 from supabase_migrations.schema_migrations where version="+lit(version)+" and name="+lit(name)+" and statements="+arr(bodies)+")"

def f7_source():
    sys.path.insert(0,str(ROOT/"scripts/deploy"))
    from feature7_private_release_bundle import build_bundle
    sql,plan=build_bundle(ROOT)
    if sql.count("\nbegin;\n")!=1 or not sql.endswith("\ncommit;\n"):
        raise ValueError("Unexpected F7 bundle envelope")
    return plan["bundle_sha256"],sql.split("\nbegin;\n",1)[1].removesuffix("\ncommit;\n")

def manifest_and_entries():
    manifest,items=bundle()
    if not manifest["complete"]:
        raise ValueError("F5 native candidate is not integrated")
    f7_hash,f7_body=f7_source()
    entries=[i for i in items if i["path"]!=F7_SOURCE]
    identity={"version":VERSION,"name":NAME,"f7_prerequisite_sha256":f7_hash,
              "files":[{k:v for k,v in i.items() if k!="body"} for i in entries]}
    identity["release_sha256"]=sha(json.dumps(identity,sort_keys=True,separators=(",",":")).encode())
    return identity,entries,f7_body

def gate(e,identity):
    if (e.get("GITHUB_REPOSITORY")!="saifsiddiqui59/RetailGrowthAI"
        or e.get("GITHUB_REF")!="refs/heads/main" or e.get("GITHUB_EVENT_NAME")!="workflow_dispatch"
        or e.get("CREDIT_CONFIRM")!="YES-CREDIT-DEV-SCHEMA"
        or not re.fullmatch("[a-f0-9]{40}",e.get("CREDIT_MAIN_SHA","")) or e.get("CREDIT_MAIN_SHA")!=e.get("GITHUB_SHA")
        or e.get("CREDIT_BUNDLE_SHA")!=identity
        or not re.fullmatch("[a-f0-9]{64}",e.get("CREDIT_HISTORY_SHA",""))
        or not re.fullmatch("[A-Za-z0-9_.:/-]{8,200}",e.get("CREDIT_BACKUP_REF",""))
        or e.get("CREDIT_BACKUP_REF")!=e.get("CREDIT_VERIFIED_BACKUP_REF")):
        raise ValueError("Exact reviewed main, bundle, history and verified protected backup required")

def release_sql(entries,rows,complete,f7_body=None):
    pre=checks(complete,f7_body is not None).rstrip(";")
    f7_assert="" if f7_body is None else (
        "if not "+receipt(F7_VERSION,F7_NAME,[f7_body])+" then raise exception 'F7 predecessor receipt differs'; end if;")
    guard="do $credit_release$ declare j jsonb; begin "
    guard+="if (select array_agg(version||'|'||name order by version) from supabase_migrations.schema_migrations) is distinct from "+arr(rows)+" then raise exception 'Reviewed history changed'; end if; "
    guard+="if exists(select 1 from supabase_migrations.schema_migrations where version="+lit(VERSION)+" or name="+lit(NAME)+") then raise exception 'Credit release already recorded'; end if; "
    guard+="j:=("+pre+"); if exists(select 1 from jsonb_each(j) where value is distinct from 'true'::jsonb) then raise exception 'Credit preflight changed'; end if; "
    guard+=f7_assert+" end $credit_release$;"
    bodies=[i["body"] for i in entries]
    ledger="insert into supabase_migrations.schema_migrations(version,name,statements) values ("+lit(VERSION)+","+lit(NAME)+","+arr(bodies)+");"
    return "\n".join(["set local lock_timeout='10s'; set local statement_timeout='60s';",
        "lock table supabase_migrations.schema_migrations in share row exclusive mode;",
        guard,*bodies,verify_sql(complete,f7_body is not None),ledger])

def verify_receipt(env,entries,complete,f7_preinstalled):
    if query(env,"select "+receipt(VERSION,NAME,[i["body"] for i in entries])+";")!="t":
        raise RuntimeError("Credit migration receipt absent or uncertain; do not replay")
    query(env,verify_sql(complete,f7_preinstalled))

def rehearse():
    manifest,entries=bundle()
    env=local_env()
    rows=history_rows(query(env,HISTORY_SQL))
    assert_precheck(query(env,checks(manifest["complete"])))
    # The predecessor is now integrated on main. Exercise the exact F7
    # protected release transaction and receipt against the local database.
    sys.path.insert(0,str(ROOT/"scripts/deploy"))
    from feature7_protected_dev_release import build_bundle, release_sql as f7_release_sql
    f7_sql, f7_plan=build_bundle(ROOT)
    f7_identity, f7_body=f7_source()
    if f7_plan["bundle_sha256"]!=f7_identity:
        raise AssertionError("F7 source identity changed")
    result=query(env,f7_release_sql(f7_sql,rows,f7_identity))
    if "F7_COMMITTED:"+f7_identity not in result:
        raise AssertionError("Missing local F7 commit receipt")
    if query(env,"select "+receipt(F7_VERSION,F7_NAME,[f7_body])+";")!="t":
        raise AssertionError("F7 predecessor receipt mismatch")
    rows=history_rows(query(env,HISTORY_SQL))
    entries=[i for i in entries if i["path"]!=F7_SOURCE]
    assert_precheck(query(env,checks(manifest["complete"],True)))
    # A wrong predecessor receipt must roll back before creating any credit schema.
    try:
        query(env,release_sql(entries,rows,manifest["complete"],f7_body+"\n-- mismatch"),transaction=True)
    except RuntimeError:
        assert_precheck(query(env,checks(manifest["complete"],True)))
    else:
        raise AssertionError("Incorrect F7 receipt accepted")
    query(env,release_sql(entries,rows,manifest["complete"],f7_body),transaction=True)
    verify_receipt(env,entries,manifest["complete"],True)
    try: assert_precheck(query(env,checks(manifest["complete"],True)))
    except ValueError: print("PASS: repeat installation rejected")
    else: raise AssertionError("Repeat installation accepted")
    print("PASS: real disposable atomic schema, migration ledger and default-off checks; complete="+str(manifest["complete"]))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("rehearse","preflight","apply","postdeploy"))
    mode=parser.parse_args().mode
    if mode=="rehearse": return rehearse()
    e=os.environ
    if (e.get("GITHUB_REPOSITORY")!="saifsiddiqui59/RetailGrowthAI"
        or e.get("GITHUB_REF")!="refs/heads/main" or e.get("GITHUB_EVENT_NAME")!="workflow_dispatch"):
        raise ValueError("Protected exact-main DEV workflow required")
    plan,entries,f7_body=manifest_and_entries()
    print(json.dumps(plan,sort_keys=True),flush=True)
    if mode=="apply": gate(e,plan["release_sha256"])
    env=pg_environment(e.get("RETAIL_SUPABASE_DB_URL",""))
    ro=dict(env,PGOPTIONS=(env.get("PGOPTIONS","")+" -c default_transaction_read_only=on -c statement_timeout=15000").strip())
    rows=history_rows(query(ro,HISTORY_SQL))
    required={p.name.split("_",1)[0] for p in (ROOT/"supabase/migrations").glob("*.sql")}
    if not required<={r.split("|")[0] for r in rows}: raise ValueError("Missing canonical migrations")
    if query(ro,"select "+receipt(F7_VERSION,F7_NAME,[f7_body])+";")!="t":
        raise ValueError("Exact protected F7 review/fences predecessor receipt required")
    if mode!="postdeploy":
        result=assert_precheck(query(ro,checks(True,True)))
        if any(row.startswith(VERSION+"|") or row.endswith("|"+NAME) for row in rows):
            raise ValueError("Existing credit migration ledger")
        history=sha(("\n".join(rows)+"\n").encode())
        print(json.dumps({"schema_checks":result,"history_sha256":history,"activation_authorized":False}),flush=True)
        if mode=="preflight": return
        if e["CREDIT_HISTORY_SHA"]!=history: raise ValueError("Reviewed history changed")
        query(env,release_sql(entries,rows,True,f7_body),transaction=True)
    verify_receipt(ro,entries,True,True)
    print("PASS: exact credit migration receipt, schema ACL, hooks and default-OFF; activation remains separate")

if __name__=="__main__":
    try: main()
    except (ValueError,RuntimeError,OSError,ImportError,subprocess.TimeoutExpired) as exc:
        # Hosted query() redacts database output; local rehearsal retains details.
        print("BLOCKED: "+str(exc) if os.environ.get("RETAIL_DISPOSABLE_POSTGRES")=="1" else
              "BLOCKED or uncertain protected release; reconcile exact preflight/receipt before retry",file=sys.stderr)
        raise SystemExit(2) from None
