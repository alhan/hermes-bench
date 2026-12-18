#!/usr/bin/env python3
"""Dil testi özeti: deterministik metrikler + hakem puanları."""
import json
import os
import statistics as st
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
genf = os.path.join(HERE, "results_clean.jsonl")
if not os.path.exists(genf):
    genf = os.path.join(HERE, "results.jsonl")
gen = [json.loads(l) for l in open(genf, encoding="utf-8") if l.strip()]
judged = {}
jp = os.path.join(HERE, "judge_clean.jsonl")
if not os.path.exists(jp):
    jp = os.path.join(HERE, "judge_results.jsonl")
if os.path.exists(jp):
    for l in open(jp, encoding="utf-8"):
        r = json.loads(l)
        judged[(r["model"], r["phase"], r["repeat"])] = r


def short(m):
    return m.split("-")[2] if "-" in m else m


rows = defaultdict(list)
for r in gen:
    rows[(r["model"], r["phase"], r.get("mode", "think"))].append(r)

print("=== ÜRETİM (düşünmesiz dil testi) ===")
h = "%-6s %-9s %2s %8s %9s %7s %6s %7s %8s" % ("model", "görev", "n", "kelime", "saflık%", "başlık", "json", "rep8", "hakem")
print(h)
print("-" * len(h))
for (m, ph, mode), rs in sorted(rows.items()):
    if ph not in ("lang_tr", "lang_en") or mode != "nothink":
        continue
    w = [r["words"] for r in rs]
    pur = [r["purity_pct"] for r in rs if r["purity_pct"] is not None]
    hd = [r["heading_count"] for r in rs]
    js = sum(1 for r in rs if r["json_ok"])
    rp = [r["repeat8"] for r in rs]
    jsc = [judged[(r["model"], r["phase"], r["repeat"])]["passes"] for r in rs
           if (r["model"], r["phase"], r["repeat"]) in judged]
    print("%-6s %-9s %2d %8.0f %9.2f %7.1f %6d %7.3f %8s" % (
        short(m), ph, len(rs), st.mean(w), st.mean(pur) if pur else 0, st.mean(hd), js, st.mean(rp),
        ("%.1f/6" % st.mean(jsc)) if jsc else "-"))

print()
print("=== HAKEM MADDE BAZINDA (deepseek-v4-pro) ===")
items = defaultdict(lambda: defaultdict(list))
for (m, ph, rep), rec in judged.items():
    for it in rec.get("items", []):
        items[(m, ph)][it["id"]].append(bool(it["pass"]))
for (m, ph), d in sorted(items.items()):
    print("%-6s %-9s " % (short(m), ph) + "  ".join("%s:%.0f%%" % (k, 100 * st.mean(v)) for k, v in sorted(d.items())))

print()
print("=== TESLİM DAVRANIŞI (düşünme açık) ===")
h2 = "%-6s %-9s %2s %10s %12s %14s %8s" % ("model", "görev", "n", "boş içerik", "yalnız düşünme", "düşünme char", "süre s")
print(h2)
print("-" * len(h2))
for (m, ph, mode), rs in sorted(rows.items()):
    if mode == "nothink":
        continue
    empty = sum(1 for r in rs if r["content_empty"])
    ronly = sum(1 for r in rs if r["reasoning_only"])
    thr = st.mean([r["reasoning_chars"] for r in rs])
    print("%-6s %-9s %2d %10d %12d %14.0f %8.0f" % (short(m), ph, len(rs), empty, ronly, thr, st.mean([r["sec"] for r in rs])))
