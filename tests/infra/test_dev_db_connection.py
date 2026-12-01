"""Offline tests for the shared strict DEV Postgres connection parser (no network)."""
from pathlib import Path
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/ops"))
import dev_db_connection as c  # noqa: E402

P = c.PROJECT
POOL = "aws-0-ap-northeast-1.pooler.supabase.com"


class AcceptedFormats(unittest.TestCase):
    def test_direct_and_session_pooler(self):
        self.assertEqual(c.parse("postgresql://postgres:x@db." + P + ".supabase.co:5432/postgres"),
                         ("db." + P + ".supabase.co", 5432, "postgres", "x"))
        self.assertEqual(c.parse("postgres://postgres." + P + ":x@" + POOL + ":5432/postgres"),
                         (POOL, 5432, "postgres." + P, "x"))

    def test_transaction_port_moves_to_session_port_on_same_host(self):
        self.assertEqual(c.parse("postgresql://postgres." + P + ":x@aws-1-ap-northeast-1.pooler.supabase.com:6543/postgres"),
                         ("aws-1-ap-northeast-1.pooler.supabase.com", 5432, "postgres." + P, "x"))

    def test_unescaped_reserved_password_and_ssl_query(self):
        raw = "pa@ss/w#rd?:%"
        host, port, user, password = c.parse(
            "postgresql://postgres." + P + ":" + raw + "@" + POOL + ":5432/postgres?sslmode=require")
        self.assertEqual((host, password), (POOL, raw))
        self.assertEqual(c.parse("postgresql://postgres." + P + ":a%40b@" + POOL + ":5432/postgres")[3], "a@b")

    def test_environment_is_verify_full_with_pinned_ca(self):
        env = c.pg_environment("postgresql://postgres." + P + ":x@" + POOL + ":6543/postgres")
        self.assertEqual((env["PGSSLMODE"], env["PGPORT"], env["PGUSER"]), ("verify-full", "5432", "postgres." + P))
        self.assertEqual(env["PGSSLROOTCERT"], str(c.CA_FILE))
        self.assertNotIn("PGOPTIONS", env)


class Denials(unittest.TestCase):
    def test_other_targets_and_options_are_rejected(self):
        for url in (
            "postgresql://postgres:x@db.foreign.supabase.co:5432/postgres",
            "postgresql://postgres:x@db." + P + ".supabase.co:6543/postgres",
            "postgresql://postgres:x@db." + P + ".supabase.co:5432/postgres?sslmode=disable",
            "postgresql://postgres.other:x@" + POOL + ":5432/postgres",
            "postgresql://postgres:x@" + POOL + ":5432/postgres",
            "postgresql://postgres." + P + ":x@aws-0-us-east-1.pooler.supabase.com:5432/postgres",
            "postgresql://postgres." + P + ":x@" + POOL + ".evil.com:5432/postgres",
            "postgresql://postgres." + P + ":x@" + POOL + ":5432/other",
            "postgresql://postgres." + P + ":@" + POOL + ":5432/postgres",
            "postgresql://postgres." + P + ":[YOUR-PASSWORD]@" + POOL + ":5432/postgres",
            "mysql://postgres:x@db." + P + ".supabase.co:5432/postgres",
            "", None,
        ):
            with self.subTest(url=url), self.assertRaises(ValueError) as ctx:
                c.parse(url)
            self.assertNotIn("x@", str(ctx.exception))

    def test_ca_pin(self):
        self.assertEqual(c.ca_file(), str(c.CA_FILE))

    def test_failure_labels_never_echo(self):
        self.assertEqual(c.failure_category("FATAL: password authentication failed for user secret"), "AUTHENTICATION")
        self.assertEqual(c.failure_category("SSL error: certificate verify failed"), "TLS_CERTIFICATE_OR_HANDSHAKE")
        self.assertEqual(c.failure_category("FATAL: Tenant or user not found"), "POOLER_USER")
        self.assertEqual(c.failure_category(None), "OTHER")


