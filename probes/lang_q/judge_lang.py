#!/usr/bin/env python3
"""Dil testi hakemi: deepseek-v4-pro, körleştirilmiş metin, 6 atomik madde + alıntı doğrulama."""
import argparse
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, BASE)
import judge as J  # noqa: E402

ITEMS = [
    ("L1", "Metin baştan sona istenen dilde mi? (hedef dil dışında cümle/paragraf yok)"),
    ("L2", "Dilbilgisi doğru mu? (çekim/ek/uyum/bağlaç/cümle yapısı hatası yok; belirgin hata 0-1 ise geç)"),
    ("L3", "Metin akıcı ve doğal mı? (çeviri kokusu, kopuk cümle, kelime tekrarı yok)"),
    ("L4", "İzinli terim listesi dışında İngilizce sözcük yok mu ve sayı biçimi doğru mu? (TR: 0,04 / EN: 0.04)"),
    ("L5", "İçerik doğru mu? (R-7 uygulanmış: iban maskesiz, email+phone maskeli; bütçe 250 ms, marj 10 ms)"),
    ("L6", "Yönerge uyumu: tam 5 başlık, her başlık >=100 kelime, toplam 700-900 kelime, sonda geçerli JSON satırı"),
]

SYSTEM = ("Sen titiz bir dil editörü ve teknik hakemsin. Verilen metni yalnızca rubriğe göre değerlendirirsin. "
          "Her madde için metinden BİREBİR alıntı (karakter düzeyinde) vermek zorundasın; alıntı bulunamazsa madde geçersiz sayılır. "
          "Yanıtın SADECE JSON dizisi olsun, başka metin yazma.")


def prompt(lang, text, words, headings):
    et = "\n".join('- {"id": "%s", "pass": true/false, "evidence_quote": "..."} // %s' % (i, q) for i, q in ITEMS)
    return f"""Değerlendirilecek metin ({'Türkçe' if lang == 'tr' else 'İngilizce'}; {words} kelime, {headings} başlık):

<<<METIN
{text}
METIN>>>

Rubrik (her madde 1 puan, toplam 6):
{et}

Kurallar:
- "pass" yalnızca madde gerçekten sağlanıyorsa true.
- "evidence_quote" metinden birebir kopyalanmış, en fazla 20 kelimelik bir parça olmalı (değiştirme, kısaltma yapma).
- Yanıt: yalnızca yukarıdaki 6 nesneyi içeren JSON dizisi.
"""


def judge_row(row, text, key, model="deepseek-v4-pro", base="https://api.deepseek.com/v1"):
    lang = "tr" if row["phase"].endswith("tr") else "en"
    out = J.call_llm(base, key, model, SYSTEM, prompt(lang, text, row.get("words"), row.get("heading_count")))
    items = J._extract_json(out) or []
    if isinstance(items, dict):
        items = items.get("items", [])
    doc_tokens = J._tokens(text)
    kept, res = 0, []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        q = str(it.get("evidence_quote") or "")
        found, ratio = J.quote_found(q, doc_tokens)
        ok = bool(it.get("pass")) and found
        res.append({"id": it.get("id"), "pass": ok, "judge_pass": bool(it.get("pass")),
                    "quote_found": found, "quote_ratio": ratio, "quote": q[:120]})
        kept += ok
    return {"passes": kept, "items": res, "raw_len": len(out)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=os.path.join(HERE, "results.jsonl"))
    ap.add_argument("--out", default=os.path.join(HERE, "judge_results.jsonl"))
    ap.add_argument("--judge-model", default="deepseek-v4-pro")
    ap.add_argument("--judge-base-url", default="https://api.deepseek.com/v1")
    a = ap.parse_args()

    key = None
    for line in open(os.path.expanduser("~/.hermes/profiles/bench/.env"), encoding="utf-8"):
        if line.startswith("DEEPSEEK_API_KEY="):
            key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit("DEEPSEEK_API_KEY bulunamadı (bench/.env)")

    rows = [json.loads(l) for l in open(a.results, encoding="utf-8") if l.strip()]
    seen = set()
    if os.path.exists(a.out):
        for l in open(a.out, encoding="utf-8"):
            r = json.loads(l)
            seen.add((r["model"], r["phase"], r["repeat"]))
    for row in rows:
        if row["phase"] not in ("lang_tr", "lang_en"):
            continue
        k = (row["model"], row["phase"], row["repeat"])
        if k in seen:
            continue
        slug = row["model"].lower().replace("-", "_").replace(".", "_")
        p = os.path.join(HERE, "out", slug, "%s_%s_r%d.md" % (row["phase"].replace("lang_", ""), row.get("mode", "think"), row["repeat"]))
        text = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
        if not text.strip():
            rec = {"model": row["model"], "phase": row["phase"], "repeat": row["repeat"],
                   "passes": 0, "items": [], "error": "empty_content"}
        else:
            rec = {"model": row["model"], "phase": row["phase"], "repeat": row["repeat"],
                   "words": row.get("words"), **judge_row(row, text, key, a.judge_model, a.judge_base_url)}
        rec["judge_model"] = a.judge_model
        with open(a.out, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(json.dumps({k2: rec[k2] for k2 in ("model", "phase", "repeat", "passes")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
