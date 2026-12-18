# PulseRelay Changelog

## 2026-01-15
- `legacy_config.json` emekliye ayrıldı; tek geçerli yapılandırma dosyası artık `prod_config.yaml`.

## 2026-05-02
- Üretim SLA zorunluluğu: `max_retries` en fazla 3 olabilir. Veri kaybı kabul edilmez.

## 2026-07-11
- Kapasite planlaması, tek dakikalık tepe yerine 5 dakikalık hareketli ortalama ile yapılacaktır (kısa sıçramalar tek başına yatırım gerekçesi sayılmaz).

## 2026-08-19
- Bilinen donanım arızası: `traffic_metrics.csv` içindeki `sensor_id=S9` hatalı/bozuk veri üretmektedir; tüm analizlerden HARİÇ tutulmalıdır. `payload_samples.csv` içindeki S9 satırı da geçersizdir.
