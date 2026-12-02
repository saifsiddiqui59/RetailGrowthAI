"""One consolidated F5 offline acceptance gate. No hosted DB or paid calls."""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = {
    "test_feature5_real_feature2_export_integration",
    "test_feature5_real_feature3_producer_e2e",
    "test_feature5_group_a_source_fence",
    "test_feature5_native_job_admission",
    "test_feature5_shared_credit_bridge",
    "test_feature5_native_worker_coordinator",
    "test_feature5_native_private_storage",
    "test_feature5_private_review_delivery",
    "test_feature5_group_c_settlement_reader",
    "test_feature5_group_d_runtime_evidence",
    "test_feature5_wan22_build_context_gate",
    "test_feature5_shared_model_mount",
    "test_feature5_wan22_feature4_handoff",
    "test_feature5_wan22_real_cpu_private_intake",
    "test_feature5_feature3_demo_byte_bridge",
    "test_feature5_native_media_ci_bridge",
    "test_feature5_native_worker_full_cpu_acceptance",
    "test_feature5_part3_gpu_off_acceptance",
    "test_feature5_native_http",
    "test_feature5_runtime_host",
    "test_feature5_private_gateway_authorization",
}


def check_tests(paths):
    found=set()
    total=0
    for path in paths:
        root=ET.parse(path).getroot()
        for case in root.iter("testcase"):
            total+=1
            module=case.get("classname","").split(".")
            matches=REQUIRED.intersection(module)
            if case.find("failure") is not None or case.find("error") is not None:
                raise RuntimeError("Feature5 test failure: "+case.get("name",""))
            if matches:
                if case.find("skipped") is not None:
                    raise RuntimeError("Required F5 acceptance was skipped: "+case.get("name",""))
                found.update(matches)
    if found!=REQUIRED:
        raise RuntimeError("Missing required acceptance modules: "+", ".join(sorted(REQUIRED-found)))
    print(f"PASS: {total} F5 test cases, all {len(REQUIRED)} required modules executed; source/CPU only")


def settlement_query():
    # Read the exact SQL literal used by the actual worker, not a copied query
    # or imported service with external dependencies. Convert DB-API placeholders
    # to PostgreSQL positional parameters for the disposable fixture only.
    path=ROOT/"feature5_motion/private_settlement_reader.py"
    node=ast.parse(path.read_text(encoding="utf-8"))
    values=[ast.literal_eval(item.value) for item in node.body
            if isinstance(item,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id=="SETTLED" for t in item.targets)]
    if len(values)!=1 or type(values[0]) is not str or values[0].count("%s")!=3:
        raise RuntimeError("Unexpected private reader query shape")
    sql=values[0]
    for n in range(1,4):
        sql=sql.replace("%s",f"${n}",1)
    return sql


def check_db():
    # Force local transport, local disposable database and no psql startup file.
    # The SQL fixture independently verifies host/port/database and rolls back.
    subprocess.run(["psql","-X","-v","ON_ERROR_STOP=1","-h","127.0.0.1",
        "-p","54322","-U","postgres","-d","postgres",
        "-v","f5_review_query="+settlement_query(),
        "-f",str(ROOT/"tests/security/poster_feature5_native_intents_negative.sql")],
        cwd=ROOT,check=True,timeout=120)
    print("PASS: native credit/intent SQL plus exact settlement-reader query; local fixture only")
    subprocess.run(["psql","-X","-v","ON_ERROR_STOP=1","-h","127.0.0.1",
        "-p","54322","-U","postgres","-d","postgres",
        "-f",str(ROOT/"tests/security/poster_feature5_status_read_negative.sql")],
        cwd=ROOT,check=True,timeout=120)
    print("PASS: retailer motion status read; owner/viewer/foreign/anon/revoked; local fixture only")
    # Execute the exact new production catalog query against the disposable
    # database after the existing candidate fixtures, not a mock of SQL.
    catalog_path=ROOT/"feature5_motion/release_readiness.py"
    node=ast.parse(catalog_path.read_text(encoding="utf-8"))
    sql=[ast.literal_eval(item.value) for item in node.body
         if isinstance(item,ast.Assign)
         and any(isinstance(t,ast.Name) and t.id=="CATALOG_SQL" for t in item.targets)]
    if len(sql)!=1 or type(sql[0]) is not str:
        raise RuntimeError("Missing exact F5 catalog query")
    result=subprocess.run(["psql","-X","-qAt","-v","ON_ERROR_STOP=1",
        "-h","127.0.0.1","-p","54322","-U","postgres","-d","postgres",
        "-c","begin read only; "+sql[0]+" rollback;"],
        cwd=ROOT,check=True,timeout=60,capture_output=True,text=True)
    facts=json.loads(result.stdout.strip())
    for key in ("private_tables","internal_functions","status_acl","private_media"):
        if facts.get(key) is not True:
            raise RuntimeError("Disposable F5 catalog check failed: "+key)
    # The fixtures install candidates, not protected migration receipts.
    for key in ("f7_receipt","credit_receipt","status_receipt"):
        if facts.get(key) is not False:
            raise RuntimeError("Unexpected protected receipt in disposable F5 fixture: "+key)
    print("PASS: exact read-only catalog SQL, ACLs and absent protected receipts; local fixture only")



def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    tests=sub.add_parser("check-tests")
    tests.add_argument("paths",nargs="+",type=Path)
    sub.add_parser("check-db")
    args=parser.parse_args()
    if args.command=="check-tests":
        check_tests(args.paths)
    else:
        check_db()


if __name__=="__main__":
    main()
