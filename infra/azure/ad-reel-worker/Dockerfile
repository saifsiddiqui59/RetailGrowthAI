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
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends ffmpeg ca-certificates curl \
    libcairo2 libcairo2-dev pkg-config gcc fontconfig \
    && rm -rf /var/lib/apt/lists/*
COPY scripts/ops/ad_reel_requirements.txt /tmp/req.txt
COPY scripts/ops/story_video/requirements.txt /tmp/req-story.txt
RUN pip install --no-cache-dir -q --index-url https://download.pytorch.org/whl/cpu torch==2.8.0 torchaudio==2.8.0 \
    && pip install --no-cache-dir -q -r /tmp/req.txt -r /tmp/req-story.txt && rm /tmp/req.txt /tmp/req-story.txt \
    && apt-get purge -y -qq gcc libcairo2-dev pkg-config && apt-get autoremove -y -qq && rm -rf /var/lib/apt/lists/*
# Cartoon story video (Long video tab, CPU only): Kokoro Hindi voices (Apache-2.0
# weights, GitHub release; Hugging Face is not used) and the Baloo 2 font (OFL),
# both pinned by SHA-256.
ENV RGAI_KOKORO_DIR=/opt/kokoro RGAI_STORY_FONT=/usr/share/fonts/truetype/baloo2/Baloo2.ttf
RUN mkdir -p /opt/kokoro /usr/share/fonts/truetype/baloo2 \
    && curl -fsSL -o /opt/kokoro/kokoro-v1.0.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx \
    && curl -fsSL -o /opt/kokoro/voices-v1.0.bin https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin \
    && curl -fsSL -o /usr/share/fonts/truetype/baloo2/Baloo2.ttf "https://raw.githubusercontent.com/google/fonts/main/ofl/baloo2/Baloo2%5Bwght%5D.ttf" \
    && echo "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5  /opt/kokoro/kokoro-v1.0.onnx" | sha256sum -c - \
    && echo "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d  /opt/kokoro/voices-v1.0.bin" | sha256sum -c - \
    && echo "d47a6852548059b1db49a1319d06d499d546c3fa2237cf9eee9c43c8abb025c2  /usr/share/fonts/truetype/baloo2/Baloo2.ttf" | sha256sum -c - \
    && fc-cache -f
WORKDIR /opt/rgai
COPY poster-engine/fonts/DejaVuSans.ttf poster-engine/fonts/DejaVuSans-Bold.ttf poster-engine/fonts/
COPY scripts/ops/ad_reel_make.py scripts/ops/ad_reel_queue.py scripts/ops/f5_gpu_reel_queue.py scripts/ops/ad_reel_job.py scripts/ops/ad_reel_wake.py scripts/ops/creative_director_v2.py scripts/ops/worker_trace.py scripts/ops/long_video_log_filter.py scripts/ops/
# Creative Director v2 plan contract (pure Python, no extra dependencies).
COPY ai-agents/src/ai_agents/__init__.py ai-agents/src/ai_agents/feature2_creative_plan_v2.py ai-agents/src/ai_agents/
# Long video "Cartoon story": story writer + the CPU 2D cartoon renderer.
COPY scripts/ops/creative_director_story.py scripts/ops/
COPY scripts/ops/story_video/ scripts/ops/story_video/
# Self-test while baking the weights: a full synthetic reel with the real voice.
RUN python scripts/ops/ad_reel_make.py probe --real-voice --out-dir /tmp/probe \
    && python -c "from faster_whisper import WhisperModel; WhisperModel('base.en', device='cpu', compute_type='int8')" \
    && python scripts/ops/story_video/story_render.py sample --out-dir /tmp/story \
    && python -c "from PIL import Image; Image.new('RGB', (600, 800), (120, 20, 40)).save('/tmp/story/p.png')" \
    && RGAI_STORY_WORK=/tmp/story/work python scripts/ops/story_video/story_render.py render --script /tmp/story/review.json \
       --photo /tmp/story/p.png --out /tmp/story/s.mp4 --shop-name Probe \
    && rm -rf /tmp/story \
    && rm -rf /tmp/probe /root/.cache/pip
ENV HF_HUB_OFFLINE=1
RUN useradd --uid 10001 --no-create-home reel && chmod -R a+rX /opt/hf /opt/rgai /opt/kokoro
USER 10001
ENTRYPOINT ["python", "/opt/rgai/scripts/ops/ad_reel_job.py"]
