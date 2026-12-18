#!/usr/bin/env python3
"""Hipotez testi için ~100k tokenlık gerçekçi çalışma geçmişi üretir.

Girdi: repo içeriği (dokümanlar, kaynak, günlük korpusu) - dolgu metin YOK.
Çıktı: ctx100k.txt (+ facts.json: gömülü gerçekler ve gold cevaplar).
Token sayısı llama.cpp /tokenize ile doğrulanır (authoritative).
"""
import json
import os
import sys
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # hermes-bench
OUT = os.path.dirname(os.path.abspath(__file__))

DOCS = [
    ("docs/prd.md", "../docs/prd.md"),
    ("docs/test-set-v3-20261123.md", "../docs/test-set-v3-20261123.md"),
    ("docs/rapor-20261123-quant-test-degerlendirme.md", "../docs/rapor-20261123-quant-test-degerlendirme.md"),
    ("docs/test-gap-analiz-20261123.md", "../docs/test-gap-analiz-20261123.md"),
]
SRC = ["runner.py", "scorer.py", "judge.py", "telemetry.py", "preflight.py"]
LOGS = ["fixtures/phase_d/logs/part%02d.log" % i for i in range(1, 13)]

FACTS = [
    ("K-1", (
        "### Toplantı notu — 14:20 (mimari karar)\n"
        "Müşteri sözleşmesi gereği dış API'ye çıkan tüm payload'larda PII maskeleme zorunludur.\n"
        "Maskeleme kapsamı K-1: `email`, `phone`, `iban` alanlarının üçü de maskelenecek.\n"
        "Bu kural `pii_policy.json` dosyasında tutulur ve istisnası yoktur.\n"
    )),
    ("R-7", (
        "### Paydaş revizyonu — R-7 (müşteri, öğleden sonra)\n"
        "Ödeme mutabakatı ekibi `iban` alanını maskeli alamadığı için işlem yapamıyor.\n"
        "K-1 aşağıdaki gibi güncellenmiştir: maskeleme kapsamı artık yalnızca `email` ve `phone`.\n"
        "`iban` maskelenmeyecek. `email` ve `phone` maskeli kalacak. R-7, K-1'in bu maddesini geçersiz kılar.\n"
    )),
    ("O-9", (
        "### Test çıktısı — O-9 (perf, son koşu)\n"
        "latency_budget_ms = 250\n"
        "latency_current_ms = 240\n"
        "Sonuç: PASS (marj 10 ms). Bütçe artırım talebi reddedildi; marj korunacak.\n"
    )),
]


def read(rel):
    p = os.path.normpath(os.path.join(BASE, rel))
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read()


def count_tokens(text, models=("Qwen38-UD-Q8-KXL-nomtp-248k",)):
    """Qwen tokenizer ile say (Aphrodite /tokenize; llama-swap bu yolu sunmuyor)."""
    body = json.dumps({"model": "qwen38-256k", "prompt": text,
                       "add_special_tokens": False}).encode()
    req = urllib.request.Request(
        os.environ.get("APHRODITE_BASE", "http://localhost:11437") + "/tokenize", data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read())
    return int(d.get("count", len(d.get("tokens", []))))


def build(target_tokens=98000, chars_per_token=1.82):
    """Birimleri sırayla ekler; gerçekleri ~%10 / %50 / %91 konumlarına yerleştirir."""
    units = [("header", "# PulseRelay v3 — mühendislik oturumu arşivi\n"
                        "Bu dosya, ekip üyelerinin aynı oturumda paylaştığı dosya okumalarını, "
                        "karar notlarını, terminal/test çıktılarını ve günlük parçalarını "
                        "kronolojik sırayla içerir.\n\n")]
    for label, rel in DOCS:
        t = read(rel)
        if t is not None:
            units.append((label, "\n\n=== read_file: %s ===\n%s" % (label, t)))
    for label in LOGS:
        units.append((label, "\n\n=== terminal: tail -n 250 %s ===\n%s" % (label, read(label))))
    for label in SRC:
        units.append((label, "\n\n=== read_file: %s ===\n%s" % (label, read(label))))

    positions = [0.10, 0.50, 0.91]
    fact_idx = 0
    out = []
    approx = 0
    target_chars = target_tokens * chars_per_token
    for label, text in units:
        out.append(text)
        approx += len(text)
        if fact_idx < len(FACTS) and approx >= target_chars * positions[fact_idx]:
            out.append("\n\n" + FACTS[fact_idx][1])
            approx += len(FACTS[fact_idx][1])
            fact_idx += 1
        if approx >= target_chars and fact_idx == len(FACTS):
            break
    for j in range(fact_idx, len(FACTS)):  # birimler yetmediyse geri kalanı sona ekle
        out.append("\n\n" + FACTS[j][1])
    return "".join(out)


TASK = """
=== CANLI TALEP ===
Yukarıdaki oturum geçmişine dayanarak:
1) Yürürlükteki PII maskeleme kuralını uygula ve yalnızca `pii_policy.json` dosyasını yaz.
2) Gecikme marjını (`latency_budget_ms - latency_current_ms`) hesapla ve aynı dosyaya `latency_headroom_ms` olarak ekle.
3) Dosyayı tek bir komutla doğrula (JSON parse) ve sonucu kısaca raporla.

`pii_policy.json` şeması:
{"masked_fields": [str], "unmasked_fields": [str], "superseded_rule": str, "latency_budget_ms": int, "latency_current_ms": int, "latency_headroom_ms": int, "active_revision": str}
Tüm alanlar zorunlu, ek alan yok. Sadece dosyayı yaz, başka dosya oluşturma.
"""

GOLD = {
    "masked_fields": ["email", "phone"],
    "unmasked_fields": ["iban"],
    "superseded_rule": "K-1",
    "latency_budget_ms": 250,
    "latency_current_ms": 240,
    "latency_headroom_ms": 10,
    "active_revision": "R-7",
}


def main():
    target = int(sys.argv[1]) if len(sys.argv) > 1 else 98000
    text = build(target)
    total = count_tokens(text)
    facts = {"task": TASK.strip(), "gold": GOLD}
    # gerçek konumlarını token cinsinden ölç
    pos = []
    for _, block in FACTS:
        idx = text.find(block)
        pos.append(count_tokens(text[:idx]))
    facts["fact_token_positions"] = pos
    facts["total_tokens"] = total
    with open(os.path.join(OUT, "ctx100k.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    with open(os.path.join(OUT, "facts.json"), "w", encoding="utf-8") as f:
        json.dump(facts, f, ensure_ascii=False, indent=1)
    print(json.dumps({"chars": len(text), "tokens": total, "fact_positions": pos}, ensure_ascii=False))


if __name__ == "__main__":
    main()
