"""Opt-in offline production extension candidates, no hosted side effects.
No imported restricted Lemo docs/prompts or AGPL code.
"""
import hashlib,json,math,os,re,struct,subprocess,tempfile,wave
from pathlib import Path
from uuid import UUID
EARSHOT_COMMIT="613c86743cc912c1dbbbf7a8c54ac472184b5b05"
EARSHOT_VERSION="1.0.0"
SFX_IDS={"transition":"whoosh_fast/crisp"}
LANGUAGES={"en","hi","mr","te","ta","bn","kn","gu"}
STYLES={"offer_cards","orbit_product","step_sequence"}

class ExtensionError(ValueError):
    pass

def require(condition,reason):
    if not condition: raise ExtensionError(reason)
def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def number(v,lo,hi):
    return type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi
def check_identity(shop,sha):
    try: good=isinstance(shop,str) and str(UUID(shop))==shop
    except (ValueError,TypeError,AttributeError): good=False
    require(good and isinstance(sha,str) and re.fullmatch(r"[a-f0-9]{64}",sha),"Trusted identity required")
def text_ok(v):
    return isinstance(v,str) and 1<=len(v)<=90 and v==v.strip() and "<" not in v and ">" not in v and all(ord(c)>=32 and ord(c)!=127 and c not in "\u2028\u2029\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069" for c in v)

def localization_draft(*,shop_id,source_sha256,source_language,target_language,duration_seconds,cues,faithful,polished=None):
    """Provider-neutral two-pass translation review; no translation or TTS call."""
    check_identity(shop_id,source_sha256)
    require(source_language in LANGUAGES and target_language in LANGUAGES and source_language!=target_language,"Unsupported language pair")
    require(type(duration_seconds) is int and duration_seconds in (15,30,60),"Existing F4 duration required")
    require(type(cues) is list and 1<=len(cues)<=60 and type(faithful) is list and len(faithful)==len(cues),"Cue/translation mismatch")
    require(polished is None or (type(polished) is list and len(polished)==len(cues)),"Polished cue mismatch")
    rows=[];last=0
    for i,c in enumerate(cues):
        require(type(c) is dict and set(c)=={"start","duration","text"},"Invalid source cue")
        start,span=c["start"],c["duration"]
        require(number(start,0,duration_seconds) and number(span,.2,6) and start==round(start,3) and span==round(span,3),"Invalid timecode")
        a,b=round(start*1000),round(span*1000)
        require(a>=last and a+b<=duration_seconds*1000,"Overlapping or out-of-range cue")
        target=faithful[i] if polished is None else polished[i]
        require(all(text_ok(v) for v in (c["text"],faithful[i],target)),"Unsafe or oversized caption")
        rows.append({"start":start,"duration":span,"source":c["text"],"faithful":faithful[i],"target":target,"reading_rate_warning":len(target)/span>18})
        last=a+b
    d={"version":"rg_localization_draft_v1","shop_id":shop_id,"source_sha256":source_sha256,"source_language":source_language,
       "target_language":target_language,"duration_seconds":duration_seconds,"status":"NEEDS_REVIEW","cues":rows}
    return {**d,"plan_sha256":digest(d)}

def project_reviewed_captions(draft,*,trusted_shop_id,trusted_source_sha256,trusted_review_sha256):
    check_identity(trusted_shop_id,trusted_source_sha256)
    require(type(draft) is dict and draft.get("shop_id")==trusted_shop_id and draft.get("source_sha256")==trusted_source_sha256,"Foreign or stale source")
    body={k:v for k,v in draft.items() if k!="plan_sha256"}
    require(digest(body)==draft.get("plan_sha256")==trusted_review_sha256,"Review digest mismatch")
    rows=body["cues"]
    rebuilt=localization_draft(shop_id=trusted_shop_id,source_sha256=trusted_source_sha256,source_language=body["source_language"],target_language=body["target_language"],duration_seconds=body["duration_seconds"],cues=[{"start":r["start"],"duration":r["duration"],"text":r["source"]} for r in rows],faithful=[r["faithful"] for r in rows],polished=[r["target"] for r in rows])
    require(rebuilt==draft,"Malformed review")
    return [{"start":r["start"],"duration":r["duration"],"text":r["target"]} for r in rows]

def style_plan(style,*,duration_seconds,width=1080,height=1920,fps=24):
    require(style in STYLES and type(duration_seconds) is int and 1<=duration_seconds<=60 and (width,height,fps)==(1080,1920,24),"Unsupported original style")
    return {"style":style,"frames":duration_seconds*fps,"width":width,"height":height,"fps":fps}

