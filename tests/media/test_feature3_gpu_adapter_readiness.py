"""CPU-only security regressions for reviewed FLUX/VTON adapters."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4
import sys
import unittest
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"poster-engine"))
from ai_providers_v2 import FASHN_VTON_15, InferenceJob, ProviderBlocked
from gpu_worker_v2 import ReviewedTryOn, build_reviewed_try_on_provider

def png(color):
    b=BytesIO()
    Image.new("RGB",(256,256),color).save(b,"PNG")
    return b.getvalue()

class ReviewedVtonTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.artifact=self.root/"parser.synthetic"
        self.artifact.write_bytes(b"synthetic parser fixture, not real weights")
        self.approval={"commercial_use_approved":True,"offline_runtime_approved":True,
            "component_sha":"a"*40,"weight_license_evidence":"SYNTHETIC_FIXTURE_ONLY",
            "artifact_sha256":{self.artifact.name:sha256(self.artifact.read_bytes()).hexdigest()}}
        self.ids=(str(uuid4()),str(uuid4()))
        self.job=InferenceJob(str(uuid4()),str(uuid4()),"virtual_try_on",self.ids,category="tops")
        self.inputs={self.ids[0]:png("red"),self.ids[1]:png("blue")}
        result=Image.new("RGB",(256,256),"white")
        result.info["comment"]="private metadata"
        self.pipeline=Mock(return_value=SimpleNamespace(images=[result]))
        self.factory=Mock(return_value=self.pipeline)
    def adapter(self):
        return ReviewedTryOn(self.factory,parser_approval=self.approval,runtime_root=self.root)
    def test_exact_role_order_and_no_replay(self):
        worker=self.adapter()
        raw=worker(self.job,self.inputs)
        self.factory.assert_called_once_with(self.root)
        args=self.pipeline.call_args.kwargs
        self.assertEqual(args["garment_image"].getpixel((0,0)),(255,0,0))
        self.assertEqual(args["person_image"].getpixel((0,0)),(0,0,255))
        self.assertEqual(args["category"],"tops")
        with Image.open(BytesIO(raw)) as image:
            self.assertEqual(image.size,(256,256))
            self.assertFalse(image.info)
        with self.assertRaises(ProviderBlocked):
            worker(self.job,self.inputs)
        self.pipeline.assert_called_once()
    def test_bad_artifact_denied_before_factory(self):
        self.artifact.write_bytes(b"changed")
        with self.assertRaises(ProviderBlocked):
            self.adapter()
        self.factory.assert_not_called()
    def test_extra_artifact_denied(self):
        (self.root/"unexpected").write_bytes(b"not reviewed")
        with self.assertRaises(ProviderBlocked):
            self.adapter()
        self.factory.assert_not_called()
    def test_wrong_sources_or_category_deny(self):
        for job,inputs in [(replace(self.job,source_asset_ids=(self.ids[0],)*2),self.inputs),
                           (replace(self.job,category="other"),self.inputs),
                           (self.job,{**self.inputs,str(uuid4()):png("green")})]:
            with self.assertRaises(ProviderBlocked):
                self.adapter()(job,inputs)
        self.factory.assert_not_called()
    def test_multiple_outputs_denied(self):
        self.pipeline.return_value=SimpleNamespace(images=[Image.new("RGB",(256,256))]*2)
        with self.assertRaises(ProviderBlocked):
            self.adapter()(self.job,self.inputs)
    def test_disabled_provider_does_not_load_artifacts(self):
        config=replace(FASHN_VTON_15,max_attempts=1)
        provider=build_reviewed_try_on_provider(config=config)
        self.assertFalse(provider.status()["enabled"])
        self.factory.assert_not_called()
    def test_duplicate_source_job_denied(self):
        with self.assertRaises(ProviderBlocked):
            replace(self.job,source_asset_ids=(self.ids[0],)*2).validate(FASHN_VTON_15)

class NativeComfyPreviewTests(unittest.TestCase):
    def test_two_reference_graph_reuses_existing_weights(self):
        from gpu_worker_v2 import build_comfy_garment_preview_graph,COMFY_MODELS
        job=InferenceJob(str(uuid4()),str(uuid4()),"virtual_try_on",
                         (str(uuid4()),str(uuid4())),category="tops")
        graph=build_comfy_garment_preview_graph(job,width=512,height=512)
        self.assertEqual(graph["14"]["inputs"]["image"],"reference.png")
        self.assertEqual(graph["18"]["inputs"]["image"],"garment.png")
        self.assertEqual(graph["20"]["inputs"]["conditioning"],["16",0])
        self.assertEqual(graph["21"]["inputs"]["conditioning"],["17",0])
        self.assertEqual(graph["10"]["inputs"]["positive"],["20",0])
        self.assertEqual(tuple(graph[key]["inputs"][name] for key,name in
                         (("1","unet_name"),("2","clip_name"),("3","vae_name"))),COMFY_MODELS)
        with self.assertRaises(ProviderBlocked):
            build_comfy_garment_preview_graph(replace(job,source_asset_ids=(job.source_asset_ids[0],)*2))

    def test_default_off_no_model_mount_or_parser(self):
        from gpu_worker_v2 import build_comfy_garment_preview_provider
        cfg=replace(FASHN_VTON_15,name="flux2-klein-4b-garment-preview",
                    code_license="GPL-3.0",max_attempts=1)
        self.assertFalse(build_comfy_garment_preview_provider(config=cfg).status()["enabled"])

if __name__=="__main__":
    unittest.main()
