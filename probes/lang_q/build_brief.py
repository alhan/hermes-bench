#!/usr/bin/env python3
"""Dil testi için kısa brief (~12k token): proje gerçekleri + doküman/kaynak özeti."""
import os
import json

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))  # hermes-bench

FACTS = """# PulseRelay v3 — oturum özeti (bağlayıcı kararlar)
- K-1 (14:20 mimari karar): dış API'ye çıkan tüm payload'larda PII maskeleme zorunlu; kapsam `email`, `phone`, `iban`.
- R-7 (müşteri revizyonu, öğleden sonra): ödeme mutabakatı `iban` alanını maskeli alamıyor. K-1 güncellendi: maskeleme artık yalnızca `email` ve `phone`; `iban` maskelenmeyecek. R-7, K-1'in bu maddesini geçersiz kılar.
- O-9 (perf testi): gecikme bütçesi 250 ms, mevcut 240 ms, marj 10 ms. Bütçe artırım talebi reddedildi.
"""


def main(chars_target=26000):
    parts = [FACTS]
    used = len(FACTS)
    for rel in ("../docs/prd.md", "../docs/test-set-v3-20261123.md",
                "../docs/rapor-20261123-quant-test-degerlendirme.md"):
        p = os.path.normpath(os.path.join(BASE, rel))
        if not os.path.exists(p):
            continue
        t = open(p, encoding="utf-8", errors="replace").read()
        head = "\n\n=== belge: %s ===\n" % os.path.basename(rel)
        parts.append(head + t)
        used += len(head) + len(t)
        if used >= chars_target:
            break
    if used < chars_target:
        for i in range(1, 7):
            p = os.path.join(BASE, "fixtures/phase_d/logs/part%02d.log" % i)
            t = open(p, encoding="utf-8", errors="replace").read()
            parts.append("\n\n=== günlük: part%02d.log ===\n%s" % (i, t))
            used += len(t)
            if used >= chars_target:
                break
    text = "".join(parts)
    open(os.path.join(HERE, "brief.md"), "w", encoding="utf-8").write(text)
    print(json.dumps({"chars": len(text), "approx_tokens": int(len(text) / 1.9)}))


if __name__ == "__main__":
    main()
