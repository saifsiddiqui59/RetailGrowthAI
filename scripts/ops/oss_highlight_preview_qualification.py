"""Disposable actual pinned upstream preview acceptance; no cloud or model calls."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from oss_media_cpu_qualification import fetch,run

ROOT=Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory(prefix="rg-preview-runtime-") as tmp:
    root=Path(tmp)
    editing=fetch("editing",root)
    engine=fetch("ffmpeg",root)
    venv=root/"venv"
    run([sys.executable,"-m","venv",str(venv)])
    run([str(venv/"bin/python"),"-m","pip","install","--no-deps","--no-input",str(editing)],timeout=180)
    env=dict(os.environ,RG_PREVIEW_PYTHON=sys.executable,RG_PREVIEW_CLI=str(venv/"bin/video-editing"),
             RG_PREVIEW_ENGINE=str(engine),RG_PREVIEW_FFPROBE=shutil.which("ffprobe"))
    subprocess.run(["node","--test",str(ROOT/"tests/media/test_feature7_highlight_preview.mjs")],
                   env=env,cwd=ROOT,check=True,timeout=420)
