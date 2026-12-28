#!/usr/bin/env python3
"""Single source of truth for the DEV website (SWA) feature flags.

frontend/.env.production declares every website flag. This script:

* ``check``  - offline policy: Y1 API origin, DEV Supabase, every known flag
  listed as true/false, Feature 6 social and GPU-bound flags off.
* ``plan``   - reads the live Y1 boolean feature settings (JSON from
  ``az functionapp config appsettings list``, filtered to RETAIL_FEATURE*)
  and turns OFF any website flag whose backend is off. It never turns a flag
  on. Writes the effective overrides to $GITHUB_ENV, a table to the step
  summary and a build id.

No secrets are read or printed: only RETAIL_FEATURE* names and their
true/false values are used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / "frontend" / ".env.production"
Y1_ORIGIN = "https://rgai-dev-y1-p0249-d4e5ddbd.azurewebsites.net"
SUPABASE_ORIGIN = "https://jeearzffnjbvghwjjjrf.supabase.co"
REAL_AI = "RETAIL_FEATURE2_REAL_AI_ENABLED"
MODE = "VITE_CAMPAIGN_GENERATION_MODE"

# Website flag -> Y1 app settings that must all be "true" for the panel to work.
# An empty tuple means the panel only reads Supabase under the user's own JWT.
FLAGS = {
    "VITE_FEATURE2_CREATIVE_PLAN_ENABLED": ("RETAIL_FEATURE2_CREATIVE_PLAN_ENABLED",),
    "VITE_FEATURE3_V2_ENABLED": ("RETAIL_FEATURE3_V2_ENABLED",),
    "VITE_FEATURE3_MODEL_REVIEW_ENABLED": ("RETAIL_FEATURE3_V2_ENABLED", "RETAIL_FEATURE3_MODEL_REVIEW_ENABLED"),
    "VITE_FEATURE3_PRIVATE_BINARY_ENABLED": ("RETAIL_FEATURE3_V2_ENABLED", "RETAIL_FEATURE3_GPU_ENABLED"),
    "VITE_FEATURE4_PLAN_REVIEW_ENABLED": ("RETAIL_FEATURE4_PLAN_REVIEW_ENABLED",),
    "VITE_FEATURE4_PLAN_ISSUE_ENABLED": ("RETAIL_FEATURE4_PLAN_REVIEW_ENABLED", "RETAIL_FEATURE4_PLAN_ISSUE_ENABLED"),
    "VITE_FEATURE4_CPU_RENDER_ENABLED": (
        "RETAIL_FEATURE4_PLAN_REVIEW_ENABLED", "RETAIL_FEATURE4_PLAN_ISSUE_ENABLED",
        "RETAIL_FEATURE4_CPU_RENDER_ENABLED", "RETAIL_FEATURE4_CPU_WORKER_ENABLED"),
    "VITE_AD_REEL_ENABLED": (),
    "VITE_SELF_MODEL_ENABLED": (),
    "VITE_FEATURE5_PREMIUM_MOTION_ENABLED": (),
    "VITE_FEATURE5_GPU_REEL_ENABLED": (),
    "VITE_FEATURE7_PRIVATE_REVIEW_ENABLED": (),
    "VITE_FEATURE7_SHORTS_ENABLED": (),
    "VITE_OSS_MOTION_TEMPLATES_ENABLED": (
        "RETAIL_FEATURE4_PLAN_REVIEW_ENABLED", "RETAIL_FEATURE4_PLAN_ISSUE_ENABLED",
        "RETAIL_FEATURE4_CPU_RENDER_ENABLED", "RETAIL_FEATURE4_CPU_WORKER_ENABLED"),
    "VITE_PART2_SOCIAL_ENABLED": (),
    "VITE_PART2_SOCIAL_AUTHORING_ENABLED": (),
    "VITE_PART2_SOCIAL_OAUTH_ENABLED": (),
    "VITE_PART2_META_OAUTH_ENABLED": (),
    "VITE_PART2_LINKEDIN_OAUTH_ENABLED": (),
}
# Must be declared false: Feature 6 is off until the owner connects social
# apps, and these Feature 3 paths need the GPU, which stays off.
MUST_BE_OFF = (
    "VITE_PART2_SOCIAL_ENABLED", "VITE_PART2_SOCIAL_AUTHORING_ENABLED",
    "VITE_PART2_SOCIAL_OAUTH_ENABLED", "VITE_PART2_META_OAUTH_ENABLED",
    "VITE_PART2_LINKEDIN_OAUTH_ENABLED",
    "VITE_FEATURE3_MODEL_REVIEW_ENABLED", "VITE_FEATURE3_PRIVATE_BINARY_ENABLED",
)
FORBIDDEN = ("sb_secret_", "SERVICE_ROLE", "FOUNDRY_API_KEY", "rgai-dev-functions-d4e5ddbd")


def parse_env(text):
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError("MALFORMED_ENV_LINE")
        key, value = line.split("=", 1)
        if key in out:
            raise ValueError("DUPLICATE_ENV_KEY " + key)
        out[key] = value
    return out


def check(text):
    """Return the declared flags; raise ValueError on any policy breach."""
    for marker in FORBIDDEN:
        if marker in text:
            raise ValueError("FORBIDDEN_MARKER " + marker)
    env = parse_env(text)
    if env.get("VITE_CAMPAIGN_API_BASE_URL") != Y1_ORIGIN:
        raise ValueError("API_ORIGIN_NOT_Y1")
    if env.get("VITE_SUPABASE_URL") != SUPABASE_ORIGIN:
        raise ValueError("SUPABASE_NOT_DEV")
    if not env.get("VITE_SUPABASE_PUBLISHABLE_KEY", "").startswith("sb_publishable_"):
        raise ValueError("PUBLISHABLE_KEY_MISSING")
    if env.get(MODE) not in ("mock", "foundry"):
        raise ValueError("GENERATION_MODE_INVALID")
    unknown = sorted(k for k in env if (k.startswith("VITE_FEATURE") or k.startswith("VITE_PART2")) and k not in FLAGS)
    if unknown:
        raise ValueError("UNKNOWN_FLAG " + ",".join(unknown))
    declared = {}
    for key in FLAGS:
        if env.get(key) not in ("true", "false"):
            raise ValueError("FLAG_NOT_DECLARED " + key)
        declared[key] = env[key] == "true"
    on = [k for k in MUST_BE_OFF if declared[k]]
    if on:
        raise ValueError("MUST_BE_OFF " + ",".join(on))
    declared[MODE] = env[MODE]
    return declared


def backend_flags(rows):
    """Only RETAIL_FEATURE* booleans; anything else is ignored, never echoed."""
    if not isinstance(rows, list):
        raise ValueError("BACKEND_SETTINGS_NOT_LIST")
    out = {}
    for row in rows:
        if isinstance(row, dict) and str(row.get("name", "")).startswith("RETAIL_FEATURE"):
            out[row["name"]] = str(row.get("value", "")).strip().lower() == "true"
    return out


def generation_mode(declared_mode, backend):
    """'foundry' only labels text as real AI; build 'mock' unless Y1 really has it on."""
    if declared_mode == "foundry" and backend.get(REAL_AI, False):
        return "foundry", "on"
    if declared_mode == "foundry":
        return "mock", "Y1 off: " + REAL_AI
    return "mock", "declared mock"


def effective(declared, backend):
    """Declared flags, downgraded to off where a required backend setting is off."""
    result, rows = {}, []
    mode, note = generation_mode(declared[MODE], backend)
    result[MODE] = mode
    rows.append((MODE, mode, note))
    for key in FLAGS:
        wanted = declared[key]
        missing = [s for s in FLAGS[key] if not backend.get(s, False)]
        on = wanted and not missing
        result[key] = on
        if not wanted:
            note = "declared off"
        elif missing:
            note = "Y1 off: " + ", ".join(missing)
        else:
            note = "on"
        rows.append((key, on, note))
    return result, rows


def as_text(value):
    return value if isinstance(value, str) else ("true" if value else "false")


def build_id(tree, flags):
    blob = tree + "\n" + "\n".join(k + "=" + as_text(v) for k, v in sorted(flags.items()))
    return hashlib.sha256(blob.encode()).hexdigest()


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    plan = sub.add_parser("plan")
    plan.add_argument("--backend-json", required=True, type=Path)
    plan.add_argument("--tree", required=True, help="git tree id of frontend/")
    args = p.parse_args(argv)
    declared = check(ENV_FILE.read_text(encoding="utf-8"))
    if args.cmd == "check":
        print("WEBSITE_FLAGS=POLICY_OK " + " ".join(k for k, v in declared.items() if v is True))
        return 0
    backend = backend_flags(json.loads(args.backend_json.read_text(encoding="utf-8")))
    flags, rows = effective(declared, backend)
    bid = build_id(args.tree, flags)
    lines = ["| Website flag | Built | Why |", "|---|---|---|"]
    lines += ["| %s | %s | %s |" % (k, on if isinstance(on, str) else ("on" if on else "off"), note)
              for k, on, note in rows]
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write("### DEV website flags\n\n" + "\n".join(lines) + "\n")
    if os.environ.get("GITHUB_ENV"):
        with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as fh:
            for k, v in flags.items():
                fh.write("%s=%s\n" % (k, as_text(v)))
            fh.write("RGAI_WEBSITE_BUILD_ID=%s\n" % bid)
    print("RGAI_WEBSITE_BUILD_ID=" + bid)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as exc:
        print("::error::WEBSITE_FLAGS " + str(exc))
        sys.exit(2)
