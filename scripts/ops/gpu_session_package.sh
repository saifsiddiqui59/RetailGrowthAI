#!/usr/bin/env bash
# Package one DEV GPU session's outputs for the operator (CPU only, no GPU).
# Usage: gpu_session_package.sh OUT_DIR RECIPIENT_PEM ENC_DIR
# - encodes f5-frames/frame_%03d.png to f5-motion.mp4 (24 fps) when present;
#   a failed encode is reported but never loses the other outputs
# - prints a Markdown summary of session.json and the receipts to stdout
# - encrypts the folder to RECIPIENT_PEM (AES-256-CBC key wrapped with
#   RSA-OAEP-SHA256) into ENC_DIR/outputs.tgz.enc + outputs.key.enc,
#   because this repository is public
set -euo pipefail
out="$1"; pem="$2"; enc="$3"
mkdir -p "$out" "$enc"
if ls "$out"/f5-frames/frame_*.png >/dev/null 2>&1; then
  if ! command -v ffmpeg >/dev/null 2>&1; then
    { sudo apt-get update -qq && sudo apt-get install -y -qq --no-install-recommends ffmpeg; } >/dev/null 2>&1 \
      || echo "ffmpeg install failed; frames are kept" >&2
  fi
  if command -v ffmpeg >/dev/null 2>&1; then
    ffmpeg -loglevel error -y -framerate 24 -i "$out/f5-frames/frame_%03d.png" \
      -c:v libx264 -pix_fmt yuv420p -crf 18 "$out/f5-motion.mp4" || echo "encode failed; frames are kept" >&2
  fi
fi
python3 - "$out" <<'PY'
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
print("### DEV GPU session")
s = out / "session.json"
if s.exists():
    d = json.loads(s.read_text())
    for e in d.get("executions", []):
        print(f"- {e['mode']}: {e['status']}, ~{e['estimated_usd']} USD")
    print(f"- estimated total: {d.get('estimated_total_usd')} USD")
for mode in ("f3", "f5"):
    r = out / f"{mode}-receipt.json"
    if r.exists():
        d = json.loads(r.read_text())
        print(f"- {mode} ok={d.get('ok')} steps={d.get('steps')} error={str(d.get('error'))[:200]}")
print(f"- files: {sum(1 for p in out.rglob('*') if p.is_file())}")
PY
work="$(mktemp -d)"
tar -C "$(dirname "$out")" -czf "$work/out.tgz" "$(basename "$out")"
openssl rand -out "$work/k.bin" 32
openssl enc -aes-256-cbc -pbkdf2 -salt -in "$work/out.tgz" -out "$enc/outputs.tgz.enc" -pass "file:$work/k.bin"
openssl pkeyutl -encrypt -pubin -inkey "$pem" \
  -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 \
  -in "$work/k.bin" -out "$enc/outputs.key.enc"
rm -rf "$work"
