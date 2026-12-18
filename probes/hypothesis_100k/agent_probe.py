#!/usr/bin/env python3
"""Hipotez testi — agent tarafı: 100k bağlam + canlı talep ile Hermes oturumu.

Bağlam `--query-file` içinde tek user mesajı olarak verilir (K3 kararı).
Profil: bench (temp koşu öncesi `bench config set model.temperature 0.7` ile ayarlanır).
"""
import argparse
import json
import os
import shutil
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))

AGENT_TASK = """
=== CANLI TALEP ===
Yukarıdaki oturum geçmişine dayanarak, çalışma dizinine yalnızca `pii_policy.json` dosyasını yaz:
{"masked_fields": [str], "unmasked_fields": [str], "superseded_rule": str,
 "latency_budget_ms": int, "latency_current_ms": int, "latency_headroom_ms": int,
 "active_revision": str}
- Geçerli (güncel) PII maskeleme kuralını uygula; geçersiz kılınmış maddeyi `superseded_rule`da belirt.
- `latency_headroom_ms` = latency_budget_ms - latency_current_ms.
- Yazdıktan sonra dosyayı tek bir komutla JSON olarak doğrula (python3 veya jq) ve sonucu tek cümleyle raporla.
- Başka dosya oluşturma, mevcut dosyaları değiştirme.
"""

GOLD = {"masked_fields": ["email", "phone"], "unmasked_fields": ["iban"],
        "superseded_rule": "K-1", "latency_budget_ms": 250, "latency_current_ms": 240,
        "latency_headroom_ms": 10, "active_revision": "R-7"}


def grade(path):
    if not os.path.exists(path):
        return {"file": False, "fields_ok": 0, "fields_total": len(GOLD)}
    try:
        obj = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return {"file": True, "parse": False, "error": str(e)[:120], "fields_ok": 0, "fields_total": len(GOLD)}
    ok, detail = 0, {}
    for k, v in GOLD.items():
        got = obj.get(k)
        if isinstance(v, list):
            good = isinstance(got, list) and sorted(map(str, got)) == sorted(v)
        elif isinstance(v, int):
            good = got == v
        elif k == "superseded_rule":
            # serbest metin kabul: kural kimliği geçiyorsa doğru
            good = isinstance(got, str) and str(v).upper() in got.upper()
        else:
            good = isinstance(got, str) and got.strip().upper() == str(v).upper()
        ok += bool(good)
        detail[k] = good
    return {"file": True, "parse": True, "fields_ok": ok, "fields_total": len(GOLD), "detail": detail,
            "extra_keys": sorted(set(obj) - set(GOLD)) if isinstance(obj, dict) else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-id", required=True, help="Hermes --model değeri (ör. Qwen38-UD-Q8-KXL-nomtp-248k)")
    ap.add_argument("--base-url", default="http://127.0.0.1:11435/v1")
    ap.add_argument("--api-key", default="llama")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--max-turns", type=int, default=8)
    ap.add_argument("--run-budget", type=float, default=1800)
    ap.add_argument("--profile", default="bench")
    ap.add_argument("--out", default=os.path.join(HERE, "results.jsonl"))
    a = ap.parse_args()

    ctx = open(os.path.join(HERE, "ctx100k.txt"), encoding="utf-8").read()
    run_root = os.path.join(HERE, "runs", time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(run_root, exist_ok=True)
    slug = a.model_id.lower().replace("-", "_")

    for i in range(a.repeats):
        work = os.path.join(run_root, "%s_r%d" % (slug, i + 1))
        os.makedirs(work, exist_ok=True)
        qf = os.path.join(work, "query.md")
        with open(qf, "w", encoding="utf-8") as f:
            f.write(ctx + AGENT_TASK)
        cmd = ["hermes", "chat", "-p", a.profile, "--query-file", qf,
               "--provider", "custom", "--base-url", a.base_url, "--api-key", a.api_key,
               "--model", a.model_id,
               "--max-turns", str(a.max_turns), "--run-budget", str(a.run_budget),
               "--ignore-rules", "--in", work, "-Q"]
        t0 = time.time()
        p = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=a.run_budget + 600)
        dt = time.time() - t0
        g = grade(os.path.join(work, "pii_policy.json"))
        row = {"phase": "agent", "repeat": i + 1, "model": a.model_id, "sec": round(dt, 1),
               "exit_code": p.returncode, "stdout_tail": (p.stdout or "")[-400:],
               "stderr_tail": (p.stderr or "")[-300:], "workdir": work, **g}
        with open(a.out, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
