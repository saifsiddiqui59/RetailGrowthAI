# Ad reel CPU worker for the DEV Azure Container Apps job (woken by a storage queue message; a 2-minute timer job adds it).
# Build context = repository root. Model weights (OmniVoice, faster-whisper
# base.en) are baked in at build time so each job start needs no download.
# OmniVoice weights are CC-BY-NC: owner allowed them for the pilot only.
FROM python:3.11-slim-bookworm
ARG SOURCE_SHA=unknown
LABEL org.opencontainers.image.source="https://github.com/saifsiddiqui59/RetailGrowthAI" \
      org.opencontainers.image.revision="${SOURCE_SHA}"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/opt/hf \
    RGAI_SUPABASE_URL=https://jeearzffnjbvghwjjjrf.supabase.co
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY scripts/ops/ad_reel_requirements.txt /tmp/req.txt
RUN pip install --no-cache-dir -q --index-url https://download.pytorch.org/whl/cpu torch==2.8.0 torchaudio==2.8.0 \
    && pip install --no-cache-dir -q -r /tmp/req.txt && rm /tmp/req.txt
WORKDIR /opt/rgai
COPY poster-engine/fonts/DejaVuSans.ttf poster-engine/fonts/DejaVuSans-Bold.ttf poster-engine/fonts/
COPY scripts/ops/ad_reel_make.py scripts/ops/ad_reel_queue.py scripts/ops/f5_gpu_reel_queue.py scripts/ops/ad_reel_job.py scripts/ops/ad_reel_wake.py scripts/ops/creative_director_v2.py scripts/ops/
# Creative Director v2 plan contract (pure Python, no extra dependencies).
COPY ai-agents/src/ai_agents/__init__.py ai-agents/src/ai_agents/feature2_creative_plan_v2.py ai-agents/src/ai_agents/
# Self-test while baking the weights: a full synthetic reel with the real voice.
RUN python scripts/ops/ad_reel_make.py probe --real-voice --out-dir /tmp/probe \
    && python -c "from faster_whisper import WhisperModel; WhisperModel('base.en', device='cpu', compute_type='int8')" \
    && rm -rf /tmp/probe /root/.cache/pip
ENV HF_HUB_OFFLINE=1
RUN useradd --uid 10001 --no-create-home reel && chmod -R a+rX /opt/hf /opt/rgai
USER 10001
ENTRYPOINT ["python", "/opt/rgai/scripts/ops/ad_reel_job.py"]
