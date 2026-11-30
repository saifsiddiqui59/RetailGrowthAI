#!/usr/bin/env python3
"""Build one all-or-nothing F7 private review DEV SQL candidate from two source files.

SOURCE-ONLY utility. It does not connect to Supabase, apply SQL, provision Azure
resources, waive security review or authorize customer/retailer approvals.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat

ROOT = Path(__file__).resolve().parents[2]
DEV_PROJECT = "jeearzffnjbvghwjjjrf"
CANDIDATES = (
    "supabase/candidates/feature7_private_video_review_20261130.sql",
    "supabase/candidates/feature7_private_release_fences_20261130.sql",
)
MAX_SOURCE_BYTES = 128_000
START = re.compile(r"(?m)^begin;\s*$", re.IGNORECASE)
END = re.compile(r"(?m)^commit;\s*$", re.IGNORECASE)

PREFLIGHT = """
-- Serialize this exact release; fail closed on partial installations.
select pg_catalog.pg_advisory_xact_lock(731107, 20261130);
do $rgai_f7_preflight$
begin
  if to_regclass('public.shops') is null
     or to_regclass('public.campaigns') is null
     or to_regclass('public.media_assets') is null
     or to_regclass('public.shop_memberships') is null
     or to_regclass('storage.objects') is null
     or to_regprocedure('retail_private.has_role(uuid,text[])') is null
     or to_regprocedure('extensions.digest(bytea,text)') is null
     or not exists(select 1 from storage.buckets where id='retailgrowth-media' and not public)
  then raise exception 'F7 DEV release foundation mismatch'; end if;
  if to_regclass('public.feature7_private_reviews') is not null
     or to_regclass('retail_private.feature7_video_sources') is not null
     or to_regclass('retail_private.feature7_upload_rights') is not null
     or to_regprocedure('public.feature7_read_upload_generation(uuid,uuid,text)') is not null
     or to_regprocedure('public.feature7_review_source(uuid,uuid,integer,text,text)') is not null
     or exists(select 1 from pg_policies where schemaname='storage' and tablename='objects'
         and policyname='retailgrowth_f7_video_insert')
  then raise exception 'F7 DEV release already/partially installed'; end if;
end $rgai_f7_preflight$;
"""


class ReleaseGuardError(ValueError):
    pass


def _source(root: Path, name: str):
    target = root / name
    if (not target.is_file() or target.is_symlink()
            or any(p.is_symlink() for p in target.parents)):
        raise ReleaseGuardError("Missing or linked source file: " + name)
    if not stat.S_ISREG(target.lstat().st_mode):
        raise ReleaseGuardError("Non-regular source file: " + name)
    # Read one stable regular-file descriptor. A post-preflight symlink swap
    # must never make an unreviewed SQL file part of a protected release.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(target, flags)
    except OSError as exc:
        raise ReleaseGuardError("SQL source changed before opening: " + name) from exc
    with os.fdopen(fd, "rb") as reader:
        first = os.fstat(reader.fileno())
        if not stat.S_ISREG(first.st_mode) or first.st_size > MAX_SOURCE_BYTES:
            raise ReleaseGuardError("Invalid or oversized SQL candidate: " + name)
        raw = reader.read(MAX_SOURCE_BYTES + 1)
        final = os.fstat(reader.fileno())
    pathname = target.lstat()
    fence = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
    if (not stat.S_ISREG(pathname.st_mode) or fence(first) != fence(final)
            or fence(first) != fence(pathname)):
        raise ReleaseGuardError("SQL source changed while reading: " + name)
    if not raw or len(raw) > MAX_SOURCE_BYTES or b"\0" in raw:
        raise ReleaseGuardError("Invalid or oversized SQL candidate: " + name)
    try:
        value = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReleaseGuardError("Non-UTF8 SQL candidate: " + name) from exc
    begins = list(START.finditer(value))
    ends = list(END.finditer(value))
    if len(begins) != 1 or len(ends) != 1 or begins[0].start() >= ends[0].start():
        raise ReleaseGuardError("Expected exactly one BEGIN/COMMIT pair: " + name)
    leading = value[:begins[0].start()]
    if any(line.strip() and not line.lstrip().startswith("--")
           for line in leading.splitlines()):
        raise ReleaseGuardError("SQL before BEGIN is not allowed: " + name)
    if value[ends[0].end():].strip():
        raise ReleaseGuardError("SQL after COMMIT is not allowed: " + name)
    body = value[begins[0].end():ends[0].start()].strip()
    if not body:
        raise ReleaseGuardError("Empty SQL migration: " + name)
    return body, hashlib.sha256(raw).hexdigest()


def build_bundle(root: Path = ROOT):
    """Return the candidate bundle and its content SHA manifest; never apply."""
    entries = []
    bodies = []
    for name in CANDIDATES:
        body, digest = _source(root, name)
        entries.append({"path": name, "sha256": digest})
        bodies.append("-- SOURCE: " + name + "\n" + body)
    sql = (
        "-- SOURCE-ONLY: protected DEV migration candidate; DO NOT AUTO-APPLY.\n"
        "-- The target project and independent release rights MUST be verified.\n"
        "begin;\n" + PREFLIGHT.strip() + "\n\n"
        + "\n\n".join(bodies) + "\ncommit;\n"
    )
    manifest = {
        "kind": "FEATURE7_PRIVATE_TWO_CANDIDATE_ATOMIC_DEV_BUNDLE_NOT_APPLIED",
        "expected_dev_project": DEV_PROJECT,
        "files": entries,
        "bundle_sha256": hashlib.sha256(sql.encode("utf-8")).hexdigest(),
        "hosted_deployed": False,
    }
    return sql, manifest


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project-ref", required=True)
    p.add_argument("--output", type=Path, help="Write private offline bundle to a new path")
    args = p.parse_args(argv)
    if args.project_ref != DEV_PROJECT:
        raise SystemExit("BLOCKED: wrong DEV project reference")
    sql, manifest = build_bundle()
    if args.output:
        output = args.output.expanduser().resolve(strict=False)
        if output.is_relative_to(ROOT.resolve()):
            raise SystemExit("BLOCKED: write release bundle outside the checkout")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(output, flags, 0o600)
        with os.fdopen(fd, "wb") as writer:
            writer.write(sql.encode("utf-8"))
    print(json.dumps(manifest, sort_keys=True))


if __name__ == "__main__":
    main()
