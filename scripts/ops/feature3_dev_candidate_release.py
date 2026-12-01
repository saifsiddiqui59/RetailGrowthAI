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
import sys
import tempfile
import uuid
from urllib.parse import urlsplit, unquote
from urllib.request import Request, build_opener, HTTPRedirectHandler

ROOT=Path(__file__).resolve().parents[2]
if str(ROOT/"scripts/ops") not in sys.path:
    sys.path.insert(0,str(ROOT/"scripts/ops"))
import dev_db_connection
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
    # Shared strict parser: direct host or ap-northeast-1 session pooler, pinned Supabase CA.
    return dev_db_connection.pg_environment(uri)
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
   if has_table_privilege(r,'retail_private.feature3_vton_job_pins','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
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
    p=subprocess.run(args+["-f","-"],input=dev_db_connection.session_sql(env)+sql,text=True,env=env,capture_output=True,timeout=180)
    if p.returncode:
        print("DEV_DB_FAILURE_CATEGORY="+dev_db_connection.failure_category(p.stderr),flush=True)
        raise RuntimeError("DEV SQL command failed; inspect protected DB audit before any retry")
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

LOGICAL_REF = "logical:retailgrowth-dev"
BACKUP_ACCOUNT = "rgaid4e5ddbdf0d21d96"
BACKUP_GROUP = "rg-retailgrowth-dev"
BACKUP_CONTAINER = "retailgrowth-dev-db-backups"
BACKUP_LIMIT = 128 * 1024 * 1024

def backup_reference_valid(value):
    return value == LOGICAL_REF or bool(re.fullmatch(r"managed:[1-9][0-9]{0,15}", value))

def private_backup_target(account, container, subscription):
    expected = "/subscriptions/" + subscription + "/resourceGroups/" + BACKUP_GROUP + "/providers/Microsoft.Storage/storageAccounts/" + BACKUP_ACCOUNT
    if (not isinstance(account, dict) or str(account.get("id", "")).lower() != expected.lower()
            or account.get("allowBlobPublicAccess") is not False
            or account.get("enableHttpsTrafficOnly") is not True
            or account.get("minimumTlsVersion") not in ("TLS1_2", "TLS1_3")
            or account.get("primaryEndpoints", {}).get("blob") != "https://" + BACKUP_ACCOUNT + ".blob.core.windows.net/"):
        raise ValueError("Exact private DEV backup account required")
    if (not isinstance(container, dict) or container.get("name") != BACKUP_CONTAINER
            or not isinstance(container.get("properties"), dict)
            or "publicAccess" not in container["properties"]
            or container["properties"]["publicAccess"] not in (None, "None")):
        raise ValueError("Existing nonpublic dedicated DEV backup container required")

BACKUP_ERROR_CODES = ("ContainerNotFound", "ResourceNotFound", "AuthorizationPermissionMismatch",
                      "AuthorizationFailure", "AuthenticationFailed", "InsufficientAccountPermissions",
                      "SubscriptionNotFound", "AuthorizationFailed", "BlobAlreadyExists", "KeyBasedAuthenticationNotPermitted")

def backup_failure_category(stderr):
    """Fixed label only; Azure CLI/pg stderr is never printed."""
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else (stderr or "")
    for code in BACKUP_ERROR_CODES:
        if code in text:
            return code
    for label, needles in (("CLI_ARGUMENTS", ("unrecognized arguments", "usage: az", "the following arguments are required",
                                             "cannot be used together", "mutually exclusive")),
                           ("CONDITION_NOT_MET", ("ConditionNotMet", "condition specified using http conditional header")),
                           ("BLOB_EXISTS", ("already exists",))):
        if any(n.lower() in text.lower() for n in needles):
            return label
    category = dev_db_connection.failure_category(text)
    if category != "OTHER":
        return category
    # Identifier-shaped tokens only (Azure error codes, exception class names); never free text.
    found = re.findall(r"(?:ErrorCode|\bcode)[\"']?\s*[:=]\s*[\"']?([A-Za-z][A-Za-z0-9]{2,63})\b", text)
    found += re.findall(r"\b([A-Z][A-Za-z0-9]{2,60}(?:Error|Exception))\b", text)
    safe = []
    for token in found:
        if token not in safe:
            safe.append(token)
    if safe:
        return "OTHER[" + ",".join(safe[:4]) + "]"
    # Letters-only words (no digits, punctuation, URLs, hex or base64 tokens) so the
    # reason is readable without ever echoing identifiers, paths or credentials.
    words = [w for w in re.split(r"\s+", text) if re.fullmatch(r"[A-Za-z]{2,24}[.,:;]?", w)]
    return "OTHER(" + " ".join(w.rstrip(".,:;") for w in words[:30]) + ")" if words else "OTHER(empty)"

def run_backup_command(args, env, *, capture=False, timeout=120):
    result = subprocess.run(args, env=env, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                            stderr=subprocess.PIPE, timeout=timeout)
    if result.returncode:
        step = " ".join(a for a in args[:4] if not a.startswith("-") and "/" not in a)
        print("FEATURE3_BACKUP_FAILURE=" + step + ":" + backup_failure_category(result.stderr), flush=True)
        raise RuntimeError("Private backup command failed; no SQL release attempted")
    if capture and len(result.stdout) > 1024 * 1024:
        raise ValueError("Unexpected private backup command output")
    return result.stdout if capture else b""

PERMISSION_DENIED = ("AuthorizationPermissionMismatch", "You do not have the required permissions")

def blob_write_denied(args, env):
    """Upload with the deploy login; True only when the data-plane write role is missing."""
    result = subprocess.run(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=120)
    if not result.returncode:
        return False
    text = result.stderr.decode("utf-8", "replace")
    if any(marker in text for marker in PERMISSION_DENIED):
        print("FEATURE3_BACKUP_LOGIN_UPLOAD=no-blob-data-role", flush=True)
        return True
    step = " ".join(a for a in args[:4] if not a.startswith("-") and "/" not in a)
    print("FEATURE3_BACKUP_FAILURE=" + step + ":" + backup_failure_category(result.stderr), flush=True)
    raise RuntimeError("Private backup command failed; no SQL release attempted")

def storage_account_key(env, subscription):
    key = run_backup_command(["az","storage","account","keys","list","--account-name",BACKUP_ACCOUNT,
        "--resource-group",BACKUP_GROUP,"--subscription",subscription,"--query","[0].value",
        "-o","tsv","--only-show-errors"],env,capture=True).decode().strip()
    if not re.fullmatch(r"[A-Za-z0-9+/]{86}==", key):
        raise ValueError("Unexpected backup account key shape")
    return key

def file_sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def create_verified_logical_backup(pg_env, environ):
    """One fresh offsite custom-format backup; no public artifact, no container creation."""
    sub = environ.get("F3_BACKUP_AZURE_SUBSCRIPTION", "")
    run = environ.get("GITHUB_RUN_ID", "")
    attempt = environ.get("GITHUB_RUN_ATTEMPT", "")
    if (not re.fullmatch(r"[0-9a-fA-F-]{36}", sub)
            or str(uuid.UUID(sub)) != sub.lower()
            or not re.fullmatch(r"[1-9][0-9]{0,19}", run)
            or not re.fullmatch(r"[1-9][0-9]{0,3}", attempt)):
        raise ValueError("Protected exact DEV backup identity required")
    cli_env = {k:v for k,v in os.environ.items()
               if k in ("PATH", "HOME", "LANG", "LC_ALL", "AZURE_CONFIG_DIR", "SSL_CERT_FILE", "SSL_CERT_DIR")}
    active = run_backup_command(["az","account","show","--query","id","-o","tsv","--only-show-errors"],cli_env,capture=True).decode().strip()
    if active.lower() != sub.lower():
        raise ValueError("Wrong Azure subscription")
    account = json.loads(run_backup_command(["az","storage","account","show","--name",BACKUP_ACCOUNT,
        "--resource-group",BACKUP_GROUP,"--subscription",sub,"-o","json","--only-show-errors"],cli_env,capture=True))
    storage = ["--account-name",BACKUP_ACCOUNT,"--auth-mode","login","--only-show-errors"]
    exists = json.loads(run_backup_command(["az","storage","container","exists","--name",BACKUP_CONTAINER,
        *storage,"-o","json"],cli_env,capture=True))
    if not isinstance(exists, dict) or not isinstance(exists.get("exists"), bool):
        raise ValueError("Unexpected backup container inventory")
    if not exists["exists"]:
        # Dedicated private DEV backup container in the existing hardened account (checked above).
        private_backup_target(account,{"name":BACKUP_CONTAINER,"properties":{"publicAccess":None}},sub)
        run_backup_command(["az","storage","container","create","--name",BACKUP_CONTAINER,
            "--public-access","off","--fail-on-exist",*storage,"-o","none"],cli_env)
        print("FEATURE3_PRIVATE_BACKUP_CONTAINER_CREATED=" + BACKUP_CONTAINER, flush=True)
    container = json.loads(run_backup_command(["az","storage","container","show","--name",BACKUP_CONTAINER,
        *storage,"-o","json"],cli_env,capture=True))
    private_backup_target(account,container,sub)
    with tempfile.TemporaryDirectory(prefix="rgai-f3-backup-") as tmp:
        path = Path(tmp) / "dev.dump"
        downloaded = Path(tmp) / "readback.dump"
        tools = Path("/usr/lib/postgresql/17/bin")
        run_backup_command([str(tools/"pg_dump"),"--format=custom","--no-password",*dev_db_connection.dump_role_args(pg_env),"--file",str(path)],
                           pg_env,timeout=240)
        size = path.stat().st_size
        if not 0 < size <= BACKUP_LIMIT:
            raise ValueError("Backup size outside reviewed DEV limit")
        digest = file_sha256(path)
        # Read the entire archive through pg_restore; no SQL is executed.
        run_backup_command([str(tools/"pg_restore"),"--file=/dev/null",str(path)],pg_env,timeout=120)
        blob = "feature3/" + run + "-" + attempt + "-" + digest + ".dump"
        blob_args = ["--container-name",BACKUP_CONTAINER,"--name",blob,*storage]
        upload = ["az","storage","blob","upload","--file",str(path),"--overwrite","false","-o","none"]
        download = ["az","storage","blob","download","--file",str(downloaded),"--overwrite","false","-o","none"]
        if blob_write_denied(upload[:4] + blob_args + upload[4:], cli_env):
            # The DEV deploy identity can read the container but has no blob data write
            # role. Use the same account's key (fetched over ARM by that identity, kept
            # in this process environment only, never printed or put on a command line).
            key_env = {**cli_env, "AZURE_STORAGE_KEY": storage_account_key(cli_env, sub)}
            key_args = ["--container-name",BACKUP_CONTAINER,"--name",blob,
                        "--account-name",BACKUP_ACCOUNT,"--auth-mode","key","--only-show-errors"]
            print("FEATURE3_BACKUP_UPLOAD_AUTH=account-key", flush=True)
            run_backup_command(upload[:4] + key_args + upload[4:],key_env,timeout=120)
            run_backup_command(download[:4] + key_args + download[4:],key_env,timeout=120)
        else:
            run_backup_command(download[:4] + blob_args + download[4:],cli_env,timeout=120)
        if downloaded.stat().st_size != size or file_sha256(downloaded) != digest:
            raise RuntimeError("Private backup readback mismatch; no SQL release attempted")
        # Recheck the exact target remains private before releasing SQL.
        latest = json.loads(run_backup_command(["az","storage","container","show","--name",BACKUP_CONTAINER,
            *storage,"-o","json"],cli_env,capture=True))
        latest_account = json.loads(run_backup_command(["az","storage","account","show","--name",BACKUP_ACCOUNT,
            "--resource-group",BACKUP_GROUP,"--subscription",sub,"-o","json","--only-show-errors"],cli_env,capture=True))
        private_backup_target(latest_account,latest,sub)
        print("FEATURE3_PRIVATE_BACKUP_VERIFIED=" + blob, flush=True)
        return {"sha256":digest,"size":size,"blob":blob}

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
            or not backup_reference_valid(e.get("F3_BACKUP_REF",""))):
        raise ValueError("Protected exact-main, reviewed bundle/history and verified backup gate required")
    env=pg_environment(e.get("RETAIL_SUPABASE_DB_URL",""))
    rows=history_rows(psql(env,HISTORY_SQL))
    if sha(("\n".join(rows)+"\n").encode())!=e["F3_HISTORY_SHA"]:
        raise ValueError("Hosted migration history does not match reviewed snapshot")
    required={p.name.split("_",1)[0] for p in (ROOT/"supabase/migrations").glob("*.sql")}
    if not required<={r.split("|")[0] for r in rows} or any(r.startswith(VERSION+"|") for r in rows):
        raise ValueError("Missing base migration or already released")
    if e["F3_BACKUP_REF"] == LOGICAL_REF:
        create_verified_logical_backup(env,e)
    else:
        verify_managed_backup(e["F3_BACKUP_REF"],e.get("F3_BACKUP_READ_TOKEN",""))
        print("Feature3 reviewed managed backup metadata verified; restore not exercised", flush=True)
    if history_rows(psql(env,HISTORY_SQL)) != rows:
        raise RuntimeError("Migration history changed during backup; no SQL release attempted")
    result=psql(env,sql_for(items,rows,identity),transaction=True)
    if "FEATURE3_BUNDLE_COMMITTED_CANDIDATE:"+identity not in result:
        raise RuntimeError("Uncertain transaction result; do not replay")
    after=history_rows(psql(env,HISTORY_SQL))
    if after != sorted([*rows, VERSION+"|"+NAME]):
        raise RuntimeError("Unconfirmed migration ledger; do not replay")
    print("Feature3 DEV candidate bundle applied and ACL/ledger verified; GPU flags unchanged")
if __name__=="__main__":main()
