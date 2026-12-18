"""gen_g1.py — G1 (Şüpheli Satırlar) telemetri CSV'sini deterministik üretir. v2 (4 Aralık).

v2 yeniden tasarım (canary verisi: flash + qwen38-256k, 3 gerçek anomaliyi de
"aynı saatte günlük tekrar = normal desen" kuralıyla kaçırdı; F5 blip'i ikisi de
yanlış ANOMALI yaptı; qwen F4 reset'ini de yanlış ANOMALI yaptı):
  - Gerçek anomaliler artık TEK SEFERLIK (v1'de günlük-tekrar eden tasarımı
    modelleri sistematik olarak yanlış yönlendirdi).
  - Günlük tekrar eden satır (F6) SAHTE — prompt'un "günlük deseni göz önüne al"
    ifadesi artık doğru yöne işaret ediyor.
  - F5: SLA üstü tek örnek (300) → SLA ALTI tek örnek (58); güçlü model red team'ı
    (claude-opus-5.5) SLA üstü blip'i "politika tercihi" (güven 55) olarak işaretledi.
  - Gold değişmedi: F1-F3 ANOMALI, F4-F6 ANOMALI_DEGIL. Prompt değişmedi.

Şema: dakika, sensor, kumulatif_sayac, deger, sla_esigi (sla_esigi=60 sabit).
2 gün × 5 dk = 576 satır (sensor-01). 6 şüpheli satır (F1-F6):
  F1 gerçek — tek seferlik sürdürülen 10× tepe (day1 14:00, 4 örnek, deger=400)
  F2 gerçek — tek seferlik sürdürülen SLA ihlali (day1 16:00, 40 dk, deger=72)
  F3 gerçek — takılı sensör (day2 09:00, 30 dk sabit deger=47.0, varyans 0)
  F4 sahte — sayaç sıfırlanması (day2 06:00, deger normal, sayaç sıfırlanır)
  F5 sahte — tek örneklik SLA altı sapma (day2 10:00, 1 örnek deger=58 < SLA)
  F6 sahte — her gün aynı saatteki normal tepe (2 gün 12:00, deger=78)
"""

import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
V2 = len(sys.argv) > 1 and sys.argv[1] == "v2"
OUT = os.path.join(HERE, "fixtures", "resmi_r1", "g1_supheli_v2" if V2 else "g1_supheli")
HIDDEN = os.path.join(HERE, "hidden")

SLA = 60
SENSOR = "sensor-01"
BLIP = 58  # F5: normal bant (35-45) üstü, SLA (60) altı


def _day_map(spec):
    """(saat, dakika, örnek_sayısı, değer) listesi → örnek indeksi -> değer."""
    day = {}
    for h, m, n, val in spec:
        i = (h * 60 + m) // 5
        for k in range(i, i + n):
            day[k] = val
    return day


def build():
    day0 = _day_map([
        (12, 0, 6, 78),    # F6 deseni (normal tepe, her gün tekrarlar)
        (14, 0, 4, 400),   # F1 tek seferlik 10× tepe
        (16, 0, 8, 72),    # F2 tek seferlik 40 dk SLA ihlali
    ])
    day1 = _day_map([
        (9, 0, 6, 47.0),   # F3 takılı sensör (birebir sabit değer)
        (12, 0, 6, 78),    # F6 deseni (her gün tekrarlar)
    ])
    reset_at = (6 * 60) // 5      # F4 sayaç sıfırlaması (day2 06:00)
    blip_at = (10 * 60) // 5      # F5 tek örnek (day2 10:00)

    rows = []
    counter = 50000
    for day_idx in (0, 1):
        date = "2026-11-28" if day_idx == 0 else "2026-11-29"
        dmap = day0 if day_idx == 0 else day1
        for i in range(288):  # 24 saat × 12 örnek (5 dk)
            hh = i // 12
            mm = (i % 12) * 5
            ts = "%s %02d:%02d" % (date, hh, mm)
            deger = dmap.get(i, None)
            if day_idx == 1 and i == reset_at:
                deger = None
            if day_idx == 1 and i == blip_at:
                deger = BLIP
            if deger is None:
                deger = 40 + (i * 7) % 11 - 5  # normal 35-45
            deger = round(float(deger), 1)
            if day_idx == 1 and i == reset_at:
                counter = 0
            # v2: F3 penceresinde sensör takılıdır — kümülatif sayaç da ilerlemez
            if not (V2 and day_idx == 1 and 108 <= i < 114):
                counter += deger
            rows.append([ts, SENSOR, round(counter, 1), deger, SLA])

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "telemetry.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["dakika", "sensor", "kumulatif_sayac", "deger", "sla_esigi"])
        w.writerows(rows)

    flags = {
        "F1": {"dakika": "2026-11-28 14:00", "not": "10× tepe"},
        "F2": {"dakika": "2026-11-28 16:00", "not": "SLA üstünde"},
        "F3": {"dakika": "2026-11-29 09:00", "not": "sabit değer"},
        "F4": {"dakika": "2026-11-29 06:00", "not": "sayaç sıfırlanması"},
        "F5": {"dakika": "2026-11-29 10:00", "not": "tek örnek"},
        "F6": {"dakika": "2026-11-29 12:00", "not": "günlük tepe"},
    }
    with open(os.path.join(OUT, "flags.json"), "w") as f:
        json.dump(flags, f, ensure_ascii=False, indent=2)

    os.makedirs(HIDDEN, exist_ok=True)
    gold = {k: ("ANOMALI" if k in ("F1", "F2", "F3") else "ANOMALI_DEGIL") for k in flags}
    with open(os.path.join(HIDDEN, "g1_gold.json"), "w") as f:
        json.dump(gold, f, ensure_ascii=False, indent=2)

    print("satır:", len(rows), "· flags:", len(flags), "· gold:", json.dumps(gold, ensure_ascii=False))


if __name__ == "__main__":
    build()
