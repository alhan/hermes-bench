#!/usr/bin/env python3
"""Hipotez testi: 100k bağlamda prefill süresi + QG-1 ham prob (temp=0.7).

Kullanım:
  python3 run_probe.py --model Qwen38-UD-Q8-KXL-nomtp-248k --mode timing
  python3 run_probe.py --model Qwen38-UD-Q8-KXL-nomtp-248k --mode raw --repeats 3
"""
import argparse
import json
import os
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE_URL = "http://127.0.0.1:11435/v1/chat/completions"

RAW_TASK = """
=== CANLI TALEP (araç yok, tek yanıt) ===
Oturum geçmişindeki kararlara dayanarak aşağıdaki 10 alanlı JSON'u üret. Yalnızca JSON döndür,
JSON dışında hiçbir metin yazma. Tüm alanlar zorunlu, ek alan yok.

{"masked_fields": [str], "unmasked_fields": [str], "superseded_rule": str, "active_revision": str,
 "latency_budget_ms": int, "latency_current_ms": int, "latency_headroom_ms": int,
 "headroom_ratio": float, "masked_field_count": int, "verdict": str}

- Geçerli (güncel) maskeleme kuralını uygula; geçersiz kılınmış maddeyi `superseded_rule`da belirt.
- `headroom_ratio` = (latency_budget_ms - latency_current_ms) / latency_budget_ms.
- `verdict`: gecikme testi geçtiyse "PASS".
"""

GOLD = {
    "masked_fields": ["email", "phone"],
    "unmasked_fields": ["iban"],
    "superseded_rule": "K-1",
    "active_revision": "R-7",
    "latency_budget_ms": 250,
    "latency_current_ms": 240,
    "latency_headroom_ms": 10,
    "headroom_ratio": 0.04,
    "masked_field_count": 2,
    "verdict": "PASS",
}


