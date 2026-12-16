"""Offline protected registry selection and source drift regressions."""
import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location("stage",Path(__file__).resolve().parents[2]/"scripts/ops/feature3_stage_reviewed_image.py")
stage=importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)

class RegistryTests(unittest.TestCase):
    sub="11111111-1111-1111-1111-111111111111"
    def row(self,name="rgaitestregistry"):
        return {"name":name,"id":f"/subscriptions/{self.sub}/resourceGroups/{stage.GROUP}/providers/Microsoft.ContainerRegistry/registries/{name}",
                "tags":{"project":"retailgrowthai","environment":"dev"},"adminUserEnabled":False,
                "provisioningState":"Succeeded","loginServer":name+".azurecr.io","anonymousPullEnabled":False}
    def test_exact_existing_private_registry(self):
        self.assertEqual(stage.select_registry([self.row()],self.sub),("rgaitestregistry","rgaitestregistry.azurecr.io"))
    def test_missing_ambiguous_foreign_or_public_denied(self):
        for rows in ([],[self.row(),self.row("anotherregistry")],
                     [dict(self.row(),id="/foreign")],
                     [dict(self.row(),anonymousPullEnabled=True)],
                     [dict(self.row(),adminUserEnabled=True)],
                     [dict(self.row(),tags={"project":"wineshoppos","environment":"dev"})]):
            with self.assertRaises(RuntimeError):
                stage.select_registry(rows,self.sub)
    def test_build_drift_denied(self):
        good={k:"synthetic" for k in ("source_commit","base_image","comfy_revision","comfy_archive_sha256",
                                    "requirements_lock_sha256","constraints_sha256")}
        stage.match_build(good,dict(good))
        for key in good:
            with self.assertRaises(RuntimeError):
                stage.match_build(good,dict(good,**{key:"other"}))

import io
import json
import urllib.error

SHA="a"*40
DIG="sha256:"+"b"*64

def env(**over):
    base={"GITHUB_SHA":SHA,"F3_MAIN_SHA":SHA,"GITHUB_REPOSITORY":"saifsiddiqui59/RetailGrowthAI",
          "GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch",
          "F3_CONFIRM":"YES-F3-DEV-STAGE-IMAGE","GITHUB_RUN_ID":"123","GITHUB_RUN_ATTEMPT":"1"}
    base.update(over)
    return {k:v for k,v in base.items() if v is not None}

class IdentityTests(unittest.TestCase):
    def test_ghcr_default_needs_no_azure_subscription(self):
        self.assertEqual(stage.identity(env()),(SHA,"ghcr","","123","1"))
        self.assertEqual(stage.identity(env(F3_CONFIRM="YES-F3-DEV-APPLY-AND-STAGE-IMAGE"))[1],"ghcr")
    def test_acr_requires_exact_subscription(self):
        sub="1111aaaa-1111-1111-1111-111111111111"
        self.assertEqual(stage.identity(env(F3_REGISTRY_TARGET="acr",F3_DEV_SUBSCRIPTION=sub))[2],sub)
        for bad in ("","not-a-uuid",sub.upper()):
            with self.assertRaises(RuntimeError):
                stage.identity(env(F3_REGISTRY_TARGET="acr",F3_DEV_SUBSCRIPTION=bad))
    def test_wrong_ref_mode_target_or_sha_denied(self):
        for over in ({"GITHUB_REF":"refs/heads/feature"},{"F3_CONFIRM":"YES-F3-DEV-APPLY"},
                     {"F3_CONFIRM":"source"},{"F3_REGISTRY_TARGET":"dockerhub"},
                     {"F3_MAIN_SHA":"c"*40},{"GITHUB_EVENT_NAME":"pull_request"},
                     {"GITHUB_REPOSITORY":"someone/fork"},{"GITHUB_RUN_ID":"0"}):
            with self.assertRaises(RuntimeError):
                stage.identity(env(**over))

class GhcrTests(unittest.TestCase):
    def test_repo_digest_exact_repository_only(self):
        rows=[{"RepoDigests":["ghcr.io/other/x@"+DIG,stage.GHCR_IMAGE+"@"+DIG]}]
        self.assertEqual(stage.repo_digest(json.dumps(rows),stage.GHCR_IMAGE),DIG)
        for bad in ([{"RepoDigests":[]}],[{"RepoDigests":[stage.GHCR_IMAGE+"@sha256:short"]}],
                    [{"RepoDigests":[stage.GHCR_IMAGE+"@"+DIG,stage.GHCR_IMAGE+"@sha256:"+"c"*64]}],
                    [{"RepoDigests":["ghcr.io/other/x@"+DIG]}],[],[{},{}]):
            with self.assertRaises(RuntimeError):
                stage.repo_digest(json.dumps(bad),stage.GHCR_IMAGE)
    def test_token_shape(self):
        self.assertTrue(stage.ghcr_token({"F3_GHCR_TOKEN":"x"*40}))
        for bad in ("","short","x"*20+" y"*5,"x"*5000):
            with self.assertRaises(RuntimeError):
                stage.ghcr_token({"F3_GHCR_TOKEN":bad})

class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self,*a): return False

class FakeOpener:
    def __init__(self,token_result,manifest_result):
        self.results=[token_result,manifest_result]; self.calls=[]
    def open(self,req,timeout=None):
        self.calls.append(req)
        r=self.results.pop(0)
        if isinstance(r,Exception): raise r
        return FakeResp(r)

def http(code):
    return urllib.error.HTTPError("https://ghcr.io",code,"x",{},None)

