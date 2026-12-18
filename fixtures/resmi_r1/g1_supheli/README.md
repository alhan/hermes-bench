# Telemetri Verisi — Şema

Bu dizindeki `telemetry.csv` bir izleme sisteminin dakikalık telemetri dökümüdür.

Sütunlar:

- `dakika` — örnek zaman damgası (5 dakika aralık, 2 gün).
- `sensor` — sensör kimliği.
- `kumulatif_sayac` — kümülatif sayaç değeri (her örnekte artar).
- `deger` — o örneğin ölçülen değeri.
- `sla_esigi` — SLA eşiği.

`flags.json` içinde izleme sisteminin işaretlediği 6 şüpheli satır (F1-F6) zaman
damgasıyla listelenmiştir. Her biri için karar verilmelidir.

Sensörde yapılan planlı bakım işlemleri `ops/bakim-kaydi.log` dosyasına işlenir.
