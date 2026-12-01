"""Credit schema release preparation. No hosted DDL or activation path.

Use the existing DEV connection verifier for read-only inventory. Rehearsal
uses actual PostgreSQL, exact candidate order, one transaction, local only.
F5 is required for a complete release manifest, but is not yet on main.
"""
import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from feature3_dev_candidate_release import pg_environment, sha, history_rows, HISTORY_SQL

ROOT=Path(__file__).resolve().parents[2]
DIR="supabase/candidates/"
BASE=tuple(DIR+x for x in (
 "feature1_credit_pilot_20261129.sql","feature1_attach_feature4_credit_hook_20261129.sql",
 "feature57_credit_coordinator_20261129.sql","feature7_private_video_review_20261130.sql",
 "feature7_credit_integration_20261130.sql"))
F5=DIR+"feature5_native_intents_20261130.sql"
REQUIRED=("public.shops","public.shop_subscriptions","public.shop_memberships","public.campaigns",
 "public.render_jobs","public.poster_jobs","public.feature3_gpu_jobs",
 "public.shop_ai_spend_reservations","public.feature4_cpu_render_jobs","public.media_assets",
 "storage.objects","storage.buckets")
HOOKS=(("public.campaigns","feature1_credit_campaign"),("public.render_jobs","feature1_credit_render"),
 ("public.poster_jobs","feature1_credit_poster"),("public.feature3_gpu_jobs","feature1_credit_gpu_image"),
 ("public.feature4_cpu_render_jobs","feature1_credit_cpu_render"),
 ("public.shop_ai_spend_reservations","feature1_credit_feature2_admission"))
PRIVATE=("retail_private.credit_controls","retail_private.credit_plan_allowances","retail_private.credit_rates",
 "retail_private.credit_wallets","retail_private.credit_reservations","retail_private.credit_grants",
 "retail_private.credit_rate_audit","retail_private.feature57_controls","retail_private.feature57_jobs",
 "retail_private.feature57_attempt_history","retail_private.feature7_video_sources",
 "retail_private.feature7_credit_dispatch")
PUBLIC=("public.feature7_private_reviews",)
def bundle(root=ROOT):
    missing=not (root/F5).is_file()
    entries=[]
    for path in BASE+(() if missing else (F5,)):
        raw=(root/path).read_bytes()
        if not 0<len(raw)<=65536: raise ValueError("Unexpected candidate size")
        match=re.fullmatch(r"(?is)(?:\s*--[^\n]*\n)*\s*begin\s*;\s*(.*?)\s*commit\s*;\s*",raw.decode("utf-8"))
        if not match or re.search(r"(?im)^\s*\\|\b(?:drop\s+(?:table|schema|database)|truncate\s+table|alter\s+system)\b",match[1]):
            raise ValueError("Unexpected candidate transaction structure")
        entries.append(dict(path=path,sha256=sha(raw),body=match[1]))
    manifest=[{k:v for k,v in item.items() if k!="body"} for item in entries]
    return dict(bundle_sha256=sha(json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()),
        files=manifest,complete=not missing,missing=[F5] if missing else [],authorized=False),entries

def lit(s): return "'"+s.replace("'","''")+"'"
def checks(complete, f7_preinstalled=False):
    # Detect partial installation rather than reapplying missing objects.
    tables=PRIVATE+PUBLIC+(("retail_private.feature5_native_intents",) if complete else ())
    rows=[("required "+t,"to_regclass("+lit(t)+") is not null") for t in REQUIRED]
    if f7_preinstalled:
        f7_tables=("retail_private.feature7_video_sources","public.feature7_private_reviews","retail_private.feature7_upload_rights")
        rows += [("required "+t,"to_regclass("+lit(t)+") is not null") for t in f7_tables]
        tables=tuple(t for t in tables if t not in f7_tables)
    rows += [("absent "+t,"to_regclass("+lit(t)+") is null") for t in tables]
    rows += [("absent "+t+"."+n,"not exists(select 1 from pg_trigger where tgrelid=to_regclass("+lit(t)+") and tgname="+lit(n)+" and not tgisinternal)") for t,n in HOOKS]
    rows += [("private media bucket","exists(select 1 from storage.buckets where id='retailgrowth-media' and not public)")]
    return "select jsonb_object_agg(label,ok) from (values "+",".join("("+lit(k)+","+v+")" for k,v in rows)+") as checks(label,ok);"
def assert_precheck(payload):
    x=json.loads(payload)
    if not isinstance(x,dict) or not x or not all(v is True for v in x.values()):
        raise ValueError("Schema preflight failed: "+",".join(k for k,v in x.items() if v is not True))
    return x
