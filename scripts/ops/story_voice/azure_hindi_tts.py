"""Speak a cartoon story's Hindi lines with Azure AI Speech neural voices (hi-IN).

Owner-approved (2026-12-08, about INR 6-10 per 10-minute story). No GPU. Reads the
fictional lines file, picks a native Hindi voice per character, shapes each line
with SSML (speaking style when the voice has one, else pitch/rate by emotion) and
prints each clip as base64 MP3 in the job log (VOICE_B64_BEGIN <id> / VOICE_B64_END)
because artifact storage is not reachable from the build sandbox.
Env: SPEECH_KEY, SPEECH_REGION, LINES (path).
"""
import base64, json, os, sys, time, urllib.request, urllib.error
from xml.sax.saxutils import escape

KEY, REGION = os.environ['SPEECH_KEY'], os.environ['SPEECH_REGION']
BASE = f'https://{REGION}.tts.speech.microsoft.com/cognitiveservices'

# character -> (preferred voices in order, pitch %, rate %)
CAST = {
    'sheru': (['hi-IN-ArjunNeural', 'hi-IN-MadhurNeural'], 0, 0),
    'mishti': (['hi-IN-AnanyaNeural', 'hi-IN-SwaraNeural', 'hi-IN-AartiNeural'], 3, 2),
    'chiku': (['hi-IN-RehaanNeural', 'hi-IN-KunalNeural', 'hi-IN-MadhurNeural'], 8, 6),
    'grey': (['hi-IN-KunalNeural', 'hi-IN-MadhurNeural'], -6, -2),
    'black': (['hi-IN-MadhurNeural', 'hi-IN-ArjunNeural'], 4, -4),
    'tux': (['hi-IN-MadhurNeural', 'hi-IN-ArjunNeural'], -14, -12),
    'fluffy': (['hi-IN-KunalNeural', 'hi-IN-MadhurNeural'], -12, -6),
    'aunty': (['hi-IN-KavyaNeural', 'hi-IN-AartiNeural', 'hi-IN-SwaraNeural'], -4, 8),
    'host': (['hi-IN-ArjunNeural', 'hi-IN-MadhurNeural'], 2, 10),
}
CHORUS = ['grey', 'black', 'fluffy', 'chiku']
# emotion -> (styles to try, extra pitch %, extra rate %)
EMO = {
    'happy': (['cheerful', 'friendly'], 4, 4), 'laughing': (['cheerful', 'excited'], 6, 6),
    'cheering': (['excited', 'cheerful'], 8, 8), 'sad': (['sad'], -5, -10), 'crying': (['sad'], -3, -12),
    'angry': (['angry', 'unfriendly'], 3, 6), 'surprised': (['excited'], 8, 4),
    'shy': (['gentle', 'friendly'], 2, -6), 'loving': (['gentle', 'friendly'], 1, -8),
    'worried': (['fearful', 'sad'], 2, 4), 'smug': (['friendly'], -2, -3), 'serious': (['serious'], -3, -4),
    'singing': (['cheerful'], 6, -12), 'busy_typing': ([], -2, 6), 'neutral': ([], 0, 0), 'sleepy': (['sad'], -6, -15),
}


def http(url, data=None, headers=None, tries=8):
    h = {'Ocp-Apim-Subscription-Key': KEY, 'User-Agent': 'rgai-story-voice'}
    h.update(headers or {})
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and k < tries - 1:
                time.sleep(4 + 4 * k)
                continue
            raise SystemExit(f'HTTP {e.code} {e.read()[:200]!r}')


def main():
    voices = {v['ShortName']: v for v in json.loads(http(BASE + '/voices/list'))
              if v.get('Locale') == 'hi-IN'}
    for n, v in sorted(voices.items()):
        print('VOICE', n, v.get('Gender'), v.get('VoiceType'), 'styles=', ','.join(v.get('StyleList') or []))
    pick = {}
    for c, (prefs, _, _) in CAST.items():
        pick[c] = next((p for p in prefs if p in voices), None) or next(iter(voices))
    print('CAST', json.dumps(pick))
    lines = json.load(open(os.environ['LINES'], encoding='utf-8'))
    chars = 0
    for ln in lines:
        who = CHORUS if ln['spk'] == 'all' else [ln['spk']]
        for j, c in enumerate(who):
            name = pick[c]
            _, p0, r0 = CAST[c]
            styles, p1, r1 = EMO.get(ln['emotion'], EMO['neutral'])
            have = voices[name].get('StyleList') or []
            style = next((s for s in styles if s in have), None)
            body = f'<prosody pitch="{p0 + p1:+d}%" rate="{r0 + r1:+d}%">{escape(ln["text"])}</prosody>'
            if style:
                body = f'<mstts:express-as style="{style}" styledegree="1.4">{body}</mstts:express-as>'
            ssml = ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
                    'xmlns:mstts="https://www.w3.org/2001/mstts" xml:lang="hi-IN">'
                    f'<voice name="{name}">{body}</voice></speak>')
            audio = http(BASE + '/v1', ssml.encode('utf-8'), {
                'Content-Type': 'application/ssml+xml',
                'X-Microsoft-OutputFormat': 'audio-24khz-48kbitrate-mono-mp3'})
            chars += len(ln['text'])
            tag = ln['id'] + (f'_{c}' if ln['spk'] == 'all' else '')
            b = base64.b64encode(audio).decode()
            print('VOICE_B64_BEGIN', tag, name, style or '-')
            for k in range(0, len(b), 120):
                print(b[k:k + 120])
            print('VOICE_B64_END', flush=True)
            time.sleep(float(os.environ.get('TTS_PAUSE', '0.2')))
    print('TTS_DONE lines', len(lines), 'billed_chars_approx', chars)


if __name__ == '__main__':
    main()
