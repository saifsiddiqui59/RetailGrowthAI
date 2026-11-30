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

if __name__=="__main__":
    unittest.main()
