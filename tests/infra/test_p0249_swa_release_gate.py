"""No cloud writes: same-run SWA release scope and exact artifacts."""
from pathlib import Path
import sys
import tempfile
import unittest
import json
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts/deploy"))
import p0249_swa_release_gate as m

SUB="00000000-0000-4000-8000-000000000001"
class SWAGateTests(unittest.TestCase):
    def test_reject_missing_acceptance_before_any_azure_access(self):
        with patch.object(m.cpu,"az_json") as az:
            with self.assertRaises(RuntimeError):
                m.prepare({},".")
            az.assert_not_called()

    def test_exact_existing_free_site(self):
        data={"name":m.SITE,"id":m.cpu.resource_id(SUB,"Microsoft.Web/staticSites",m.SITE),
              "sku":{"name":"Free"},"defaultHostname":m.HOST}
        m.exact_site(SUB,data)
        for bad in ({**data,"defaultHostname":"other.azurestaticapps.net"},
                    {**data,"sku":{"name":"Standard"}},{**data,"id":data["id"].replace(m.RG,"foreign")}):
            with self.assertRaises(RuntimeError):
                m.exact_site(SUB,bad)

    def test_served_bytes_must_match_approved_origin_artifact(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)/"y1"
            (root/"assets").mkdir(parents=True)
            html='<div id="root"></div><script src="/assets/index-abcd.js"></script>'
            js='const api="'+m.live.Y1+'";'
            (root/"index.html").write_text(html)
            (root/"assets/index-abcd.js").write_text(js)
            def read(path):
                return html if path in m.live.ROUTES else js
            with patch.object(m.live,"fetch",side_effect=read):
                m.served(folder,"y1")
            with patch.object(m.live,"fetch",return_value="foreign"):
                with self.assertRaises(RuntimeError):
                    m.served(folder,"y1")
