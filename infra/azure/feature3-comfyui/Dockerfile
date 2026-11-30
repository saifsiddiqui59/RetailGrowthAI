# Reviewed OFFLINE build context, no checkpoint or credential in the image.
# Build inputs: immutable approved CUDA/PyTorch base; clean git archive of the
# pinned ComfyUI commit with prefix ComfyUI/; fully hashed compatible lock and
# wheelhouse. No network install or build-time/runtime model download.
ARG COMFY_BASE_IMAGE
FROM ${COMFY_BASE_IMAGE}
ARG COMFY_BASE_IMAGE
ARG COMFY_SOURCE_SHA256
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 \
    PYTHONPATH=/opt/retailgrowthai HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
    HF_DATASETS_OFFLINE=1 HOME=/tmp
WORKDIR /opt
# Named BuildKit context "reviewed_comfy" is operator-owned, never Git storage.
# It contains comfy.tar (git archive), requirements.lock, wheels/.
RUN --network=none --mount=type=bind,from=reviewed_comfy,target=/reviewed,readonly \
    set -eu; \
    printf '%s' "$COMFY_BASE_IMAGE" | grep -Eq '^[^[:space:]@]+@sha256:[0-9a-f]{64}$'; \
    printf '%s' "$COMFY_SOURCE_SHA256" | grep -Eq '^[0-9a-f]{64}$'; \
    printf '%s  %s\n' "$COMFY_SOURCE_SHA256" /reviewed/comfy.tar | sha256sum -c -; \
    python -c 'import tarfile; t=tarfile.open("/reviewed/comfy.tar"); assert t.pax_headers.get("comment")=="79cf64c21a1dba50749945ba9fe2e3a692f45438"' ; \
    tar -xf /reviewed/comfy.tar --no-same-owner --no-same-permissions; \
    test -f /opt/ComfyUI/main.py; \
    python -m pip install --no-index --only-binary=:all: --require-hashes --find-links=/reviewed/wheels -r /reviewed/requirements.lock; \
    python -m pip check; \
    python -m pip install --dry-run --no-index --only-binary=:all: --find-links=/reviewed/wheels -r /opt/ComfyUI/requirements.txt; \
    test -x /usr/bin/timeout; \
    test ! -e /opt/ComfyUI/extra_model_paths.yaml
COPY poster-engine/ /opt/retailgrowthai/poster-engine/
COPY feature5_motion/ /opt/retailgrowthai/feature5_motion/
WORKDIR /opt/retailgrowthai
USER 10001:10001
ENTRYPOINT ["/usr/bin/timeout","--signal=TERM","--kill-after=15s","900s","python","/opt/retailgrowthai/poster-engine/flux_t4_container_entrypoint.py","--runtime","comfyui","--weights","/mnt/retailgrowth-models","--approval","/mnt/private/jobs/runtime-approval.json","--request","/mnt/private/jobs/input.json","--output","/mnt/private/jobs/unreviewed-output"]
