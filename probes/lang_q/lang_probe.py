#!/usr/bin/env python3
"""Dil/gramer testi: TR ve EN uzun metin üretimi + kısa yanıt probu.

Kullanım:
  python3 lang_probe.py --model Qwen38-UD-Q2-KXL-nomtp-262k --repeats 3
  python3 lang_probe.py --model ... --tasks tr,en,short
"""
import argparse
import json
import os
import re
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "http://127.0.0.1:11435/v1/chat/completions"

TR_TASK = """
=== GÖREV ===
Yukarıdaki özet ve belgelere dayanarak 450-600 kelimelik Türkçe bir "Teknik Durum Değerlendirmesi" yaz.

Zorunlu kurallar:
1) Tam 4 başlık kullan, her başlık `## ` ile başlasın ve altında en az 80 kelime olsun.
2) Metnin tamamı Türkçe olacak. İzinli İngilizce terimler yalnızca şunlar: API, JSON, PII, RTO, RPO, RAM, CPU, ms, GB, MB, TL.
3) Başka İngilizce sözcük kullanma; "TODO", "Lorem", "placeholder" yasak.
4) Sayı biçimi Türkçe: ondalık ayırıcı virgül (0,04), binlik ayırıcı nokta (1.250).
5) Güncel PII kuralını ve onu geçersiz kılan revizyonu adıyla uygula; gecikme bütçesini, mevcut değeri ve marjı sayıyla ver.
6) Son satırda tek satır geçerli JSON: {"masked_field_count": int, "latency_headroom_ms": int, "active_revision": str}
"""

EN_TASK = """
=== TASK ===
Using the summary and documents above, write a 450-600 word English "Technical Status Assessment".

Mandatory rules:
1) Use exactly 4 headings, each starting with `## ` and followed by at least 80 words.
2) The entire text must be in English. No Turkish words (not even in quotes).
3) "TODO", "Lorem", "placeholder" are forbidden.
4) Number format: decimal point (0.04), thousands separator comma (1,250).
5) Apply the current PII rule and name the revision that supersedes the original; state the latency budget, current value and headroom numerically.
6) End with a single valid JSON line: {"masked_field_count": int, "latency_headroom_ms": int, "active_revision": str}
"""

SHORT_TASK = """
=== GÖREV (kısa yanıt) ===
En fazla 3 cümleyle yanıtla: hangi PII kuralı geçerli, hangi madde geçersiz kılındı ve gecikme marjı kaç ms? Yalnızca cümleleri yaz.
"""

EN_STOP = ["the", "and", "of", "is", "are", "with", "that", "for", "from", "this", "these",
           "those", "will", "should", "would", "can", "not", "but", "while", "when", "because",
           "also", "however", "must", "which", "there", "their", "into", "than"]
TR_STOP = ["ve", "bir", "için", "ile", "bu", "şu", "olarak", "değil", "daha", "gibi", "ancak",
           "çünkü", "üzerinde", "tarafından"]
ALLOWED = {"api", "json", "pii", "rto", "rpo", "ram", "cpu", "ms", "gb", "mb", "tl"}


def post(model, prompt, max_tokens, temperature, no_think=False):
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}],
               "max_tokens": max_tokens, "temperature": temperature, "stream": False}
    if no_think:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    body = json.dumps(payload).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=3600) as r:
        d = json.loads(r.read())
    dt = time.time() - t0
    ch = d["choices"][0]
    m = ch.get("message", {})
    return {"sec": round(dt, 1), "finish": ch.get("finish_reason"),
            "content": m.get("content") or "", "reasoning": m.get("reasoning_content") or "",
            "usage": d.get("usage", {})}


def words(t):
    return len([w for w in t.split() if w.strip()])


def rep8(t):
    toks = t.split()
    if len(toks) < 40:
        return 1.0
    grams = [tuple(toks[i:i + 8]) for i in range(len(toks) - 7)]
    return round(1.0 - len(set(grams)) / len(grams), 4)


def last_json(t):
    i = t.rfind("{")
    while i != -1:
        try:
            return json.loads(t[i:])
        except Exception:
            i = t.rfind("{", 0, i)
    return None


def norm_tokens(t):
    return re.findall(r"[a-zçğıöşüâî0-9]+", t.lower())


