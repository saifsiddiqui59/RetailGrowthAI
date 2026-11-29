#!/usr/bin/env python3
"""Read-only current Flex deployment blob candidate, not active/restore proof.

Use the exact scoped ARM deployment container, Entra read authorization and
ETag-conditional download. Never extract, execute, upload or retain the ZIP.
The same-run independent active package and restore proof remain mandatory.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlsplit
import zipfile

from feature4_original_package_inventory import DEV_SITE, STORAGE, scope, require
from feature4_original_source_contract import collect, decode, MANIFEST

BLOB = "released-package.zip"
MAX_ZIP = 512 * 1024 * 1024
MAX_SOURCE = 1024 * 1024


def container(site, subscription):
    scope(site, subscription)
    storage = site["properties"]["functionAppConfig"]["deployment"]["storage"]
    require(storage["type"].lower() == "blobcontainer", "not-container")
    url = urlsplit(storage["value"])
    name = url.path.removeprefix("/")
    require(url.scheme == "https" and url.netloc == STORAGE + ".blob.core.windows.net"
            and not url.query and not url.fragment
            and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", name)
            and "--" not in name, "unsafe-container")
    return name


def identity(blob):
    require(isinstance(blob, dict) and blob.get("name") == BLOB, "blob-identity")
    p = blob["properties"]
    size, etag = p["contentLength"], p["etag"]
    require(type(size) is int and 0 < size <= MAX_ZIP, "blob-size")
    require(isinstance(etag, str) and re.fullmatch(r'"?0x[0-9A-Fa-f]+"?', etag), "blob-etag")
    return size, etag


def az(*args):
    # No key/SAS fallback, command logging, or untrusted shell execution.
    result = subprocess.run(["az", *args, "--only-show-errors"], check=True,
                            capture_output=True, timeout=180)
    require(len(result.stdout) <= 2 * 1024 * 1024, "oversized-cli-output")
    return json.loads(result.stdout) if result.stdout.strip() else None


def inspect_zip(path, live_functions):
    require(path.stat().st_size <= MAX_ZIP, "zip-size")
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        require(len(entries) <= 100000 and len({x.filename for x in entries}) == len(entries),
                "zip-entry-ambiguity")
        def source(name):
            info = z.getinfo(name)
            require(info.file_size <= MAX_SOURCE and not info.is_dir(), "source-size")
            with z.open(info) as f:
                data = f.read(MAX_SOURCE + 1)
            require(len(data) <= MAX_SOURCE, "source-size")
            return data.decode("utf-8")
        require(isinstance(json.loads(source("host.json")), dict), "host-json")
        bindings = collect(source("function_app.py"))
        # A named binding comparison is a necessary condition, not active bytes proof.
        prefix = DEV_SITE + "/"
        names = [x["name"] for x in live_functions]
        require(all(isinstance(n, str) and n.startswith(prefix) and n.count("/") == 1
                    for n in names) and len(set(names)) == len(names), "index-identity")
        expected = decode(json.loads(MANIFEST.read_text())["legacy_bindings"])
        planner = source("planning_worker.py")
        return {"candidate_sha256": digest,
                "candidate_index_matches_live": set(bindings) == {n[len(prefix):] for n in names},
                "candidate_legacy_bindings_match": all(bindings.get(k) == v for k, v in expected.items()),
                "candidate_retained_planner_source_marker": "retained_fixture_enabled" in planner,
                "active_package_proved": False,
                "restore_proved": False,
                "mutation_permitted": False}


def run(root, subscription, cli=az):
    site = json.loads((root / "original.json").read_text())
    name = container(site, subscription)
    args = ("--account-name", STORAGE, "--container-name", name,
            "--name", BLOB, "--auth-mode", "login")
    before = identity(cli("storage", "blob", "show", *args, "-o", "json"))
    with tempfile.TemporaryDirectory(prefix="f4-package-", dir=root) as temp:
        file = Path(temp) / "candidate.zip"
        cli("storage", "blob", "download", *args, "--if-match", before[1],
            "--file", str(file), "--no-progress", "-o", "none")
        require(file.stat().st_size == before[0], "download-size")
        require(identity(cli("storage", "blob", "show", *args, "-o", "json")) == before,
                "blob-changed")
        # Refresh host identity/container and index, so a stale observation cannot
        # masquerade as a matching candidate.
        site_after = cli("resource", "show", "-g", "rg-retailgrowth-dev",
                         "--resource-type", "Microsoft.Web/sites", "--name", DEV_SITE,
                         "--api-version", "2024-11-01", "-o", "json")
        require(container(site_after, subscription) == name, "container-changed")
        current = cli("functionapp", "function", "list", "-g", "rg-retailgrowth-dev",
                      "-n", DEV_SITE, "-o", "json")
        require(current == json.loads((root / "functions.json").read_text())
                or sorted(x["name"] for x in current) ==
                   sorted(x["name"] for x in json.loads((root / "functions.json").read_text())),
                "index-changed")
        result = inspect_zip(file, current)
        require(identity(cli("storage", "blob", "show", *args, "-o", "json")) == before,
                "blob-changed")
        return result


def main():
    try:
        result = run(Path(os.environ["F4_INVENTORY_DIR"]), os.environ["AZURE_SUBSCRIPTION_ID"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError, zipfile.BadZipFile, SyntaxError):
        print("BLOCKED: candidate package could not be safely identified/read")
        return 3
    print("F4_ORIGINAL_PACKAGE_CANDIDATE=" + json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
