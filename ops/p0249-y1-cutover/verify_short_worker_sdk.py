#!/usr/bin/env python3
"""Offline exact SDK metadata proof for 38 HTTP plus eight short workers.

No host startup, handler execution, credentials, network, or uploaded worker ZIP.
The existing verified vendored HTTP ZIP supplies dependencies. The already
verified short-stage source supplies only the two deliberately changed members.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from prepare_http_only import HTTP, MEMBER, ORIGINAL, SHORT_HOST, strip_only_long_render_trigger
from vendor_http_package import MAX_FILES, MAX_TOTAL, PREFIX, safe_name

QUEUES = {
    "plan_campaign": "retail-campaign-planning",
    "planning_poison": "retail-campaign-planning-poison",
    "render_poison": "retail-reel-render-poison",
    "render_campaign_poster": "retail-poster-render",
}
TIMERS = {
    "recover_stale_jobs": "0 */2 * * * *",
    "dispatch_onboarding_emails": "0 */10 * * * *",
    "dispatch_pending_posters": "0 */2 * * * *",
    "feature2_collect_india_trends": "0 15 5 * * *",
}
HTTP_NAMES = HTTP | {"p0249_health"}


def validate_metadata(rows):
    expected = HTTP_NAMES | QUEUES.keys() | TIMERS.keys()
    if not isinstance(rows, list) or len(rows) != len(expected) or {r["name"] for r in rows} != expected:
        raise ValueError("SHORT_WORKER_INDEX_DRIFT")
    for row in rows:
        name, bindings = row["name"], row["bindings"]
        if name in HTTP_NAMES:
            if (sum(b["type"] == "httpTrigger" for b in bindings) != 1
                    or any(b["type"] not in ("httpTrigger", "http") for b in bindings)):
                raise ValueError("HTTP_BINDING_DRIFT")
        elif name in QUEUES:
            if (len(bindings) != 1 or bindings[0]["type"] != "queueTrigger"
                    or bindings[0].get("queueName") != QUEUES[name]
                    or bindings[0].get("connection") != "RETAIL_STORAGE"):
                raise ValueError("QUEUE_BINDING_DRIFT")
        elif (len(bindings) != 1 or bindings[0]["type"] != "timerTrigger"
                or bindings[0].get("schedule") != TIMERS[name]
                or bindings[0].get("runOnStartup") is not False
                or bindings[0].get("useMonitor") is not True):
            raise ValueError("TIMER_BINDING_DRIFT")


def check_archive(z):
    entries = z.infolist()
    if (len(entries) > MAX_FILES + 120 or sum(e.file_size for e in entries) > MAX_TOTAL
            or len({e.filename for e in entries}) != len(entries)
            or any(not safe_name(e.filename) or stat.S_ISLNK(e.external_attr >> 16) for e in entries)
            or z.testzip() is not None):
        raise ValueError("UNSAFE_SHORT_STAGE_ARCHIVE")


def build_local_package(http_zip, short_zip, output):
    """Build one local ZIP; preserve every dependency and non-stage member.

    This is not a release or authorization. The offline workflow never
    uploads the consumer-bearing ZIP; a future protected release must
    independently rebuild and verify it before any live handoff.
    """
    if output.exists() or output.is_symlink():
        raise ValueError("SHORT_STAGE_OUTPUT_EXISTS")
    with ZipFile(http_zip) as http, ZipFile(short_zip) as short:
        check_archive(http)
        check_archive(short)
        original = {n for n in http.namelist() if not n.startswith(PREFIX)}
        if original != set(short.namelist()):
            raise ValueError("SHORT_STAGE_INVENTORY_DRIFT")
        if any(http.read(n) != short.read(n) for n in original - {MEMBER, "host.json"}):
            raise ValueError("SHORT_STAGE_SOURCE_DRIFT")
        if (short.read(MEMBER) != strip_only_long_render_trigger(ORIGINAL.read_bytes())
                or short.read("host.json") != SHORT_HOST.read_bytes()):
            raise ValueError("SHORT_STAGE_CONTRACT_DRIFT")
        if not any(n.startswith(PREFIX) for n in http.namelist()):
            raise ValueError("SHORT_STAGE_DEPENDENCIES_ABSENT")
        created = False
        try:
            with ZipFile(output, "x", ZIP_DEFLATED) as target:
                created = True
                for entry in http.infolist():
                    upstream = short if entry.filename in (MEMBER, "host.json") else http
                    target.writestr(copy.copy(upstream.getinfo(entry.filename)), upstream.read(entry.filename))
            with ZipFile(output) as target:
                check_archive(target)
                if target.namelist() != http.namelist():
                    raise ValueError("SHORT_STAGE_FINAL_INVENTORY_DRIFT")
                for name in target.namelist():
                    upstream = short if name in (MEMBER, "host.json") else http
                    if (target.read(name) != upstream.read(name)
                            or target.getinfo(name).external_attr != upstream.getinfo(name).external_attr):
                        raise ValueError("SHORT_STAGE_FINAL_MEMBER_DRIFT")
        except Exception:
            if created:
                output.unlink(missing_ok=True)
            raise


def verify(http_zip, short_zip, output=None):
    with tempfile.TemporaryDirectory(prefix="p0249-short-index-") as directory:
        root = Path(directory) / "extracted"
        root.mkdir()
        package = output if output is not None else Path(directory) / "y1-46-short-worker-vendored.zip"
        build_local_package(http_zip, short_zip, package)
        with package.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        with ZipFile(package) as z:
            check_archive(z)
            z.extractall(root)
        program = r'''
import json, socket, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path[:0] = [str(root), str(root / ".python_packages/lib/site-packages")]
def deny(*args, **kwargs):
    raise RuntimeError("NETWORK_FORBIDDEN_DURING_SHORT_INDEX")
socket.socket.connect = deny
socket.socket.connect_ex = deny
socket.create_connection = deny
import function_app
rows = [{"name": f.get_function_name(),
         "bindings": json.loads(f.get_function_json())["bindings"]}
        for f in function_app.app.get_functions()]
print(json.dumps(rows))
'''
        result = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", program, str(root)],
                                cwd=root, env={"PATH": os.defpath, "LANG": "C.UTF-8"},
                                text=True, capture_output=True, timeout=120)
        if result.returncode:
            print(result.stderr[-4000:], file=sys.stderr)
            raise RuntimeError("SHORT_WORKER_SDK_IMPORT_FAILED")
        validate_metadata(json.loads(result.stdout))
        print("P0249_SHORT_WORKER_REAL_SDK_INDEX=38_HTTP_4_QUEUE_4_TIMER_NO_LONG_RENDER")
        print("P0249_SHORT_WORKER_LOCAL_ZIP_SHA256=" + digest)
        print("P0249_SHORT_WORKER_HOSTED_ACTIVATION=false")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--http-vendored", required=True, type=Path)
    parser.add_argument("--short-source", required=True, type=Path)
    parser.add_argument("--output", type=Path, help="Retain the exact SDK-tested ZIP for a separate protected release")
    args = parser.parse_args()
    verify(args.http_vendored, args.short_source, args.output)
