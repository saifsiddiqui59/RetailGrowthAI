"""Protected one-shot legacy render/poster acceptance on the existing DEV pair.

No service-role mutation, GPU, paid inference, new account or provider.
The private create-only permit is intentionally retained across attempts.
A failed or uncertain submission is reconciled by read-only inventory, never
blindly retried. Only the same-run CPU handoff lane can enable fresh submission.
"""
import json
import os
import time
import uuid
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request

import f4_reusable_dev_fixtures as fixtures
import f4_reusable_dev_campaign as campaign
import f4_reusable_dev_media as media
import p0249_y1_api_denials as denials
import p0249_retained_y1_campaign_parity as parity
import p0249_rendered_download_readback as downloads

require = fixtures.require
CONFIRM = "YES-P0249-DEV-SUBMIT-LEGACY-OUTPUTS-ONCE"
STAGES = ("render", "poster-draft", "poster-render")
# Separate create-only permits for the single reconciled poster retry. The
# original permits stay as the audit trail and are never deleted or reused.
RETRY_STAGES = ("poster-draft-retry", "poster-render-retry")
MAX_WAIT = 2400


def permit_path(shop_id, stage):
    require(stage in STAGES + RETRY_STAGES, "OUTPUT_PERMIT_STAGE_INVALID")
    sid = fixtures.canonical(shop_id)
    return sid + "/uploads/" + str(uuid.uuid5(
        uuid.NAMESPACE_URL, fixtures.MARK + ":p0249-output:" + stage + ":" + sid)) + ".png"


def claim(subject, stage, adopt_existing=False, report=print):
    """Create the durable create-only permit for one stage.

    adopt_existing is only for reconcile retry stages, whose caller proves the
    poster draft is absent right after: a prior reconcile may have claimed the
    retry permit and then stopped before creating the draft. The existing
    object must hold the exact permit bytes; anything else blocks.
    """
    bearer, shop, slot, _ = subject
    require(not adopt_existing or stage in RETRY_STAGES, "OUTPUT_PERMIT_STAGE_INVALID")
    require(fixtures.validate_memberships(bearer, shop["id"]) and
            fixtures.read_shop(bearer, shop["id"]) == [shop], "OUTPUT_OWNER_REQUIRED")
    path = permit_path(shop["id"], stage)
    base = fixtures.helper.SUPABASE + "/storage/v1/object/"
    raw = media.png(slot)
    req = Request(base + media.BUCKET + "/" + path, data=raw, method="POST",
                  headers={**bearer, "Content-Type": "image/png", "x-upsert": "false"})
    adopted = False
    try:
        try:
            with fixtures.helper.NO_REDIRECT_OPENER.open(req, timeout=25) as res:
                require(res.status in (200, 201) and res.geturl() == req.full_url
                        and len(res.read(4097)) <= 4096, "OUTPUT_PERMIT_UNCERTAIN")
        except HTTPError as err:
            # Storage reports an existing object as 409 (or 400 with a 409 body).
            body = err.read(4097)
            err.close()
            require(adopt_existing and (err.code == 409 or (err.code == 400 and b'"409"' in body)),
                    "OUTPUT_PERMIT_UNCERTAIN")
            adopted = True
        get = Request(base + "authenticated/" + media.BUCKET + "/" + path, headers=bearer)
        with fixtures.helper.NO_REDIRECT_OPENER.open(get, timeout=25) as res:
            require(res.status == 200 and res.geturl() == get.full_url
                    and res.read(len(raw)+1) == raw, "OUTPUT_PERMIT_UNCERTAIN")
    except Exception:
        raise RuntimeError("OUTPUT_PERMIT_UNCERTAIN_NO_REPLAY") from None
    if adopted:
        report("P0249_OUTPUT_RETRY_PERMIT=ADOPTED_EXACT_BYTES_DRAFT_ABSENCE_REQUIRED")


def post(path, token, body):
    req = Request(denials.Y1 + path, data=json.dumps(body, separators=(",", ":")).encode(),
                  method="POST", headers={"Authorization": "Bearer " + token,
                  "Content-Type": "application/json", "Accept": "application/json",
                  "Cache-Control": "no-store"})
    start = time.monotonic()
    try:
        res = fixtures.helper.NO_REDIRECT_OPENER.open(req, timeout=parity.TIMEOUT)
    except HTTPError as exc:
        res = exc
    with res:
        require(res.geturl() == req.full_url and bool(res.headers.get("X-Request-ID")),
                "OUTPUT_POST_RESPONSE_UNVERIFIED")
        raw = res.read(parity.MAX_BODY+1)
        code = res.code
    require(len(raw) <= parity.MAX_BODY and time.monotonic()-start < parity.TIMEOUT,
            "OUTPUT_POST_RESPONSE_UNVERIFIED")
    return code, json.loads(raw)


def get_rows(bearer, table, **query):
    return fixtures.user_call(bearer, "/rest/v1/" + table + "?" + urlencode(query))


