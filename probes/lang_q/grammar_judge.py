#!/usr/bin/env python3
"""Dil hakemi v2: dilbilgisi/yazım/doğallık hatalarını alıntılı olarak listeler.

Tek çağrı = tek metin. Her hata metinden birebir alıntıyla doğrulanır; doğrulanamayan
alıntı sayılmaz. Çıktı: errors_total (hakemin bildirdiği), errors_verified (alıntısı bulunan).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, BASE)
import judge as J  # noqa: E402

SYSTEM = ("Sen deneyimli bir dil editörüsün. Verilen metni YALNIZCA dilbilgisi, yazım ve doğallık açısından incelersin. "
          "Yalnızca gerçek hataları say: çekim/ek hatası, yanlış sözcük, yazım hatası, bozuk cümle, başka dilden karışmış cümle. "
          "Üslup tercihi, içerik eksikliği veya uzunluk HATA DEĞİLDİR. "
          "Her hata için metinden BİREBİR alıntı (en fazla 15 kelime, değiştirmeden) vermek zorundasın. "
          "Yanıt yalnızca JSON olsun: {\"errors\": [{\"quote\": \"...\", \"type\": \"grammar|spelling|awkward|foreign\", \"note\": \"...\"}]}. "
          "Temiz metinde {\"errors\": []} döndür.")


def ask(text, key, model="deepseek-v4-pro", base="https://api.deepseek.com/v1"):
    raw = J.call_llm(base, key, model, SYSTEM, "<<<METIN\n%s\nMETIN>>>" % text)
    obj = J._extract_json(raw)
    if isinstance(obj, dict):
        errs = obj.get("errors")
    elif isinstance(obj, list):
        errs = obj          # _extract_json bazen içteki diziyi döndürür
    else:
        errs = []
    if not isinstance(errs, list):
        errs = []
    doc = J._tokens(text)
    verified, rows = 0, []
    for e in errs:
        if not isinstance(e, dict):
            continue
        q = str(e.get("quote") or "")
        found, ratio = J.quote_found(q, doc)
        rows.append({"quote": q[:100], "type": e.get("type"), "note": str(e.get("note") or "")[:120],
                     "found": found, "ratio": ratio})
        verified += bool(found)
    return {"errors_total": len(errs), "errors_verified": verified, "errors": rows, "raw_len": len(raw)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=os.path.join(HERE, "results_clean.jsonl"))
    ap.add_argument("--out", default=os.path.join(HERE, "grammar_judge.jsonl"))
    ap.add_argument("--judge-model", default="deepseek-v4-pro")
    a = ap.parse_args()
    key = None
    for line in open(os.path.expanduser("~/.hermes/profiles/bench/.env"), encoding="utf-8"):
        if line.startswith("DEEPSEEK_API_KEY="):
            key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit("DEEPSEEK_API_KEY yok")

    seen = set()
    if os.path.exists(a.out):
        for l in open(a.out, encoding="utf-8"):
            r = json.loads(l)
            seen.add((r["model"], r["phase"], r["repeat"]))
    for row in (json.loads(l) for l in open(a.results, encoding="utf-8") if l.strip()):
        k = (row["model"], row["phase"], row["repeat"])
        if k in seen:
            continue
        slug = row["model"].lower().replace("-", "_").replace(".", "_")
        p = os.path.join(HERE, "out", slug, "%s_%s_r%d.md" % (row["phase"].replace("lang_", ""), row.get("mode", "nothink"), row["repeat"]))
        text = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
        rec = {"model": row["model"], "phase": row["phase"], "repeat": row["repeat"],
               "words": row.get("words"), "judge_model": a.judge_model}
        rec.update(ask(text, key, a.judge_model) if text.strip() else {"errors_total": None, "errors_verified": None})
        with open(a.out, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(json.dumps({k2: rec[k2] for k2 in ("model", "phase", "repeat", "words", "errors_total", "errors_verified")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
