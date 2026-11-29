import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock
from uuid import UUID
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'e2e'))
import f4_retained_campaign_adapters as a

SHOP_A, SHOP_B = (str(UUID(int=i)) for i in (1, 2))
ORIGIN = 'https://rgai-dev-functions-d4e5ddbd.azurewebsites.net'


def bearer(**delta):
    claims = {'iss': a.SUPABASE + '/auth/v1', 'role': 'authenticated', 'aud': 'authenticated', 'sub': SHOP_A, **delta}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
    return {'apikey': a.PUBLIC, 'Authorization': 'Bearer abc.' + body + '.def'}


def response(status=200, raw=b'{"id":"fixture"}'):
    from unittest.mock import MagicMock
    result = MagicMock()
    result.__enter__.return_value = result
    result.getcode.return_value = status
    result.read.return_value = raw
    return result


class SignedAPI(unittest.TestCase):
    def test_exact_campaign_post_and_get(self):
        op = Mock()
        op.open.return_value = response(202, b'{"status":"PLANNING"}')
        self.assertEqual(a.signed_api(bearer(), ORIGIN, 'POST', '/api/campaigns', {'shop_id': SHOP_A}, opener=op), (202, {'status':'PLANNING'}))
        req = op.open.call_args.args[0]
        self.assertEqual(req.full_url, ORIGIN + '/api/campaigns')
        self.assertEqual(req.get_method(), 'POST')
        self.assertEqual(set(req.headers), {'Authorization', 'Accept', 'Cache-control', 'Content-type'})
        op.open.return_value = response()
        a.signed_api(bearer(), ORIGIN, 'GET', '/api/campaigns/' + SHOP_A, None, opener=op)
        self.assertEqual(op.open.call_count, 2)

    def test_foreign_origin_route_or_privileged_token_rejected_before_io(self):
        op = Mock()
        for token, origin, method, path in (
            (bearer(role='service_role'), ORIGIN, 'GET', '/api/campaigns/' + SHOP_A),
            (bearer(iss='https://foreign.example'), ORIGIN, 'GET', '/api/campaigns/' + SHOP_A),
            (bearer(), 'https://foreign.example', 'POST', '/api/campaigns'),
            (bearer(), ORIGIN, 'DELETE', '/api/campaigns/' + SHOP_A),
            (bearer(), ORIGIN, 'GET', '/api/campaigns/../admin'),
            (bearer(), ORIGIN, 'POST', '/api/campaigns/' + SHOP_A),
        ):
            with self.assertRaises(RuntimeError):
                a.signed_api(token, origin, method, path, {} if method == 'POST' else None, opener=op)
        op.open.assert_not_called()

    def test_no_retry_or_sensitive_error(self):
        for result in (response(302), response(200, b'x' * (a.MAX_BODY+1)), TimeoutError('SECRET')):
            op = Mock()
            if isinstance(result, Exception): op.open.side_effect = result
            else: op.open.return_value = result
            with self.assertRaisesRegex(RuntimeError, '^CAMPAIGN_TRANSPORT_UNCONFIRMED$'):
                a.signed_api(bearer(), ORIGIN, 'POST', '/api/campaigns', {}, opener=op)
            op.open.assert_called_once()

    def test_error_payload_is_not_returned(self):
        op = Mock()
        op.open.return_value = response(503, b'{"secret":"never return"}')
        self.assertEqual(a.signed_api(bearer(), ORIGIN, 'GET', '/api/campaigns/' + SHOP_A, None, opener=op), (503, None))


class Permits(unittest.TestCase):
    def test_reopen_and_scope(self):
        with tempfile.TemporaryDirectory() as d:
            with a.DurableShopPermits(d, [SHOP_A, SHOP_B]) as p:
                self.assertTrue(p.claim(SHOP_A))
                self.assertFalse(p.claim(SHOP_A))
                with self.assertRaises(RuntimeError): p.claim(str(UUID(int=3)))
            with a.DurableShopPermits(d, [SHOP_A, SHOP_B]) as p:
                self.assertFalse(p.claim(SHOP_A))
                self.assertTrue(p.claim(SHOP_B))
            self.assertEqual(len(list(Path(d).iterdir())), 2)

    def test_concurrent_single_claim(self):
        with tempfile.TemporaryDirectory() as d:
            def claim(_):
                with a.DurableShopPermits(d, [SHOP_A, SHOP_B]) as p: return p.claim(SHOP_A)
            with ThreadPoolExecutor(max_workers=8) as pool:
                self.assertEqual(sum(pool.map(claim, range(32))), 1)

    def test_missing_insecure_and_symlink_directories_block(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'target'; target.mkdir(mode=0o755)
            with self.assertRaises(RuntimeError): a.DurableShopPermits(target, [SHOP_A, SHOP_B])
            link = Path(d) / 'link'; link.symlink_to(target)
            with self.assertRaises(RuntimeError): a.DurableShopPermits(link, [SHOP_A, SHOP_B])
            with self.assertRaises(OSError): a.DurableShopPermits(Path(d)/'missing', [SHOP_A, SHOP_B])

if __name__ == '__main__': unittest.main()
