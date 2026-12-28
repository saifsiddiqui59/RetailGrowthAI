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
    # OSS-06: hash-locked OpenCV wheels and the SHA-pinned MIT YuNet model, same venv.
    run([str(venv/"bin/python"),"-m","pip","install","--require-hashes","--only-binary=:all:","--no-input",
         "-r",str(ROOT/"video-engine/face_framing_requirements.txt")],timeout=240)
    sys.path.insert(0,str(ROOT/"video-engine"))
    from face_framing import MODEL_SOURCE,MODEL_SHA256
    import hashlib,urllib.request
    model=root/"yunet.onnx"
    import time
    for attempt in range(3):  # anonymous Hugging Face downloads can rate-limit (429)
        try:
            model.write_bytes(urllib.request.urlopen(MODEL_SOURCE,timeout=60).read());break
        except OSError:
            if attempt==2: raise
            time.sleep(20*(attempt+1))
    assert hashlib.sha256(model.read_bytes()).hexdigest()==MODEL_SHA256,"YuNet digest mismatch"
    run([str(venv/"bin/python"),"-m","unittest","-v",str(ROOT/"tests/media/test_face_framing.py")],
        timeout=240,env=dict(os.environ,RG_FACE_MODEL=str(model)))
    env=dict(os.environ,RG_PREVIEW_PYTHON=str(venv/"bin/python"),RG_FACE_MODEL=str(model),RG_PREVIEW_CLI=str(venv/"bin/video-editing"),
             RG_PREVIEW_ENGINE=str(engine),RG_PREVIEW_FFPROBE=shutil.which("ffprobe"))
    subprocess.run(["node","--test",str(ROOT/"tests/media/test_feature7_highlight_preview.mjs")],
                   env=env,cwd=ROOT,check=True,timeout=420)
    # OSS-07 "Shorts from my video": highlight pick + framing + burned captions, end to end.
    subprocess.run(["node","--test",str(ROOT/"tests/media/test_feature7_shorts_producer.mjs")],
                   env=env,cwd=ROOT,check=True,timeout=600)
