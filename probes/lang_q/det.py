#!/usr/bin/env python3
"""Deterministik dil metrikleri (dosyalardan): uzunluk, dil karışması, biçim, tekrar."""
import glob
import json
import os
import re
import statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
TR_STOP = ["ve", "bir", "için", "ile", "bu", "şu", "olarak", "değil", "daha", "gibi", "ancak", "çünkü", "üzerinde"]
EN_STOP = ["the", "and", "of", "is", "are", "with", "that", "for", "from", "this", "these", "those",
           "will", "should", "would", "can", "but", "while", "when", "because", "also", "however"]


def toks(t):
    return re.findall(r"[a-zçğıöşüâî0-9]+", t.lower())


rows = {}
for f in sorted(glob.glob(os.path.join(HERE, "out", "*", "*_nothink_r*.md"))):
    if f.endswith(".reasoning.md"):
        continue
    model = f.split("/")[-2]
    lang = "tr" if "/tr_" in f else "en"
    t = open(f, encoding="utf-8").read()
    w = len(t.split())
    tk = toks(t)
    n = max(1, len(tk))
    grams = [tuple(t.split()[i:i + 8]) for i in range(max(0, len(t.split()) - 7))]
    rows.setdefault((model, lang), []).append({
        "words": w,
        "len_ok": 450 <= w <= 600,
        "heads": len(re.findall(r"^## ", t, flags=re.M)),
        "json": bool(re.search(r'\{"masked_field_count"', t)),
        "foreign": round(100 * sum(1 for x in tk if x in (EN_STOP if lang == "tr" else TR_STOP)) / n, 2),
        "turk_char": len(re.findall(r"[çğıöş]", t)) if lang == "en" else None,
        "rep8": round(1 - len(set(grams)) / len(grams), 3) if grams else 0,
        "dec_comma": bool(re.search(r"\d,\d", t)),
        "dec_dot": bool(re.search(r"\b\d\.\d", t)),
    })

print("%-6s %-3s %2s %14s %8s %7s %6s %8s %9s" % ("model", "dil", "n", "kelime", "aralık", "başlık", "json", "yabancı%", "8gram"))
print("-" * 78)
for (m, lang), rs in sorted(rows.items()):
    w = [r["words"] for r in rs]
    print("%-6s %-3s %2d %6.0f (%d-%d) %8d %7.1f %6d %8.2f %9.3f" % (
        m.replace("-","_").split("_")[2].upper(), lang, len(rs), st.mean(w), min(w), max(w),
        sum(r["len_ok"] for r in rs), st.mean([r["heads"] for r in rs]),
        sum(r["json"] for r in rs), st.mean([r["foreign"] for r in rs]), max(r["rep8"] for r in rs)))
print()
print("sayı biçimi: TR metinlerde ondalık virgül / EN metinlerde ondalık nokta")
for (m, lang), rs in sorted(rows.items()):
    print("  %-6s %-3s virgül=%d nokta=%d" % (m.replace("-","_").split("_")[2].upper(), lang,
                                                sum(r["dec_comma"] for r in rs), sum(r["dec_dot"] for r in rs)))
print()
gj = os.path.join(HERE, "grammar_judge_clean.jsonl")
if not os.path.exists(gj):
    gj = os.path.join(HERE, "grammar_judge.jsonl")
if os.path.exists(gj):
    per = {}
    for l in open(gj, encoding="utf-8"):
        r = json.loads(l)
        lang = "tr" if r["phase"].endswith("tr") else "en"
        per.setdefault((r["model"], lang), []).append(r)
    print("hakem (deepseek-v4-pro) dilbilgisi hataları — doğrulanmış alıntı sayısı")
    print("%-6s %-3s %4s %10s %14s" % ("model", "dil", "n", "hata/500k", "doğrulanmış"))
    for (m, lang), rs in sorted(per.items()):
        rate = [500.0 * (r.get("errors_verified") or 0) / max(1, r.get("words") or 1) for r in rs]
        print("%-6s %-3s %4d %10.1f %14s" % (m.replace("-","_").split("_")[2].upper(), lang, len(rs), st.mean(rate),
                                             "/".join(str(r.get("errors_verified")) for r in rs)))