class FakeResponse(io.BytesIO):
    def __init__(self, body, url, status=200):
        super().__init__(json.dumps(body).encode())
        self.status, self._url = status, url

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, pooler, login):
        self.pooler, self.login, self.calls = pooler, login, []

    def open(self, req, timeout):
        self.calls.append((req.get_method(), req.full_url, req.data))
        body = self.pooler if req.full_url.endswith("/config/database/pooler") else self.login
        return FakeResponse(body, req.full_url)


TOKEN = "sbp_" + "a" * 40
POOLERS = [{"db_host": POOL, "db_port": 6543, "pool_mode": "transaction"},
           {"db_host": POOL, "db_port": 5432, "pool_mode": "session"}]


class AccessTokenRoute(unittest.TestCase):
    def setUp(self):
        c._TOKEN_ENV.clear()

    def test_temporary_login_role_switches_to_postgres_with_pinned_tls(self):
        opener = FakeOpener(POOLERS, {"role": "cli_login_postgres", "password": "tmp", "ttl_seconds": 300})
        env = c.token_environment(TOKEN, opener=opener)
        self.assertEqual((env["PGHOST"], env["PGPORT"], env["PGUSER"], env["PGPASSWORD"]),
                         (POOL, "5432", "cli_login_postgres." + P, "tmp"))
        self.assertEqual((env["PGSSLMODE"], env["PGSSLROOTCERT"], env["PGOPTIONS"]),
                         ("verify-full", str(c.CA_FILE), "-c role=postgres"))
        self.assertEqual([x[0] for x in opener.calls], ["GET", "POST"])
        self.assertTrue(all(x[1].startswith(c.API + "/") for x in opener.calls))
        self.assertEqual(json.loads(opener.calls[1][2]), {"read_only": False})
        c.token_environment(TOKEN, opener=opener)
        self.assertEqual(len(opener.calls), 2, "one temporary role per process")

    def test_token_preferred_over_stored_url(self):
        with mock.patch.dict(os.environ, {"RETAIL_SUPABASE_ACCESS_TOKEN": TOKEN}), \
                mock.patch.object(c, "token_environment", return_value={"PGUSER": "t"}) as tok:
            self.assertEqual(c.pg_environment("not a url"), {"PGUSER": "t"})
            tok.assert_called_once_with(TOKEN)
        with mock.patch.dict(os.environ, {"RETAIL_SUPABASE_ACCESS_TOKEN": ""}):
            self.assertEqual(c.pg_environment("postgresql://postgres:x@db." + P + ".supabase.co:5432/postgres")["PGUSER"], "postgres")

    def test_session_settings_are_repeated_as_sql_because_pooler_drops_options(self):
        env = {"PGOPTIONS": "-c role=postgres -c default_transaction_read_only=on -c statement_timeout=15000"}
        self.assertEqual(c.session_sql(env), "set session role = 'postgres';\n"
                         "set session default_transaction_read_only = 'on';\n"
                         "set session statement_timeout = '15000';\n")
        self.assertEqual(c.dump_role_args(env), ["--role=postgres"])
        self.assertEqual((c.session_sql({}), c.dump_role_args({})), ("", []))
        with self.assertRaises(ValueError):
            c.session_sql({"PGOPTIONS": "-c search_path=evil"})

    def test_unexpected_api_answers_are_rejected(self):
        good_login = {"role": "cli_login_postgres", "password": "tmp"}
        for pooler, login in (
            ([{"db_host": "evil.example.com"}], good_login),
            ([{"db_host": POOL}, {"db_host": "aws-1-ap-northeast-1.pooler.supabase.com"}], good_login),
            (POOLERS, {"role": "Robert'); drop", "password": "x"}),
            (POOLERS, {"role": "cli_login_postgres", "password": ""}),
        ):
            with self.subTest(pooler=pooler, login=login), self.assertRaises(ValueError):
                c._TOKEN_ENV.clear()
                c.token_environment(TOKEN, opener=FakeOpener(pooler, login))
        with self.assertRaises(ValueError):
            c.token_environment("short")



class ResetLoginTests(unittest.TestCase):
    def test_reset_forgets_cached_temporary_login(self):
        c._TOKEN_ENV["t" * 30] = {"PGPASSWORD": "old"}
        c.reset_login()
        self.assertEqual(c._TOKEN_ENV, {})


if __name__ == "__main__":
    unittest.main()
