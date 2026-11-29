"""Operator-local execution adapters, never a deployment/approval authority.

The permit directory MUST be pre-provisioned private durable storage shared by
all authorized executions of this fixture. Ephemeral Actions workspaces are not
suitable. No entry point: the existing release/ownership guard remains required.
"""
import base64
import json
import os
from pathlib import Path
import re
import stat
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

from f4_retained_campaign_execution import DEV_APIS, canonical, require

SUPABASE = 'https://jeearzffnjbvghwjjjrf.supabase.co'
PUBLIC = 'sb_publishable_tEqNinZfiLzrAyF4E1pAeQ_vZRvJYjq'
MAX_BODY = 256 * 1024


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def signed_api(bearer, origin, method, path, data, *, opener=None):
    """Only ordinary authenticated DEV campaign POST/GET, never admin calls."""
    return _signed_request(bearer, origin, method, path, data, opener=opener, plans=False)


def signed_plan_api(bearer, origin, method, path, data, *, opener=None):
    """Only signed draft issue/read; no review, revoke or render route."""
    return _signed_request(bearer, origin, method, path, data, opener=opener, plans=True)


def _signed_request(bearer, origin, method, path, data, *, opener, plans):
    require(origin in DEV_APIS, 'UNTRUSTED_DEV_API')
    require(isinstance(bearer, dict) and set(bearer) == {'apikey', 'Authorization'}
            and bearer['apikey'] == PUBLIC, 'SIGNED_RETAILER_REQUIRED')
    auth = bearer['Authorization']
    require(isinstance(auth, str) and len(auth) <= 8200 and
            re.fullmatch(r'Bearer [A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', auth),
            'SIGNED_RETAILER_REQUIRED')
    # Local shape checks only; actual server verifies cryptographic signature.
    try:
        middle = auth.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(middle + '=' * (-len(middle) % 4)))
        require(claims.get('iss') == SUPABASE + '/auth/v1' and
                claims.get('role') == claims.get('aud') == 'authenticated', 'SIGNED_RETAILER_REQUIRED')
        canonical(claims.get('sub'))
    except (ValueError, AttributeError, TypeError, RuntimeError):
        raise RuntimeError('SIGNED_RETAILER_REQUIRED') from None
    if plans:
        if method == 'POST':
            match = re.fullmatch(r'/api/campaigns/([^/]+)/feature4-plans', path)
            require(match is not None and type(data) is dict and set(data) == {'day_id'}, 'UNSAFE_PLAN_ROUTE')
            canonical(match[1]); canonical(data['day_id'])
        elif method == 'GET':
            match = re.fullmatch(r'/api/feature4-creative-plans/([^/]+)', path)
            require(match is not None and data is None, 'UNSAFE_PLAN_ROUTE')
            canonical(match[1])
        else:
            raise RuntimeError('UNSAFE_PLAN_ROUTE')
    elif method == 'POST':
        require(path == '/api/campaigns' and isinstance(data, dict), 'UNSAFE_CAMPAIGN_ROUTE')
    elif method == 'GET':
        require(path.startswith('/api/campaigns/') and data is None, 'UNSAFE_CAMPAIGN_ROUTE')
        canonical(path.removeprefix('/api/campaigns/'))
    else:
        raise RuntimeError('UNSAFE_CAMPAIGN_ROUTE')
    body = None if data is None else json.dumps(data, separators=(',', ':')).encode('utf-8')
    require(body is None or len(body) <= 16384, 'CAMPAIGN_REQUEST_TOO_LARGE')
    request = Request(origin + path, data=body, method=method, headers={
        'Authorization': auth, 'Accept': 'application/json', 'Cache-Control': 'no-store',
        **({'Content-Type': 'application/json'} if body is not None else {})})
    transport = opener or build_opener(ProxyHandler({}), NoRedirects())
    try:
        try:
            response = transport.open(request, timeout=25)
        except HTTPError as exc:
            response = exc
        with response:
            status = response.getcode()
            require(not 300 <= status < 400, 'CAMPAIGN_REDIRECT_DENIED')
            raw = response.read(MAX_BODY + 1)
            require(len(raw) <= MAX_BODY, 'CAMPAIGN_RESPONSE_TOO_LARGE')
            if status not in ((200, 201) if plans else (200, 202)):
                return status, None
            parsed = json.loads(raw)
            require(isinstance(parsed, dict), 'INVALID_CAMPAIGN_RESPONSE')
            return status, parsed
    except (OSError, ValueError, RuntimeError, TypeError):
        # Never expose URLs, tokens, or upstream payloads through an exception.
        raise RuntimeError('CAMPAIGN_TRANSPORT_UNCONFIRMED') from None


class DurableShopPermits:
    """POSIX one-use claim per exact retained shop, no unlock or retry API.

    Same directory across invocations; a missing/untrusted directory blocks.
    Claims survive process restarts. A write/fsync failure blocks rather than
    removing a potentially committed claim. This does not certify that the
    operator-provided filesystem is durable or shared across machines.
    """
    def __init__(self, directory, allowed_shops, *, kind="campaign"):
        require(kind in ("campaign", "draft-plan"), "PERMIT_SCOPE_INVALID")
        self.kind = kind
        self.directory = Path(directory)
        self.allowed = frozenset(canonical(x) for x in allowed_shops)
        require(len(self.allowed) == 2 and self.directory.is_absolute(), 'PERMIT_SCOPE_INVALID')
        require(not self.directory.is_symlink(), 'PERMIT_DIRECTORY_UNSAFE')
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        self.fd = os.open(self.directory, flags)
        try:
            info = os.fstat(self.fd)
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and
                    info.st_mode & 0o077 == 0, 'PERMIT_DIRECTORY_UNSAFE')
        except Exception:
            os.close(self.fd)
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def claim(self, shop_id):
        require(self.fd is not None and canonical(shop_id) in self.allowed, 'PERMIT_SCOPE_INVALID')
        name = 'retained-' + self.kind + '-v1-' + shop_id + '.claimed'
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=self.fd)
        except FileExistsError:
            return False
        try:
            marker = ('ONE_USE_RETAINED_' + self.kind.upper().replace('-', '_') + '_V1\n').encode('ascii')
            require(os.write(fd, marker) == len(marker), 'PERMIT_WRITE_UNCONFIRMED')
            os.fsync(fd)
        finally:
            os.close(fd)
        os.fsync(self.fd)
        return True
