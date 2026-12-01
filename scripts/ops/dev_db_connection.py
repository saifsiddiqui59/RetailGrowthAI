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
"""
from __future__ import annotations

import hashlib
import os
import re
import ssl
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

PROJECT = "jeearzffnjbvghwjjjrf"
DIRECT_HOST = "db." + PROJECT + ".supabase.co"
POOLER_HOST = re.compile(r"aws-[0-9]{1,4}-ap-northeast-1\.pooler\.supabase\.com")
CA_FILE = Path(__file__).resolve().parent / "certs" / "supabase-prod-ca-2021.crt"
CA_SHA256 = "807025ad50d4ed219d2c9c7d299c004f824eb00cf7f65afef607d07b72e6cafa"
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


def pg_environment(uri):
    host, port, user, password = parse(uri)
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "LC_ALL")}
    env.update(PGHOST=host, PGPORT=str(port), PGDATABASE="postgres", PGUSER=user,
               PGPASSWORD=password, PGSSLMODE="verify-full", PGSSLROOTCERT=ca_file(),
               PGCONNECT_TIMEOUT="15")
    return env


def failure_category(stderr):
    """Fixed diagnostic label only; never echo stderr, which can contain hostnames or SQL."""
    m = (stderr or "").lower()
    for label, needles in (
        ("TLS_CERTIFICATE_OR_HANDSHAKE", ("certificate", "ssl error", "ssl handshake", "ssl syscall")),
        ("AUTHENTICATION", ("password authentication failed", "sasl", "no password supplied")),
        ("POOLER_USER", ("tenant or user not found", "user not found")),
        ("NETWORK", ("could not translate host name", "connection refused", "timeout expired",
                     "network is unreachable", "could not connect to server", "connection timed out")),
        ("SQL_PERMISSION", ("permission denied",)),
    ):
        if any(n in m for n in needles):
            return label
    return "OTHER"
