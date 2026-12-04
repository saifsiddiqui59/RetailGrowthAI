"""Print the quality and timing telemetry of one DEV GPU session folder.

Only allow-listed receipt fields are printed (timings, GPU name, per-image
quality metrics, sizes), so a receipt can never leak a URL or token into a
public workflow log.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

FIELDS = ("ok", "mode", "steps", "error", "gpu", "timings", "seconds", "quality",
          "images", "frames", "f5_input", "model_check", "startup_seconds", "total_seconds")


def safe(value, depth=0):
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        return {str(k): safe(v, depth + 1) for k, v in list(value.items())[:40]
                if not any(s in str(k).lower() for s in ("sas", "url", "token", "key", "secret"))}
    if isinstance(value, list):
        return [safe(v, depth + 1) for v in value[:60]]
    if isinstance(value, str):
        return "[redacted]" if ("http" in value or "sig=" in value) else value[:300]
    return value


def main(folder: str) -> int:
    out = Path(folder)
    print("### GPU session quality")
    for mode in ("f3", "f5"):
        path = out / f"{mode}-receipt.json"
        if not path.exists():
            print(f"- {mode}: no receipt")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        kept = {k: safe(v) for k, v in data.items() if k in FIELDS}
        print(f"#### {mode}\n```json\n{json.dumps(kept, indent=1, sort_keys=True)[:6000]}\n```")
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()
                   and not p.name.startswith("frame_"))
    print("- files: " + ", ".join(files))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
