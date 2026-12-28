"""Review-bound integration against the actual existing F4/F7 compiler."""
import copy,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"video-engine"))
from feature4_edit_execution import execute_approved_edit
from test_feature4_edit_execution import reviewed_pair
from kajiyama_f7_plan import plan_source_preparation,digest,PreparationPlanError
from kajiyama_adapter import compile_edit_request,EditingContractError
from production_extensions import localization_draft,project_reviewed_captions,style_plan,frame_layout,ExtensionError,render_earshot_cue

class OSSMediaTests(unittest.TestCase):
    def reviewed(self):
        bundle=execute_approved_edit(*reviewed_pair())
        return bundle["request"],bundle["manifest"]
    def plan(self,r,m,**kw):
        return plan_source_preparation(r,m,**({"approved_request_sha256":digest(r),"approved_manifest_sha256":digest(m),"enabled":True}|kw))
    def test_real_review_compiler(self):
        r,m=self.reviewed();old=copy.deepcopy((r,m))
        p=self.plan(r,m)
        self.assertEqual(p["candidates"][0]["asset_id"],"motionwalk")
        self.assertEqual((p["candidates"][0]["start"],p["candidates"][0]["end"]),(1.5,10.5))
        self.assertEqual(p["status"],"ADVISORY_ONLY")
        self.assertFalse(p["execution_enabled"]);self.assertTrue(p["retain_original_compositor"])
        self.assertEqual((r,m),old)
    def test_stale_approval(self):
        r,m=self.reviewed();old=digest(r);r["scenes"][0]["trim_start"]=2
        with self.assertRaises(PreparationPlanError):self.plan(r,m,approved_request_sha256=old)
    def test_foreign_manifest(self):
        r,m=self.reviewed();m["shop_id"]="99999999-9999-4999-8999-999999999999"
        with self.assertRaises(PreparationPlanError):self.plan(r,m)
    def test_disabled(self):
        r,m=self.reviewed()
        with self.assertRaises(PreparationPlanError):self.plan(r,m,enabled=False)
    def test_no_arbitrary_media_or_links(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/"in").mkdir();(root/"out").mkdir()
            f=root/"in/a.mp4";f.write_bytes(b"synthetic")
            args=dict(workspace=root,authorized_sources={"a":f},clips=[{"asset_id":"a","start":0,"end":1}],job_id="test",enabled=True)
            self.assertEqual(compile_edit_request(**args)["project"]["operations"][0]["type"],"TRIM")
            for patch in [{"enabled":False},{"clips":[{"asset_id":"b","start":0,"end":1}]},{"clips":[{"asset_id":"a","start":1,"end":0}]},{"clips":[{"asset_id":"a","start":0,"end":1,"path":"/tmp/foreign.mp4"}]}]:
                with self.subTest(patch=patch),self.assertRaises(EditingContractError):compile_edit_request(**(args|patch))
            f.unlink();f.symlink_to("/etc/passwd")
            with self.assertRaises(EditingContractError):compile_edit_request(**args)
    def test_localization_review(self):
        r,_=self.reviewed();shop=r["shop_id"];sha="a"*64
        d=localization_draft(shop_id=shop,source_sha256=sha,source_language="en",target_language="mr",duration_seconds=15,cues=[{"start":0,"duration":2,"text":"Hello"}],faithful=["नमस्कार"])
        kwargs=dict(trusted_shop_id=shop,trusted_source_sha256=sha,trusted_review_sha256=d["plan_sha256"])
        self.assertEqual(project_reviewed_captions(d,**kwargs),[{"start":0,"duration":2,"text":"नमस्कार"}])
        d["cues"][0]["target"]="tampered"
        with self.assertRaises(ExtensionError):project_reviewed_captions(d,**kwargs)
    def test_original_style_geometry(self):
        for style in ("offer_cards","orbit_product","step_sequence"):
            p=style_plan(style,duration_seconds=3)
            self.assertNotEqual(frame_layout(p,0),frame_layout(p,35))
            for x,y,w,h in frame_layout(p,32):self.assertTrue(0<=x<x+w<=1080 and 0<=y<y+h<=1920)
    def test_sfx_default_disabled(self):
        with self.assertRaises(ExtensionError):render_earshot_cue(cue="transition",duration_seconds=.8,seed=42,output_dir="/tmp",executable="/bin/true")
if __name__=="__main__":unittest.main()