def admin_rows(key, table, **query):
    return fixtures.helper.request(fixtures.helper.SUPABASE + "/rest/v1/" + table + "?" +
              urlencode(query), headers=fixtures.helper.admin_headers(key), timeout=25)[1]


def scoped_rows(subject, saved, table, **extra):
    bearer, shop, _, _ = subject
    return get_rows(bearer, table, shop_id="eq."+shop["id"],
                    campaign_id="eq."+saved["campaign_id"], day_id="eq."+saved["day_id"],
                    limit=2, **extra)


def assert_absent(subject, saved, key):
    bearer, shop, _, _ = subject
    for table in ("render_jobs", "poster_drafts"):
        require(scoped_rows(subject,saved,table,select="id") == [],
                "PRIOR_OUTPUT_RECONCILE_ONLY")
        require(admin_rows(key,table,shop_id="eq."+shop["id"],
                    campaign_id="eq."+saved["campaign_id"],day_id="eq."+saved["day_id"],
                    select="id",limit=2) == [], "PRIOR_OUTPUT_RECONCILE_ONLY")
    # Preserve the second trial render unit for native F4; no unrelated quota.
    require(admin_rows(key,"shop_usage_reservations",shop_id="eq."+shop["id"],
                operation="eq.render",select="job_id",limit=2) == [],
            "PRIOR_RENDER_QUOTA_RECONCILE_ONLY")


def accepted(result, code, id_key, status):
    actual, body = result
    require(actual == code and isinstance(body,dict) and set(body)=={id_key,"status"}
            and body["status"] == status, "OUTPUT_POST_UNCERTAIN_RECONCILE_ONLY")
    return fixtures.canonical(body[id_key])


def wait_terminal(jobs, request=denials._request, sleep=time.sleep, clock=time.monotonic):
    deadline=clock()+MAX_WAIT
    outstanding=list(jobs)
    while outstanding:
        require(clock()<deadline, "OUTPUT_TERMINAL_TIMEOUT_NO_REPLAY")
        pending=[]
        for path, token, jid, pid in outstanding:
            code, body=request("GET",path,token)
            require(code==200 and isinstance(body,dict) and body.get("job_id")==jid
                    and (pid is None or body.get("poster_id")==pid)
                    and body.get("error_code") is None, "OUTPUT_STATUS_UNVERIFIED")
            state=body.get("status")
            require(state in ("QUEUED","RUNNING","SUCCEEDED"),"OUTPUT_TERMINAL_FAILURE")
            if state=="SUCCEEDED":
                fixtures.canonical(body.get("output_asset_id"))
            else:
                pending.append((path,token,jid,pid))
        outstanding=pending
        if outstanding:
            sleep(min(30,max(0,deadline-clock())))


def render_ledger(key, subjects, pair, render_ids):
    for i, (bearer,shop,_,_) in enumerate(subjects):
        sid, jid = shop["id"], render_ids[i]
        expected={"shop_id":sid,"operation":"render","job_id":jid}
        rows=admin_rows(key,"shop_usage_reservations",shop_id="eq."+sid,
                        operation="eq.render",select="shop_id,operation,job_id",limit=2)
        require(rows==[expected],"OUTPUT_SINGLE_RENDER_RESERVATION_REQUIRED")
        require(get_rows(bearer,"shop_usage_reservations",job_id="eq."+jid,
                        select="shop_id,operation,job_id",limit=2)==[expected],
                "OUTPUT_SIGNED_QUOTA_MISMATCH")
        require(get_rows(subjects[1-i][0],"shop_usage_reservations",job_id="eq."+jid,
                        select="job_id",limit=1)==[],"OUTPUT_FOREIGN_QUOTA_VISIBLE")
        job=downloads.exactly_one(admin_rows(key,"render_jobs",id="eq."+jid,
                 select="id,shop_id,campaign_id,day_id,status,attempts,render_claim_token,render_lease_until",
                 limit=2),"OUTPUT_RENDER_LEDGER_REQUIRED")
        require(job["shop_id"]==sid and job["campaign_id"]==pair[i]["campaign_id"]
                and job["day_id"]==pair[i]["day_id"] and job["status"]=="SUCCEEDED"
                and job["attempts"]==1 and job["render_claim_token"] is None
                and job["render_lease_until"] is None,"OUTPUT_RENDER_CLAIM_NOT_CLEAN")
        event=downloads.exactly_one(admin_rows(key,"job_outbox",kind="eq.render",job_id="eq."+jid,
                select="kind,job_id,state,delivery_attempts,lease_until,lease_token,sent_at",limit=2),
                "OUTPUT_RENDER_OUTBOX_REQUIRED")
        require(event["state"]=="SENT" and event["delivery_attempts"]==1
                and event["lease_until"] is None and event["lease_token"] is None
                and isinstance(event["sent_at"],str),"OUTPUT_RENDER_OUTBOX_NOT_CLEAN")
        require(admin_rows(key,"job_poison_events",kind="eq.render",job_id="eq."+jid,
                           select="id",limit=1)==[],"OUTPUT_RENDER_POISON_PRESENT")



