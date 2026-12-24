import copy,sys,tempfile,unittest,wave,math,struct
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"video-engine"))
from free_cpu_policy import require_free_route,CostPolicyError
from production_extensions import digest,EARSHOT_COMMIT,EARSHOT_VERSION,wav_quality
from oss_sfx_handoff import compile_reviewed_sfx,SfxHandoffError
from feature4_intent_compiler import compile_approved_storyboard
from test_feature4_intent_compiler import pair,OTHER

def fixture():
    d,s=pair()
    d.update(mode="text",duration_seconds=15,music_asset_id=None,output={"width":540,"height":960,"fps":24})
    d["scenes"]=[{"start":i*5,"duration":5,"headline":t} for i,t in enumerate(("Diwali Fashion","Luxury Boutique","Visit Our Store"))]
    d["scenes"][1]["sfx_asset_id"]="transition"
    s["brand"]["logo_asset_id"]=None
    s["assets"]={"transition":{**s["assets"]["musicowned"],"mime_type":"audio/wav",
             "object_path":s["shop_id"]+"/feature4/synthetic-transition.wav",
             "rights_source":"Synthetic qualification only","rights_evidence":"Local synthetic test fixture; no commercial authorization"}}
    return d,s

def reviewed(d,s,proof):
    return {"shop_id":s["shop_id"],"job_id":s["video_job_id"],"draft_sha256":digest(d),
            "snapshot_sha256":digest(s),"asset_id":"transition","wav_sha256":proof["sha256"],
            "duration_seconds":.8,"engine_commit":EARSHOT_COMMIT,"engine_version":EARSHOT_VERSION}

class PolicyTests(unittest.TestCase):
    def test_known_free_engines(self):
        for op,e in [("source_preview","kajiyama"),("sound_effect","earshot"),("compose","hyperframes"),("caption_review","local_contract")]:
            p=require_free_route(operation=op,engine=e,execution="github_standard_public_cpu",enabled=True)
            self.assertIsNone(p["fallback"]);self.assertFalse(p["paid_api_allowed"])
    def test_unknown_or_paid_denied(self):
        for e in ("higgsfield","Higgsfield","remotion","comfy_cloud","elevenlabs","openai","claude","",None):
            with self.subTest(engine=e),self.assertRaises(CostPolicyError):
                require_free_route(operation="compose",engine=e,execution="github_standard_public_cpu",enabled=True)
    def test_paid_or_unapproved_compute_denied(self):
        for target in ("azure_cpu","azure_gpu","github_large_runner","colab_pro","colab_free_gpu","production"):
            with self.subTest(target=target),self.assertRaises(CostPolicyError):
                require_free_route(operation="compose",engine="hyperframes",execution=target,enabled=True)
    def test_disabled_and_wrong_operation(self):
        for patch in [{"enabled":False},{"operation":"sound_effect"},{"operation":[]},{"engine":[]},{"execution":[]}]:
            with self.assertRaises(CostPolicyError):
                require_free_route(**({"operation":"compose","engine":"hyperframes","execution":"local_cpu","enabled":True}|patch))

class HandoffTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.d,self.s=fixture();b=compile_approved_storyboard(self.d,self.s)
        self.staged=self.root/"staged";self.staged.mkdir()
        self.wav=self.staged/b["manifest"]["assets"]["transition"]["path"]
        with wave.open(str(self.wav),"wb") as w:
            w.setparams((1,2,48000,0,"NONE","not compressed"))
            w.writeframes(b"".join(struct.pack("<h",int(3000*math.sin(i/12))) for i in range(38400)))
        self.r=reviewed(self.d,self.s,wav_quality(self.wav,.8))
    def call(self,**kw):
        return compile_reviewed_sfx(**({"draft":self.d,"snapshot":self.s,"review":self.r,
            "trusted_review_sha256":digest(self.r),"asset_root":self.staged,
            "composition_dir":self.root/"project","execution":"local_cpu","enabled":True}|kw))
    def test_existing_composition(self):
        original=copy.deepcopy((self.d,self.s))
        result=self.call();html=(Path(result["project"])/"index.html").read_text()
        self.assertIn('id="sfx1"',html);self.assertRegex(html,r'id="sfx1"[^>]*data-start="5(?:\.0)?"')
        self.assertEqual(result["wav_sha256"],self.r["wav_sha256"])
        self.assertEqual((self.d,self.s),original)
    def test_stale_draft(self):
        self.d["scenes"][1].pop("sfx_asset_id")
        with self.assertRaises(SfxHandoffError):self.call()
    def test_revoked_asset(self):
        self.s["assets"]["transition"]["approved"]=False
        with self.assertRaises(SfxHandoffError):self.call()
    def test_other_shop(self):
        self.r["shop_id"]=OTHER
        with self.assertRaises(SfxHandoffError):self.call()
    def test_digest_mismatch(self):
        with self.assertRaises(SfxHandoffError):self.call(trusted_review_sha256="0"*64)
    def test_changed_bytes(self):
        with wave.open(str(self.wav),"wb") as w:
            w.setparams((1,2,48000,0,"NONE","not compressed"))
            w.writeframes(b"".join(struct.pack("<h",int(5000*math.sin(i/13))) for i in range(38400)))
        with self.assertRaises(SfxHandoffError):self.call()
    def test_symlink_denied(self):
        p=self.root/"other.wav";self.wav.rename(p);self.wav.symlink_to(p)
        with self.assertRaises(SfxHandoffError):self.call()
if __name__=="__main__":unittest.main()
