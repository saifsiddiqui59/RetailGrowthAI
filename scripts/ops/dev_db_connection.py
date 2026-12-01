"""One shared, strict parser for the protected DEV Postgres secret (RETAIL_SUPABASE_DB_URL).

Used by the Feature 3, Feature 7 and credit DEV release scripts and the automatic
DEV release. It accepts the same formats the Y1/#249 read-only path already
accepts for the same secret, and nothing broader:

* host: the project's direct host ``db.<project>.supabase.co`` or the
  Supavisor session pooler ``aws-<n>-ap-northeast-1.pooler.supabase.com``;
* user: ``postgres`` (direct) or ``postgres.<project>`` (pooler);
* port 5432, or pooler transaction port 6543, which is moved to the session
  port 5432 on the same host (pg_dump and multi-statement releases need it);
* an optional ``sslmode=require``/``verify-full`` query;
* a password that contains unescaped URL-reserved characters.

TLS is always ``verify-full`` against Supabase's public root CA, committed here
and pinned by DER SHA-256 (the GitHub runner's system store does not include it).
Nothing here prints or returns the password except inside the psql environment.

Preferred route (no stored database password): when the existing dev secret
RETAIL_SUPABASE_ACCESS_TOKEN (the project's Supabase access token, already used
by the passwordless Supabase CLI workflows and the Y1 read-only path) is
present, a short-lived login role is requested from the Supabase Management
API exactly as ``supabase db push --linked`` does, and the session switches to
``postgres`` so objects keep their normal owner. RETAIL_SUPABASE_DB_URL is used
only when no access token is configured.
"""
from __future__ import annotations

import hashlib
import os
import re
import ssl
from pathlib import Path
import json
from urllib.parse import quote, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

PROJECT = "jeearzffnjbvghwjjjrf"
DIRECT_HOST = "db." + PROJECT + ".supabase.co"
POOLER_HOST = re.compile(r"aws-[0-9]{1,4}-ap-northeast-1\.pooler\.supabase\.com")
CA_FILE = Path(__file__).resolve().parent / "certs" / "supabase-prod-ca-2021.crt"
CA_SHA256 = "807025ad50d4ed219d2c9c7d299c004f824eb00cf7f65afef607d07b72e6cafa"
API = "https://api.supabase.com/v1/projects/" + PROJECT
ROLE = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_TOKEN_ENV = {}
PLACEHOLDERS = ("password", "changeme", "YOUR-PASSWORD", "[YOUR-PASSWORD]")


def _escape_raw_password(raw):
    """Escape a password pasted with reserved characters, only for this project's exact URL shape."""
    m = re.fullmatch(r"(postgres(?:ql)?://(?:postgres|postgres\." + PROJECT + r"):)(.*)"
                     r"(@(?:" + re.escape(DIRECT_HOST) + r"|aws-[0-9]{1,4}-ap-northeast-1\.pooler\.supabase\.com)"
                     r":(?:5432|6543)/postgres(?:\?sslmode=(?:require|verify-full))?)", raw, re.S)
    if not m:
        return raw
    return m[1] + quote(unquote(m[2]), safe="") + m[3]


def parse(uri):
    """Return (host, port, user, password) or raise ValueError without echoing the input."""
    if not isinstance(uri, str):
        raise ValueError("Exact RetailGrowthAI DEV direct/session connection required")
    try:
        u = urlsplit(_escape_raw_password(uri.strip()))
        host, port = u.hostname, u.port
    except ValueError:
        raise ValueError("Exact RetailGrowthAI DEV direct/session connection required") from None
    pooler = bool(host and POOLER_HOST.fullmatch(host))
    user = "postgres." + PROJECT if pooler else "postgres"
    password = unquote(u.password or "")
    if (u.scheme not in ("postgres", "postgresql") or not (host == DIRECT_HOST or pooler)
            or unquote(u.username or "") != user
            or port not in ((5432, 6543) if pooler else (5432,))
            or u.path != "/postgres" or u.fragment
            or u.query not in ("", "sslmode=require", "sslmode=verify-full")
            or not password or password in PLACEHOLDERS or "\x00" in password):
        raise ValueError("Exact RetailGrowthAI DEV direct/session connection required")
    return host, 5432, user, password


