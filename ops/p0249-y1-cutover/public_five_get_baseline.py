#!/usr/bin/env python3
"""Bounded public DEV Y1 baseline, not ARM index or signed tenant acceptance.

Only pinned public health and synthetic UUID missing-JWT GETs; no credentials,
writes, Azure management, original Flex mutation, or worker activation.
"""
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from p0249_y1_canary_guard import get

UUID = "00000000-0000-4000-8000-000000000001"
ROUTES = (
    ("health", "/api/p0249/health", 200),
    ("campaign", "/api/campaigns/" + UUID, 401),
    ("render", "/api/render-jobs/" + UUID, 401),
    ("poster_job", "/api/poster-jobs/" + UUID, 401),
    ("poster_draft", "/api/poster-drafts/" + UUID, 401),
)
ROUNDS = 4
TIMEOUT = 18
IDLE_SECONDS = 240


def percentile(samples, fraction):
    return sorted(samples)[math.ceil(len(samples) * fraction) - 1]


def run_window(label, read=get):
    latencies = []
    accepted = 0
    errors_503 = 0
    for _ in range(ROUNDS):
        for name, path, expected in ROUTES:
            status, marked, seconds = read(path, TIMEOUT)
            ok = status == expected and marked is True and 0 <= seconds < TIMEOUT
            accepted += int(ok)
            errors_503 += int(status == 503)
            latencies.append(seconds)
            print("P0249_PUBLIC_GET=" + json.dumps({
                "window": label, "route": name, "status": status,
                "marked": marked, "seconds": seconds, "accepted": ok,
            }, sort_keys=True), flush=True)
    result = {
        "window": label, "samples": len(latencies), "accepted": accepted,
        "http_503": errors_503, "p95_s": percentile(latencies, .95),
        "p99_s": percentile(latencies, .99),
    }
    print("P0249_PUBLIC_BASELINE_WINDOW=" + json.dumps(result, sort_keys=True), flush=True)
    return accepted == ROUNDS * len(ROUTES)


def observe(read=get, sleep=time.sleep):
    first = run_window("initial", read)
    sleep(IDLE_SECONDS)
    second = run_window("after_240s_idle", read)
    passed = first and second
    print("P0249_PUBLIC_FIVE_GET_BASELINE=" + ("PASS" if passed else "FAIL"), flush=True)
    print("P0249_FULL_HOSTED_ACCEPTANCE=false", flush=True)
    return passed


if __name__ == "__main__":
    raise SystemExit(0 if observe() else 2)
