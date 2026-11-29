"""Three bounded credential-free GETs to exact public Y1 DEV download routes.

No Azure access, authenticated sessions, POST/PATCH, media reads or deployment.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from p0249_y1_canary_guard import get

UUID = "00000000-0000-4000-8000-000000000001"
ROUTES = ("render-jobs", "poster-jobs", "feature4-render-jobs")
TIMEOUT = 18


def observe(read=get, report=print):
    accepted = 0
    for route in ROUTES:
        status, marked, elapsed = read("/api/" + route + "/" + UUID + "/download", TIMEOUT)
        ok = type(status) is int and status == 401 and marked is True and 0 <= elapsed < TIMEOUT
        accepted += int(ok)
        # Fixed route labels and bounded numeric HTTP status only.
        report("P0249_PUBLIC_DOWNLOAD_DENIAL=" + route + ":" + ("PASS" if ok else "FAIL"))
    report("P0249_PUBLIC_DOWNLOAD_DENIALS=" + str(accepted) + "/3")
    return accepted == len(ROUTES)


if __name__ == "__main__":
    raise SystemExit(0 if observe() else 2)
