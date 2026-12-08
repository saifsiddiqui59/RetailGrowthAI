"""CPU-only Hindi voice test: IndicF5 (AI4Bharat, MIT) vs nothing else.

Runs on a GitHub-hosted CPU runner (no GPU). Downloads IndicF5 from the
first reachable Hugging Face repo, lists its reference prompts, speaks a few
fictional cartoon lines and prints the clips as base64 MP3 in the job log
(VOICE_B64_BEGIN name / VOICE_B64_END), because artifact downloads are not
reachable from the build sandbox. No retailer data, no secrets.
"""
import base64, glob, json, os, subprocess, sys, time

CANDIDATES = os.environ.get('INDICF5_REPOS', 'ai4bharat/IndicF5,shethjenil/IndicF5,AbhishekDelMundu/IndicF5,raajain/IndicF5').split(',')
LINES = json.loads(open(os.path.join(os.path.dirname(__file__), 'test_lines.json'), encoding='utf-8').read())


def fetch():
    from huggingface_hub import snapshot_download
    for repo in CANDIDATES:
        try:
            path = snapshot_download(repo.strip())
            print('MODEL_REPO', repo, flush=True)
            return repo, path
        except Exception as exc:  # gated or missing
            print('skip', repo, type(exc).__name__, str(exc)[:160], flush=True)
    sys.exit('no IndicF5 repo reachable')


def main():
    repo, path = fetch()
    for f in sorted(glob.glob(path + '/**', recursive=True)):
        if os.path.isfile(f):
            print('FILE', os.path.relpath(f, path), os.path.getsize(f))
    prompts = sorted(glob.glob(path + '/prompts/*.wav'))
    import numpy as np, soundfile as sf, torch
    from transformers import AutoModel
    torch.set_num_threads(os.cpu_count() or 2)
    t = time.time()
    model = AutoModel.from_pretrained(path, trust_remote_code=True)
    print('load_s', round(time.time() - t, 1), flush=True)
    refs = json.loads(os.environ.get('REFS', '{}'))
    os.makedirs('out', exist_ok=True)
    for i, ln in enumerate(LINES):
        ref = refs.get(ln['voice'])
        if not ref:
            print('no ref for', ln['voice'], 'prompts:', [os.path.basename(p) for p in prompts]); continue
        t = time.time()
        audio = model(ln['text'], ref_audio_path=os.path.join(path, ref['wav']), ref_text=ref['text'])
        audio = np.asarray(audio, dtype=np.float32)
        if audio.dtype == np.int16 or np.abs(audio).max() > 1.5:
            audio = audio / 32768.0
        wav = f'out/{i:02d}_{ln["voice"]}.wav'
        sf.write(wav, audio, 24000)
        dur = len(audio) / 24000
        print('SYNTH', i, ln['voice'], 'audio_s', round(dur, 2), 'cpu_s', round(time.time() - t, 1), flush=True)
        mp3 = wav[:-4] + '.mp3'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', wav, '-b:a', '64k', mp3], check=True)
        b = base64.b64encode(open(mp3, 'rb').read()).decode()
        print('VOICE_B64_BEGIN', os.path.basename(mp3))
        for k in range(0, len(b), 100):
            print(b[k:k + 100])
        print('VOICE_B64_END', flush=True)


if __name__ == '__main__':
    main()
