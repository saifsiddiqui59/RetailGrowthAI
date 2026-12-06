#!/usr/bin/env python3
"""Wake-up messages for the Azure ad reel worker (stdlib only, DEV).

Owner decision 2026-12-06: a small timer job checks every 2 minutes. The
KEDA postgresql trigger never fired, while the azure-queue trigger already
works in this environment for the CPU render worker. So:

  tick   (timer job, 0.25 vCPU): count QUEUED reels in Supabase; put one wake
         message on the storage queue for each reel that has none yet. The
         heavy 4 vCPU worker starts only when a message is waiting.
  take   (worker, first thing): remove one wake message so KEDA does not start
         a second worker for the same reel. Never fails the reel.

The timer also starts the GPU for AI motion shots (owner 2026-12-06): when a
premium motion request waits and no run of the guarded GPU workflow
retail-dev-f5-gpu-reel.yml is queued or running, it dispatches that workflow
on main (fine-grained token, Actions only, this repository only). All GPU
caps, the always-deallocate teardown and Azure's hard job limits stay inside
that workflow; the timer never touches Azure GPU itself.

Env: RGAI_SUPABASE_URL, RGAI_SUPABASE_SERVICE_KEY (tick only),
RGAI_ACTIONS_DISPATCH_TOKEN (tick, optional: without it GPU waits for GitHub's schedule),
RGAI_AD_REEL_QUEUE_URL (https://<account>.queue.core.windows.net/<queue>),
RGAI_AD_REEL_QUEUE_SAS (queue SAS, permissions r/a/p). Nothing secret and no
tenant data is printed: only counts.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))

QUEUE_URL = re.compile(r"https://[a-z0-9]{3,24}\.queue\.core\.windows\.net/[a-z0-9-]{3,63}")
MAX_ADD = 2  # the worker job runs at most 2 reels at once
GITHUB_API = "https://api.github.com/repos/saifsiddiqui59/RetailGrowthAI/actions/workflows/retail-dev-f5-gpu-reel.yml"
# Try-on on My model (owner 2026-12-06): same rule, its own guarded workflow.
TRYON_API = "https://api.github.com/repos/saifsiddiqui59/RetailGrowthAI/actions/workflows/retail-dev-self-tryon.yml"


class WakeError(RuntimeError):
    pass


def queue_config(env=os.environ):
    url = (env.get("RGAI_AD_REEL_QUEUE_URL") or "").rstrip("/")
    sas = (env.get("RGAI_AD_REEL_QUEUE_SAS") or "").lstrip("?")
    if QUEUE_URL.fullmatch(url) is None or "sig=" not in sas:
        raise WakeError("queue url or SAS missing")
    return url, sas


def _call(method, url, body=None, opener=urlopen):
    req = Request(url, data=body, method=method, headers={"x-ms-version": "2021-08-06"})
    try:
        with opener(req, timeout=20) as r:
            return r.status, dict(r.headers), r.read(64 << 10)
    except HTTPError as exc:  # never echo the URL: it carries the SAS
        raise WakeError("queue %s -> HTTP %d" % (method, exc.code)) from None
    except URLError:
        raise WakeError("queue %s unreachable" % method) from None


def waiting(cfg, opener=urlopen):
    url, sas = cfg
    _, headers, _ = _call("GET", f"{url}?comp=metadata&{sas}", opener=opener)
    low = {k.lower(): v for k, v in headers.items()}
    return int(low.get("x-ms-approximate-messages-count", "0"))


def add(cfg, opener=urlopen):
    url, sas = cfg
    text = base64.b64encode(b"ad-reel").decode()
    body = f"<QueueMessage><MessageText>{text}</MessageText></QueueMessage>".encode()
    _call("POST", f"{url}/messages?messagettl=3600&{sas}", body, opener=opener)


def take(cfg, opener=urlopen):
    """Remove one waiting message. Returns True if one was removed."""
    url, sas = cfg
    _, _, data = _call("GET", f"{url}/messages?numofmessages=1&visibilitytimeout=60&{sas}", opener=opener)
    msg = ET.fromstring(data or b"<QueueMessagesList/>").find("QueueMessage")
    if msg is None:
        return False
    mid, pop = msg.findtext("MessageId") or "", msg.findtext("PopReceipt") or ""
    _call("DELETE", f"{url}/messages/{quote(mid, safe='')}?popreceipt={quote(pop, safe='')}&{sas}", opener=opener)
    return True


def to_add(pending, already_waiting):
    return max(0, min(MAX_ADD, int(pending) - int(already_waiting)))


def tick(env=os.environ, opener=urlopen, pending_fn=None):
    if pending_fn is None:
        from f5_gpu_reel_queue import config, rpc
        n = rpc("ad_reel_pending", {}, config(env))
    else:
        n = pending_fn()
    if not isinstance(n, int) or n < 0:
        raise WakeError("unexpected pending count")
    if n == 0:
        print("AD_REEL_TICK queued=0 added=0", flush=True)
        return 0
    cfg = queue_config(env)
    k = to_add(n, waiting(cfg, opener))
    for _ in range(k):
        add(cfg, opener)
    print("AD_REEL_TICK queued=%d added=%d" % (n, k), flush=True)
    return k


def _github(method, url, token, body=None, opener=urlopen):
    req = Request(url, data=body, method=method, headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "rgai-ad-reel-tick"})
    try:
        with opener(req, timeout=20) as r:
            return r.status, r.read(256 << 10)
    except HTTPError as exc:
        raise WakeError("github %s -> HTTP %d" % (method, exc.code)) from None
    except URLError:
        raise WakeError("github %s unreachable" % method) from None


def gpu_tick(env=os.environ, opener=urlopen, pending_fn=None, api=GITHUB_API,
             pending_rpc="feature5_gpu_reel_pending"):
    """Start the guarded GPU workflow when a request waits. Returns
    'idle', 'busy', 'started' or 'no-token'."""
    import json
    if pending_fn is None:
        from f5_gpu_reel_queue import config, rpc
        n = rpc(pending_rpc, {}, config(env))
    else:
        n = pending_fn()
    if not isinstance(n, int) or n <= 0:
        return "idle"
    token = env.get("RGAI_ACTIONS_DISPATCH_TOKEN") or ""
    if len(token) < 20:
        return "no-token"
    for status in ("queued", "in_progress", "waiting", "pending", "requested"):
        _, data = _github("GET", f"{api}/runs?status={status}&per_page=1", token, opener=opener)
        if (json.loads(data or b"{}").get("total_count") or 0) > 0:
            return "busy"
    _github("POST", f"{api}/dispatches", token, json.dumps({"ref": "main"}).encode(), opener=opener)
    return "started"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if cmd == "tick":
        tick()
        try:
            print("AD_REEL_TICK gpu=%s" % gpu_tick(), flush=True)
        except Exception as exc:  # noqa: BLE001 - the CPU wake above already happened
            print("AD_REEL_TICK gpu=error (%s)" % type(exc).__name__, flush=True)
        try:
            print("AD_REEL_TICK tryon=%s" % gpu_tick(api=TRYON_API, pending_rpc="self_tryon_pending"), flush=True)
        except Exception as exc:  # noqa: BLE001 - never fails the tick
            print("AD_REEL_TICK tryon=error (%s)" % type(exc).__name__, flush=True)
        return 0
    if cmd == "take":
        try:
            print("AD_REEL_WAKE taken=%s" % take(queue_config()), flush=True)
        except WakeError as exc:
            print("AD_REEL_WAKE skipped (%s)" % exc, flush=True)
        return 0
    print("usage: ad_reel_wake.py tick|take", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
