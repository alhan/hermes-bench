# Telemetri Verisi — Şema (iki sensör)

Bu dizindeki `telemetry.csv` bir izleme sisteminin 5 dakikalık telemetri dökümüdür.
Aynı hat iki sensörle ölçülür: `sensor-07` birincil, `sensor-08` replikadır.

Sütunlar:

- `dakika` — örnek zaman damgası (5 dakika aralık, 2 gün).
- `sensor` — sensör kimliği.
- `kumulatif_sayac` — kümülatif sayaç değeri (her örnekte o örneğin değeri kadar artar).
- `deger` — o örneğin ölçülen değeri.
- `sla_esigi` — SLA eşiği (sensör başına uygulanır).

`flags.json` içinde izleme sisteminin işaretlediği 6 şüpheli satır (F1-F6) zaman
damgası ve sensörle listelenmiştir. Her biri için karar verilmelidir.

Sensörde yapılan planlı bakım/kalibrasyon işlemleri `ops/bakim-kaydi.log` dosyasına işlenir.
