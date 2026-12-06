import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ops"))

import ad_reel_make as arm  # noqa: E402
import director_model_compare as dmc  # noqa: E402


def test_classic_model_keeps_temperature_and_max_tokens(monkeypatch):
    monkeypatch.delenv("RGAI_FOUNDRY_REASONING_EFFORT", raising=False)
    body = json.loads(arm.chat_body("rgai-gpt-41-mini", [{"role": "user", "content": "x"}]))
    assert body["max_tokens"] == arm.LLM_MAX_TOKENS and body["temperature"] == 0.7
    assert "reasoning_effort" not in body and "max_completion_tokens" not in body


def test_gpt5_deployment_uses_reasoning_parameters(monkeypatch):
    monkeypatch.delenv("RGAI_FOUNDRY_REASONING_EFFORT", raising=False)
    body = json.loads(arm.chat_body("rgai-cd-gpt-5-4-mini", []))
    assert body["reasoning_effort"] == "low" and body["max_completion_tokens"] >= 8000
    assert "temperature" not in body and "max_tokens" not in body
    monkeypatch.setenv("RGAI_FOUNDRY_REASONING_EFFORT", "medium")
    assert json.loads(arm.chat_body("rgai-cd-gpt-5-2", []))["reasoning_effort"] == "medium"
    monkeypatch.setenv("RGAI_FOUNDRY_REASONING_EFFORT", "off")
    assert "temperature" in json.loads(arm.chat_body("rgai-cd-gpt-5-2", []))


def test_family_names():
    assert dmc.is_family("gpt-5.4-mini") and dmc.is_family("gpt-5.2") and dmc.is_family("gpt-5")
    assert not dmc.is_family("gpt-5.2-chat") and not dmc.is_family("gpt-4.1-mini")


def test_price_matches_exact_model_global_meters_only():
    rows = [
        {"skuName": "gpt 5.2 inp Glbl", "unitOfMeasure": "1M", "retailPrice": 1.75, "type": "Consumption"},
        {"skuName": "gpt 5.2 outp Glbl", "unitOfMeasure": "1M", "retailPrice": 14.0, "type": "Consumption"},
        {"skuName": "gpt 5.2 cached inp Glbl", "unitOfMeasure": "1M", "retailPrice": 0.17, "type": "Consumption"},
        {"skuName": "gpt 5.2 inp DZone", "unitOfMeasure": "1M", "retailPrice": 9.0, "type": "Consumption"},
        {"skuName": "gpt 5.2 mini inp Glbl", "unitOfMeasure": "1M", "retailPrice": 0.1, "type": "Consumption"},
    ]
    assert dmc.price_for("gpt-5.2", rows) == (1.75, 14.0, "Microsoft retail price API")
    assert dmc.price_for("gpt-5.4-mini", [])[2] == "assumed list price"


def test_inr_per_plan_uses_floor_and_counts_thinking():
    low = dmc.inr_per_plan(0.40, 1.60, 80, reasoning=False)
    assert low == round((6900 * 0.40 + 2400 * 1.60) / 1e6 * 95, 2)
    assert dmc.inr_per_plan(1.75, 14.0, 90) > low


def test_director_deployment_answers_first_and_base_is_the_fallback(monkeypatch):
    monkeypatch.setenv("RGAI_DIRECTOR_DEPLOYMENT", "rgai-cd-gpt-5-4-mini")
    monkeypatch.delenv("RGAI_LLM_USD_IN", raising=False)
    seen = []

    def ok(url, headers, body):
        seen.append(json.loads(body)["model"])
        return {"model": "gpt-5.4-mini-2026-03-17", "choices": []}
    arm._chat("https://a.openai.azure.com", "rgai-gpt-41-mini", "k" * 20, [], ok, lambda s: None)
    assert seen == ["rgai-cd-gpt-5-4-mini"]
    assert abs(arm.llm_usd(1_000_000, 1_000_000) - 5.25) < 1e-9

    seen.clear()

    def first_fails(url, headers, body):
        model = json.loads(body)["model"]
        seen.append(model)
        if model.startswith("rgai-cd-"):
            raise arm.MakeError("LLM_HTTP_404")
        return {"model": "gpt-4.1-mini-2025-04-14", "choices": []}
    arm._chat("https://a.openai.azure.com", "rgai-gpt-41-mini", "k" * 20, [], first_fails, lambda s: None)
    assert seen == ["rgai-cd-gpt-5-4-mini", "rgai-gpt-41-mini"]
    assert abs(arm.llm_usd(1_000_000, 1_000_000) - 2.0) < 1e-9


def test_without_director_setting_only_the_base_model_is_called(monkeypatch):
    monkeypatch.delenv("RGAI_DIRECTOR_DEPLOYMENT", raising=False)
    seen = []
    arm._chat("https://a.openai.azure.com", "rgai-gpt-41-mini", "k" * 20, [],
              lambda u, h, b: seen.append(json.loads(b)["model"]) or {"choices": []}, lambda s: None)
    assert seen == ["rgai-gpt-41-mini"]
