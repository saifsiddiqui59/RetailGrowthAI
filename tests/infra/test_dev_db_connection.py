"""Offline tests for the shared strict DEV Postgres connection parser (no network)."""
from pathlib import Path
import sys
import unittest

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


if __name__ == "__main__":
    unittest.main()
