"""No model download/GPU: real SHA256 over small synthetic snapshot fixture."""
import json
from hashlib import sha256
from unittest.mock import patch
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from io import BytesIO
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"poster-engine"))
from flux_t4_snapshot import REQUIRED_CONFIG_FILES,verify_reviewed_flux_snapshot
from flux_t4_review_candidate import build_review_candidate,write_candidate
from ai_providers_v2 import ProviderBlocked
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts/ops"))
from feature3_flux_staging_plan import (validate_inventory, plan_staging, verify_staged_directory,
    REQUIRED_FILES, MODEL, OFFICIAL_REVISION, SCHEMA, SHARE_QUOTA_BYTES, RESERVE_BYTES,
    collect_upstream_inventory)

SHARDS=(
 "text_encoder/model-00001-of-00002.safetensors",
 "text_encoder/model-00002-of-00002.safetensors",
 "transformer/diffusion_pytorch_model.safetensors",
 "vae/diffusion_pytorch_model.safetensors",
)

def fake_snapshot(root):
    root.mkdir()
    for name in sorted(REQUIRED_CONFIG_FILES | set(SHARDS)):
        target=root/name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(("fixture-"+name).encode())
    (root/"model_index.json").write_text('{"_class_name":"Flux2KleinPipeline"}')
    return root

