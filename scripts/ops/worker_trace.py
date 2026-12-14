#!/usr/bin/env python3
"""Send the Long video writer's status lines to App Insights (rgai-dev-law).

The ad reel worker's Container Apps environment keeps no console logs, so a
failed story left no trace (DEV drafts c95db279, fb5343bb, 2026-12-14).
Only lines the public log filter allows (counts, scores, codes) are sent:
never story text, prompts, keys or URLs. Best effort: never raises, 3 s
timeout, does nothing without APPLICATIONINSIGHTS_CONNECTION_STRING.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re
import urllib.request

from long_video_log_filter import keep

ROLE = "rgai-ad-reel-worker"


def _target(conn):
    parts = dict(x.split("=", 1) for x in (conn or "").split(";") if "=" in x)
    ikey, ingest = parts.get("InstrumentationKey", ""), parts.get("IngestionEndpoint", "")
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", ikey) or not re.fullmatch(r"https://[A-Za-z0-9.-]+/?", ingest):
        return None
    return ikey, ingest.rstrip("/") + "/v2/track"


def envelope(ikey, line, props=None):
    return {"name": "Microsoft.ApplicationInsights.Message", "time": datetime.now(timezone.utc).isoformat(),
            "iKey": ikey, "tags": {"ai.cloud.role": ROLE},
            "data": {"baseType": "MessageData", "baseData": {"ver": 2, "message": line, "severityLevel": 1,
                                                              "properties": {"source": "long_video", **(props or {})}}}}


def trace(line, props=None, *, conn=None, send=None):
    """Send one allowed status line; True when it was sent."""
    try:
        line = str(line or "").strip()
        target = _target(conn if conn is not None else os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING", ""))
        if not target or not keep(line):
            return False
        ikey, url = target
        body = json.dumps(envelope(ikey, line, {k: str(v)[:64] for k, v in (props or {}).items()})).encode()
        if send is None:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=3) as r:
                r.read(1024)
        else:
            send(url, body)
        return True
    except Exception:  # noqa: BLE001 - telemetry must never break a story
        return False


def tee(stream_text, props=None):
    """Forward every allowed line of a captured stderr block."""
    for line in (stream_text or "").splitlines():
        trace(line, props)
