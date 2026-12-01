#!/usr/bin/env python3
"""Verify a local, non-deployed SWA cutover or rollback build."""
import argparse
import hashlib
import json
from pathlib import Path
from verify_p0249_swa_origin import ASSET, FLEX, Y1, ROUTES, verify, AZURE_ORIGIN, MAX_ASSET_BYTES, MAX_TOTAL_BYTES

FORBIDDEN = ("sb_secret_", "RETAIL_SUPABASE_SERVICE_ROLE_KEY", "RETAIL_FOUNDRY_API_KEY")


def inspect(root, expected):
    root = Path(root)
    if not root.is_dir() or root.is_symlink() or expected not in (FLEX, Y1):
        raise ValueError("INVALID_LOCAL_BUILD")
    config = root / "staticwebapp.config.json"
    index = root / "index.html"
    def read_file(path):
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("UNSAFE_LOCAL_ASSET")
        if path.stat().st_size > MAX_ASSET_BYTES:
            raise ValueError("LOCAL_ASSET_TOO_LARGE")
        return path.read_text(encoding="utf-8")
    cfg = json.loads(read_file(config))
    if cfg.get("navigationFallback", {}).get("rewrite") != "/index.html":
        raise ValueError("SPA_FALLBACK_MISSING")
    def read(path):
        if path in ROUTES:
            return read_file(index)
        if not ASSET.fullmatch(path):
            raise ValueError("INVALID_LOCAL_GRAPH_PATH")
        return read_file(root / path.lstrip("/"))
    count = verify(expected, read)
    manifest = {}
    total = 0
    # Inspect every output, not only currently reachable routes. Never print
    # file contents or arbitrary URLs, and never follow symlinks.
    for item in sorted(root.rglob("*")):
        if item.is_symlink():
            raise ValueError("UNSAFE_LOCAL_ASSET")
        if item.is_dir():
            continue
        if not item.is_file() or len(manifest) >= 1000:
            raise ValueError("LOCAL_INVENTORY_LIMIT")
        size = item.stat().st_size
        total += size
        if total > MAX_TOTAL_BYTES or size > MAX_ASSET_BYTES:
            raise ValueError("LOCAL_BUILD_SIZE_LIMIT")
        data = item.read_bytes()
        if any(marker.encode() in data for marker in FORBIDDEN):
            raise ValueError("PRIVILEGED_FRONTEND_SETTING")
        if item.suffix in (".js", ".mjs", ".html"):
            origins = {m.group(0).lower() for m in AZURE_ORIGIN.finditer(data.decode("utf-8"))}
            if origins - {expected}:
                raise ValueError("LOCAL_MIXED_OR_FOREIGN_ORIGIN")
        manifest[item.relative_to(root).as_posix()] = hashlib.sha256(data).hexdigest()
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"reachable_js": count, "files": len(manifest), "manifest_sha256": digest}


# Emit only fixed verifier codes, never arbitrary exception strings or bundle data.
SAFE_REASONS = frozenset(["INVALID_LOCAL_BUILD","UNSAFE_LOCAL_ASSET","LOCAL_ASSET_TOO_LARGE","SPA_FALLBACK_MISSING","INVALID_LOCAL_GRAPH_PATH","LOCAL_INVENTORY_LIMIT","LOCAL_BUILD_SIZE_LIMIT","PRIVILEGED_FRONTEND_SETTING","LOCAL_MIXED_OR_FOREIGN_ORIGIN","UNAPPROVED_EXPECTED_API_ORIGIN","SWA_INVALID_HTML","SWA_ASSET_GRAPH_SIZE_LIMIT","SWA_ENTRY_INVALID","SWA_INCONSISTENT_ROUTE_BUILD","SWA_ASSET_GRAPH_LIMIT","SWA_INVALID_JAVASCRIPT","SWA_API_ORIGIN_ABSENT_MIXED_OR_FOREIGN"])


def safe_reason(exc):
    if isinstance(exc, (RuntimeError, ValueError)) and str(exc) in SAFE_REASONS:
        return str(exc)
    if isinstance(exc, UnicodeError):
        return "LOCAL_ASSET_ENCODING_INVALID"
    if isinstance(exc, OSError):
        return "LOCAL_ASSET_IO_FAILED"
    return "UNCLASSIFIED_VERIFIER_FAILURE"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", required=True, type=Path)
    parser.add_argument("--expected", required=True, choices=("y1", "flex"))
    args = parser.parse_args()
    try:
        result = inspect(args.dist, Y1 if args.expected == "y1" else FLEX)
        print("P0249_LOCAL_SWA_" + args.expected.upper() + "=" + json.dumps(result, sort_keys=True))
        print("P0249_SWA_HOSTED_CUTOVER=false")
    except Exception as exc:
        print("P0249_LOCAL_SWA_BUILD=BLOCKED")
        print("P0249_LOCAL_SWA_REASON=" + safe_reason(exc))
        raise SystemExit(2) from None
