"""CPU-only technical candidate processing. No model calls or approval inference."""
import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from PIL import Image, ImageDraw, ImageChops

HUMAN = ("sheet", "face", "poses", "turnaround", "expressions", "hands_props", "movement")
ANIMAL = ("sheet", "walk", "turnaround", "expressions", "poses")
ID = re.compile(r"[a-z][a-z0-9_]{0,47}")
SHA = re.compile(r"[0-9a-f]{64}")
MAX_BYTES = 12 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 8_000_000

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def safe(root, path):
    root = root.resolve()
    if not path.resolve().is_relative_to(root):
        raise ValueError("path outside source")
    for part in (path, *path.parents):
        if part == root:
            break
        if part.is_symlink():
            raise ValueError("symlink forbidden")
    return path

def png(path):
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("missing or oversized file")
    with Image.open(path) as im:
        if im.format != "PNG" or getattr(im, "n_frames", 1) != 1:
            raise ValueError("not a static PNG")
        w,h = im.size
        if abs(w-1536) > 1536*.02 or abs(h-1024) > 1024*.02:
            raise ValueError("wrong sheet dimensions")
        im.verify()
    with Image.open(path) as im:
        im.load()
        rgb=im.convert("RGB")
        if all(lo==hi for lo,hi in rgb.getextrema()):
            raise ValueError("blank or flat-color sheet")
    return {"bytes":path.stat().st_size,"sha256":sha(path),"width":w,"height":h}

def cutout(image):
    """Remove only edge-connected near-white pixels; preserve enclosed whites."""
    im = image.convert("RGBA")
    rgb = im.convert("RGB")
    mask = rgb.point(lambda v: 255 if v >= 245 else 0).split()
    white = ImageChops.multiply(ImageChops.multiply(mask[0],mask[1]),mask[2])
    padded = Image.new("L",(im.width+2,im.height+2),255)
    padded.paste(white,(1,1))
    ImageDraw.floodfill(padded,(0,0),128)
    alpha = padded.crop((1,1,im.width+1,im.height+1)).point(lambda v: 0 if v==128 else 255)
    im.putalpha(ImageChops.multiply(im.getchannel("A"),alpha))
    return im

def extract(root, layout_path, assets, out, character):
    """Explicit per-character coordinates only. Output is unapproved crop candidates."""
    if layout_path.stat().st_size > 65536:
        raise ValueError("oversized rig layout")
    layout = json.loads(layout_path.read_text())
    if not isinstance(layout,dict) or layout.get("version") != 1:
        raise ValueError("invalid rig layout")
    if layout.get("character_id") != character:
        raise ValueError("layout character mismatch")
    hashes = layout.get("source_hashes")
    if not isinstance(hashes,dict) or not hashes or any(
        part not in assets or not isinstance(digest,str) or not SHA.fullmatch(digest)
        or sha(assets[part]) != digest for part,digest in hashes.items()
    ):
        raise ValueError("layout source hash mismatch")
    layers = layout.get("layers")
    if not isinstance(layers,list) or not 1 <= len(layers) <= 100:
        raise ValueError("invalid layers")
    names = set()
    records = []
    for layer in layers:
        name,part,box,pivot = (layer[k] for k in ("id","sheet","box","pivot"))
        if not isinstance(name,str) or not ID.fullmatch(name) or name in names or part not in hashes:
            raise ValueError("invalid layer id or source")
        if not isinstance(box,list) or len(box)!=4 or any(type(v) is not int for v in box):
            raise ValueError("invalid crop")
        if not isinstance(pivot,list) or len(pivot)!=2 or any(type(v) not in (int,float) or not 0<=v<=1 for v in pivot):
            raise ValueError("invalid normalized pivot")
        with Image.open(assets[part]) as im:
            x,y,x2,y2=box
            if not (0<=x<x2<=im.width and 0<=y<y2<=im.height):
                raise ValueError("crop outside sheet")
            sprite=cutout(im.crop(box))
            if sprite.getchannel("A").getbbox() is None or sprite.getchannel("A").getextrema()[0] != 0:
                raise ValueError("empty or opaque crop")
            out.mkdir(parents=True,exist_ok=True)
            sprite.save(out/(name+".png"))
        names.add(name)
        records.append({"id":name,"sheet":part,"source_sha256":hashes[part],"box":box,"pivot":pivot,"width":sprite.width,"height":sprite.height,"sha256":sha(out/(name+".png"))})
    return records

