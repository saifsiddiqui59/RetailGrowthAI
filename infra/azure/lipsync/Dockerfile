# DEV lip-sync GPU image: ByteDance LatentSync 1.5 (Apache 2.0) at a pinned
# commit + MediaPipe face points (Apache 2.0) instead of InsightFace
# (non-commercial weights). No model weights inside: they are read from the
# shared read-only Azure Files mount /mnt/retailgrowth-models/lipsync.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG LATENTSYNC_REV
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 \
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 HOME=/tmp \
    DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libegl1 libgles2 libgl1 libglib2.0-0 git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN set -eu; printf '%s' "$LATENTSYNC_REV" | grep -Eq '^[0-9a-f]{40}$'; \
    git init -q /opt/latentsync; cd /opt/latentsync; \
    git remote add origin https://github.com/bytedance/LatentSync.git; \
    git fetch -q --depth=1 origin "$LATENTSYNC_REV"; \
    test "$(git rev-parse FETCH_HEAD)" = "$LATENTSYNC_REV"; \
    git checkout -q FETCH_HEAD; rm -rf .git assets
COPY lipsync/requirements.in /opt/retailgrowthai/lipsync/requirements.in
RUN set -eu; python -m pip freeze | grep -Ei '^(torch|torchvision|torchaudio|triton)==' > /tmp/constraints.txt; \
    python -m pip install --no-cache-dir --only-binary=:all: -c /tmp/constraints.txt \
      -r /opt/retailgrowthai/lipsync/requirements.in; \
    python -m pip check || true; \
    python -m pip freeze > /opt/retailgrowthai/lipsync/pip-freeze.txt; \
    python -c "import torch, diffusers, mediapipe, decord, kornia, DeepCache; print('deps ok', torch.__version__)"
COPY lipsync/ /opt/retailgrowthai/lipsync/
COPY poster-engine/gpu_dev_session.py /opt/retailgrowthai/poster-engine/gpu_dev_session.py
WORKDIR /opt/retailgrowthai
USER 10001:10001
ENTRYPOINT ["/usr/bin/timeout","--signal=TERM","--kill-after=15s","870s","python","/opt/retailgrowthai/lipsync/lipsync_session.py"]