def frame_layout(plan,frame):
    require(type(plan) is dict and type(frame) is int and type(plan.get("frames")) is int and plan["frames"]%24==0,"Invalid frame plan")
    require(plan==style_plan(plan.get("style"),duration_seconds=plan["frames"]//24,width=plan.get("width"),height=plan.get("height"),fps=plan.get("fps")),"Invalid frame plan")
    require(0<=frame<plan["frames"],"Frame outside timeline")
    t=frame/max(1,plan["frames"]-1);ease=t*t*(3-2*t)
    if plan["style"]=="offer_cards":return [(120+round(180*(1-ease)),280+i*370,660,280) for i in range(3)]
    if plan["style"]=="orbit_product":return [(420+round(300*math.cos(2*math.pi*t+i*2*math.pi/3)),800+round(500*math.sin(2*math.pi*t+i*2*math.pi/3)),240,240) for i in range(3)]
    return [(140,350+i*370,max(1,round(800*max(.04,min(1,3*ease-i)))),220) for i in range(3)]

def wav_quality(path,duration):
    p=Path(path)
    require(p.is_file() and not p.is_symlink() and 44<p.stat().st_size<=2*1024*1024,"Invalid WAV")
    with wave.open(str(p),"rb") as w:
        ch,rate,bits,n=w.getnchannels(),w.getframerate(),w.getsampwidth(),w.getnframes()
        require(ch in (1,2) and rate==48000 and bits in (2,3) and w.getcomptype()=="NONE" and abs(n/rate-duration)<=.02,"Unexpected PCM profile")
        data=w.readframes(n)
    require(len(data)==n*ch*bits and n>0,"Truncated PCM")
    vals=(v[0] for v in struct.iter_unpack("<h",data)) if bits==2 else (int.from_bytes(data[i:i+3],"little",signed=True) for i in range(0,len(data),3))
    peak=total=clip=0;scale=2**(8*bits-1)
    for v in vals:
        peak=max(peak,abs(v));total+=v;clip+=abs(v)>=scale-1
    require(.005<=peak/scale<=.99 and clip==0 and abs(total/(n*ch*scale))<.02,"Silent, clipped or excessive DC")
    return {"duration_seconds":n/rate,"sample_rate":rate,"channels":ch,"peak_dbfs":round(20*math.log10(peak/scale),3),"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"bytes":p.stat().st_size}

def render_earshot_cue(*,cue,duration_seconds,seed,output_dir,executable,enabled=False):
    """Reviewed installation only. Exact commit verified by operator/build;
    no network/model installs, provider fallback or implicit execution here."""
    require(enabled is True,"Experimental SFX disabled")
    require(cue in SFX_IDS and number(duration_seconds,.1,2) and type(seed) is int and 0<=seed<2**31,"Invalid SFX cue")
    raw=Path(output_dir);exe=Path(executable)
    require(raw.is_dir() and not raw.is_symlink() and exe.is_absolute() and exe.is_file() and not exe.is_symlink(),"Trusted directory/executable required")
    root=raw.resolve();dest=root/"transition.wav"
    require(not dest.exists() and not dest.is_symlink(),"Output exists")
    with tempfile.TemporaryDirectory(dir=root,prefix=".earshot-") as td:
        temp=Path(td);wav=temp/"cue.wav"
        env={"PATH":str(exe.parent)+":/usr/bin:/bin","HOME":td,"EARSHOT_HOME":td,"EARSHOT_OFFLINE":"1",
             "HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1","CUDA_VISIBLE_DEVICES":"","EARSHOT_THREADS":"2",
             "OPENBLAS_NUM_THREADS":"2","OMP_NUM_THREADS":"2","NUMBA_NUM_THREADS":"2","LANG":"C.UTF-8"}
        ver=subprocess.run([str(exe),"--version"],cwd=td,env=env,capture_output=True,text=True,timeout=10,check=True)
        require(ver.stdout.strip() in (EARSHOT_VERSION,"earshot "+EARSHOT_VERSION),"Unexpected Earshot version")
        subprocess.run([str(exe),"--threads","2","sfx","render",SFX_IDS[cue],"-o",str(wav),"--seed",str(seed),"--dur",str(duration_seconds),"--peak","-6","--sr","48000"],cwd=td,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=90,check=True)
        proof=wav_quality(wav,duration_seconds)
        os.link(wav,dest)
    return {**proof,"path":str(dest),"engine":"earshot","expected_commit":EARSHOT_COMMIT,"version":EARSHOT_VERSION}