def process(source,out,character,kind,source_sha):
    if not ID.fullmatch(character) or kind not in ("human","cat","animal") or not re.fullmatch(r"[0-9a-f]{40}",source_sha):
        raise ValueError("invalid job identity")
    source=source.resolve()
    base=source/"scripts/ops/story_video"
    book=base/"character_books"/character/"v1"
    legacy=base/"assets/story_art/characters"
    parts=HUMAN if kind=="human" else ANIMAL
    out.mkdir(parents=True,exist_ok=False)
    report={"id":character,"kind":kind,"source_sha":source_sha,"status":"INCOMPLETE","render_ready":False,
            "visual_review":"PENDING","rig_status":"NOT_VERIFIED","required":list(parts),"files":{},"missing":[],"invalid":{}}
    assets={}
    seen=set()
    for part in parts:
        new=safe(source,book/"artwork"/(part+".png"))
        old=safe(source,legacy/(character+"_"+part+".png"))
        try:
            if new.exists() and old.exists() and sha(new)!=sha(old):
                raise ValueError("conflicting legacy and book assets")
            path=new if new.exists() else old
            if not path.exists():
                report["missing"].append(part)
                continue
            info=png(path)
            if info["sha256"] in seen:
                raise ValueError("duplicate sheet content")
            seen.add(info["sha256"])
            assets[part]=path
            report["files"][part]=info
        except (ValueError,OSError) as exc:
            report["invalid"][part]=str(exc)
    layout=safe(source,book/"rig_layout.json")
    if not layout.exists() and character == "raju":
        # Built-in legacy candidate only applies to the exact original sheets.
        candidate=Path(__file__).with_name("character_batch_raju_layout.json")
        expected=json.loads(candidate.read_text())["source_hashes"]
        if all(part in assets and report["files"][part]["sha256"] == digest for part,digest in expected.items()):
            layout=candidate
    if layout.exists():
        try:
            report["crop_candidates"]=extract(source,layout,assets,out/"rig_candidates",character)
            report["layout_sha256"]=sha(layout)
            report["rig_status"]="CROPS_ONLY_NOT_VERIFIED"
        except (ValueError,OSError,TypeError,KeyError) as exc:
            shutil.rmtree(out/"rig_candidates",ignore_errors=True)
            report["rig_status"]="INVALID_LAYOUT"
            report["invalid"]["rig_layout"]=str(exc)
    # Only complete, technically valid artwork can be packaged. No visual/rights or rig approval.
    if report["invalid"]:
        report["status"]="INVALID"
    elif not report["missing"]:
        report["status"]="TECHNICAL_CANDIDATE"
        package=out/"candidate"
        package.mkdir()
        for part,path in assets.items():
            shutil.copyfile(path,package/(part+".png"))
        manifest={"id":character,"kind":kind,"source_sha":source_sha,"status":"TECHNICAL_CANDIDATE",
                  "render_ready":False,"visual_review":"PENDING","rights_review":"PENDING",
                  "files":{part+".png":info for part,info in report["files"].items()}}
        (package/"manifest.json").write_text(json.dumps(manifest,sort_keys=True,indent=2)+"\n")
    (out/"report.json").write_text(json.dumps(report,sort_keys=True,indent=2)+"\n")
    print(character,report["status"],"missing",",".join(report["missing"]),"invalid",",".join(report["invalid"]))
    print(character,"RIG_CROP_CANDIDATES",len(report.get("crop_candidates",[])),report["rig_status"],flush=True)
    return report

def main():
    p=argparse.ArgumentParser()
    for key in ("source","out","id","kind","sha"):
        p.add_argument("--"+key,required=True)
    a=p.parse_args()
    report=process(Path(a.source),Path(a.out),a.id,a.kind,a.sha)
    return 1 if report["invalid"] else 0

if __name__=="__main__":
    raise SystemExit(main())
