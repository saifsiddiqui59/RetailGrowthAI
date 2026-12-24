"""F4 reviewed SFX handoff, source-only, no registration or approval creation.

The server must independently persist the review digest after authenticating
membership, commercial rights, asset provenance and immutable draft. Never
use a digest from the browser or generated WAV as authorization.
"""
from pathlib import Path
import re
from production_extensions import digest,wav_quality,EARSHOT_COMMIT,EARSHOT_VERSION
from feature4_intent_compiler import compile_approved_storyboard
from creative_contract import compile_creative_reel
from free_cpu_policy import require_free_route

class SfxHandoffError(ValueError):
    pass

def require(condition,message):
    if not condition:
        raise SfxHandoffError(message)

def compile_reviewed_sfx(*,draft,snapshot,review,trusted_review_sha256,
                         asset_root,composition_dir,execution,enabled=False):
    require_free_route(operation="sound_effect",engine="earshot",execution=execution,enabled=enabled)
    require(type(review) is dict and set(review)=={"shop_id","job_id","draft_sha256",
            "snapshot_sha256","asset_id","wav_sha256","duration_seconds","engine_commit","engine_version"},
            "Invalid review fields")
    require(isinstance(trusted_review_sha256,str) and re.fullmatch("[a-f0-9]{64}",trusted_review_sha256)
            and digest(review)==trusted_review_sha256,"Persisted independent review required")
    require(review["shop_id"]==snapshot["shop_id"]==draft["shop_id"]
            and review["job_id"]==snapshot["video_job_id"]
            and review["draft_sha256"]==digest(draft)
            and review["snapshot_sha256"]==digest(snapshot),"Stale or foreign review")
    require(review["engine_commit"]==EARSHOT_COMMIT and review["engine_version"]==EARSHOT_VERSION,
            "Unqualified synthesis identity")
    aid=review["asset_id"]
    require(type(aid) is str and re.fullmatch("[A-Za-z0-9_-]{1,100}",aid),"Invalid effect ID")
    scenes=[s for s in draft["scenes"] if s.get("sfx_asset_id")==aid]
    require(len(scenes)==1 and type(review["duration_seconds"]) in (float,int)
            and .1<=review["duration_seconds"]<=min(2,scenes[0]["duration"]),
            "Exactly one reviewed bounded effect required")
    row=snapshot["assets"].get(aid,{})
    require(row.get("mime_type")=="audio/wav" and row.get("kind")=="audio"
            and row.get("approved") is True and row.get("shop_id")==review["shop_id"],
            "Independently registered private WAV required")
    bundle=compile_approved_storyboard(draft,snapshot)
    require(aid in bundle["manifest"]["assets"],"Approved compiler omitted effect")
    root=Path(asset_root)
    require(root.is_dir() and not root.is_symlink(),"Trusted staged directory required")
    path=root/bundle["manifest"]["assets"][aid]["path"]
    require(not path.is_symlink() and path.resolve().parent==root.resolve()
            and path.is_file() and path.stat().st_nlink==1,"Unsafe staged WAV")
    proof=wav_quality(path,review["duration_seconds"])
    require(proof["sha256"]==review["wav_sha256"],"Staged effect changed")
    project=compile_creative_reel(bundle["request"],bundle["manifest"],root,composition_dir)
    # Check exact copied bytes in the actual compiled package (not just HTML).
    copies=[p for p in (project/"assets").glob("*.wav") if p.name!="silence.wav"]
    require(any(wav_quality(p,review["duration_seconds"])["sha256"]==proof["sha256"]
                for p in copies if p.stat().st_size==proof["bytes"]),
            "Compiled package missing reviewed WAV")
    require(wav_quality(path,review["duration_seconds"])==proof,"Source changed during compile")
    return {"bundle":bundle,"project":str(project),"wav_sha256":proof["sha256"],
            "review_sha256":trusted_review_sha256,"status":"COMPILED_NOT_RENDERED"}
