"""Feature 6 (social publishing) must stay off and undeployed by default."""
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "azure-functions" / "campaign-api"
SOCIAL = SERVICE / "social_publishing"
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(SOCIAL))


def test_social_sources_are_outside_the_functions_zip():
    spec = importlib.util.spec_from_file_location("rgai_package", ROOT / "scripts/deploy/package.py")
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    entries = package.source_files()
    assert not [name for name in entries if "social" in name]
    assert any(SOCIAL.glob("social_*.py"))


def test_function_app_never_imports_social_modules():
    source = (SERVICE / "function_app.py").read_text("utf-8")
    assert "social_" not in source


def test_frontend_social_routes_require_build_flag():
    app = (ROOT / "frontend/src/App.jsx").read_text("utf-8")
    assert "VITE_PART2_SOCIAL_ENABLED === 'true'" in app
    assert "socialPublishingEnabled ? socialRoutes() : null" in app


class _Request:
    def __init__(self, operation="start"):
        self.route_params = {"resource": "accounts", "operation": operation}
        self.headers = {"Authorization": "Bearer not-checked"}
        self.params = {}

    def get_json(self):
        return {}


@pytest.mark.parametrize("env", [
    {},
    {"RETAIL_PART2_SOCIAL_ENABLED": "false", "RETAIL_PART2_OAUTH_ENABLED": "true",
     "RETAIL_PART2_AUTHORING_ENABLED": "true"},
    {"RETAIL_PART2_SOCIAL_ENABLED": "TRUE"},
])
def test_http_blueprint_routes_return_404_when_switches_are_off(monkeypatch, env):
    pytest.importorskip("azure.functions")
    for name in ("RETAIL_PART2_SOCIAL_ENABLED", "RETAIL_PART2_OAUTH_ENABLED",
                 "RETAIL_PART2_AUTHORING_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    blueprint = importlib.import_module("social_http_blueprint")
    for handler in (blueprint.read_social_workspace, blueprint.manage_social_oauth,
                    blueprint.write_social_job):
        fn = getattr(handler, "__wrapped__", None) or getattr(handler, "_function", None)
        fn = fn.get_user_function() if hasattr(fn, "get_user_function") else (fn or handler)
        response = fn(_Request())
        assert response.status_code == 404
        assert response.get_body() == b'{"error":"NOT_FOUND"}'
