"""Convert a Creative Director story JSON (retailgrowthai.story_script.v1) into engine Scenes."""
import json, os, re
from engine import B, Scene

STORY_JSON = os.environ.get('STORY_JSON', '')
SET_MAP = {'classroom': ('classroom', {}), 'village': ('village', {}), 'room': ('room', dict(win=1, curtain=0)), 'room_night': ('room', dict(night=True, win=0, curtain=1)),
           'lane': ('lane', {}), 'mwindow': ('mwindow', dict(aunty_lit=True)), 'door': ('door', dict(door=1)),
           'stage': ('stage', dict(spot=None, cheer=0)), 'roof': ('roof', {}),
           'roof_party': ('roof', dict(party=True, lanterns=True, screen='title'))}
import story_library  # noqa: E402
SET_MAP.update(story_library.set_map())
OUTDOOR_LIB = {k for k, b in story_library.library_sets().items() if b.get('staging') == 'outdoor'}
RESET = dict(eyes='open', mouth='neutral', brows=None, blush=None, cry=None, tear=None, sing=None, dance=None,
             cheer=None, typing=None, arms=None, look=None, prop=None, tilt=None)
EMO = {
    'neutral': {}, 'happy': dict(mouth='smile'), 'sad': dict(eyes='half', brows='sad', mouth='frown'),
    'angry': dict(eyes='half', brows='angry', mouth='frown'),
    'surprised': dict(eyes='wide', brows='raised', mouth='o'),
    'shy': dict(eyes='happy', blush=True, mouth='smile', tilt=0.12),
    'smug': dict(eyes='smug', brows='one_up', mouth='smug'),
    'crying': dict(cry=True, eyes='closed', mouth='frown', brows='sad'),
    'laughing': dict(eyes='happy', mouth='giggle'), 'singing': dict(sing=True, eyes='closed', mouth='smile', prop='guitar'),
    'dancing': dict(dance=True, eyes='happy', mouth='open'), 'cheering': dict(cheer=True, eyes='happy', mouth='open'),
    'worried': dict(eyes='wide', brows='sad', mouth='frown'), 'sleepy': dict(eyes='half'),
    'loving': dict(eyes='happy', blush=True, mouth='smile'), 'serious': dict(eyes='narrow', brows='flat', mouth='flat'),
    'busy_typing': dict(typing=True, look=(0, 0.6), mouth='flat', brows='flat'),
}
SFX_EXTRA = {'typing': 'typing'}


def gy(s, feet=1800):
    return feet - 342 * s