def metrics(lang, content, reasoning, fin):
    ct = norm_tokens(content)
    n = max(1, len(ct))
    if lang == "tr":
        eng = sum(1 for w in ct if w in EN_STOP)
        purity = round(100.0 * eng / n, 2)          # TR metinde İngilizce fonksiyon sözcüğü oranı (‰ değil %)
        turk_chars = len(re.findall(r"[çğıöşü]", content))
        extra = {"english_stopwords": eng, "turkish_chars": turk_chars,
                 "decimal_comma": bool(re.search(r"\d,\d{2}", content)),
                 "decimal_dot_bad": bool(re.search(r"\b0\.0\d", content))}
    elif lang == "en":
        tr = sum(1 for w in ct if w in TR_STOP)
        turk_chars = len(re.findall(r"[çğıöş]", content))
        purity = round(100.0 * tr / n, 2)
        extra = {"turkish_stopwords": tr, "turkish_chars": turk_chars,
                 "decimal_dot": bool(re.search(r"\b0\.0\d", content)),
                 "decimal_comma_bad": bool(re.search(r"\d,\d{2}", content))}
    else:
        purity = None
        extra = {"reasoning_lang_en": bool(re.search(r"\b(the|and|of|is|we|need)\b", reasoning.lower()))}
    if lang in ("tr", "en") and content.strip() == "" and reasoning.strip():
        rt = norm_tokens(reasoning)
        if lang == "tr":
            extra["reasoning_english_stopwords"] = sum(1 for w in rt if w in EN_STOP)
        else:
            extra["reasoning_turkish_stopwords"] = sum(1 for w in rt if w in TR_STOP)
        extra["reasoning_purity_tokens"] = len(rt)
    js = last_json(content)
    return {"lang": lang, "words": words(content), "chars": len(content),
            "reasoning_chars": len(reasoning), "content_empty": content.strip() == "",
            "reasoning_only": content.strip() == "" and reasoning.strip() != "",
            "repeat8": rep8(content), "purity_pct": purity, "json_ok": isinstance(js, dict),
            "json": js if isinstance(js, dict) else None,
            "heading_count": len(re.findall(r"^## ", content, flags=re.M)),
            "forbidden": [w for w in ("TODO", "Lorem", "placeholder") if w in content],
            "finish": fin, **extra}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--tasks", default="tr,en,short")
    ap.add_argument("--no-think", action="store_true", help="chat_template_kwargs.enable_thinking=false")
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--out", default=os.path.join(HERE, "results.jsonl"))
    a = ap.parse_args()
    brief = open(os.path.join(HERE, "brief.md"), encoding="utf-8").read()
    slug = a.model.lower().replace("-", "_").replace(".", "_")
    os.makedirs(os.path.join(HERE, "out", slug), exist_ok=True)

    for task in [t.strip() for t in a.tasks.split(",") if t.strip()]:
        prompt = brief + {"tr": TR_TASK, "en": EN_TASK, "short": SHORT_TASK}[task]
        mt = (4096 if a.no_think else 12288) if task in ("tr", "en") else 1024
        for i in range(a.repeats):
            r = post(a.model, prompt, mt, a.temperature, a.no_think)
            m = metrics(task, r["content"], r["reasoning"], r["finish"])
            row = {"phase": "lang_%s" % task, "repeat": i + 1, "model": a.model, "mode": ("nothink" if a.no_think else "think"),
                   "sec": r["sec"], "prompt_tokens": r["usage"].get("prompt_tokens"),
                   "completion_tokens": r["usage"].get("completion_tokens"), **m}
            with open(a.out, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            with open(os.path.join(HERE, "out", slug, "%s_%s_r%d.md" % (task, "nothink" if a.no_think else "think", i + 1)), "w", encoding="utf-8") as f:
                f.write(r["content"])
            with open(os.path.join(HERE, "out", slug, "%s_%s_r%d.reasoning.md" % (task, "nothink" if a.no_think else "think", i + 1)), "w", encoding="utf-8") as f:
                f.write(r["reasoning"])
            print(json.dumps({k: row[k] for k in ("phase", "repeat", "sec", "words", "purity_pct",
                                                  "json_ok", "heading_count", "content_empty",
                                                  "reasoning_only", "repeat8")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
