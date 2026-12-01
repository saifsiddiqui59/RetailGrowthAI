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
ENV AzureWebJobsScriptRoot=/home/site/wwwroot \
    FUNCTIONS_WORKER_RUNTIME=python \
    PYTHONPATH=/home/site/wwwroot/.python_packages/lib/site-packages:/home/site/wwwroot \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
    RETAIL_FEATURE4_CPU_WORKER_ENABLED=false \
    RETAIL_FEATURE4_CPU_WORKER_DISPATCH_TIMER=false
WORKDIR /home/site/wwwroot
# Inherit the supported Functions host entrypoint. No public routes in this image.
