#!/usr/bin/env bash
# Credential-free build: fixed base and dated signed Debian archive. No registry publish.
set -euo pipefail
test "${GITHUB_SHA:-}" != ""
[[ "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]]
base='python@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64'
snapshot='20261130T000000Z'
docker build --platform linux/amd64 --build-arg "PYTHON_BASE_IMAGE=$base" --build-arg "DEBIAN_SNAPSHOT=$snapshot" -f ops/p0249-y1-cutover/Dockerfile.cpu-render -t rgai-p0249-cpu-smoke:local .
docker run --rm --network none --read-only --cpus 1 --memory 2g --tmpfs /tmp:rw,nosuid,nodev,size=512m --cap-drop ALL --security-opt no-new-privileges --mount "type=bind,source=$GITHUB_WORKSPACE/ops/p0249-y1-cutover/cpu_image_smoke.py,target=/app/ops/p0249-y1-cutover/cpu_image_smoke.py,readonly" --entrypoint python rgai-p0249-cpu-smoke:local /app/ops/p0249-y1-cutover/cpu_image_smoke.py
mkdir -p cpu-image-evidence
image_id="$(docker image inspect rgai-p0249-cpu-smoke:local --format '{{.Id}}')"
[[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]
printf '%s\n' "$GITHUB_SHA" > cpu-image-evidence/source.sha
printf '%s\n' "$base" > cpu-image-evidence/base-image.txt
printf '%s\n' "$snapshot" > cpu-image-evidence/debian-snapshot.txt
printf '%s\n' "$image_id" > cpu-image-evidence/image-id.txt
docker run --rm --network none --read-only --entrypoint dpkg-query rgai-p0249-cpu-smoke:local -W > cpu-image-evidence/debian-packages.txt
docker run --rm --network none --read-only --entrypoint python rgai-p0249-cpu-smoke:local -m pip freeze > cpu-image-evidence/python-packages.txt
docker save rgai-p0249-cpu-smoke:local | gzip -1 > cpu-image-evidence/cpu-image.tar.gz
(cd cpu-image-evidence && sha256sum cpu-image.tar.gz > image-archive.sha256)
echo 'P0249_CPU_IMAGE_PUBLISHED=false'
echo 'P0249_CPU_RELEASE_ARCHIVE=LOCAL_ONLY'
