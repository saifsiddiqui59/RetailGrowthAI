"""Read-only report for the owner's "bigger GPU than T4" quota ask (2026-12-07).

Reads files that the workflow saved and prints a short, secret-free summary:
- serverless GPU quota rows of the existing DEV GPU environment (T4 and A100),
- subscription-level Container Apps GPU usages in the region,
- public retail prices of Container Apps serverless GPU meters (USD and INR),
- whether the quota API answers for Microsoft.App.
It never calls Azure management APIs and never writes anything; with
--fetch-prices it only reads the public, unauthenticated Azure Retail Prices API.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # missing or not JSON: the step that made it failed
        return None


def _items(doc):
    if isinstance(doc, list):
        return doc
    if isinstance(doc, dict):
        return doc.get("value") or doc.get("Items") or []
    return []


def gpu_quota_rows(doc) -> list[dict]:
    rows = []
    for item in _items(doc):
        if not isinstance(item, dict):
            continue
        name = item.get("name") or {}
        text = name.get("value") if isinstance(name, dict) else name
        local = name.get("localizedValue") if isinstance(name, dict) else None
        if "gpu" not in f"{text} {local}".lower():
            continue
        rows.append({"name": text, "label": local, "limit": item.get("limit"),
                     "in_use": item.get("currentValue"), "unit": item.get("unit")})
    return rows


PRICES = "https://prices.azure.com/api/retail/prices"


def fetch_prices(region: str, currency: str) -> dict:
    import urllib.parse
    import urllib.request
    q = {"$filter": f"serviceName eq 'Azure Container Apps' and armRegionName eq '{region}'",
         "currencyCode": currency}
    url, items = f"{PRICES}?{urllib.parse.urlencode(q)}", []
    for _ in range(20):
        with urllib.request.urlopen(url, timeout=30) as r:
            doc = json.load(r)
        items += doc.get("Items", [])
        url = doc.get("NextPageLink")
        if not url:
            break
    return {"Items": items}


def _is_gpu(p: dict) -> bool:
    text = " ".join(str(p.get(k, "")) for k in ("meterName", "skuName", "productName")).lower()
    return any(t in text for t in ("gpu", "a100", "t4"))


def gpu_prices(usd_doc, inr_doc) -> list[dict]:
    inr = {}
    for p in _items(inr_doc):
        if _is_gpu(p):
            inr[(p.get("meterName"), p.get("type"), p.get("skuName"))] = p.get("retailPrice")
    out = []
    for p in _items(usd_doc):
        meter = str(p.get("meterName", ""))
        if not _is_gpu(p):
            continue
        out.append({"meter": meter, "product": p.get("productName"), "sku": p.get("skuName"), "type": p.get("type"),
                    "unit": p.get("unitOfMeasure"), "usd": p.get("retailPrice"),
                    "inr": inr.get((p.get("meterName"), p.get("type"), p.get("skuName")))})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, required=True)
    ap.add_argument("--fetch-prices", metavar="REGION")
    a = ap.parse_args(argv)
    d = a.dir
    if a.fetch_prices:
        for cur, name in (("USD", "prices-usd.json"), ("INR", "prices-inr.json")):
            (d / name).write_text(json.dumps(fetch_prices(a.fetch_prices, cur)), encoding="utf-8")
        return 0
    report = {
        "env_gpu_quota": gpu_quota_rows(_load(d / "env-usages.json")),
        "subscription_gpu_usages": gpu_quota_rows(_load(d / "sub-usages.json")),
        "quota_api_microsoft_app": (
            "answers" if _load(d / "quota-api.json") is not None else "no answer / not supported"),
        "prices_eastus": gpu_prices(_load(d / "prices-usd.json"), _load(d / "prices-inr.json")),
        "pipeline_roles": sorted({r.get("roleDefinitionName") for r in _items(_load(d / "roles.json"))
                                  if isinstance(r, dict) and r.get("roleDefinitionName")}),
        "gpu_allocated_by_this_check": False,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
