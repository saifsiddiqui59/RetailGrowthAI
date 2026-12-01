"""CPU-only, zero-cloud tests for shared Feature3/Feature5 Azure Files mount plan."""
from hashlib import sha256
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from feature5_motion import shared_model_mount as m


def sample():
    return {
        "gpu_started": False,
        "files": [
            {"path": name, "size": size, "sha256": digest, "source": repo, "revision": "a" * 40}
            for name, (size, digest, repo) in m.EXPECTED.items()
        ],
        "total_bytes": m.EXPECTED_BYTES,
    }


class SharedModelMountTests(unittest.TestCase):
    def test_exact_6_file_model_manifest(self):
        obj = sample()
        revisions = m.validate_manifest(obj)
        self.assertEqual(len(revisions), 3)
        self.assertEqual(sum(x["size"] for x in obj["files"]), 34277265757)
        self.assertEqual({x["path"] for x in obj["files"]}, set(m.EXPECTED))

    def test_rejects_corrupt_or_untrusted_metadata(self):
        for key, value in [("size", 1), ("sha256", "f" * 64), ("source", "unapproved/repo"), ("revision", "main")]:
            obj = sample()
            obj["files"][0][key] = value
            with self.subTest(key=key), self.assertRaises(m.PreflightError):
                m.validate_manifest(obj)
        obj = sample()
        obj["gpu_started"] = True
        with self.assertRaises(m.PreflightError):
            m.validate_manifest(obj)
        obj = sample()
        obj["total_bytes"] += 1
        with self.assertRaises(m.PreflightError):
            m.validate_manifest(obj)
        obj = sample()
        obj["files"][0] = obj["files"][1].copy()
        with self.assertRaises(m.PreflightError):
            m.validate_manifest(obj)

    def test_rejects_mixed_upstream_revisions(self):
        obj = sample()
        obj["files"][1]["revision"] = "b" * 40
        with self.assertRaises(m.PreflightError):
            m.validate_manifest(obj)

    def test_comfy_model_paths_are_share_relative_and_disjoint(self):
        config = m.comfy_extra_paths()
        self.assertIn("base_path: /mnt/retailgrowth-models/feature3", config)
        self.assertIn("base_path: /mnt/retailgrowth-models/feature5", config)
        for stem in ("diffusion_models", "text_encoders", "vae"):
            self.assertEqual(config.count("  " + stem + ": " + stem), 2)
        self.assertNotIn("wine", config.lower())

    def test_azure_file_volume_is_explicit_ro_no_gpu_actions(self):
        config = m.job_volume_fragment()
        self.assertEqual(config["environment_storage"]["storage_type"], "AzureFile")
        self.assertEqual(config["environment_storage"]["access_mode"], "ReadOnly")
        self.assertEqual(config["environment_storage"]["azure_file_share_name"], "retailgrowth-models")
        self.assertEqual(config["template_fragment"]["containers"][0]["volumeMounts"][0]["mountPath"], m.MOUNT_PATH)
        self.assertFalse(config["gpu_start_authorized"])
        self.assertFalse(config["executes_azure_commands"])
        self.assertNotIn("key", json.dumps(config).lower())

    def test_private_manifest_reader_is_bounded_and_unambiguous(self):
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp) / "manifest.json"
            manifest.write_text(json.dumps(sample()), encoding="utf-8")
            self.assertEqual(m.validate_manifest(m.read_private_manifest(manifest)),
                             m.validate_manifest(sample()))
            cases = (
                '{"files":[],"files":[]}',
                '{"nested":{"key":"original","key":"rewritten"}}',
                '{"total_bytes":NaN}',
                '{"total_bytes":Infinity}',
                "null",
                "[]",
                "[" * 20000 + "0" + "]" * 20000,
                " " * (m.MAX_PRIVATE_MANIFEST_BYTES + 1),
            )
            for raw in cases:
                with self.subTest(size=len(raw), prefix=raw[:20]):
                    manifest.write_text(raw, encoding="utf-8")
                    with self.assertRaises(m.PreflightError):
                        m.read_private_manifest(manifest)
            manifest.write_text("{}", encoding="utf-8")
            linked = Path(temp) / "linked.json"
            linked.symlink_to(manifest)
            with self.assertRaises(m.PreflightError):
                m.read_private_manifest(linked)

    def test_manifest_reader_does_not_follow_hardlinks_or_changed_descriptor(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "private-models.json"
            path.write_text(json.dumps(sample()), encoding="utf-8")
            self.assertEqual(m.validate_manifest(m.read_private_manifest(path)),
                             m.validate_manifest(sample()))
            linked = Path(td) / "other-name.json"
            os.link(path,linked)
            with self.assertRaises(m.PreflightError):
                m.read_private_manifest(path)
            linked.unlink()
            real_fstat = os.fstat
            calls = []
            def changing_fstat(fd):
                info = real_fstat(fd)
                calls.append(1)
                if len(calls) == 2:
                    return SimpleNamespace(
                        st_mode=info.st_mode, st_nlink=info.st_nlink,
                        st_dev=info.st_dev, st_ino=info.st_ino,
                        st_size=info.st_size, st_mtime_ns=info.st_mtime_ns+1,
                        st_ctime_ns=info.st_ctime_ns)
                return info
            with patch.object(m.os, "fstat", side_effect=changing_fstat):
                with self.assertRaises(m.PreflightError):
                    m.read_private_manifest(path)
            self.assertEqual(len(calls),2)

    def test_private_manifest_denies_hardlinks_and_nonregular_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "private.json"
            manifest.write_text(json.dumps(sample()), encoding="utf-8")
            linked = root / "another-name.json"
            os.link(manifest, linked)
            with self.assertRaises(m.PreflightError):
                m.read_private_manifest(manifest)
            linked.unlink()
            self.assertEqual(m.validate_manifest(m.read_private_manifest(manifest)),
                             m.validate_manifest(sample()))
            if hasattr(os, "mkfifo"):
                fifo = root / "pipe.json"
                os.mkfifo(fifo)
                with self.assertRaises(m.PreflightError):
                    m.read_private_manifest(fifo)

    def test_private_manifest_path_swap_between_stat_and_open_denied(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "manifest.json"
            alternate = root / "alternate.json"
            alternate.write_text(json.dumps(sample()), encoding="utf-8")
            real_open = os.open
            for as_symlink in (False, True):
                with self.subTest(as_symlink=as_symlink):
                    manifest.write_text(json.dumps(sample()), encoding="utf-8")
                    original = root / "original.json"
                    def swap_open(path, flags, *args, **kwargs):
                        manifest.rename(original)
                        if as_symlink:
                            manifest.symlink_to(alternate)
                        else:
                            manifest.write_text(json.dumps(sample()), encoding="utf-8")
                        return real_open(path, flags, *args, **kwargs)
                    with patch.object(m.os, "open", side_effect=swap_open):
                        with self.assertRaises(m.PreflightError):
                            m.read_private_manifest(manifest)
                    manifest.unlink()
                    original.unlink()

    def test_private_manifest_path_replacement_after_open_is_denied(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "private.json"
            moved = root / "moved.json"
            manifest.write_text(json.dumps(sample()), encoding="utf-8")
            real_read = os.read
            swapped = False

            def swap_after_read(fd, count):
                nonlocal swapped
                block = real_read(fd, count)
                if block and not swapped:
                    swapped = True
                    manifest.rename(moved)
                    # Recreate a valid but different inode at the original path.
                    manifest.write_text(json.dumps(sample()), encoding="utf-8")
                return block

            with patch.object(m.os, "read", side_effect=swap_after_read):
                with self.assertRaises(m.PreflightError):
                    m.read_private_manifest(manifest)
            self.assertTrue(swapped)

    def test_private_manifest_rejects_inplace_rewrite_with_restored_mtime(self):
        from unittest.mock import patch
        import time
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp) / "private.json"
            manifest.write_text(json.dumps(sample()), encoding="utf-8")
            original = manifest.stat()
            real_read = os.read
            modified = False

            def rewrite_after_read(fd, count):
                nonlocal modified
                data = real_read(fd, count)
                if data and not modified:
                    modified = True
                    # Rewrite identical-size bytes, then restore the mtime;
                    # inode/size/mtime alone would falsely look unchanged.
                    time.sleep(0.02)
                    with manifest.open("r+b") as handle:
                        handle.seek(0)
                        handle.write(b" " * len(data))
                    os.utime(manifest, ns=(original.st_atime_ns, original.st_mtime_ns))
                return data

            with patch.object(m.os, "read", side_effect=rewrite_after_read):
                with self.assertRaises(m.PreflightError):
                    m.read_private_manifest(manifest)
            self.assertTrue(modified)
            self.assertEqual(manifest.stat().st_mtime_ns, original.st_mtime_ns)

    def test_stat_only_mount_rejects_intermediate_links_and_hardlinks(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            base=Path(td)
            root=base/"mounted"
            root.mkdir()
            item_path="feature5/diffusion_models/fake-model.safetensors"
            approved={"feature5/diffusion_models/fake-model.safetensors":
                      (4,"f"*64,"synthetic/fixture")}
            with patch.object(m,"EXPECTED",approved):
                original=root/item_path
                original.parent.mkdir(parents=True)
                original.write_bytes(b"FAKE")
                self.assertTrue(m.check_mounted_files(root))
                hardlink=base/"hardlink.safetensors"
                hardlink.hardlink_to(original)
                with self.assertRaises(m.PreflightError):
                    m.check_mounted_files(root)
                hardlink.unlink()
                original.unlink()
                real_dir=base/"outside"
                real_dir.mkdir()
                (real_dir/"fake-model.safetensors").write_bytes(b"FAKE")
                original.parent.rmdir()
                original.parent.symlink_to(real_dir,target_is_directory=True)
                with self.assertRaises(m.PreflightError):
                    m.check_mounted_files(root)

    def test_mounted_files_must_exist_and_not_be_symlinks(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(m.PreflightError):
                m.check_mounted_files(temp)
            bad_root = Path(temp) / "linked"
            bad_root.symlink_to(temp, target_is_directory=True)
            with self.assertRaises(m.PreflightError):
                m.check_mounted_files(bad_root)


    def test_explicit_full_sha256_readback_of_small_local_fixture_only(self):
        """Never read the actual 34GB Azure share in automated tests."""
        relative = "feature5/vae/wan2.2_vae.safetensors"
        original = b"tiny CPU-only fixture, NOT real Wan weights"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / relative
            path.parent.mkdir(parents=True)
            path.write_bytes(original)
            expected = {relative: (len(original), sha256(original).hexdigest(), "fixture-only")}
            with patch.dict(m.EXPECTED, expected, clear=True):
                self.assertTrue(m.check_mounted_files(temp))
                self.assertEqual(m.verify_mounted_sha256(temp), {relative: sha256(original).hexdigest()})
                # Same byte count and metadata shape do not establish integrity.
                path.write_bytes(b"x" * len(original))
                self.assertTrue(m.check_mounted_files(temp))
                with self.assertRaisesRegex(m.PreflightError, "SHA-256 mismatch"):
                    m.verify_mounted_sha256(temp)

    def test_full_scan_rejects_parent_directory_symlinks(self):
        relative = "feature5/vae/wan2.2_vae.safetensors"
        payload = b"safe synthetic bytes"
        with tempfile.TemporaryDirectory() as temp:
            real = Path(temp) / "actual" / "vae"
            real.mkdir(parents=True)
            (real / "wan2.2_vae.safetensors").write_bytes(payload)
            (Path(temp) / "feature5").symlink_to(Path(temp) / "actual", target_is_directory=True)
            with patch.dict(m.EXPECTED, {relative: (len(payload), sha256(payload).hexdigest(), "fixture")}, clear=True):
                with self.assertRaises(m.PreflightError):
                    m.check_mounted_files(temp)
                with self.assertRaises(m.PreflightError):
                    m.verify_mounted_sha256(temp)

    def test_full_scan_never_runs_without_two_explicit_cli_flags(self):
        with tempfile.TemporaryDirectory() as temp:
            for args in (["--verify-sha256"], ["--verify-sha256", "--mounted-root", temp],
                         ["--confirm-full-scan", "--mounted-root", temp]):
                with self.subTest(args=args), self.assertRaises(SystemExit) as caught:
                    m.main(args)
                self.assertEqual(caught.exception.code, 2)

    def test_full_scan_rejects_same_bytes_path_swap_while_hashing_later_file(self):
        first="feature5/vae/first.safetensors"
        second="feature5/vae/second.safetensors"
        payload=b"fixture only"
        expected={name:(len(payload),sha256(payload).hexdigest(),"fixture") for name in (first,second)}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in expected:
                p=root/name
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(payload)
            second_inode=(root/second).stat().st_ino
            real_read=os.read
            changed=[]
            def swap(fd,count):
                block=real_read(fd,count)
                if block and os.fstat(fd).st_ino==second_inode and not changed:
                    replacement=root/"replacement"
                    replacement.write_bytes(payload)
                    replacement.replace(root/first)
                    changed.append(True)
                return block
            with patch.dict(m.EXPECTED,expected,clear=True),patch.object(m.os,"read",side_effect=swap):
                with self.assertRaisesRegex(m.PreflightError,"changed"):
                    m.verify_mounted_sha256(root)
            self.assertTrue(changed)

    def test_full_scan_rejects_previous_checkpoint_rewrite(self):
        first="feature5/vae/first.safetensors"
        second="feature5/vae/second.safetensors"
        payload=b"fixture only"
        expected={name:(len(payload),sha256(payload).hexdigest(),"fixture") for name in (first,second)}
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in expected:
                p=root/name
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(payload)
            second_inode=(root/second).stat().st_ino
            original=(root/first).stat()
            real_read=os.read
            changed=[]
            def rewrite(fd,count):
                block=real_read(fd,count)
                if block and os.fstat(fd).st_ino==second_inode and not changed:
                    (root/first).write_bytes(b"x"*len(payload))
                    os.utime(root/first,ns=(original.st_atime_ns,original.st_mtime_ns))
                    changed.append(True)
                return block
            with patch.dict(m.EXPECTED,expected,clear=True),patch.object(m.os,"read",side_effect=rewrite):
                with self.assertRaisesRegex(m.PreflightError,"changed"):
                    m.verify_mounted_sha256(root)
            self.assertTrue(changed)


if __name__ == "__main__":
    unittest.main()
