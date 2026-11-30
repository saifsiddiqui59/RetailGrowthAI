"""F3-08: live reader composition must not accept test-only JWT authority.

All inputs are synthetic; these tests do not create real users or fetch JWKS.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "azure-functions" / "campaign-api"))
from feature3_private_png_runtime import build_private_png_reader_factory
from security import SupabaseJWTVerifier

ORIGIN = "https://synthetic-dev-project.supabase.co"
KEY = "sb_publishable_synthetic_test_only_12345"


def fixture_receipt(shop_id, job_id, raw):
    # Keep the real receipt shape while isolating JWT framing and byte bounds.
    # Invalid mutable/lazy values remain invalid, never coerced to bytes.
    from hashlib import sha256
    return dict(shop_id=shop_id, job_id=job_id,
                media_asset_id="11111111-1111-4111-8111-111111111111",
                image_sha256=sha256(raw).hexdigest() if type(raw) is bytes else "a"*64,
                mime_type="image/png", image_bytes=raw, private=True,
                signed_url_issued=False, approved_model=False, publish_approved=False)


def compose(**kwargs):
    return build_private_png_reader_factory(
        supabase_origin=ORIGIN,
        publishable_key=KEY,
        authoritative_rights_read=lambda *args: None,
        **kwargs,
    )


class LiveVerifierBoundaryTests(unittest.TestCase):
    def test_rejects_malformed_project_config_before_any_adapter_creation(self):
        # No JWT/JWKS client or TenantStore may be constructed from a
        # caller-supplied project URL or privileged/invalid API key.
        origins = (
            "http://synthetic-dev-project.supabase.co",
            "https://synthetic-dev-project.supabase.co.evil.test",
            "https://synthetic-dev-project.supabase.co/path",
            "https://synthetic-dev-project.supabase.co\\n",
            "https://user@synthetic-dev-project.supabase.co",
            "https://synthetic-dev-project.supabase.co:444",
        )
        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.SupabaseJWTVerifier") as verifier:
            for origin in origins:
                with self.subTest(origin=repr(origin)):
                    with self.assertRaisesRegex(ValueError, "project configuration"):
                        build_private_png_reader_factory(
                            supabase_origin=origin,
                            publishable_key=KEY,
                            authoritative_rights_read=lambda *args: True,
                        )
            for key in ("service_role_secret", "sb_secret_test123456",
                        "sb_publishable_short", KEY + "\\n", ""):
                with self.subTest(key=repr(key)):
                    with self.assertRaisesRegex(ValueError, "project configuration"):
                        build_private_png_reader_factory(
                            supabase_origin=ORIGIN,
                            publishable_key=key,
                            authoritative_rights_read=lambda *args: True,
                        )
            store.assert_not_called()
            verifier.assert_not_called()

    def test_runtime_module_compiles_before_security_tests(self):
        # Guard against malformed source escaping in generated security fixes.
        import ast
        source = (Path(__file__).resolve().parents[2] / "azure-functions" /
                  "campaign-api" / "feature3_private_png_runtime.py").read_text()
        ast.parse(source, filename="feature3_private_png_runtime.py")

    def test_live_path_rejects_callable_fixture_without_reading_rights(self):
        calls = []
        with patch("feature3_private_png_runtime.TenantStore") as store:
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            with self.assertRaisesRegex(ValueError, "trusted JWT/JWKS"):
                compose(jwt_verifier=lambda token: calls.append(token))
        self.assertEqual(calls, [])

    def test_live_path_rejects_real_verifier_with_fake_jwks_client(self):
        from types import SimpleNamespace
        verifier = object.__new__(SupabaseJWTVerifier)
        verifier.issuer = ORIGIN + "/auth/v1"
        verifier.client = SimpleNamespace(
            uri=ORIGIN + "/auth/v1/.well-known/jwks.json")
        with patch("feature3_private_png_runtime.TenantStore") as store:
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            with self.assertRaisesRegex(ValueError, "trusted JWT/JWKS"):
                compose(jwt_verifier=verifier)

    def test_live_path_accepts_concrete_verifier_without_network(self):
        verifier = SupabaseJWTVerifier(ORIGIN)
        with patch("feature3_private_png_runtime.TenantStore") as store:
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            factory = compose(jwt_verifier=verifier)
        self.assertTrue(callable(factory))

    def test_live_reader_rejects_jwks_client_replaced_after_composition(self):
        from types import SimpleNamespace
        from uuid import uuid4
        verifier = SupabaseJWTVerifier(ORIGIN)
        with patch("feature3_private_png_runtime.TenantStore") as store:
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            factory = compose(jwt_verifier=verifier)
            verifier.client = SimpleNamespace(
                uri=ORIGIN + "/auth/v1/.well-known/jwks.json")
            with self.assertRaisesRegex(ValueError, "project changed"):
                factory(str(uuid4()), str(uuid4()))
            store.return_value.member.assert_not_called()
            store.return_value.feature3_gpu_job.assert_not_called()

    def test_live_reader_rejects_same_uri_jwks_client_replacement(self):
        from jwt import PyJWKClient
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        verifier = SupabaseJWTVerifier(ORIGIN)
        with patch("feature3_private_png_runtime.TenantStore") as store:
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            factory = compose(jwt_verifier=verifier)
            shop, job = str(uuid4()), str(uuid4())
            scoped = factory(shop, job)
            verifier.client = PyJWKClient(
                ORIGIN + "/auth/v1/.well-known/jwks.json")
            with self.assertRaises(PrivateGeneratedDownloadDenied):
                scoped.read(user_token="abc.def.ghi", shop_id=shop, job_id=job)
            store.return_value.member.assert_not_called()
            store.return_value.feature3_gpu_job.assert_not_called()

    def test_live_route_rejects_malformed_compact_jws_before_backend_io(self):
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        verifier = SupabaseJWTVerifier(ORIGIN)
        calls = []

        class CountingReader:
            def __init__(self, **kwargs):
                calls.append("construct")

            def read(self, **kwargs):
                calls.append("read")
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], b"synthetic-only" * 10)

        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader",
                CountingReader):
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            for token in ("synthetic-test-token", "abc.def", "abc..def",
                          ".abc.def", "abc.def.", "abc.def.ghi.jkl",
                          "abc.def.ghi=", "abc.def.ghi+", "abc.def.ghi/",
                          "a.def.ghi", "abc.d.ghi", "abc.def.g", "ab.def.ghi", "abc.de.ghi",
                          "a" * 2049 + ".def.ghi",
                          "abc." + "b" * 6145 + ".ghi",
                          "abc.def." + "c" * 2049):
                with self.subTest(token=token):
                    with self.assertRaises(PrivateGeneratedDownloadDenied):
                        scoped.read(user_token=token, shop_id=shop, job_id=job)
            self.assertEqual(calls, ["construct"])
            # Framing alone never authorizes bytes; the real verifier and
            # downstream reader still own cryptographic/tenant checks.
            self.assertEqual(scoped.read(user_token="eyJhbGciOiJSUzI1NiIsImtpZCI6InRlc3QifQ.e30.c2ln",
                                         shop_id=shop, job_id=job), fixture_receipt(shop, job, b"synthetic-only" * 10))
            self.assertEqual(calls, ["construct", "read"])

    def test_live_route_rejects_untrusted_jose_header_before_backend_io(self):
        import base64
        import json
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        verifier = SupabaseJWTVerifier(ORIGIN)
        calls = []

        class StubReader:
            def __init__(self, **kwargs):
                pass

            def read(self, **kwargs):
                calls.append("read")
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], b"synthetic-only" * 10)

        def token(header):
            raw = json.dumps(header, separators=(",", ":")).encode()
            segment = base64.urlsafe_b64encode(raw).decode().rstrip("=")
            return segment + ".e30.c2ln"

        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader",
                StubReader):
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            for header in (
                    {"alg": "none", "kid": "test"},
                    {"alg": "HS256", "kid": "test"},
                    {"alg": "RS256"},
                    {"alg": "RS256", "kid": ""},
                    {"alg": "RS256", "kid": "test", "jku": "https://evil.test"},
                    {"alg": "RS256", "kid": "test", "crit": ["b64"]},
                    {"alg": "RS256", "kid": "test", "b64": False},
                    {"alg": "RS256", "kid": "test", "b64": True},
                    {"alg": "RS256", "kid": "test", "typ": "application/other"},
                    ["RS256", "test"]):
                with self.subTest(header=header):
                    with self.assertRaises(PrivateGeneratedDownloadDenied):
                        scoped.read(user_token=token(header),
                                    shop_id=shop, job_id=job)
            self.assertEqual(calls, [])
            self.assertEqual(scoped.read(
                user_token=token({"alg": "RS256", "kid": "test"}),
                shop_id=shop, job_id=job), fixture_receipt(shop, job, b"synthetic-only" * 10))
            self.assertEqual(calls, ["read"])

    def test_duplicate_jose_header_fields_fail_before_backend_access(self):
        import base64
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied

        calls = []

        class StubReader:
            def __init__(self, **kwargs):
                pass

            def read(self, **kwargs):
                calls.append("read")
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], b"synthetic-only" * 10)

        verifier = SupabaseJWTVerifier(ORIGIN)
        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader", StubReader):
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            for raw in (
                b'{"alg":"RS256","alg":"none","kid":"test"}',
                b'{"alg":"none","alg":"RS256","kid":"test"}',
                b'{"alg":"RS256","kid":"test","kid":"other"}',
                b'{"alg":"RS256","kid":"test","nested":{"x":1,"x":2}}',
            ):
                segment = base64.urlsafe_b64encode(raw).decode().rstrip("=")
                with self.subTest(raw=raw), self.assertRaises(PrivateGeneratedDownloadDenied):
                    scoped.read(user_token=segment + ".e30.c2ln", shop_id=shop, job_id=job)
            self.assertEqual(calls, [])

    def test_live_reader_rejects_lazy_mutable_or_custom_download_bodies(self):
        # A streamed/lazy body could be consumed after the final rights and
        # project checks; only an immutable concrete bytes value may escape.
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        verifier = SupabaseJWTVerifier(ORIGIN)
        calls = []

        class CountingReader:
            def __init__(self, **kwargs):
                pass

            def read(self, **kwargs):
                calls.append("read")
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], candidate[0])

        class BytesSubclass(bytes):
            pass

        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader",
                CountingReader):
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            candidate = [None]
            for value in (None, bytearray(b"png"), memoryview(b"png"),
                          BytesSubclass(b"png"), iter([b"png"]), "png"):
                candidate[0] = value
                with self.subTest(type=type(value).__name__):
                    with self.assertRaises(PrivateGeneratedDownloadDenied):
                        scoped.read(user_token="eyJhbGciOiJSUzI1NiIsImtpZCI6InRlc3QifQ.e30.c2ln", shop_id=shop,
                                    job_id=job)
            candidate[0] = b"synthetic-only" * 10
            self.assertEqual(
                scoped.read(user_token="eyJhbGciOiJSUzI1NiIsImtpZCI6InRlc3QifQ.e30.c2ln", shop_id=shop, job_id=job),
                fixture_receipt(shop, job, b"synthetic-only" * 10))
        self.assertEqual(len(calls), 7)

    def test_live_reader_denies_bytes_if_store_rotates_during_backend_read(self):
        # Even a successfully returned immutable payload must be discarded if
        # tenant authority changes while the private reader is performing IO.
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        verifier = SupabaseJWTVerifier(ORIGIN)
        calls = []

        class MutableStore:
            origin = ORIGIN
            key = KEY

            def member(self, *args): raise AssertionError("Unexpected RLS read")
            def feature3_gpu_job(self, *args): raise AssertionError("Unexpected RLS read")
            def feature3_generated_asset(self, *args): raise AssertionError("Unexpected RLS read")

        store = MutableStore()

        class MutatingReader:
            def __init__(self, **kwargs):
                calls.append("construct")

            def read(self, **kwargs):
                calls.append("read")
                store.origin = "https://foreign-project.supabase.co"
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], b"synthetic-private-png-bytes" * 5)

        with patch("feature3_private_png_runtime.TenantStore", return_value=store), patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader",
                MutatingReader):
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            with self.assertRaises(PrivateGeneratedDownloadDenied):
                scoped.read(user_token="eyJhbGciOiJSUzI1NiIsImtpZCI6InRlc3QifQ.e30.c2ln", shop_id=shop, job_id=job)
        self.assertEqual(calls, ["construct", "read"])

    def test_live_reader_denies_when_jwks_client_rotates_during_backend_read(self):
        # A same-URL replacement during IO cannot authorize returned bytes.
        from uuid import uuid4
        from jwt import PyJWKClient
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        verifier = SupabaseJWTVerifier(ORIGIN)
        calls = []

        class CountingReader:
            def __init__(self, **kwargs):
                pass

            def read(self, **kwargs):
                calls.append("read")
                verifier.client = PyJWKClient(
                    ORIGIN + "/auth/v1/.well-known/jwks.json")
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], b"synthetic-private-png-bytes" * 5)

        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader",
                CountingReader):
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            with self.assertRaises(PrivateGeneratedDownloadDenied):
                scoped.read(user_token="eyJhbGciOiJSUzI1NiIsImtpZCI6InRlc3QifQ.e30.c2ln", shop_id=shop, job_id=job)
        self.assertEqual(calls, ["read"])

    def test_scoped_adapter_rejects_empty_short_and_oversized_private_payloads(self):
        # The scoped HTTP-facing adapter must enforce the same byte bounds as
        # the private Storage reader even if an injected backend misbehaves.
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        verifier = SupabaseJWTVerifier(ORIGIN)
        payload = [b""]

        class StubReader:
            def __init__(self, **kwargs):
                pass

            def read(self, **kwargs):
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], payload[0])

        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader",
                StubReader):
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            for size in (0, 1, 99, 25 * 1024 * 1024 + 1):
                payload[0] = b"x" * size
                with self.subTest(size=size):
                    with self.assertRaises(PrivateGeneratedDownloadDenied):
                        scoped.read(user_token="eyJhbGciOiJSUzI1NiIsImtpZCI6InRlc3QifQ.e30.c2ln",
                                    shop_id=shop, job_id=job)
            for size in (100, 25 * 1024 * 1024):
                payload[0] = b"x" * size
                with self.subTest(size=size):
                    self.assertEqual(
                        len(scoped.read(user_token="eyJhbGciOiJSUzI1NiIsImtpZCI6InRlc3QifQ.e30.c2ln",
                                        shop_id=shop, job_id=job)["image_bytes"]), size)

    def test_ambiguous_or_nonobject_jwt_claims_denied_before_private_read(self):
        # Synthetic JWS framing only: the real verifier still owns signature,
        # issuer, audience, expiration and tenant authorization.
        import base64
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        calls = []

        class StubReader:
            def __init__(self, **kwargs):
                pass

            def read(self, **kwargs):
                calls.append("read")
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], b"synthetic-only" * 10)

        def segment(raw):
            return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

        header = segment(b'{"alg":"RS256","kid":"synthetic"}')
        verifier = SupabaseJWTVerifier(ORIGIN)
        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader",
                StubReader):
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            for raw in (
                    b'{"sub":"shop-a","sub":"shop-b"}',
                    b'{"nested":{"role":"viewer","role":"owner"}}',
                    b'["not","claims"]',
                    b'null',
                    b'{"sub":',
                    b'{"sub":"\\xff"}'):
                with self.subTest(payload=raw):
                    with self.assertRaises(PrivateGeneratedDownloadDenied):
                        scoped.read(
                            user_token=header + "." + segment(raw) + ".c2ln",
                            shop_id=shop, job_id=job)
            self.assertEqual(calls, [])
            result = scoped.read(
                user_token=header + "." + segment(b'{"sub":"synthetic"}') + ".c2ln",
                shop_id=shop, job_id=job)
            self.assertEqual(result, fixture_receipt(shop, job, b"synthetic-only" * 10))
            self.assertEqual(calls, ["read"])

    def test_nonfinite_json_constants_denied_before_private_backend(self):
        # Python's JSON decoder accepts NaN/Infinity by default even though
        # these are not valid JSON; fail closed before the JWT verifier or IO.
        import base64
        from uuid import uuid4
        from feature3_private_png_reader import PrivateGeneratedDownloadDenied
        calls = []

        class StubReader:
            def __init__(self, **kwargs):
                pass

            def read(self, **kwargs):
                calls.append("read")
                return fixture_receipt(kwargs["shop_id"], kwargs["job_id"], b"synthetic-only" * 10)

        def segment(raw):
            return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

        verifier = SupabaseJWTVerifier(ORIGIN)
        with patch("feature3_private_png_runtime.TenantStore") as store, patch(
                "feature3_private_png_runtime.Feature3RevocablePNGReader", StubReader):
            store.return_value.origin = ORIGIN
            store.return_value.key = KEY
            shop, job = str(uuid4()), str(uuid4())
            scoped = compose(jwt_verifier=verifier)(shop, job)
            valid_header = b'{"alg":"RS256","kid":"synthetic"}'
            valid_payload = b'{"sub":"synthetic"}'
            for raw_header, raw_payload in (
                    (b'{"alg":"RS256","kid":"synthetic","extra":NaN}', valid_payload),
                    (b'{"alg":"RS256","kid":"synthetic","extra":[Infinity]}', valid_payload),
                    (valid_header, b'{"sub":"synthetic","iat":NaN}'),
                    (valid_header, b'{"sub":"synthetic","nested":{"exp":-Infinity}}')):
                with self.subTest(header=raw_header, payload=raw_payload):
                    with self.assertRaises(PrivateGeneratedDownloadDenied):
                        scoped.read(
                            user_token=segment(raw_header) + "." +
                                       segment(raw_payload) + ".c2ln",
                            shop_id=shop, job_id=job)
            self.assertEqual(calls, [])
            self.assertEqual(
                scoped.read(
                    user_token=segment(valid_header) + "." +
                               segment(valid_payload) + ".c2ln",
                    shop_id=shop, job_id=job),
                fixture_receipt(shop, job, b"synthetic-only" * 10))
            self.assertEqual(calls, ["read"])

    def test_injected_isolated_store_retains_synthetic_fixture_support(self):
        class Store:
            origin = ORIGIN
            key = KEY
        factory = compose(
            tenant_store=Store(), jwt_verifier=lambda token: "synthetic-only")
        self.assertTrue(callable(factory))


if __name__ == "__main__":
    unittest.main()