class CandidateTests(unittest.TestCase):
    def test_manifest_hashes_all_files_but_never_auto_approves(self):
        with TemporaryDirectory() as td:
            root=Path(td)
            weights=fake_snapshot(root/"weights")
            dest=root/"review"/"candidate.json"
            saved=write_candidate(weights,dest)
            self.assertEqual(saved,dest)
            data=json.loads(dest.read_text())
            self.assertFalse(data["dependencies_operator_approved"])
            self.assertEqual(set(data["configs_sha256"]),set(REQUIRED_CONFIG_FILES))
            self.assertEqual(set(data["shards_sha256"]),set(SHARDS))
            self.assertEqual(len(data["model_index_sha256"]),64)
            self.assertEqual(dest.stat().st_mode & 0o777,0o600)
            with self.assertRaises(ProviderBlocked):
                verify_reviewed_flux_snapshot(weights,dest)
            with self.assertRaises(ProviderBlocked):
                write_candidate(weights,dest)
    def test_any_absent_file_or_invalid_index_fails_closed(self):
        with TemporaryDirectory() as td:
            root=Path(td);weights=fake_snapshot(root/"weights")
            (weights/"tokenizer/tokenizer.json").unlink()
            with self.assertRaises(ProviderBlocked):build_review_candidate(weights)
        with TemporaryDirectory() as td:
            root=Path(td);weights=fake_snapshot(root/"weights")
            (weights/"model_index.json").write_text('{"_class_name":"OtherPipeline"}')
            with self.assertRaises(ProviderBlocked):build_review_candidate(weights)
    def test_symlinked_shard_parent_denied_before_hash(self):
        with TemporaryDirectory() as td:
            root=Path(td);weights=fake_snapshot(root/"weights")
            directory=weights/"text_encoder"
            outside=root/"outside"
            directory.rename(outside)
            directory.symlink_to(outside,target_is_directory=True)
            with self.assertRaises(ProviderBlocked):build_review_candidate(weights)
    def test_candidate_inside_snapshot_or_existing_path_denied(self):
        with TemporaryDirectory() as td:
            root=Path(td);weights=fake_snapshot(root/"weights")
            with self.assertRaises(ProviderBlocked):
                write_candidate(weights,weights/"candidate.json")
            with self.assertRaises(ProviderBlocked):
                write_candidate(weights,root/"weights"/"already-here.json")
            with self.assertRaises(ProviderBlocked):
                write_candidate(weights,Path("relative-candidate.json"))
    def test_extra_runtime_file_denied_by_candidate_and_runtime(self):
        for extra in ("text_encoder/pytorch_model.bin","tokenizer/extra_config.json","remote_code.py"):
            with TemporaryDirectory() as td:
                weights=fake_snapshot(Path(td)/"weights")
                (weights/extra).write_bytes(b"not reviewed")
                with self.subTest(extra=extra),self.assertRaises(ProviderBlocked):
                    build_review_candidate(weights)

    def test_staging_plan_and_real_synthetic_digest_readback(self):
        with TemporaryDirectory() as td:
            root=fake_snapshot(Path(td)/"weights")
            inventory={"schema":SCHEMA,"repository":MODEL,"revision_sha":OFFICIAL_REVISION,
                "files":[{"path":name,"bytes":(root/name).stat().st_size,
                    "sha256":sha256((root/name).read_bytes()).hexdigest()} for name in sorted(REQUIRED_FILES)]}
            entries=validate_inventory(inventory)
            plan=plan_staging(inventory,occupied_bytes=34_277_265_757)
            self.assertTrue(plan["fits_existing_quota"])
            self.assertEqual(len(plan["pending"]),len(REQUIRED_FILES))
            self.assertFalse(plan["download_permitted"])
            self.assertFalse(plan["gpu_started"])
            full=plan_staging(inventory,occupied_bytes=SHARE_QUOTA_BYTES-RESERVE_BYTES)
            self.assertFalse(full["fits_existing_quota"])
            existing=next(iter(entries))
            partial=plan_staging(inventory,occupied_bytes=34_277_265_757,already_staged={existing:entries[existing]})
            self.assertEqual(partial["remaining_transfer_bytes"],plan["remaining_transfer_bytes"]-entries[existing]["bytes"])
            proof=verify_staged_directory(inventory,root)
            self.assertTrue(proof["upstream_bytes_verified"])
            self.assertFalse(proof["review_candidate"]["dependencies_operator_approved"])
            name="tokenizer/tokenizer.json"
            (root/name).write_bytes(b"x"*(root/name).stat().st_size)
            with self.assertRaises(ProviderBlocked):verify_staged_directory(inventory,root)
            for invalid in ({**inventory,"revision_sha":"a"*40},
                            {**inventory,"files":inventory["files"][:-1]},
                            {**inventory,"files":[{**inventory["files"][0],"path":"../evil"}]+inventory["files"][1:]}):
                with self.assertRaises(ProviderBlocked):plan_staging(invalid,occupied_bytes=0)
            with self.assertRaises(ProviderBlocked):plan_staging(inventory,occupied_bytes=0,already_staged={existing:entries[existing]})

    def test_pinned_raw_collection_reads_pointers_not_weight_bodies(self):
        calls=[]
        class Response(BytesIO):
            def __init__(self,url,raw,reported_url=None):
                super().__init__(raw)
                self.url=reported_url or url
                self.headers={"Content-Length":str(len(raw))}
            def geturl(self):return self.url
            def getcode(self):return 200
        def transport(request,timeout):
            url=request.full_url
            calls.append(url)
            self.assertIn("/raw/"+OFFICIAL_REVISION+"/",url)
            self.assertIsNone(request.get_header("Authorization"))
            name=url.split("/raw/"+OFFICIAL_REVISION+"/",1)[1]
            body=(b"version https://git-lfs.github.com/spec/v1\noid sha256:"+b"a"*64+b"\nsize 1000000000\n"
                  if name in SHARDS else name.encode())
            return Response(url,body)
        result=collect_upstream_inventory(transport=transport)
        self.assertEqual(len(calls),len(REQUIRED_FILES))
        rows=validate_inventory(result)
        self.assertEqual(rows[SHARDS[0]]["bytes"],1000000000)
        self.assertEqual(rows["model_index.json"]["sha256"],sha256(b"model_index.json").hexdigest())
        def redirected(request,timeout):
            return Response(request.full_url,b"bad","https://other.invalid/")
        with self.assertRaises(ProviderBlocked):collect_upstream_inventory(transport=redirected)
        def wrong_pointer(request,timeout):
            return Response(request.full_url,b"not a pointer")
        with self.assertRaises(ProviderBlocked):collect_upstream_inventory(transport=wrong_pointer)
        def oversized(request,timeout):
            response=Response(request.full_url,b"x")
            response.headers["Content-Length"]=str(100*1024**2)
            return response
        with self.assertRaises(ProviderBlocked):collect_upstream_inventory(transport=oversized)

    def test_no_gpu_or_network_dependency(self):
        source=(Path(__file__).resolve().parents[2]/"poster-engine/flux_t4_review_candidate.py").read_text()
        self.assertNotIn("from_pretrained",source)
        self.assertNotIn("torch.cuda",source)
        self.assertNotIn("huggingface_hub",source)

if __name__=="__main__":unittest.main()
