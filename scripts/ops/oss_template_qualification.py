"""OSS-08: original motion templates through the existing F4 compiler and native
HyperFrames render. Synthetic approved fixture only; no media, model or cloud calls.
Checks the decoded frames: each template layer is visible and actually moves."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "video-engine"), str(ROOT / "tests/media")]
from creative_contract import compile_creative_reel  # noqa: E402
from feature4_intent_compiler import compile_approved_storyboard  # noqa: E402
from free_cpu_policy import require_free_route  # noqa: E402
from render_adapter import verify_mp4  # noqa: E402
from test_feature4_intent_compiler import pair  # noqa: E402

TEMPLATES = ("offer_cards", "orbit_product", "step_sequence")
W, H = 54, 96  # analysis grid


def frame(video, t):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                          "-vf", f"scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                         capture_output=True, check=True, timeout=30).stdout
    assert len(raw) == W * H * 3
    return raw


def accent_mask(px, accent):
    return [all(abs(px[i * 3 + c] - accent[c]) < 70 for c in range(3)) for i in range(W * H)]


def centroid(mask):
    pts = [(i % W, i // W) for i, m in enumerate(mask) if m]
    return (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts), len(pts)) if pts else None


def main(tmp):
    require_free_route(operation="compose", engine="hyperframes", execution="github_standard_public_cpu", enabled=True)
    d, s = pair()
    d.update(mode="text", duration_seconds=15, music_asset_id=None, output={"width": 540, "height": 960, "fps": 24})
    d["scenes"] = [{"start": i * 5, "duration": 5, "headline": t, "animation_preset": a, "transition": "cut"}
                   for i, (t, a) in enumerate(zip(("Diwali Fashion", "Luxury Boutique", "Visit Our Store"), TEMPLATES))]
    s["brand"]["logo_asset_id"] = None
    s["assets"] = {}
    accent_hex = s["brand"].get("accent_color") or s["brand"].get("primary_color")
    b = compile_approved_storyboard(d, s)
    staged = tmp / "staged"
    staged.mkdir()
    project = compile_creative_reel(b["request"], b["manifest"], staged, tmp / "composition")
    html = (Path(project) / "index.html").read_text(encoding="utf-8")
    for cls in ("tpl-cards", "tpl-orbit", "tpl-steps"):
        assert html.count(cls) >= 2, cls  # markup + CSS
    out = tmp / "templates.mp4"
    subprocess.run(["node", str(ROOT / "video-engine/hyperframes/render.mjs"), str(project), str(out)],
                   check=True, timeout=600)
    proof = verify_mp4(out, duration=15, width=540, height=960, fps=24)
    report = {}
    # Accent colour from the compiled CSS so the check follows the approved brand.
    import re
    accent = re.search(r"\.halo\{[^}]*background:(#[0-9a-fA-F]{6})", html).group(1)
    rgb = tuple(int(accent[i:i + 2], 16) for i in (1, 3, 5))
    for i, name in enumerate(TEMPLATES):
        a, b2 = i * 5 + 0.6, i * 5 + 1.6
        ma, mb = accent_mask(frame(out, a), rgb), accent_mask(frame(out, b2), rgb)
        ca, cb = centroid(ma), centroid(mb)
        late = centroid(accent_mask(frame(out, i * 5 + 4.4), rgb))
        assert ca and cb and late, f"{name}: template layer not visible {ca} {cb} {late}"
        # Accent pixels that changed between samples (orbit keeps its centroid, so count XOR).
        moved = sum(x != y for x, y in zip(ma, mb))
        assert moved > 40, f"{name}: no visible motion ({moved} changed accent cells)"
        report[name] = {"t0": ca, "t1": cb, "late": late, "motion": round(moved, 2)}
    # Steps fill progressively: accent area grows from first to last sample.
    assert report["step_sequence"]["late"][2] > report["step_sequence"]["t0"][2] * 1.5, report["step_sequence"]
    print(json.dumps({"status": "PASS", "engine": "oss08_templates_hyperframes", "synthetic": True,
                      "accent": accent, "brand_accent_field": accent_hex, "proof": proof, "templates": report},
                     sort_keys=True, default=str))


if __name__ == "__main__":
    import os
    keep=os.environ.get("RG_KEEP_TEMPLATE_MP4")
    with tempfile.TemporaryDirectory(prefix="oss-templates-") as t:
        main(Path(t))
        if keep:
            import shutil; shutil.copy(Path(t)/"templates.mp4",keep)