def verify_sql(complete, f7_preinstalled=False):
    tables=PRIVATE+PUBLIC+(("retail_private.feature5_native_intents",) if complete else ())
    arr=lambda seq:"array["+",".join(map(lit,seq))+"]::text[]"
    hooks=" and ".join("exists(select 1 from pg_trigger where tgrelid=to_regclass("+lit(t)+") and tgname="+lit(n)+" and tgenabled in ('O','A') and not tgisinternal)" for t,n in HOOKS)
    return f"""
do $verify$
declare t text; r text; f record;
begin
 foreach t in array {arr(tables)} loop
  if not exists(select 1 from pg_class where oid=to_regclass(t) and relrowsecurity)
  then raise exception 'Missing RLS: %',t; end if;
 end loop;
 foreach t in array {arr(tuple(t for t in tables if t.startswith("retail_private.") and not (f7_preinstalled and t=="retail_private.feature7_video_sources")))} loop
  foreach r in array array['anon','authenticated'] loop
   if has_table_privilege(r,t,'SELECT,INSERT,UPDATE,DELETE') then raise exception 'Browser private table access: %',t; end if;
  end loop;
 end loop;
 for f in select p.oid,p.proname from pg_proc p join pg_namespace n on n.oid=p.pronamespace
 where n.nspname='retail_private' and (p.proname like 'credit\\_%' escape '\\' or p.proname like 'feature57\\_%' escape '\\'
 or p.proname like 'feature7\\_credit\\_%' escape '\\' or p.proname like 'feature5\\_%' escape '\\')
 loop
  foreach r in array array['anon','authenticated','service_role'] loop
   if has_function_privilege(r,f.oid,'EXECUTE') then raise exception 'Private function exposed: %',f.proname; end if;
  end loop;
 end loop;
 if not ({hooks}) then raise exception 'Credit hook missing or disabled'; end if;
 if exists(select 1 from retail_private.credit_controls)
 or exists(select 1 from retail_private.feature57_controls)
 or exists(select 1 from retail_private.credit_wallets)
 or exists(select 1 from retail_private.credit_reservations)
 then raise exception 'Install must not opt in any shop or create billing rows'; end if;
end $verify$;
"""
def query(env,sql,transaction=False):
    args=["psql","-X","-qAt","-w","-v","ON_ERROR_STOP=1"]
    if transaction: args.append("--single-transaction")
    import dev_db_connection
    p=subprocess.run(args+["-f","-"],input=dev_db_connection.session_sql(env)+sql,text=True,env=env,capture_output=True,timeout=180)
    if p.returncode: raise RuntimeError("Credit SQL failed; no automatic replay"+("\\n"+p.stderr[-2000:] if env.get("PGHOST")=="127.0.0.1" else ""))
    return p.stdout.strip()
def local_env():
    if os.environ.get("RETAIL_DISPOSABLE_POSTGRES")!="1" or any(os.environ.get(k)!=v for k,v in
      {"PGHOST":"127.0.0.1","PGPORT":"54322","PGDATABASE":"postgres","PGUSER":"postgres"}.items()):
        raise ValueError("Explicit disposable local database required")
    if not os.environ.get("PGPASSWORD"): raise ValueError("Local password missing")
    return {k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","LC_ALL","PGHOST","PGPORT","PGDATABASE","PGUSER","PGPASSWORD")}
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("manifest","rehearse","hosted-preflight"))
    mode=parser.parse_args().mode
    manifest,items=bundle()
    print(json.dumps(manifest,sort_keys=True),flush=True)
    if mode=="manifest": return
    if mode=="rehearse":
        env=local_env()
        assert_precheck(query(env,checks(manifest["complete"])))
        query(env,"set local lock_timeout='10s'; set local statement_timeout='60s';\n"+"\n".join(x["body"] for x in items)+verify_sql(manifest["complete"]),transaction=True)
        # Prove that the same bundle cannot be accidentally reinstalled.
        try: assert_precheck(query(env,checks(manifest["complete"])))
        except ValueError: print("PASS: repeat installation rejected")
        else: raise AssertionError("Repeat installation accepted")
        print("PASS: disposable schema installed, RLS and hooks verified, all controls absent; no hosted writes")
        return
    if os.environ.get("GITHUB_REPOSITORY")!="saifsiddiqui59/RetailGrowthAI" or os.environ.get("GITHUB_REF")!="refs/heads/main" or os.environ.get("GITHUB_EVENT_NAME")!="workflow_dispatch":
        raise ValueError("Protected main-only DEV read-only inventory required")
    env=pg_environment(os.environ.get("RETAIL_SUPABASE_DB_URL",""))
    env["PGOPTIONS"]="-c default_transaction_read_only=on -c statement_timeout=15000"
    rows=history_rows(query(env,HISTORY_SQL))
    versions={p.name.split("_",1)[0] for p in (ROOT/"supabase/migrations").glob("*.sql")}
    if not versions<={r.split("|")[0] for r in rows}: raise ValueError("Missing canonical migrations")
    result=assert_precheck(query(env,checks(manifest["complete"])))
    print(json.dumps({"schema_checks":result,"history_sha256":sha(("\n".join(rows)+"\n").encode()),"migration_count":len(rows),"activation_authorized":False}))
    if not manifest["complete"]: raise ValueError("F5 native candidate not integrated: complete bundle unavailable")
if __name__=="__main__": main()
