# F4 only: staged OCI context, no repository-wide COPY or ZIP.
# Exact observed Functions Python 3.11 digest; updates require source review.
ARG FUNCTIONS_BASE=mcr.microsoft.com/azure-functions/python@sha256:18950c5360096c1b03337e823988d3707051d735d9337f449aea72451c9cf82e
FROM ${FUNCTIONS_BASE}
ARG SOURCE_SHA
LABEL org.opencontainers.image.source="https://github.com/saifsiddiqui59/RetailGrowthAI" \
      org.opencontainers.image.revision="${SOURCE_SHA}" \
      io.retailgrowthai.worker="feature4-cpu"
USER root
# Signed distro packages required by the pinned Chromium headless shell.
RUN apt-get update -qq \
    && audio="" \
    && for pkg in libasound2 libasound2t64; do \
         candidate="$(apt-cache policy "$pkg" | awk '$1 == "Candidate:" { print $2; exit }')"; \
         if [ -n "$candidate" ] && [ "$candidate" != "(none)" ]; then audio="$pkg"; break; fi; \
       done \
    && test -n "$audio" \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       "$audio" ca-certificates fontconfig fonts-dejavu-core libatk-bridge2.0-0 libatk1.0-0 \
       libcairo2 libcups2 libdbus-1-3 libdrm2 libgbm1 libglib2.0-0 libnspr4 libnss3 \
       libpango-1.0-0 libx11-6 libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 \
       libxkbcommon0 libxrandr2 \
    && rm -rf /var/lib/apt/lists/*
COPY worker/ /home/site/wwwroot/
COPY probe_feature4_cpu_container.py /opt/rgai/probe_feature4_cpu_container.py
# F7 CPU speech-to-text (faster-whisper 1.2.1, CTranslate2 int8). Separate
# hash-locked venv outside wwwroot; pinned Systran/faster-whisper-small model,
# every file SHA256-verified here and again before/after each decode. No GPU,
# torch or onnxruntime; the worker runs it offline (HF_HUB_OFFLINE=1).
# -B: no __pycache__ may land in the hash-sealed wwwroot tree.
RUN python3 -m venv --copies /opt/rgai/asr-env \
    && /opt/rgai/asr-env/bin/pip install --no-cache-dir --disable-pip-version-check --no-deps \
       --require-hashes --only-binary=:all: -r /home/site/wwwroot/asr_runtime/requirements.txt \
    && python3 -B /home/site/wwwroot/asr_runtime/fetch_model.py --dest /opt/rgai/asr-model \
    && /opt/rgai/asr-env/bin/python -B -c "import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '/home/site/wwwroot'); import faster_whisper; assert faster_whisper.__version__ == '1.2.1'; from faster_whisper_cpu import validate_local_model; validate_local_model('/opt/rgai/asr-model', '/home/site/wwwroot/asr_runtime/model_manifest.json')"
ENV AzureWebJobsScriptRoot=/home/site/wwwroot \
    FUNCTIONS_WORKER_RUNTIME=python \
    PYTHONPATH=/home/site/wwwroot/.python_packages/lib/site-packages:/home/site/wwwroot \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
    RETAIL_FEATURE4_CPU_WORKER_ENABLED=false \
    RETAIL_FEATURE4_CPU_WORKER_DISPATCH_TIMER=false \
    FEATURE7_ASR_PYTHON=/opt/rgai/asr-env/bin/python \
    FEATURE7_ASR_MODEL_DIR=/opt/rgai/asr-model \
    FEATURE7_ASR_MODEL_MANIFEST=/home/site/wwwroot/asr_runtime/model_manifest.json
WORKDIR /home/site/wwwroot
# Inherit the supported Functions host entrypoint. No public routes in this image.