# The private outbox is deliberately not exposed through PostgREST. Use only
# the existing protected project-scoped PAT, with the read-only Management API.
# Never grant browser access or call the mutating claim RPC to inspect it.
MANAGEMENT_URL = "https://api.supabase.com/v1/projects/jeearzffnjbvghwjjjrf/database/query/read-only"
PROFILE_SQL = """select
  pg_catalog.to_regclass('retail_private.credit_controls') is not null as credit_installed,
  pg_catalog.has_table_privilege('authenticated','retail_private.poster_outbox','SELECT') as browser_read,
  pg_catalog.has_table_privilege('anon','retail_private.poster_outbox','SELECT') as anon_read,
  pg_catalog.has_table_privilege('service_role','retail_private.poster_outbox','SELECT') as service_read,
  (select count(*) from retail_private.poster_outbox where state in ('PENDING','CLAIMED')) as pending
"""



def exact_private_sql(sql,params):
    allowed={PROFILE_SQL:0,OUTBOX_SQL:1,CONTROL_SQL:1,CREDIT_SQL:2}
    require(sql in allowed and isinstance(params,(tuple,list)) and
            len(params)==allowed[sql], "POSTER_PRIVATE_QUERY_NOT_ALLOWLISTED")
    for i,value in enumerate(params,1):
        try:
            canonical=str(uuid.UUID(value))
        except Exception:
            raise RuntimeError("POSTER_PRIVATE_QUERY_PARAM_INVALID") from None
        require(canonical==value,"POSTER_PRIVATE_QUERY_PARAM_INVALID")
        sql=sql.replace("$"+str(i),"'"+canonical+"'")
    return sql


