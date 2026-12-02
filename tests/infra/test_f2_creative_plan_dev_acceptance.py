import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for extra in ("tests/e2e", "ai-agents/src"):
    if str(ROOT / extra) not in sys.path:
        sys.path.insert(0, str(ROOT / extra))

import f2_creative_plan_dev_acceptance as acc  # noqa: E402


def test_waits_through_restart_then_returns_200():
    seq = iter([(503, None, 1), (0, None, 1), (200, {"plan": {}}, 1)])
    clock = iter(range(0, 1000, 10))
    status, body = acc.wait_enabled("/r", "t", get=lambda r, t: next(seq),
                                    sleep=lambda s: None, now=lambda: next(clock))
    assert status == 200 and body == {"plan": {}}


def test_unexpected_status_fails_fast():
    try:
        acc.wait_enabled("/r", "t", get=lambda r, t: (404, None, 1), sleep=lambda s: None)
    except Exception as exc:
        assert "CREATIVE_PLAN_HTTP_404" in str(exc)
    else:
        raise AssertionError("404 must fail")


def test_requires_exact_confirm_and_sha():
    try:
        acc.run({"RGAI_F2_PLAN_CONFIRM": "NO"})
    except Exception as exc:
        assert "EXACT_CONFIRM_AND_SHA" in str(exc)
    else:
        raise AssertionError("must refuse")


def test_workflow_rolls_back_and_targets_existing_dev_only():
    wf = (ROOT / ".github/workflows/f2-creative-plan-dev-enable-protected.yml").read_text()
    assert "RETAIL_FEATURE2_CREATIVE_PLAN_ENABLED=false" in wf
    assert "VITE_FEATURE2_CREATIVE_PLAN_ENABLED=true" in wf
    assert "rgai-dev-y1-p0249-d4e5ddbd" in wf and "create" not in wf.lower().replace("creative", "")