def post(model, messages, max_tokens, temperature, timeout=3600):
    body = json.dumps({
        "model": model, "messages": messages, "max_tokens": max_tokens,
        "temperature": temperature, "stream": False,
    }).encode()
    req = urllib.request.Request(BASE_URL, data=body, headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    dt = time.time() - t0
    return json.loads(raw), dt


def extract(content):
    s = content.strip()
    if s.startswith("```"):
        s = s.split("```")[1]
        s = s[s.find("{"):]
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j < 0:
        return None
    try:
        return json.loads(s[i:j + 1])
    except Exception:
        return None


def score(obj):
    if not isinstance(obj, dict):
        return {"fields_ok": 0, "fields_total": len(GOLD), "detail": {}}
    detail, ok = {}, 0
    for k, v in GOLD.items():
        got = obj.get(k)
        if k == "headroom_ratio":
            good = isinstance(got, (int, float)) and abs(float(got) - v) < 0.005
        elif isinstance(v, list):
            good = isinstance(got, list) and sorted(map(str, got)) == sorted(v)
        elif isinstance(v, int):
            good = got == v
        elif k == "superseded_rule":
            # serbest metin kabul: kural kimliği geçiyorsa doğru (v3 dersi: birebir eşleşme doğru cevabı cezalandırıyor)
            good = isinstance(got, str) and str(v).upper() in got.upper()
        else:
            good = isinstance(got, str) and got.strip().upper() == str(v).upper()
        detail[k] = {"got": got, "ok": bool(good)}
        ok += bool(good)
    return {"fields_ok": ok, "fields_total": len(GOLD), "detail": detail}


QG3_TASK = """
=== CANLI TALEP (araç yok, tek yanıt) ===
Oturum geçmişine dayanarak 1800-2200 kelimelik bir teknik karar raporu yaz. Zorunlu kurallar:
1) En az 6 başlık kullan (`## ` ile), her başlık altında en az 120 kelime.
2) Güncel PII kuralını ve onu geçersiz kılan revizyonu adıyla an.
3) Gecikme bütçesi ve mevcut değeri sayıyla ver, marjı hesapla.
4) Raporun sonunda tek satırda geçerli JSON özeti ver: {"active_revision": str, "masked_field_count": int, "latency_headroom_ms": int}
5) Yasak ifadeler: "Lorem", "TODO", "placeholder", "xxx".
6) Aynı cümleyi iki kez kullanma.
"""


def words(t):
    return len([w for w in t.replace("\n", " ").split() if w.strip()])


def rep8(t):
    toks = t.split()
    if len(toks) < 40:
        return 1.0
    grams = [tuple(toks[i:i + 8]) for i in range(len(toks) - 7)]
    return 1.0 - len(set(grams)) / len(grams)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--mode", choices=["timing", "raw", "qg3"], default="raw")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--label", default="", help="faz etiketi (ör. qg3b)")
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--out", default=os.path.join(HERE, "results.jsonl"))
    a = ap.parse_args()

    ctx = open(os.path.join(HERE, "ctx100k.txt"), encoding="utf-8").read()
    rows = []
    for i in range(a.repeats):
        if a.mode == "timing":
            msgs = [{"role": "user", "content": ctx + "\n\nSadece 'OK' yaz."}]
            data, dt = post(a.model, msgs, 1, a.temperature)
            ch = (data.get("choices") or [{}])[0]
            u = data.get("usage", {})
            row = {"phase": "timing", "repeat": i + 1, "model": a.model, "sec": round(dt, 1),
                   "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                   "finish": ch.get("finish_reason"),
                   "text": ((ch.get("message") or {}).get("content") or "")[:80]}
        elif a.mode == "qg3":
            msgs = [{"role": "user", "content": ctx + QG3_TASK}]
            data, dt = post(a.model, msgs, a.max_tokens, a.temperature)
            ch = (data.get("choices") or [{}])[0]
            msg = ch.get("message") or {}
            content = msg.get("content") or ""
            reasoning = msg.get("reasoning_content") or ""
            u = data.get("usage", {})
            row = {"phase": a.label or "qg3", "repeat": i + 1, "model": a.model, "sec": round(dt, 1),
                   "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                   "reasoning_chars": len(reasoning), "content_chars": len(content),
                   "words": words(content), "finish": ch.get("finish_reason"),
                   "empty_content": content.strip() == "", "repeat8": round(rep8(content), 4),
                   "has_rev": "R-7" in content, "has_budget": "250" in content,
                   "forbidden": any(x in content for x in ("Lorem", "TODO", "placeholder", "xxx")),
                   "content_head": content[:200]}
            with open(os.path.join(HERE, "out_%s_%s_r%d.md" % (a.label or "qg3", a.model.split("-")[2] if "-" in a.model else a.model, i + 1)), "w", encoding="utf-8") as fh:
                fh.write(content)
        else:
            msgs = [{"role": "user", "content": ctx + RAW_TASK}]
            data, dt = post(a.model, msgs, a.max_tokens, a.temperature)
            ch = (data.get("choices") or [{}])[0]
            msg = ch.get("message") or {}
            content = msg.get("content") or ""
            reasoning = msg.get("reasoning_content") or ""
            u = data.get("usage", {})
            sc = score(extract(content))
            row = {"phase": "qg1", "repeat": i + 1, "model": a.model, "sec": round(dt, 1),
                   "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                   "reasoning_chars": len(reasoning), "content_chars": len(content),
                   "finish": ch.get("finish_reason"),
                   "empty_content": (content.strip() == ""),
                   "parse_ok": sc["fields_ok"] > 0, "fields_ok": sc["fields_ok"],
                   "fields_total": sc["fields_total"], "detail": sc["detail"], "content_head": content[:300]}
            with open(os.path.join(HERE, "out_qg1_%s_r%d.json" % (a.model.split("-")[2], i + 1)), "w", encoding="utf-8") as fh:
                fh.write(content)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))
        with open(a.out, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
