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


def load_f5(path):
    """Load IndicF5 weights straight into the F5-TTS DiT (no remote code)."""
    from safetensors.torch import load_file
    from f5_tts.model import DiT
    from f5_tts.infer.utils_infer import load_vocoder, load_model, preprocess_ref_audio_text, infer_process
    sd = load_file(os.path.join(path, 'model.safetensors'))
    keys = list(sd)
    print('KEYS', len(keys), keys[:3], flush=True)
    norm = {}
    for k, v in sd.items():
        for anchor in ('transformer.', 'mel_spec.'):
            i = k.find(anchor)
            if i >= 0:
                norm[k[i:]] = v
                break
    import inspect

    def kw(fn, **kws):
        names = inspect.signature(fn).parameters
        print('SIG', fn.__name__, list(names), flush=True)
        return fn(**{k: v for k, v in kws.items() if k in names})
    vocoder = kw(load_vocoder, vocoder_name='vocos', is_local=False, device='cpu')
    cfg = dict(dim=1024, depth=22, heads=16, ff_mult=2, text_dim=512, conv_layers=4)
    ema = kw(load_model, model_cls=DiT, model_cfg=cfg, mel_spec_type='vocos',
             vocab_file=os.path.join(path, 'checkpoints', 'vocab.txt'), device='cpu', use_ema=False)
    res = ema.load_state_dict(norm, strict=False)
    print('WEIGHTS missing', len(res.missing_keys), res.missing_keys[:4], 'unexpected', len(res.unexpected_keys),
          res.unexpected_keys[:4], flush=True)
    if len(res.missing_keys) > 2:
        sys.exit('IndicF5 weights did not match the DiT')
    ema.eval()

    def speak(text, ref_audio_path, ref_text):
        ra, rt = preprocess_ref_audio_text(ref_audio_path, ref_text)
        wave, sr, _ = kw(infer_process, ref_audio=ra, ref_text=rt, gen_text=text, model_obj=ema,
                         vocoder=vocoder, mel_spec_type='vocos', nfe_step=32, speed=1.0, device='cpu')
        return wave if sr == 24000 else __import__('librosa').resample(wave, orig_sr=sr, target_sr=24000)
    return speak


def auto_refs(path, readme):
    """Female 'happy' prompt shipped with IndicF5 + Hindi read-speech clips
    from Google FLEURS (CC BY 4.0) with their transcripts."""
    import re, csv, tarfile, urllib.request
    refs = {}
    m = re.search(r'PAN_F_HAPPY_00001\.wav.*?ref_text\s*=\s*\"([^\"]+)\"', readme, re.S)
    if m:
        refs['female_happy'] = {'wav': 'prompts/PAN_F_HAPPY_00001.wav', 'text': m.group(1)}
    base = 'https://huggingface.co/datasets/google/fleurs/resolve/main/data/hi_in/'
    os.makedirs('fleurs', exist_ok=True)
    urllib.request.urlretrieve(base + 'dev.tsv', 'fleurs/dev.tsv')
    urllib.request.urlretrieve(base + 'audio/dev.tar.gz', 'fleurs/dev.tar.gz')
    rows = list(csv.reader(open('fleurs/dev.tsv', encoding='utf-8'), delimiter='\t'))
    print('FLEURS_ROW', rows[0][:2], len(rows[0]), [c[:20] for c in rows[0]])
    want = {'MALE': 2, 'FEMALE': 1}
    pick = []
    for r in rows:
        g = r[-1].strip().upper()
        n = int(r[-2]) if r[-2].isdigit() else 0
        if want.get(g, 0) > 0 and 16000 * 5 <= n <= 16000 * 9:
            want[g] -= 1; pick.append((g, r[1], r[2]))
    names = {p[1] for p in pick}
    with tarfile.open('fleurs/dev.tar.gz') as tf:
        for mbr in tf.getmembers():
            if os.path.basename(mbr.name) in names:
                mbr.name = os.path.basename(mbr.name); tf.extract(mbr, 'fleurs')
    cnt = {}
    for g, fn, txt in pick:
        k = ('male' if g == 'MALE' else 'female') + '_read' + str(cnt.setdefault(g, 0) + 1); cnt[g] += 1
        refs[k] = {'wav': os.path.abspath('fleurs/' + fn), 'text': txt}
    return refs


def main():
    repo, path = fetch()
    for f in sorted(glob.glob(path + '/**', recursive=True)):
        if os.path.isfile(f):
            print('FILE', os.path.relpath(f, path), os.path.getsize(f))
    prompts = sorted(glob.glob(path + '/prompts/*.wav'))
    readme = open(os.path.join(path, 'README.md'), encoding='utf-8').read()
    print('README_REF_LINES', [l.strip() for l in readme.splitlines() if 'ref_' in l])
    import numpy as np, soundfile as sf, torch
    torch.set_num_threads(os.cpu_count() or 2)
    t = time.time()
    model = load_f5(path)
    print('load_s', round(time.time() - t, 1), flush=True)
    refs = json.loads(os.environ.get('REFS') or '{}') or auto_refs(path, readme)
    print('REFS', json.dumps({k: v['text'][:60] for k, v in refs.items()}, ensure_ascii=False))
    os.makedirs('out', exist_ok=True)
    jobs = [(ln, key) for ln in LINES for key in refs if key.startswith(ln['voice'])]
    for i, (ln, key) in enumerate(jobs):
        ref = refs[key]
        t = time.time()
        audio = model(ln['text'], ref['wav'] if os.path.isabs(ref['wav']) else os.path.join(path, ref['wav']), ref['text'])
        audio = np.asarray(audio, dtype=np.float32)
        if audio.dtype == np.int16 or np.abs(audio).max() > 1.5:
            audio = audio / 32768.0
        wav = f'out/{i:02d}_{ln["speaker"]}_{key}.wav'
        sf.write(wav, audio, 24000)
        dur = len(audio) / 24000
        print('SYNTH', i, ln['speaker'], key, 'audio_s', round(dur, 2), 'cpu_s', round(time.time() - t, 1), flush=True)
        mp3 = wav[:-4] + '.mp3'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', wav, '-b:a', '64k', mp3], check=True)
        b = base64.b64encode(open(mp3, 'rb').read()).decode()
        print('VOICE_B64_BEGIN', os.path.basename(mp3))
        for k in range(0, len(b), 100):
            print(b[k:k + 100])
        print('VOICE_B64_END', flush=True)


if __name__ == '__main__':
    main()
