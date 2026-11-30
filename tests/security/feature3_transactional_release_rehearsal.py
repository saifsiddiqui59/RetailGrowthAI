"""Execute exact Feature3 transactional candidate against disposable local CI DB only."""
import importlib.util
import os
from pathlib import Path
import subprocess

spec = importlib.util.spec_from_file_location("release", Path(__file__).resolve().parents[2] / "scripts/ops/feature3_dev_candidate_release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

def main():
    if (os.environ.get("GITHUB_ACTIONS") != "true" or
        os.environ.get("PGHOST") != "127.0.0.1" or os.environ.get("PGPORT") != "54322" or
        os.environ.get("PGDATABASE") != "postgres" or os.environ.get("PGUSER") != "postgres"):
        raise RuntimeError("Disposable CI database only")
    env = {k:os.environ[k] for k in ("PATH","HOME","PGHOST","PGPORT","PGDATABASE","PGUSER","PGPASSWORD")}
    identity, items = release.bundle()
    rows = release.history_rows(release.psql(env,release.HISTORY_SQL))
    sql = release.sql_for(items,rows,identity)
    expected = sorted([*rows,release.VERSION+"|"+release.NAME])
    def inventory():
        names = ",".join(release.literal(f) for f in release.FUNCTIONS)
        return release.psql(env,"select count(*) from unnest(array["+names+"]) f where to_regprocedure(f) is not null; select (to_regclass('retail_private.feature3_vton_job_pins') is not null)::int;").strip()
    assert inventory()=="0\n0", "Dirty starting database"
    # Force a failure AFTER the entire bundle, including ledger insertion.
    try:
        release.psql(env,sql+"\nselect 1/0;",transaction=True)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Injected failure unexpectedly succeeded")
    assert release.history_rows(release.psql(env,release.HISTORY_SQL))==rows
    assert inventory()=="0\n0", "Partial schema survived rollback"
    result=release.psql(env,sql,transaction=True)
    assert "FEATURE3_BUNDLE_COMMITTED_CANDIDATE:"+identity in result
    assert release.history_rows(release.psql(env,release.HISTORY_SQL))==expected
    assert inventory()=="4\n1"
    try:
        release.psql(env,sql,transaction=True)
    except RuntimeError:
        pass
    else:
        raise AssertionError("Duplicate candidate unexpectedly succeeded")
    assert release.history_rows(release.psql(env,release.HISTORY_SQL))==expected
    assert inventory()=="4\n1"
    print("PASS: exact bundled SQL, atomic rollback, committed ACL/ledger, duplicate denial; disposable DB only")

if __name__=="__main__":
    main()
