"""Internal Node -> pinned CPU adapter bridge; not a public CLI or worker.
The caller has checked a separately persisted review. Source digest rechecked.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from free_cpu_policy import require_free_route
from kajiyama_runner import run_local_edit,fingerprint

def main():
    raw=sys.stdin.buffer.read(32769)
    if len(raw)>32768:
        raise ValueError("Oversized preview request")
    d=json.loads(raw)
    if set(d)!={"workspace","asset_id","source_sha256","clip","job_id","cli","engine_root","ffprobe","execution"}:
        raise ValueError("Unexpected trusted bridge fields")
    require_free_route(operation="source_preview",engine="kajiyama",execution=d["execution"],enabled=True)
    asset=d["asset_id"]
    import re
    if not isinstance(asset,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",asset):
        raise ValueError("Invalid staged ID")
    root=Path(d["workspace"]).resolve(strict=True)
    source=root/"in"/(asset+".mp4")
    if fingerprint(source)[1]!=d["source_sha256"]:
        raise ValueError("Source digest mismatch")
    result=run_local_edit(workspace=root,authorized_sources={asset:source},
        clips=[d["clip"]],job_id=d["job_id"],cli=d["cli"],engine_root=d["engine_root"],
        ffprobe=d["ffprobe"],enabled=True,timeout_seconds=300)
    if fingerprint(source)[1]!=d["source_sha256"]:
        raise ValueError("Source changed")
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":
    main()
