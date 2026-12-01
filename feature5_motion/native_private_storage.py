"""F5 private MP4 upload and streaming byte readback for the existing bucket.

Inert until explicitly enabled by a trusted worker. Uses the same Supabase
backend authentication and no-redirect pattern as Feature3 private storage.
No bucket creation, signed URL, deletion, retries, or billing operations.
The supplied guard MUST independently verify the exact durable IMPORT_INTENT
and current rights/lease. Only the existing importer may call these methods.
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit, quote
from urllib.request import Request, HTTPRedirectHandler, build_opener
from threading import Lock

from .contracts import canonical_uuid
from .part3_private_import_bridge import BUCKET, MAX_MEDIA, UnknownPart3PrivateImport
from .wan22_motion_adapter import WanCompatibilityError

_SHA = re.compile(r"^[a-f0-9]{64}$")
_PROJECT = re.compile(r"^[a-z0-9]+[.]supabase[.]co$")
_CHUNK = 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class NativePrivateStorage:
    def __init__(self, *, origin, approved_origin, backend_secret, verify_current_import,
                 transport=None, enabled=False):
        u=urlsplit(origin) if isinstance(origin,str) else None
        if (u is None or origin!=approved_origin or u.scheme!="https"
                or not _PROJECT.fullmatch(u.netloc) or u.path not in ("","/")
                or u.query or u.fragment):
            raise WanCompatibilityError("Exact reviewed Supabase project origin required")
        if (not isinstance(backend_secret,str) or len(backend_secret)>16384
                or any(ord(c)<33 or ord(c)>126 for c in backend_secret)):
            raise WanCompatibilityError("Trusted backend credential required")
        if backend_secret.startswith("sb_secret_") and len(backend_secret)>=20:
            self._headers={"apikey":backend_secret}
        elif backend_secret.startswith("eyJ") and backend_secret.count(".")==2:
            self._headers={"apikey":backend_secret,"Authorization":"Bearer "+backend_secret}
        else:
            raise WanCompatibilityError("Trusted backend credential required")
        self._origin=origin.rstrip("/")
        self._verify=verify_current_import
        self._transport=transport or build_opener(_NoRedirect()).open
        self._enabled=enabled
        self._attempted=set()
        self._lock=Lock()

    def _scope(self, shop, job, attempt, key):
        if self._enabled is not True or not callable(self._verify):
            raise WanCompatibilityError("Native private Storage disabled")
        shop,job,attempt=map(canonical_uuid,(shop,job,attempt))
        if key!=f"{shop}/renders/{job}/{attempt}.mp4":
            raise WanCompatibilityError("Foreign native private object")
        if self._verify(shop,job,attempt,BUCKET,key) is not True:
            raise WanCompatibilityError("Current durable private import required")
        return shop,job,attempt,key

    def _url(self,key):
        return self._origin+"/storage/v1/object/"+BUCKET+"/"+quote(key,safe="/")

    def _open(self,method,key,payload=None):
        headers=dict(self._headers)
        if method=="POST":
            headers.update({"Content-Type":"video/mp4","x-upsert":"false"})
        return self._transport(Request(self._url(key),data=payload,headers=headers,method=method),
                               timeout=30)

    def _check_response(self,response,key):
        code=response.getcode()
        if response.geturl()!=self._url(key) or type(code) is not int or not 200<=code<300:
            raise UnknownPart3PrivateImport("Private Storage response unconfirmed")

    @staticmethod
    def _read_local(path,digest):
        # Stable descriptor; do not read through a symlink or special file.
        if not hasattr(os,"O_NOFOLLOW") or not hasattr(os,"O_NONBLOCK"):
            raise WanCompatibilityError("Secure private file read unavailable")
        p=Path(path)
        def identity(s):
            return (s.st_dev,s.st_ino,s.st_mode,s.st_nlink,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
        before=p.stat(follow_symlinks=False)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_mode&0o077
                or not 1024<=before.st_size<=MAX_MEDIA):
            raise WanCompatibilityError("Invalid private MP4")
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as stream:
            if identity(os.fstat(stream.fileno()))!=identity(before):
                raise WanCompatibilityError("Private file changed before upload")
            raw=stream.read(MAX_MEDIA+1)
            if (len(raw)!=before.st_size or sha256(raw).hexdigest()!=digest
                    or identity(os.fstat(stream.fileno()))!=identity(before)
                    or identity(p.stat(follow_symlinks=False))!=identity(before)):
                raise WanCompatibilityError("Private bytes changed before upload")
        return raw

    def upload_private_once(self,shop,job,attempt,path,key,digest):
        scope=self._scope(shop,job,attempt,key)
        if type(digest) is not str or not _SHA.fullmatch(digest):
            raise WanCompatibilityError("Immutable media digest required")
        raw=self._read_local(path,digest)
        self._scope(*scope)
        # Cross-process single-use is enforced by the existing SQL CAS.
        # This process also fences even a lost HTTP acknowledgement.
        with self._lock:
            if scope in self._attempted:
                raise UnknownPart3PrivateImport("Storage attempt already consumed")
            self._attempted.add(scope)
        try:
            with self._open("POST",key,raw) as response:
                self._check_response(response,key)
                ack=response.read(65537)
            if type(ack) is not bytes or len(ack)>65536:
                raise UnknownPart3PrivateImport("Private Storage ACK oversized")
            def unique(pairs):
                result={}
                for k,v in pairs:
                    if k in result:
                        raise ValueError("Duplicate ACK field")
                    result[k]=v
                return result
            row=json.loads(ack.decode("utf-8"),object_pairs_hook=unique)
            if type(row) is not dict or row.get("Key") not in (key,BUCKET+"/"+key):
                raise UnknownPart3PrivateImport("Private Storage ACK identity denied")
            self._scope(*scope)
            return {"bucket":BUCKET,"path":key,"private":True,"sha256":digest,"bytes":len(raw)}
        except Exception as exc:
            raise UnknownPart3PrivateImport("Private upload uncertain; never replay") from exc

    def read_back_private_chunks(self,shop,job,attempt,bucket,key):
        if bucket!=BUCKET:
            raise WanCompatibilityError("Unexpected private bucket")
        scope=self._scope(shop,job,attempt,key)
        try:
            with self._open("GET",key) as response:
                self._check_response(response,key)
                total=0
                while True:
                    block=response.read(_CHUNK)
                    if type(block) is not bytes or len(block)>_CHUNK:
                        raise UnknownPart3PrivateImport("Invalid private readback chunk")
                    if not block:
                        break
                    total+=len(block)
                    if total>MAX_MEDIA:
                        raise UnknownPart3PrivateImport("Private readback exceeds limit")
                    yield block
                if total<1024:
                    raise UnknownPart3PrivateImport("Private readback empty or incomplete")
            self._scope(*scope)
        except Exception as exc:
            raise UnknownPart3PrivateImport("Private readback unconfirmed") from exc
