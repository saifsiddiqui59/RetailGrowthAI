"""Execute the exact protected-release transaction on disposable local Supabase.
No caller-supplied URL/credentials, no hosted mutation. Fail if the ledger or
source foundation is missing; exercise stale-history rollback and replay denial.
"""
import os
import subprocess
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts/deploy'))
import feature7_protected_dev_release as release

def main():
    if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('F7_DISPOSABLE_REHEARSAL')!='1':
        raise SystemExit('Disposable CI opt-in required')
    env={k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL')}
    env.update(PGHOST='127.0.0.1',PGPORT='54322',PGDATABASE='postgres',PGUSER='postgres',
               PGPASSWORD='postgres',PGSSLMODE='disable',PGCONNECT_TIMEOUT='10')
    def sql(q):
        return release.psql(env,q)
    rows=release.parse_history(sql(release.HISTORY))
    bundle,plan=release.build_bundle()
    sha=plan['bundle_sha256']
    absent="select (to_regclass('public.feature7_private_reviews') is null and to_regclass('retail_private.feature7_upload_rights') is null)::text;"
    assert sql(absent).strip()=='true'
    # A history mismatch must roll back every release side effect.
    try:
        sql(release.release_sql(bundle,rows+['99999999999999|fixture_mismatch'],sha))
    except RuntimeError:
        pass
    else:
        raise AssertionError('stale history accepted')
    assert sql(absent).strip()=='true'
    assert release.parse_history(sql(release.HISTORY))==rows
    result=sql(release.release_sql(bundle,rows,sha))
    assert 'F7_COMMITTED:'+sha in result
    expected=release.VERSION+'|'+release.NAME
    actual=release.parse_history(sql(release.HISTORY))
    assert actual==sorted(rows+[expected])
    try:
        sql(release.release_sql(bundle,actual,sha))
    except RuntimeError:
        pass
    else:
        raise AssertionError('duplicate release accepted')
    assert release.parse_history(sql(release.HISTORY))==actual
    subprocess.run(['psql','-X','-v','ON_ERROR_STOP=1','-v','F7_ALREADY_APPLIED=1','-f',
        'tests/security/feature7_private_release_fences_negative.sql'],env=env,cwd=ROOT,
        check=True,timeout=180)
    print('F7_ATOMIC_RELEASE_COMPATIBILITY=PASS')
if __name__=='__main__':
    main()
