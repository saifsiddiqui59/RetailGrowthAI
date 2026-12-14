#!/usr/bin/env python3
"""Keep only the Long video writer's own status lines from worker logs.

The repository and its Actions logs are public, so this prints an allow-list
of status prefixes (counts, scores, failure codes) and drops everything else:
no story text, prompts, keys or URLs.
"""
from __future__ import annotations

import json
import re
import sys

PREFIXES = ("long video script:", "script written:", "script failed:", "script cost to us:",
            "narrative review:", "narrative repair scenes:", "narrative scene ", "narrative provider attempts:",
            "plot check:", "outline:", "story plan model", "story:", "scene ")
SAFE = re.compile(r"^[\w\s:{}\[\]\",.\-+=/()%#]*$", re.ASCII)
SECRET = re.compile(r"https?://|key|token|secret|password|sig=", re.IGNORECASE)


def keep(line):
    line = str(line or "").strip()
    return (line.startswith(PREFIXES) and len(line) <= 600 and SAFE.match(line) is not None
            and SECRET.search(line) is None)


def main(path):
    rows = json.load(open(path, encoding="utf-8"))
    for r in rows:
        for line in str(r.get("Line", "")).splitlines():
            if keep(line):
                video = str(r.get("Video") or "")[:8]
                print(str(r.get("TimeGenerated", ""))[:19], ("[" + video + "] ") if video.isalnum() else "", line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
