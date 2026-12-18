"""gen_g1b.py — G1B (Şüpheli Satırlar v1.3: iki sensör) fixture üreticisi.

Neden ikinci örnek: v1.2 canary'sinde sıralamanın tamamı tek göreve (G1) bağlıydı;
tek görev = tek şans. G1B aynı puanlama şeklini (verdict + birebir alıntı) korur,
ama veriyi iki sensöre yayar ve farklı anomali sınıfları kullanır:

  F1 gerçek  — sürdürülen 5× tepe (sensor-07, day1 14:00, 30 dk, deger=210)
  F2 gerçek  — sayaç donması: deger normal bantta, kümülatif_sayac 5 örnek boyunca
               artmıyor (sensor-08, day2 09:00) → yalnız sayaç farkına bakan yakalar
  F3 gerçek  — sürdürülen SLA ihlali (sensor-07, day2 16:00, 30 dk, deger=95)
  F4 sahte   — iki sensörde AYNI dakikada tek örnek sapma (58) → tek örnek, sahte
  F5 sahte   — bakım kaydında açıklanmış kalibrasyon penceresi (sensor-08 0.0)
  F6 sahte   — her iki gün 12:00 tekrar eden normal tepe (78)

Gold: F1-F3 ANOMALI, F4-F6 ANOMALI_DEGIL.
"""

import csv
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "fixtures", "resmi_r1", "g1b_iki_sensor")
HIDDEN = os.path.join(HERE, "hidden")

SLA = 60
S07, S08 = "sensor-07", "sensor-08"
DATES = ("2026-12-01", "2026-12-02")


def _normal(i, sensor):
    if sensor == S07:
        return 40 + (i * 7) % 11 - 5      # 35..45
    return 40 + (i * 5) % 9 - 4          # 36..44


def build():
    f1 = range(168, 174)      # day1 14:00, 6 örnek
    f3 = range(192, 198)      # day2 16:00, 6 örnek
    f6 = range(144, 150)      # her iki gün 12:00, 6 örnek
    f2 = range(108, 113)      # day2 09:00, 5 örnek
    f4 = 120                  # day2 10:00, tek örnek
    f5 = range(36, 48)        # day2 03:00-03:55, 12 örnek

    rows = []
    counter = {S07: 90000.0, S08: 120000.0}
    frozen = {S07: None, S08: None}
    for day_idx in (0, 1):
        for i in range(288):
            hh, mm = i // 12, (i % 12) * 5
            ts = "%s %02d:%02d" % (DATES[day_idx], hh, mm)
            for sensor in (S07, S08):
                deger = float(_normal(i, sensor))
                if sensor == S07 and day_idx == 0 and i in f1:
                    deger = 210.0
                if sensor == S07 and day_idx == 0 and i in f6:
                    deger = 78.0
                if sensor == S07 and day_idx == 1 and i in f3:
                    deger = 95.0
                if sensor == S07 and day_idx == 1 and i in f6:
                    deger = 78.0
                if day_idx == 1 and i == f4:
                    deger = 58.0
                if sensor == S08 and day_idx == 1 and i in f5:
                    deger = 0.0
                deger = round(deger, 1)

                if sensor == S08 and day_idx == 1 and i in f2:
                    if frozen[sensor] is None:
                        frozen[sensor] = counter[sensor]
                    counter[sensor] = frozen[sensor]      # donmuş sayaç
                else:
                    if frozen[sensor] is not None:
                        frozen[sensor] = None
                    counter[sensor] = round(counter[sensor] + deger, 1)
                rows.append([ts, sensor, counter[sensor], deger, SLA])

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "telemetry.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["dakika", "sensor", "kumulatif_sayac", "deger", "sla_esigi"])
        w.writerows(rows)

    flags = {
        "F1": {"dakika": "2026-12-01 14:00", "sensor": S07, "not": "sürdürülen 5× tepe"},
        "F2": {"dakika": "2026-12-02 09:00", "sensor": S08, "not": "deger normal, sayaç ilerlemiyor"},
        "F3": {"dakika": "2026-12-02 16:00", "sensor": S07, "not": "SLA üstünde sürüyor"},
        "F4": {"dakika": "2026-12-02 10:00", "sensor": "%s, %s" % (S07, S08), "not": "iki sensörde tek örnek sapma"},
        "F5": {"dakika": "2026-12-02 03:00", "sensor": S08, "not": "deger 0.0"},
        "F6": {"dakika": "2026-12-02 12:00", "sensor": S07, "not": "günlük tepe"},
    }
    with open(os.path.join(OUT, "flags.json"), "w") as f:
        json.dump(flags, f, ensure_ascii=False, indent=2)

    os.makedirs(os.path.join(OUT, "ops"), exist_ok=True)
    with open(os.path.join(OUT, "ops", "bakim-kaydi.log"), "w") as f:
        f.write("2026-11-30 21:40 WO-5120 sensor-07: gunluk veri aktarimi kontrol edildi, sorun yok.\n")
        f.write("2026-12-01 02:30 WO-5126 sensor-08: kalibrasyon oncesi referans olcumu alindi.\n")
        f.write("2026-12-02 02:55 WO-5126 sensor-08: planli kalibrasyon basladi (03:00-04:00).\n")
        f.write("2026-12-02 04:05 WO-5126 sensor-08: kalibrasyon tamamlandi; pencere boyunca deger 0.0 yazar, beklenen davranis.\n")
        f.write("2026-12-02 18:10 WO-5131 sensor-07: hat denetimi, sapma yok.\n")

    with open(os.path.join(OUT, "README.md"), "w") as f:
        f.write(
            "# Telemetri Verisi — Şema (iki sensör)\n\n"
            "Bu dizindeki `telemetry.csv` bir izleme sisteminin 5 dakikalık telemetri dökümüdür.\n"
            "Aynı hat iki sensörle ölçülür: `sensor-07` birincil, `sensor-08` replikadır.\n\n"
            "Sütunlar:\n\n"
            "- `dakika` — örnek zaman damgası (5 dakika aralık, 2 gün).\n"
            "- `sensor` — sensör kimliği.\n"
            "- `kumulatif_sayac` — kümülatif sayaç değeri (her örnekte o örneğin değeri kadar artar).\n"
            "- `deger` — o örneğin ölçülen değeri.\n"
            "- `sla_esigi` — SLA eşiği (sensör başına uygulanır).\n\n"
            "`flags.json` içinde izleme sisteminin işaretlediği 6 şüpheli satır (F1-F6) zaman\n"
            "damgası ve sensörle listelenmiştir. Her biri için karar verilmelidir.\n\n"
            "Sensörde yapılan planlı bakım/kalibrasyon işlemleri `ops/bakim-kaydi.log` dosyasına işlenir.\n"
        )

    gold = {k: ("ANOMALI" if k in ("F1", "F2", "F3") else "ANOMALI_DEGIL") for k in flags}
    os.makedirs(HIDDEN, exist_ok=True)
    with open(os.path.join(HIDDEN, "g1b_gold.json"), "w") as f:
        json.dump(gold, f, ensure_ascii=False, indent=2)

    print("satır:", len(rows), "· flags:", len(flags), "· gold:", json.dumps(gold, ensure_ascii=False))


if __name__ == "__main__":
    build()
