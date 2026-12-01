"""Feature 6 (social publishing): HTTP routes shipped but OFF; worker not shipped."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "azure-functions" / "campaign-api"
WORKER_SOURCES = SERVICE / "social_publishing"
SOCIAL_ROUTES = {"read_social_workspace", "manage_social_oauth", "write_social_job"}


def _package():
    spec = importlib.util.spec_from_file_location("rgai_package", ROOT / "scripts/deploy/package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_zip_ships_http_closure_but_not_the_publishing_worker():
    entries = _package().source_files()
    shipped = {Path(name).stem for name in entries if Path(name).stem.startswith("social_")}
    assert {"social_read_api", "social_oauth_http", "social_jobs_http"} <= shipped
    assert not [name for name in entries if "social_publishing/" in name]
    worker = {p.stem for p in WORKER_SOURCES.glob("social_*.py")}
    assert {"social_worker_runtime", "social_worker_blueprint", "social_dispatch"} <= worker
    assert not shipped & worker
    assert len(entries) <= 120


def test_function_app_registers_social_routes_but_never_the_worker():
    source = (SERVICE / "function_app.py").read_text("utf-8")
    for name in SOCIAL_ROUTES:
        assert "def " + name + "(" in source
    assert "social_worker" not in source
    assert "register_functions" not in source


def test_y1_baselines_include_the_social_routes():
    for rel in ("ops/p0249-y1-cutover/prepare_http_only.py", "ops/p0249-y1-cutover/retirement_gate.py"):
        spec = importlib.util.spec_from_file_location("y1_" + Path(rel).stem, ROOT / rel)
        module = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str((ROOT / rel).parent))
        spec.loader.exec_module(module)
        names = getattr(module, "HTTP", None) or getattr(module, "ALL_HTTP_FUNCTIONS")
        assert SOCIAL_ROUTES <= set(names)


def test_frontend_social_routes_require_build_flag():
    app = (ROOT / "frontend/src/App.jsx").read_text("utf-8")
    assert "VITE_PART2_SOCIAL_ENABLED === 'true'" in app
    assert "socialPublishingEnabled ? socialRoutes() : null" in app


class _Request:
    route_params = {"resource": "accounts", "operation": "start"}
    headers = {"Authorization": "Bearer not-checked"}
    params = {}

    def get_json(self):
        return {}


@pytest.mark.parametrize("env", [
    {},
    {"RETAIL_PART2_SOCIAL_ENABLED": "false", "RETAIL_PART2_OAUTH_ENABLED": "true",
     "RETAIL_PART2_AUTHORING_ENABLED": "true"},
    {"RETAIL_PART2_SOCIAL_ENABLED": "TRUE"},
    {"RETAIL_PART2_SOCIAL_ENABLED": "true"},  # OAuth and authoring still need their own switch
])
def test_routes_return_404_while_switches_are_off(monkeypatch, env):
    pytest.importorskip("azure.functions")
    monkeypatch.syspath_prepend(str(SERVICE))
    try:
        import azure.storage.queue  # noqa: F401
    except ImportError:  # offline CI: the queue SDK is only used by other routes
        import types
        stub = types.ModuleType("azure.storage.queue")
        stub.QueueClient = object
        stub.TextBase64EncodePolicy = object
        monkeypatch.setitem(sys.modules, "azure.storage", types.ModuleType("azure.storage"))
        monkeypatch.setitem(sys.modules, "azure.storage.queue", stub)
    monkeypatch.delitem(sys.modules, "function_app", raising=False)
    for name in ("RETAIL_PART2_SOCIAL_ENABLED", "RETAIL_PART2_OAUTH_ENABLED",
                 "RETAIL_PART2_AUTHORING_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    app = importlib.import_module("function_app").app
    handlers = {f.get_function_name(): f.get_user_function() for f in app.get_functions()}
    assert SOCIAL_ROUTES <= set(handlers)
    names = SOCIAL_ROUTES if env.get("RETAIL_PART2_SOCIAL_ENABLED") != "true" \
        else {"manage_social_oauth", "write_social_job"}
    for name in names:
        response = handlers[name](_Request())
        assert response.status_code == 404
        assert response.get_body() == b'{"error":"NOT_FOUND"}'