def pg_read_env(uri):
    from urllib.parse import urlsplit,unquote,quote
    project="jeearzffnjbvghwjjjrf"
    direct="db."+project+".supabase.co"
    try:
        raw=uri.strip()
        # Reuse the exact-endpoint normalization from
        # dev-supabase-db-connect-dryrun-once.yml. The old protected secret
        # may contain an unescaped reserved character in its password.
        # Only this fixed project, user and provider endpoint is normalized.
        for scheme in ("postgresql","postgres"):
            prefix=scheme+"://postgres."+project+":"
            if not raw.startswith(prefix):
                continue
            for port_number in (5432,6543):
                suffix="@aws-0-ap-northeast-1.pooler.supabase.com:"+str(port_number)+"/postgres"
                if raw.endswith(suffix):
                    pw=raw[len(prefix):-len(suffix)]
                    raw=prefix+quote(unquote(pw),safe="")+suffix
                    break
            break
        u=urlsplit(raw)
        require(u.scheme in ("postgresql","postgres") and u.hostname is not None,
                "POSTER_PRIVATE_DB_SCOPE_INVALID")
        # Shared Supavisor hosts have a provider-assigned numeric index.
        # Keep the exact DEV region, TLS hostname and project-bound username.
        import re
        shared=bool(re.fullmatch(r"aws-[0-9]{1,4}-ap-northeast-1\.pooler\.supabase\.com",u.hostname))
        require(u.hostname==direct or shared,"POSTER_PRIVATE_DB_HOST_INVALID")
        user="postgres."+project if shared else "postgres"
        require(unquote(u.username or "")==user,"POSTER_PRIVATE_DB_USER_INVALID")
        port=u.port
        require(port in ((5432,6543) if shared else (5432,)), "POSTER_PRIVATE_DB_PORT_INVALID")
        require(u.path=="/postgres" and u.query in ("", "sslmode=require", "sslmode=verify-full")
                and not u.fragment,"POSTER_PRIVATE_DB_URI_OPTIONS_INVALID")
        password=unquote(u.password or "")
        require(bool(password) and password not in ("password","changeme","YOUR-PASSWORD")
                and chr(0) not in password,"POSTER_PRIVATE_DB_PASSWORD_FORMAT_INVALID")
        clean={k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","LC_ALL")}
        clean.update(PGHOST=u.hostname,PGPORT=str(port),PGDATABASE="postgres",PGUSER=user,
                     PGPASSWORD=password,PGSSLMODE="verify-full",
                     PGSSLROOTCERT="/etc/ssl/certs/ca-certificates.crt",
                     PGCONNECT_TIMEOUT="15",PGOPTIONS="-c default_transaction_read_only=on")
        return clean
    except RuntimeError:
        raise
    except (ValueError,TypeError,AttributeError):
        raise RuntimeError("POSTER_PRIVATE_DB_SCOPE_INVALID") from None


SUPABASE_CA_URL = "https://supabase-downloads.s3-ap-southeast-1.amazonaws.com/prod/ssl/prod-ca-2021.crt"
SUPABASE_CA_SHA256 = "807025ad50d4ed219d2c9c7d299c004f824eb00cf7f65afef607d07b72e6cafa"


def fetch_supabase_ca():
    """Public root CA only; HTTPS, exact endpoint, no redirects, pinned DER."""
    import hashlib
    import ssl
    try:
        req=Request(SUPABASE_CA_URL)
        with fixtures.helper.NO_REDIRECT_OPENER.open(req,timeout=15) as res:
            require(res.status==200 and res.geturl()==SUPABASE_CA_URL,
                    "POSTER_PRIVATE_DB_CA_DOWNLOAD_FAILED")
            raw=res.read(16385)
        require(0<len(raw)<=16384 and raw.count(b"-----BEGIN CERTIFICATE-----")==1
                and raw.count(b"-----END CERTIFICATE-----")==1,
                "POSTER_PRIVATE_DB_CA_DOWNLOAD_FAILED")
        der=ssl.PEM_cert_to_DER_cert(raw.decode("ascii").strip())
        require(hashlib.sha256(der).hexdigest()==SUPABASE_CA_SHA256,
                "POSTER_PRIVATE_DB_CA_DOWNLOAD_FAILED")
        return raw
    except Exception:
        raise RuntimeError("POSTER_PRIVATE_DB_CA_DOWNLOAD_FAILED") from None


def private_db_failure_category(stderr):
    """Classify locally; never emit stderr, credentials, or database rows."""
    message=stderr.lower() if isinstance(stderr,str) else ""
    if any(x in message for x in ("certificate verify failed","certificate verification failed",
            "certificate does not match host","root certificate","self-signed certificate",
            "ssl error","ssl handshake","certificate has expired")):
        return "TLS_CERTIFICATE_OR_HANDSHAKE"
    if any(x in message for x in ("password authentication failed","sasl authentication failed",
            "sasl_signature_mismatch","no password supplied")):
        return "AUTHENTICATION"
    if any(x in message for x in ("tenant or user not found","user not found")):
        return "POOLER_USER"
    if any(x in message for x in ("unsupported startup parameter","unrecognized configuration parameter")):
        return "STARTUP_PARAMETER"
    if any(x in message for x in ("could not translate host name","connection refused","timeout expired",
            "network is unreachable","could not connect to server","connection timed out")):
        return "NETWORK"
    if "permission denied" in message:
        return "SQL_PERMISSION"
    if "error:" in message and "psql:" in message:
        return "SQL_OR_CLIENT_ERROR"
    return "OTHER"


def postgres_readonly(sql,params,uri,runner=None):
    import subprocess
    import tempfile
    from pathlib import Path
    query=exact_private_sql(sql,params)
    pg=pg_read_env(uri)
    runner=subprocess.run if runner is None else runner
    wrapped=("BEGIN READ ONLY;\nSET LOCAL statement_timeout='15s';\n"
             "SELECT coalesce(json_agg(q),'[]'::json) FROM ("+query+") q;\nROLLBACK;\n")
    category="OTHER"
    try:
        category="CA_DOWNLOAD_OR_PIN"
        ca=fetch_supabase_ca()
        with tempfile.TemporaryDirectory(prefix="rgai-dev-db-ca-") as directory:
            path=Path(directory)/"supabase-ca.crt"
            path.write_bytes(ca)
            pg["PGSSLROOTCERT"]=str(path)
            category="CLIENT_EXECUTION"
            proc=runner(["psql","-X","-qAt","-w","-v","ON_ERROR_STOP=1","-f","-"],
                        input=wrapped,env=pg,capture_output=True,text=True,timeout=35)
        if proc.returncode!=0:
            category=private_db_failure_category(proc.stderr)
            raise RuntimeError("POSTER_PRIVATE_DB_READONLY_FAILED")
        category="RESPONSE_FORMAT"
        require(len(proc.stdout)<=65536,"POSTER_PRIVATE_DB_READONLY_FAILED")
        rows=json.loads(proc.stdout)
        require(isinstance(rows,list) and len(rows)<=2 and all(isinstance(x,dict) for x in rows),
                "POSTER_PRIVATE_DB_READONLY_FAILED")
        return rows
    except subprocess.TimeoutExpired:
        print("P0249_PRIVATE_DB_FAILURE_CATEGORY=CLIENT_TIMEOUT",flush=True)
        raise RuntimeError("POSTER_PRIVATE_DB_READONLY_FAILED") from None
    except Exception:
        print("P0249_PRIVATE_DB_FAILURE_CATEGORY="+category,flush=True)
        raise RuntimeError("POSTER_PRIVATE_DB_READONLY_FAILED") from None


def private_query(sql, params=(), *, env=None):
    env=os.environ if env is None else env
    exact_private_sql(sql,params)
    # Prefer the configured management credential on the existing
    # project-bound read-only endpoint; no retry or fallback after denial.
    token = env.get("RGAI_DEV_READONLY_MANAGEMENT_TOKEN","")
    if not token and env.get("RETAIL_SUPABASE_DB_URL"):
        return postgres_readonly(sql,params,env["RETAIL_SUPABASE_DB_URL"])
    require(isinstance(token,str) and len(token)>=20 and "\n" not in token and "\r" not in token,
            "POSTER_PRIVATE_READONLY_TOKEN_REQUIRED")
    req=Request(MANAGEMENT_URL, method="POST",
                data=json.dumps({"query":sql,"parameters":list(params)}).encode(),
                headers={"Authorization":"Bearer "+token,"Content-Type":"application/json",
                         "Accept":"application/json"})
    try:
        with fixtures.helper.NO_REDIRECT_OPENER.open(req,timeout=30) as res:
            require(res.status in (200,201) and res.geturl()==req.full_url,
                    "POSTER_PRIVATE_READONLY_RESPONSE_INVALID")
            raw=res.read(65537)
        require(len(raw)<=65536,"POSTER_PRIVATE_READONLY_RESPONSE_INVALID")
        rows=json.loads(raw)
        require(isinstance(rows,list) and len(rows)<=2 and all(isinstance(x,dict) for x in rows),
                "POSTER_PRIVATE_READONLY_RESPONSE_INVALID")
        return rows
    except HTTPError as exc:
        category={401:"AUTHENTICATION",403:"PERMISSION",429:"RATE_LIMIT",500:"SERVER"}.get(exc.code,"HTTP_OTHER")
        print("P0249_PRIVATE_MANAGEMENT_FAILURE_CATEGORY="+category,flush=True)
        raise RuntimeError("POSTER_PRIVATE_READONLY_UNAVAILABLE") from None
    except Exception:
        print("P0249_PRIVATE_MANAGEMENT_FAILURE_CATEGORY=TRANSPORT_OR_RESPONSE",flush=True)
        raise RuntimeError("POSTER_PRIVATE_READONLY_UNAVAILABLE") from None


def billing_profile(query=private_query):
    row=downloads.exactly_one(query(PROFILE_SQL),"POSTER_BILLING_PROFILE_REQUIRED")
    require(type(row.get("credit_installed")) is bool and row.get("browser_read") is False
            and row.get("anon_read") is False and row.get("service_read") is True
            and type(row.get("pending")) is int and row["pending"]==0,
            "POSTER_PRIVATE_OUTBOX_SCOPE_UNVERIFIED")
    return row["credit_installed"]


OUTBOX_SQL = """select job_id,state,delivery_attempts,lease_token,lease_until,sent_at
from retail_private.poster_outbox where job_id=$1::uuid limit 2"""
CREDIT_SQL = """select operation,job_id,amount,state,quantity,finished_at
from retail_private.credit_reservations where shop_id=$1::uuid and job_id=$2::uuid
and operation='poster' limit 2"""
CONTROL_SQL = """select enabled from retail_private.credit_controls where shop_id=$1::uuid limit 2"""


def poster_ledger(key, subjects, pair, poster_ids, *, credit_installed, query=private_query):
    require(billing_profile(query)==credit_installed,"POSTER_BILLING_SCHEMA_CHANGED")
    for i,(bearer,shop,_,_) in enumerate(subjects):
        sid=fixtures.canonical(shop["id"])
        jid=fixtures.canonical(poster_ids[i])
        item=downloads.exactly_one(admin_rows(key,"poster_jobs",id="eq."+jid,
              select="id,shop_id,poster_id,requested_by,revision,status,attempts,claim_token,lease_until,output_asset_id,error_code",
              limit=2),"POSTER_EXACT_JOB_REQUIRED")
        pid=fixtures.canonical(item["poster_id"])
        aid=fixtures.canonical(item["output_asset_id"])
        require(item["id"]==jid and item["shop_id"]==sid and item["requested_by"]==shop["owner_user_id"]
                and item["status"]=="SUCCEEDED" and item["attempts"]==1 and item["claim_token"] is None
                and item["lease_until"] is None and item["error_code"] is None,
                "POSTER_TERMINAL_CLAIM_UNVERIFIED")
        draft=downloads.exactly_one(scoped_rows(subjects[i],pair[i],"poster_drafts",
              select="id,revision,status,output_asset_id"),"POSTER_EXACT_DRAFT_REQUIRED")
        require(draft=={"id":pid,"revision":item["revision"],"status":"READY","output_asset_id":aid},
                "POSTER_DRAFT_JOB_MISMATCH")
        require(get_rows(bearer,"poster_jobs",poster_id="eq."+pid,select="id",limit=2)==[{"id":jid}]
                and get_rows(subjects[1-i][0],"poster_jobs",id="eq."+jid,select="id",limit=1)==[],
                "POSTER_JOB_ISOLATION_UNVERIFIED")
        sub=downloads.exactly_one(admin_rows(key,"shop_subscriptions",shop_id="eq."+sid,
            select="shop_id,status,period_start",limit=2),"POSTER_SUBSCRIPTION_REQUIRED")
        require(sub["shop_id"]==sid and sub["status"] in ("TRIAL","ACTIVE")
                and isinstance(sub["period_start"],str)
                and get_rows(bearer,"shop_subscriptions",shop_id="eq."+sid,
                             select="shop_id,status,period_start",limit=2)==[sub],
                "POSTER_SUBSCRIPTION_UNVERIFIED")
        event=downloads.exactly_one(query(OUTBOX_SQL,(jid,)),"POSTER_SINGLE_OUTBOX_REQUIRED")
        require(event["job_id"]==jid and event["state"]=="SENT" and event["delivery_attempts"]==1
                and event["lease_token"] is None and event["lease_until"] is None
                and isinstance(event["sent_at"],str),"POSTER_OUTBOX_NOT_CLEAN")
        if credit_installed:
            controls=query(CONTROL_SQL,(sid,))
            require(controls in ([],[{"enabled":False}],[{"enabled":True}]),"POSTER_CREDIT_CONTROL_UNKNOWN")
            rows=query(CREDIT_SQL,(sid,jid))
            if controls==[{"enabled":True}]:
                receipt=downloads.exactly_one(rows,"POSTER_SINGLE_CREDIT_REQUIRED")
                summary=fixtures.user_call(bearer,"/rest/v1/rpc/retail_credit_owner_summary",
                                           method="POST",data={"p_shop":sid})
                require(isinstance(summary,dict) and summary.get("shop_id")==sid
                        and summary.get("enabled") is True and summary.get("active") is True
                        and type(summary.get("rates",{}).get("poster")) is int
                        and receipt["operation"]=="poster" and receipt["job_id"]==jid
                        and receipt["state"]=="CHARGED" and receipt["quantity"]==1
                        and receipt["amount"]==summary["rates"]["poster"]
                        and receipt["amount"]>0 and isinstance(receipt["finished_at"],str),
                        "POSTER_CREDIT_SETTLEMENT_UNVERIFIED")
                history=[x for x in summary.get("history",[]) if x.get("job_id")==jid
                         and x.get("operation")=="poster"]
                require(len(history)==1 and history[0].get("state")=="CHARGED"
                        and history[0].get("amount")==receipt["amount"],"POSTER_SIGNED_CREDIT_MISMATCH")
            else:
                require(rows==[],"POSTER_DISABLED_CREDIT_CHARGED")
        # Legacy subscription-gated poster rendering has no credit ledger.
        # Do not treat an absent candidate migration as an enabled paid charge.
    return "CREDIT_PROFILE_VERIFIED" if credit_installed else "LEGACY_SUBSCRIPTION_ONLY"

def submit(subjects, key, *, consent, prove, report=print, send=post, permit=claim,
           wait=wait_terminal, readback=downloads.verify, private_profile=None, private_read=private_query):
    require(consent==CONFIRM and callable(prove),"OUTPUT_EXPLICIT_CONSENT_REQUIRED")
    tokens=denials.validate_subjects(subjects)
    pair=campaign.read_saved_pair(subjects)
    require([s[2] for s in subjects]==["a","b"],"OUTPUT_EXACT_PAIR_REQUIRED")
    requests=[]
    # Validate BOTH shops, campaign lineage and absence before any write.
    for subject,saved in zip(subjects,pair):
        bearer,shop,slot,start=subject
        assert_absent(subject,saved,key)
        prepared=campaign.prepare(bearer,shop,slot,start)
        aid=fixtures.canonical(prepared["media_asset_ids"][0])
        require(len(prepared["media_asset_ids"])==1,"OUTPUT_SINGLE_OWNED_FIXTURE_REQUIRED")
        cid,did=map(fixtures.canonical,(saved["campaign_id"],saved["day_id"]))
        requests.append(("/api/campaigns/"+cid+"/renders",{"day_id":did,"preset":"instagram_reel_30s"},
                         "/api/campaigns/"+cid+"/posters",{"day_id":did,"source_asset_id":aid,
                         "template":"editorial","format":"portrait","business_name":shop["name"],
                         "accent_color":"#AA6644","background_color":"#F5F0E8"}))
    # Reciprocal valid-shape foreign POST denial before any own submission.
    for i,(rpath,rbody,ppath,pbody) in enumerate(requests):
        prove()
        require(send(rpath,tokens[1-i],rbody)==denials.NOT_FOUND and
                send(ppath,tokens[1-i],pbody)==denials.NOT_FOUND,"OUTPUT_FOREIGN_POST_NOT_DENIED")
    jobs=[]; render_ids=[]; poster_ids=[]
    for i,(rpath,rbody,ppath,pbody) in enumerate(requests):
        subject,saved=subjects[i],pair[i]
        prove()
        assert_absent(subject,saved,key)
        permit(subject,"render")
        jid=accepted(send(rpath,tokens[i],rbody),202,"job_id","QUEUED")
        render_ids.append(jid)
        jobs.append(("/api/render-jobs/"+jid,tokens[i],jid,None))
        require(scoped_rows(subject,saved,"render_jobs",select="id")==[{"id":jid}],
                "OUTPUT_RENDER_POST_NOT_DURABLE")
        prove()
        permit(subject,"poster-draft")
        pid=accepted(send(ppath,tokens[i],pbody),201,"poster_id","DRAFT")
        require(scoped_rows(subject,saved,"poster_drafts",select="id")==[{"id":pid}],
                "OUTPUT_POSTER_DRAFT_NOT_DURABLE")
        route="/api/poster-drafts/"+pid+"/renders"
        require(send(route,tokens[1-i],{})==denials.NOT_FOUND,"OUTPUT_FOREIGN_POSTER_NOT_DENIED")
        prove()
        permit(subject,"poster-render")
        poster_id=accepted(send(route,tokens[i],{}),202,"job_id","QUEUED")
        poster_ids.append(poster_id)
        jobs.append(("/api/poster-jobs/"+poster_id,tokens[i],poster_id,pid))
        require(get_rows(subject[0],"poster_jobs",poster_id="eq."+pid,select="id",limit=2)
                ==[{"id":poster_id}],"OUTPUT_POSTER_POST_NOT_DURABLE")
    require(len(set(render_ids+poster_ids))==4,"OUTPUT_DISTINCT_JOBS_REQUIRED")
    report("P0249_OUTPUT_SIGNED_POSTS=PASS_6_FOREIGN_DENIALS_6")
    wait(jobs)
    prove()
    render_ledger(key,subjects,pair,render_ids)
    require(readback(subjects)=={"own_status":4,"own_download":4,"foreign_or_invalid_denials":24},
            "OUTPUT_PRIVATE_READBACK_INCOMPLETE")
    report("P0249_OUTPUT_LEGACY_RENDER_LEDGER_AND_PRIVATE_BYTES=PASS")
    if private_profile is not None:
        mode=poster_ledger(key,subjects,pair,poster_ids,credit_installed=private_profile,query=private_read)
        report("P0249_POSTER_OUTBOX_AND_BILLING="+mode)
    else:
        report("P0249_POSTER_PRIVATE_OUTBOX=INDEPENDENT_READBACK_REQUIRED")
    return {"renders":2,"posters":2}


def admin_delete_failed_poster(key, shop_id, poster_id):
    """Remove one FAILED, output-less synthetic fixture poster draft.

    Cascades only to its own FAILED job and private outbox row. Never touches
    a READY/RENDERING draft, a render, an asset, storage or a permit.
    """
    sid, pid = fixtures.canonical(shop_id), fixtures.canonical(poster_id)
    url=(fixtures.helper.SUPABASE+"/rest/v1/poster_drafts?"+urlencode({
        "id":"eq."+pid,"shop_id":"eq."+sid,"status":"eq.FAILED","output_asset_id":"is.null",
        "select":"id"}))
    # helper.request returns (status, parsed_body, headers, elapsed).
    status,body,_,_=fixtures.helper.request(url,method="DELETE",
        headers={**fixtures.helper.admin_headers(key),"Prefer":"return=representation"},
        expected=(200,),timeout=25)
    require(status==200 and body==[{"id":pid}],"FAILED_POSTER_RESET_UNVERIFIED")
    require(admin_rows(key,"poster_drafts",id="eq."+pid,select="id",limit=1)==[]
            and admin_rows(key,"poster_jobs",poster_id="eq."+pid,select="id",limit=1)==[],
            "FAILED_POSTER_RESET_UNVERIFIED")


def reconcile(subjects, key, *, consent, prove, report=print, send=post, permit=claim,
              wait=wait_terminal, readback=downloads.verify, private_profile=None,
              private_read=private_query, reset=admin_delete_failed_poster):
    """Continue after the one-shot submission: never resubmit a render.

    Renders must already be exactly one clean SUCCEEDED job per retained day.
    A poster that terminally FAILED (no output, no usage reservation) is
    reset once and resubmitted with separate create-only retry permits; a
    READY poster is kept. Anything else is ambiguous and blocks.
    """
    require(consent==CONFIRM and callable(prove),"OUTPUT_EXPLICIT_CONSENT_REQUIRED")
    tokens=denials.validate_subjects(subjects)
    pair=campaign.read_saved_pair(subjects)
    require([s[2] for s in subjects]==["a","b"],"OUTPUT_EXACT_PAIR_REQUIRED")
    render_ids=[]; plan=[]
    for i,(subject,saved) in enumerate(zip(subjects,pair)):
        bearer,shop,slot,start=subject
        sid=fixtures.canonical(shop["id"])
        day={"shop_id":"eq."+sid,"campaign_id":"eq."+saved["campaign_id"],"day_id":"eq."+saved["day_id"]}
        render=downloads.exactly_one(admin_rows(key,"render_jobs",select="id,status",limit=2,**day),
                                     "RECONCILE_EXACT_RENDER_REQUIRED")
        require(render["status"]=="SUCCEEDED","RECONCILE_RENDER_NOT_SUCCEEDED")
        render_ids.append(fixtures.canonical(render["id"]))
        drafts=admin_rows(key,"poster_drafts",select="id,status,output_asset_id",limit=2,**day)
        require(isinstance(drafts,list) and len(drafts)<=1,"RECONCILE_POSTER_AMBIGUOUS")
        if drafts and drafts[0]["status"]=="READY":
            jobs=admin_rows(key,"poster_jobs",poster_id="eq."+drafts[0]["id"],select="id,status",limit=2)
            job=downloads.exactly_one(jobs,"RECONCILE_POSTER_JOB_AMBIGUOUS")
            require(job["status"]=="SUCCEEDED","RECONCILE_POSTER_JOB_AMBIGUOUS")
            plan.append(("keep",fixtures.canonical(job["id"]),fixtures.canonical(drafts[0]["id"])))
            continue
        if drafts:
            draft=drafts[0]
            require(draft["status"]=="FAILED" and draft["output_asset_id"] is None,
                    "RECONCILE_POSTER_IN_FLIGHT_OR_UNKNOWN")
            job=downloads.exactly_one(admin_rows(key,"poster_jobs",poster_id="eq."+draft["id"],
                    select="id,status,output_asset_id",limit=2),"RECONCILE_POSTER_JOB_AMBIGUOUS")
            require(job["status"]=="FAILED" and job["output_asset_id"] is None
                    and admin_rows(key,"shop_usage_reservations",job_id="eq."+job["id"],
                                   select="job_id",limit=1)==[],"RECONCILE_POSTER_NOT_CLEAN_FAILURE")
        prepared=campaign.prepare(bearer,shop,slot,start)
        require(len(prepared["media_asset_ids"])==1,"OUTPUT_SINGLE_OWNED_FIXTURE_REQUIRED")
        aid=fixtures.canonical(prepared["media_asset_ids"][0])
        body={"day_id":fixtures.canonical(saved["day_id"]),"source_asset_id":aid,
              "template":"editorial","format":"portrait","business_name":shop["name"],
              "accent_color":"#AA6644","background_color":"#F5F0E8"}
        plan.append(("submit",drafts[0]["id"] if drafts else None,
                     "/api/campaigns/"+fixtures.canonical(saved["campaign_id"])+"/posters",body))
    render_ledger(key,subjects,pair,render_ids)
    report("P0249_OUTPUT_RECONCILED_RENDERS=EXACT_SUCCEEDED_NO_RESUBMIT")
    poster_ids=[]; jobs=[]
    for i,step in enumerate(plan):
        subject,saved=subjects[i],pair[i]
        if step[0]=="keep":
            poster_ids.append(step[1])
            continue
        _,failed,path,body=step
        prove()
        require(send(path,tokens[1-i],body)==denials.NOT_FOUND,"OUTPUT_FOREIGN_POST_NOT_DENIED")
        permit(subject,"poster-draft-retry",adopt_existing=True)
        if failed is not None:
            reset(key,subject[1]["id"],failed)
            report("P0249_OUTPUT_FAILED_POSTER_RESET=ONE_FAILED_FIXTURE_DRAFT")
        require(scoped_rows(subject,saved,"poster_drafts",select="id")==[],"RECONCILE_POSTER_NOT_ABSENT")
        pid=accepted(send(path,tokens[i],body),201,"poster_id","DRAFT")
        route="/api/poster-drafts/"+pid+"/renders"
        require(send(route,tokens[1-i],{})==denials.NOT_FOUND,"OUTPUT_FOREIGN_POSTER_NOT_DENIED")
        prove()
        permit(subject,"poster-render-retry",adopt_existing=True)
        jid=accepted(send(route,tokens[i],{}),202,"job_id","QUEUED")
        poster_ids.append(jid)
        jobs.append(("/api/poster-jobs/"+jid,tokens[i],jid,pid))
    wait(jobs)
    prove()
    require(readback(subjects)=={"own_status":4,"own_download":4,"foreign_or_invalid_denials":24},
            "OUTPUT_PRIVATE_READBACK_INCOMPLETE")
    report("P0249_OUTPUT_LEGACY_RENDER_LEDGER_AND_PRIVATE_BYTES=PASS")
    if private_profile is not None:
        mode=poster_ledger(key,subjects,pair,poster_ids,credit_installed=private_profile,query=private_read)
        report("P0249_POSTER_OUTBOX_AND_BILLING="+mode)
    else:
        report("P0249_POSTER_PRIVATE_OUTBOX=INDEPENDENT_READBACK_REQUIRED")
    return {"renders":2,"posters":2}