def ca_file():
    raw = CA_FILE.read_text(encoding="ascii")
    if hashlib.sha256(ssl.PEM_cert_to_DER_cert(raw.strip())).hexdigest() != CA_SHA256:
        raise ValueError("Pinned Supabase root CA changed")
    return str(CA_FILE)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _api(token, method, path, body=None, opener=None):
    req = Request(API + path, method=method,
                  data=None if body is None else json.dumps(body).encode(),
                  headers={"Authorization": "Bearer " + token, "Accept": "application/json",
                           "Content-Type": "application/json", "User-Agent": "retailgrowthai-dev-release"})
    try:
        with (opener or build_opener(_NoRedirect)).open(req, timeout=30) as res:
            if res.status not in (200, 201) or res.geturl() != req.full_url:
                raise ValueError("Supabase Management API response rejected")
            raw = res.read(65537)
    except ValueError:
        raise
    except Exception as exc:
        code = getattr(exc, "code", None)
        raise RuntimeError("Supabase Management API " + path + " failed" + (": HTTP " + str(code) if code else "")) from None
    if len(raw) > 65536:
        raise ValueError("Supabase Management API response too large")
    return json.loads(raw)


def token_environment(token, opener=None):
    """Short-lived login role via the project's existing Supabase access token (no stored DB password)."""
    if not isinstance(token, str) or len(token) < 20 or any(c.isspace() for c in token):
        raise ValueError("Supabase access token format invalid")
    if token in _TOKEN_ENV:
        return dict(_TOKEN_ENV[token])
    poolers = _api(token, "GET", "/config/database/pooler", opener=opener)
    hosts = sorted({p.get("db_host") for p in (poolers if isinstance(poolers, list) else [])
                    if isinstance(p, dict) and isinstance(p.get("db_host"), str) and POOLER_HOST.fullmatch(p["db_host"])})
    if len(hosts) != 1:
        raise ValueError("Exactly one ap-northeast-1 session pooler host required")
    login = _api(token, "POST", "/cli/login-role", {"read_only": False}, opener=opener)
    role, password = login.get("role"), login.get("password")
    if not (isinstance(role, str) and ROLE.fullmatch(role) and isinstance(password, str) and password
            and "\x00" not in password):
        raise ValueError("Unexpected temporary login role response")
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL")}
    env.update(PGHOST=hosts[0], PGPORT="5432", PGDATABASE="postgres", PGUSER=role + "." + PROJECT,
               PGPASSWORD=password, PGSSLMODE="verify-full", PGSSLROOTCERT=ca_file(),
               PGCONNECT_TIMEOUT="15", PGOPTIONS="-c role=postgres")
    _TOKEN_ENV[token] = env
    return dict(env)


def reset_login():
    """Forget cached temporary logins. Each new login-role request (for example by a
    dispatched stage workflow) replaces the previous password, so long-running
    callers must log in again before each database step."""
    _TOKEN_ENV.clear()


def pg_environment(uri):
    token = os.environ.get("RETAIL_SUPABASE_ACCESS_TOKEN", "")
    if token:
        return token_environment(token)
    host, port, user, password = parse(uri)
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL")}
    env.update(PGHOST=host, PGPORT=str(port), PGDATABASE="postgres", PGUSER=user,
               PGPASSWORD=password, PGSSLMODE="verify-full", PGSSLROOTCERT=ca_file(),
               PGCONNECT_TIMEOUT="15")
    return env


SESSION_SETTINGS = ("role", "default_transaction_read_only", "statement_timeout")


def session_sql(env):
    """Repeat PGOPTIONS settings as SQL: the Supavisor pooler does not forward startup options.

    The temporary CLI login role is NOINHERIT, so it must SET ROLE postgres in the session.
    """
    out = []
    for key, value in re.findall(r"-c\s+([a-z_]+)=([A-Za-z0-9_]+)", (env or {}).get("PGOPTIONS", "")):
        if key not in SESSION_SETTINGS:
            raise ValueError("Unexpected session setting")
        out.append("set session " + key + " = '" + value + "';")
    return "\n".join(out) + ("\n" if out else "")


def dump_role_args(env):
    return ["--role=postgres"] if "-c role=postgres" in (env or {}).get("PGOPTIONS", "") else []


def failure_category(stderr):
    """Fixed diagnostic label only; never echo stderr, which can contain hostnames or SQL."""
    m = (stderr or "").lower()
    for label, needles in (
        ("TLS_CERTIFICATE_OR_HANDSHAKE", ("certificate", "ssl error", "ssl handshake", "ssl syscall")),
        ("AUTHENTICATION", ("password authentication failed", "sasl", "no password supplied")),
        ("POOLER_USER", ("tenant or user not found", "user not found")),
        ("STARTUP_PARAMETER", ("unsupported startup parameter", "unrecognized configuration parameter")),
        ("NETWORK", ("could not translate host name", "connection refused", "timeout expired",
                     "network is unreachable", "could not connect to server", "connection timed out")),
        ("SQL_PERMISSION", ("permission denied",)),
    ):
        if any(n in m for n in needles):
            return label
    return "OTHER"