def stage_cast(setk, cast):
    """Positions: name -> dict(x, y, s, layer, st)."""
    out = {}
    rest = list(cast)
    def put(n, x, y, s, layer=1, **st):
        out[n] = dict(x=x, y=y, s=s, layer=layer, st=st)
        rest.remove(n)
    if setk in ('classroom', 'village') or setk in OUTDOOR_LIB:
        # At most five foreground actors; other actors form a second row.
        front, back = rest[:5], rest[5:]
        # Stand together (at most 270 px apart) so a two-shot can come close.
        step = 0 if len(front) < 2 else min(270, 810 / (len(front) - 1))
        for i, n in enumerate(front):
            x = 540 + step * (i - (len(front) - 1) / 2)
            put(n, x, gy(0.72, 1740), 0.72)
        for i, n in enumerate(back):
            x = 540 if len(back) == 1 else 160 + 760 * i / (len(back) - 1)
            put(n, x, gy(0.54, 1380), 0.54, 0)
        return out
    if setk in ('room', 'room_night'):
        if 'sheru' in rest:
            put('sheru', 720, 900, 1.0, 0, tail_len=10)
        xs = [380, 230, 520]
        for i, n in enumerate(list(rest)[:3]):
            s = 0.85 if n == 'mishti' else 0.68
            put(n, xs[i], 1305 - 342 * s, s, 1)
        for n in list(rest):
            put(n, -400, 1100, 0.6)
        return out
    if setk == 'mwindow':
        if 'mishti' in rest:
            put('mishti', 490, 720, 0.6, 0, tail_len=10)
        if 'aunty' in rest:
            put('aunty', 830, 330, 0.5, 0, tail_len=10)
    if setk == 'door' and 'mishti' in rest:
        put('mishti', 540, gy(0.8, 1500), 0.8, 0, tail_len=10)
    if setk == 'stage' and 'host' in rest:
        put('host', 905, 1200, 0.62, 0)
    # ground row: leads in the middle
    order = sorted(rest, key=lambda n: (n not in ('sheru', 'mishti'), n))
    leads = [n for n in order if n in ('sheru', 'mishti')]
    others = [n for n in order if n not in ('sheru', 'mishti')]
    front = others[:4]
    back = others[4:]
    row = front[:len(front) // 2] + leads + front[len(front) // 2:]
    xmax = 800 if setk == 'stage' else 1000
    n = len(row)
    for i, name in enumerate(row):
        x = 540 if n == 1 else 100 + (xmax - 100) * i / (n - 1)
        if setk == 'door' and name != 'mishti':
            x = [300, 820, 160, 950][min(i, 3)]
        s = 0.85 if name in ('sheru', 'mishti') else 0.7
        put(name, x, gy(s), s, 1)
    for i, name in enumerate(back):
        put(name, 200 + i * 220, gy(0.62, 1700), 0.62, 0)
    return out


# Pace (owner 2026-12-14): about 0.25 s between two lines, no silent shot
# over 3 s, no silent run over 4 s.
LINE_GAP = 0.12
SILENT_MAX = 3.0
SILENT_RUN_MAX = 4.0


def closer_shot(spk, subject, placed, turn=0):
    """A 'wide' shot after the scene's first one comes closer, so characters
    fill the frame instead of standing tiny in a wide: who speaks gets a
    medium shot; the narrator shows who the line is about with the actor
    next to them, or the whole group on screen."""
    if spk in placed:
        return f'mcu:{spk}'
    on = [n for n in placed if 0 < placed[n]['x'] < 1080]
    who = subject if subject in on else None
    if who is None:
        front = sorted([n for n in on if placed[n].get('layer', 1) == 1] or on, key=lambda n: placed[n]['x'])
        if len(front) < 2:
            return f'mcu:{front[0]}' if front else None
        # Neighbours only (a group of three or more is tiny in a tall frame);
        # the pair changes from shot to shot.
        i = turn % (len(front) - 1)
        return f'two:{front[i]},{front[i + 1]}'
    near = [n for n in on if n != who and placed[n].get('layer', 1) == placed[who].get('layer', 1)
            and abs(placed[n]['x'] - placed[who]['x']) <= 450]
    if not near:
        return f'mcu:{who}'
    mate = min(near, key=lambda n: abs(placed[n]['x'] - placed[who]['x']))
    return f'two:{who},{mate}'


def to_fx(fx, spk, subj, cast):
    tgt = spk if spk and spk != 'all' else (subj or (cast[0] if cast else 'sheru'))
    if fx in ('money', 'confetti', 'fireworks', 'drama', 'flash'):
        return fx
    if fx == 'bigheart':
        return 'bigheart:sheru,mishti' if 'sheru' in cast and 'mishti' in cast else f'hearts:{tgt}'
    if fx == 'notes':
        return f'notes:{tgt}'
    return f'{fx}:{tgt}'


def build(path=STORY_JSON):
    data = json.load(open(path, encoding='utf-8'))
    story = []
    for si, sc in enumerate(data['scenes'], 1):
        setk = sc['set']
        if setk == 'door' and 'aunty' in sc['cast']:
            setk = 'mwindow'   # aunty shouts from her window above the street
        set_, opts = SET_MAP.get(setk, SET_MAP['room'])
        cast = [c for c in sc['cast'] if c != 'all']
        placed = stage_cast(setk, cast)
        characters = data.get('brief', {}).get('cast', {})
        for slot, actor in placed.items():
            character = characters.get(slot, {})
            if character.get('appearance'):
                actor['st']['appearance'] = character['appearance']
                if character['appearance'].get('species') == 'human':
                    age_scale = {'child': 0.72, 'teen': 0.88}.get(character['appearance'].get('age'), 1.0)
                    old_scale = actor['s']
                    actor['s'] = old_scale * age_scale
                    actor['y'] += 342 * (old_scale - actor['s'])
            if character.get('name'):
                actor['st']['character_name'] = character['name']
        beats = []
        cur_pos = {}
        screen_on = False
        silent_run = 0.0
        for bi, bt in enumerate(sc.get('beats', [])):
            spk, line = bt['speaker'], bt['line']
            cam = bt['camera']
            names = [n for n in re.split(r'[:,]', cam)[1:]]
            if any(n not in placed for n in names):
                cam = 'wide'
            if cam == 'wide' and bi > 0:
                cam = closer_shot(spk, bt.get('subject'), placed, bi) or cam
            if cam == 'wide' and set_ in ('roof', 'lane', 'stage') and len(placed) > 1:
                cam = 'group:' + ','.join(placed)
            names = [n for n in re.split(r'[:,]', cam)[1:]]
            subj = names[0] if names else None
            who = spk if spk in placed else (bt.get('subject') if bt.get('subject') in placed else subj)
            pose = {}
            if who in placed:
                p = dict(RESET)
                p.update(EMO.get(bt['emotion'], {}))
                if p.get('typing') and not (who == 'sheru' and set_ == 'room'):
                    p['typing'] = None
                if p.get('prop') == 'guitar' and who != 'sheru':
                    p['prop'] = None
                if who == 'sheru' and set_ == 'room':
                    p['tail_len'] = 10
                pose[who] = {k: v for k, v in p.items()}
            if bt['emotion'] in ('dancing', 'cheering') and not spk:
                for n in placed:
                    pose[n] = dict(RESET, **EMO[bt['emotion']])
            mv = {}
            move_k, subj_k = bt.get('move', 'none'), bt.get('subject') or who
            cur = {n: tuple(cur_pos.get(n, (a['x'], a['y'], a['s']))) for n, a in placed.items()}
            if move_k != 'none' and subj_k in placed and placed[subj_k].get('layer', 1) != 0:
                others = [n for n in placed if n != subj_k and placed[n].get('layer', 1) != 0]
                mate = min(others, key=lambda n: (n not in ('sheru', 'mishti'), abs(cur[n][0] - cur[subj_k][0]))) if others else None
                x0, y0, s0 = cur[subj_k]
                if move_k in ('approach', 'hug', 'nuzzle') and mate:
                    mx = cur[mate][0]
                    gap = 170 if move_k != 'approach' else 300
                    nx = mx - gap if x0 < mx else mx + gap
                    mv[subj_k] = (nx, y0, s0)
                elif move_k == 'back_away':
                    mv[subj_k] = (max(120, min(960, x0 + (-180 if (mate and cur[mate][0] > x0) else 180))), y0, s0)
                elif move_k in ('exit_left', 'exit_right'):
                    mv[subj_k] = (-450 if move_k == 'exit_left' else 1530, y0, s0)
                elif move_k in ('enter_left', 'enter_right') and not (0 < x0 < 1080):
                    mv[subj_k] = (placed[subj_k]['x'], y0, s0)
                ps = pose.setdefault(subj_k, dict(RESET))
                if not mv.get(subj_k) or move_k in ('hug', 'nuzzle', 'approach', 'back_away'):
                    ps['act'] = move_k if move_k not in ('approach', 'back_away') else None
                if move_k in ('hug', 'nuzzle') and mate:
                    pm = pose.setdefault(mate, dict(RESET))
                    pm.update(act=move_k, _lean=-1 if cur[mate][0] > x0 else 1)
                    ps['_lean'] = 1 if cur[mate][0] > x0 else -1
                for n, v in mv.items():
                    cur_pos[n] = v
            o = {}
            if setk == 'roof_party' and not screen_on and re.search('मोड|यादें|प्रोजेक्ट|स्क्रीन', line or ''):
                o['screen'] = 'memories'
                screen_on = True
            if set_ == 'stage' and 'money' in bt['fx']:
                o.update(spot=placed.get('sheru', {}).get('x', 430), cheer=1)
            fx = [to_fx(f, spk, subj, list(placed)) for f in bt['fx']]
            sfx = [(s, 0.15) for s in bt['sfx']]
            if line:
                if spk == 'all':
                    beats.append(B(chorus=[('all', line, 0.1)], cam=cam, pose=pose, fx=fx, sfx=sfx, opts=o))
                else:
                    beats.append(B(say=(spk, line), cam=cam, pose=pose, fx=fx, sfx=sfx, opts=o, move=mv,
                                   sing=bt['emotion'] == 'singing', gap=LINE_GAP))
                silent_run = 0.0
            else:
                dur = min(bt['seconds'] or 2.0, SILENT_MAX)
                if move_k in ('run_across', 'enter_left', 'enter_right', 'exit_left', 'exit_right'):
                    dur = max(dur, 1.6)
                dur = min(dur, SILENT_RUN_MAX - silent_run)
                if dur < 0.8:
                    continue        # no dead air: a long silent run is cut short
                silent_run += dur
                beats.append(B(dur=dur, cam=cam, pose=pose, fx=fx, sfx=sfx, opts=o, move=mv))
        story.append(Scene(f"{si}. {sc['title']}", set_, dict(opts), placed, beats, music=sc['music']))
    return story, data


STORY, DATA = build() if os.path.exists(STORY_JSON) else ([], None)
