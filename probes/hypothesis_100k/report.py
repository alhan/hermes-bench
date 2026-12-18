#!/usr/bin/env python3
"""Hipotez testi sonuçlarını özetler (ham prob + agent)."""
import json
import os
import statistics as st
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = {"masked_fields": ["email", "phone"], "unmasked_fields": ["iban"],
        "superseded_rule": "K-1", "latency_budget_ms": 250, "latency_current_ms": 240,
        "latency_headroom_ms": 10, "active_revision": "R-7"}


def regrade(workdir):
    p = os.path.join(workdir, "pii_policy.json")
    if not os.path.exists(p):
        return {"file": False, "fields_ok": 0}
    try:
        obj = json.load(open(p, encoding="utf-8"))
    except Exception:
        return {"file": True, "parse": False, "fields_ok": 0}
    ok = 0
    for k, v in GOLD.items():
        got = obj.get(k)
        if isinstance(v, list):
            good = isinstance(got, list) and sorted(map(str, got)) == sorted(v)
        elif isinstance(v, int):
            good = got == v
        elif k == "superseded_rule":
            good = isinstance(got, str) and v in got.upper()
        else:
            good = isinstance(got, str) and got.strip().upper() == v
        ok += bool(good)
    return {"file": True, "parse": True, "fields_ok": ok, "fields_total": len(GOLD)}


rows = [json.loads(l) for l in open(os.path.join(HERE, "results.jsonl"), encoding="utf-8") if l.strip()]
for r in rows:
    if r.get("phase") == "agent" and r.get("workdir"):
        r.update(regrade(r["workdir"]))

by = defaultdict(list)
for r in rows:
    by[(r["model"], r["phase"])].append(r)

hdr = "%-34s %-7s %2s %5s %9s %9s %10s %8s" % ("model", "faz", "n", "boş", "alan", "ort s", "prompt tok", "think")
print(hdr)
print("-" * len(hdr))
for (m, ph), rs in sorted(by.items()):
    secs = [r["sec"] for r in rs]
    pt = rs[0].get("prompt_tokens") or ""
    thr = ("%.0f" % st.mean([r.get("reasoning_chars", 0) for r in rs])) if ph == "qg1" else ""
    if ph in ("qg1", "agent"):
        if ph == "qg1":
            empty = sum(1 for r in rs if r.get("empty_content"))
        else:
            empty = sum(1 for r in rs if not r.get("file") or r.get("parse") is False)
        fok = "%.1f/%s" % (st.mean([r.get("fields_ok", 0) for r in rs]), rs[0].get("fields_total", 10))
    else:
        empty, fok = "-", "-"
    print("%-34s %-7s %2d %5s %9s %9.0f %10s %8s" % (m, ph, len(rs), empty, fok, st.mean(secs), pt, thr))
