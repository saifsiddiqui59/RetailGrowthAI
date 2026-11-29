#!/usr/bin/env python3
"""Verify real local Vite builds for both DEV cutover and rollback, not deploy."""
import argparse
import json
from pathlib import Path
from verify_p0249_swa_origin import (
    ASSET, AZURE_ORIGIN, FLEX, Y1, ROUTES, MAX_ASSETS, MAX_ASSET_BYTES,
    MAX_TOTAL_BYTES, verify,
)


def verify_build(root, expected):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("UNSAFE_BUILD_ROOT")
    if expected not in (Y1, FLEX):
        raise ValueError("UNAPPROVED_EXPECTED_API_ORIGIN")

    def local(path):
        if path in ROUTES:
            target = root / "index.html"
        elif ASSET.fullmatch(path):
            target = root / path.lstrip("/")
        else:
            raise ValueError("UNAPPROVED_BUILD_PATH")
        if (target.is_symlink() or target.parent.is_symlink() or
                not target.is_file() or not target.resolve().is_relative_to(root.resolve()) or
                target.stat().st_size > MAX_ASSET_BYTES):
            raise ValueError("UNSAFE_BUILD_FILE")
        return target.read_text(encoding="utf-8")

    cfg = root / "staticwebapp.config.json"
    if cfg.is_symlink() or not cfg.is_file() or cfg.stat().st_size > MAX_ASSET_BYTES:
        raise ValueError("UNSAFE_SWA_CONFIG")
    config = json.loads(cfg.read_text(encoding="utf-8"))
    if config.get("navigationFallback", {}).get("rewrite") != "/index.html":
        raise ValueError("SWA_SPA_FALLBACK_MISSING")
    reached = verify(expected, local)
    # Also scan every emitted JS chunk; don't rely on perfect static import
    # discovery. Reject stale/foreign origins even in unreachable chunks.
    seen = set()
    total = 0
    assets = list(root.rglob("*.js"))
    if not 0 < len(assets) <= MAX_ASSETS:
        raise ValueError("BUILD_ASSET_COUNT_INVALID")
    for file in assets:
        path = "/" + file.relative_to(root).as_posix()
        data = local(path)
        total += len(data.encode("utf-8"))
        if total > MAX_TOTAL_BYTES:
            raise ValueError("BUILD_SIZE_LIMIT")
        seen.update(m.group(0).lower() for m in AZURE_ORIGIN.finditer(data))
    if seen != {expected}:
        raise ValueError("BUILD_API_ORIGIN_ABSENT_MIXED_OR_FOREIGN")
    return {"reachable_js": reached, "all_js": len(assets)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", required=True, type=Path)
    parser.add_argument("--expected", required=True, choices=("flex", "y1"))
    args = parser.parse_args()
    try:
        result = verify_build(args.dist, Y1 if args.expected == "y1" else FLEX)
        print("P0249_LOCAL_SWA_BUILD=" + args.expected.upper() + ":" + json.dumps(result, sort_keys=True))
        print("P0249_SWA_DEPLOYMENT_ATTEMPTED=false")
    except Exception:
        print("P0249_LOCAL_SWA_BUILD=BLOCKED")
        raise SystemExit(2) from None