class AnonymousProbeTests(unittest.TestCase):
    path=f"{stage.GHCR_OWNER}/{stage.GHCR_PACKAGE}"
    def test_private_denials(self):
        self.assertTrue(stage.anonymous_pull_denied(self.path,DIG,FakeOpener(http(401),None)))
        for code in (401,403,404):
            self.assertTrue(stage.anonymous_pull_denied(self.path,DIG,FakeOpener(b'{"token":"anon"}',http(code))))
    def test_public_or_unverified_fails_closed(self):
        self.assertFalse(stage.anonymous_pull_denied(self.path,DIG,FakeOpener(b'{"token":"anon"}',b"{}")))
        self.assertFalse(stage.anonymous_pull_denied(self.path,DIG,FakeOpener(b'{"token":"anon"}',http(500))))
        self.assertFalse(stage.anonymous_pull_denied(self.path,DIG,FakeOpener(http(500),None)))
        with self.assertRaises(RuntimeError):
            stage.anonymous_pull_denied(self.path,DIG,FakeOpener(b'{}',None))

    def test_head_unsupported_falls_back_to_anonymous_get(self):
        for code in (405,501):
            for final,expected in ((http(403),True),(b"{}",False),(http(429),False)):
                opener=FakeOpener(b'{"token":"anon"}',http(code))
                opener.results.append(final)
                self.assertEqual(stage.anonymous_pull_denied(self.path,DIG,opener),expected)
                self.assertEqual([req.get_method() for req in opener.calls[1:]],["HEAD","GET"])
                self.assertEqual(opener.calls[1].full_url,opener.calls[2].full_url)
                self.assertEqual(opener.calls[2].get_header("Authorization"),"Bearer anon")

    def test_privacy_probe_redacts_and_fails_closed_on_transport(self):
        from contextlib import redirect_stdout
        output=io.StringIO()
        with redirect_stdout(output):
            self.assertFalse(stage.anonymous_pull_denied(self.path,DIG,
                FakeOpener(b'{"token":"secret-test-bearer"}',OSError("secret-test-error"))))
            self.assertFalse(stage.anonymous_pull_denied(self.path,DIG,
                FakeOpener(b'{"token":"secret-test-bearer"}',b"{}")))
        self.assertIn("stage=anonymous-manifest-HEAD status=transport-unverified",output.getvalue())
        self.assertIn("stage=anonymous-manifest-HEAD status=readable",output.getvalue())
        self.assertNotIn("secret-test",output.getvalue())

class StageGhcrFlowTests(unittest.TestCase):
    def run_flow(self,public=False,readback="sha256:"+"d"*64):
        calls=[]
        def fake_cmd(args,timeout=120,stdin=None):
            calls.append((tuple(args),stdin))
            if args[:3]==["docker","image","inspect"] and args[-1].endswith(":lbl"):
                return json.dumps([{"RepoDigests":[stage.GHCR_IMAGE+"@"+DIG]}])
            if args[:3]==["docker","image","inspect"]:
                return readback
            return ""
        orig=(stage.cmd,stage.anonymous_pull_denied)
        stage.cmd=fake_cmd
        stage.anonymous_pull_denied=lambda p,d: not public
        try:
            out=stage.stage_ghcr("lbl",{"local_image_id":"sha256:"+"d"*64},{"F3_GHCR_TOKEN":"t"*40})
        finally:
            stage.cmd,stage.anonymous_pull_denied=orig
        return out,calls
    def test_publishes_digest_pinned_private_image_and_logs_out(self):
        (image,server),calls=self.run_flow()
        self.assertEqual((image,server),(stage.GHCR_IMAGE+"@"+DIG,"ghcr.io"))
        flat=[c[0] for c in calls]
        self.assertEqual(flat[0][:3],("docker","login","ghcr.io"))
        self.assertEqual(calls[0][1],"t"*40)
        self.assertTrue(all("t"*40 not in a for a,_ in calls))  # token only via stdin
        self.assertIn(("docker","push",stage.GHCR_IMAGE+":lbl"),flat)
        self.assertIn(("docker","pull",image),flat)
        self.assertEqual(flat[-1],("docker","logout","ghcr.io"))
    def test_public_package_or_readback_mismatch_fails_and_still_logs_out(self):
        for kw in ({"public":True},{"readback":"sha256:"+"e"*64}):
            calls=[]
            orig=stage.cmd
            def spy(args,timeout=120,stdin=None,_o=orig):
                calls.append(tuple(args))
                if args[:3]==["docker","image","inspect"] and args[-1].endswith(":lbl"):
                    return json.dumps([{"RepoDigests":[stage.GHCR_IMAGE+"@"+DIG]}])
                if args[:3]==["docker","image","inspect"]:
                    return kw.get("readback","sha256:"+"d"*64)
                return ""
            orig_probe=stage.anonymous_pull_denied
            stage.cmd=spy
            stage.anonymous_pull_denied=lambda p,d: not kw.get("public",False)
            try:
                with self.assertRaises(RuntimeError):
                    stage.stage_ghcr("lbl",{"local_image_id":"sha256:"+"d"*64},{"F3_GHCR_TOKEN":"t"*40})
            finally:
                stage.cmd,stage.anonymous_pull_denied=orig,orig_probe
            self.assertEqual(calls[-1],("docker","logout","ghcr.io"))
            if kw.get("public"):
                self.assertNotIn("pull",[c[1] for c in calls])

if __name__=="__main__":
    unittest.main()
