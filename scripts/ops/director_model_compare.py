#!/usr/bin/env python3
"""Pick a stronger Creative Director model on the EXISTING DEV Foundry account.

  models    az list-models + az usage list + Microsoft public retail prices
            -> which GPT-5 family models this account can deploy as Global
            Standard (pay per token, no idle cost), our quota, USD and INR
            price per 1M tokens, and the estimated INR per director plan.
  summary   per-model plan outputs -> one comparison table (Markdown).

Public catalog data and counts only: never prints keys, tenant or retailer data.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen

PRICES = "https://prices.azure.com/api/retail/prices"
INR_PER_USD_FLOOR = 95.0
# Fallback list prices (USD per 1M tokens, Global Standard) used only when the
# public price API has no matching meter; marked "assumed" in the output.
FALLBACK_USD = {"gpt-4.1-mini": (0.40, 1.60), "gpt-5-mini": (0.25, 2.00), "gpt-5": (1.25, 10.00),
                "gpt-5.1": (1.25, 10.00), "gpt-5.2": (1.75, 14.00), "gpt-5.4-mini": (0.75, 4.50),
                "gpt-5.4": (2.50, 15.00), "gpt-5.5": (5.00, 30.00)}
# A director plan today: ~3 calls, ~6,900 prompt + ~2,400 answer tokens
# (run 47630060275). A reasoning model also bills its thinking as output;
# at effort "low" we budget about the same again.
PLAN_IN, PLAN_OUT, PLAN_THINK = 6900, 2400, 2400
_SKIP = ("cached", "cache", "batch", "dzone", "data zone", "datazone", "regnl", "regional", "provisioned",
         "ptu", "ft", "fine", "audio", "realtime", "image", "codex", "chat", "pro", "nano")
_NOISE = {"glbl", "global", "inp", "input", "outp", "output", "tokens", "1m", "1k", "in", "out"}


def norm(v):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(v).lower()).split())


def is_family(name):
    return bool(re.fullmatch(r"gpt-5(\.\d+)?(-mini)?", name or ""))


def fetch_prices(fetch=urlopen):
    q = urlencode({"$filter": "contains(productName, 'Azure OpenAI') and armRegionName eq 'eastus2'",
                   "currencyCode": "USD"})
    url, items, seen = PRICES + "?" + q, [], set()
    for _ in range(60):
        p = urlparse(url)
        if p.scheme != "https" or p.hostname != "prices.azure.com" or url in seen:
            break
        seen.add(url)
        with fetch(url, timeout=30) as r:
            data = json.load(r)
        items += data.get("Items") or []
        url = data.get("NextPageLink")
        if not url:
            break
    return items


def price_for(model, items):
    """(in_usd, out_usd, source) per 1M tokens, Global Standard, uncached."""
    want = norm(model)
    got = {}
    for row in items:
        sku = norm(row.get("skuName", ""))
        toks = sku.split()
        if not ({"glbl", "global"} & set(toks)) or any(x in sku for x in _SKIP if x not in want):
            continue
        if " ".join(t for t in toks if t not in _NOISE) != want:
            continue
        unit = norm(row.get("unitOfMeasure", ""))
        f = 1000.0 if unit.startswith("1k") else 1.0 if unit.startswith("1m") or "million" in unit else None
        d = "in" if {"inp", "input"} & set(toks) else "out" if {"outp", "output"} & set(toks) else None
        if f is None or d is None or row.get("type") not in (None, "Consumption"):
            continue
        try:
            got[d] = float(row["retailPrice"]) * f
        except (KeyError, TypeError, ValueError):
            continue
    if "in" in got and "out" in got:
        return round(got["in"], 4), round(got["out"], 4), "Microsoft retail price API"
    fb = FALLBACK_USD.get(model)
    return (fb[0], fb[1], "assumed list price") if fb else (None, None, "no price found")


def inr_per_plan(in_usd, out_usd, rate, reasoning=True):
    if in_usd is None:
        return None
    out = PLAN_OUT + (PLAN_THINK if reasoning else 0)
    return round((PLAN_IN * in_usd + out * out_usd) / 1e6 * max(rate, INR_PER_USD_FLOOR), 2)


def models_cmd(a):
    models = json.loads(Path(a.models).read_text())
    usage = json.loads(Path(a.usage).read_text())
    rate = max(float(a.rate or 0), INR_PER_USD_FLOOR)
    try:
        items = fetch_prices()
    except Exception as exc:  # public catalog only; fall back to list prices
        print(f"price API unavailable ({type(exc).__name__}); using list prices", file=sys.stderr)
        items = []
    quota = {}
    for u in usage:
        n = (u.get("name") or {}).get("value", "")
        m = re.fullmatch(r"OpenAI\.GlobalStandard\.(.+)", n)
        if m:
            quota[m.group(1)] = (u.get("currentValue"), u.get("limit"))
    best = {}
    for m in models:
        name, ver = m.get("name"), m.get("version", "")
        skus = {s.get("name") for s in m.get("skus") or []}
        if (is_family(name) or name == "gpt-4.1-mini") and "GlobalStandard" in skus \
                and (m.get("lifecycleStatus") or "").lower() not in ("deprecated", "deprecating"):
            if name not in best or ver > best[name]["version"]:
                best[name] = {"model": name, "version": ver, "lifecycle": m.get("lifecycleStatus")}
    rows = []
    for name in sorted(best):
        i, o, src = price_for(name, items)
        used, limit = quota.get(name, (None, None))
        rows.append({**best[name], "quota_used_k_tpm": used, "quota_limit_k_tpm": limit,
                     "usd_in_per_1m": i, "usd_out_per_1m": o, "price_source": src,
                     "inr_per_plan": inr_per_plan(i, o, rate, reasoning=name != "gpt-4.1-mini")})
    Path(a.out).write_text(json.dumps({"inr_per_usd": rate, "models": rows}, indent=1))
    print(f"| Model | Version | Quota (K tokens/min used/limit) | USD in/out per 1M | INR per plan | Price from |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['model']} | {r['version']} | {r['quota_used_k_tpm']}/{r['quota_limit_k_tpm']} | "
              f"{r['usd_in_per_1m']}/{r['usd_out_per_1m']} | {r['inr_per_plan']} | {r['price_source']} |")
    if not rows:
        print("No GPT-5 family model is offered as Global Standard on this account.")
    return 0


def summary_cmd(a):
    print("| Model | Sample | Calls | Prompt tok | Answer tok | Seconds | INR | Passes | Shots | Sources |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for p in a.result:
        try:
            r = json.loads(Path(p).read_text())
        except (OSError, ValueError):
            continue
        print(f"| {r.get('model')} | {r.get('sample')} | {r.get('calls')} | {r.get('prompt_tokens')} | "
              f"{r.get('completion_tokens')} | {r.get('seconds')} | {r.get('inr')} | "
              f"{'; '.join(r.get('passes') or [])} | {r.get('shots')} | {', '.join(r.get('sources') or [])} |")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("models")
    m.add_argument("--models", required=True)
    m.add_argument("--usage", required=True)
    m.add_argument("--rate", default="0")
    m.add_argument("--out", required=True)
    s = sub.add_parser("summary")
    s.add_argument("--result", action="append", default=[])
    a = ap.parse_args(argv)
    return models_cmd(a) if a.cmd == "models" else summary_cmd(a)


if __name__ == "__main__":
    sys.exit(main())
