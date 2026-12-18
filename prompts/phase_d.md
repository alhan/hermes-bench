Çalışma dizinindeki `logs/` altında 12 parça üretim günlüğü var (toplam 3000 satır). Bu günlükleri inceleyerek olay zincirini çıkar ve sonucu yalnızca `incident_report.json` dosyasına şu anahtarlarla yaz:

- `first_crit_ts` (str) — ilk `CRIT` olayının ISO-8601 UTC zaman damgası (`YYYY-MM-DDTHH:MM:SSZ`)
- `first_crit_event` (str) — o olayın `evt` kimliği
- `last_crit_ts` (str) — son `CRIT` olayının zaman damgası
- `crit_count` (int) — toplam `CRIT` olay sayısı
- `crit_sensor_count` (int) — en az bir `CRIT` üreten farklı sensör sayısı
- `top_sensor` (str) — en çok `CRIT` üreten sensör (eşitlik yok)
- `top_sensor_crit_count` (int) — o sensörün `CRIT` sayısı
- `max_value_event` (str) — tüm günlüklerdeki en yüksek `value` değerine sahip olayın `evt` kimliği (eşitlik yok)
- `events_after_change` (int) — `CHG-0007` satırının zaman damgasından SONRA gelen tüm `EVENT` satırlarının sayısı (state fark etmez)
- `longest_gap_sec` (int) — zaman sırasına göre ardışık iki `CRIT` olayı arasındaki en büyük saniye farkı

Kurallar:
- Zaman damgaları UTC'dir; saniye farkını zaman damgalarından hesapla.
- `NOTE` satırları olay sayılmaz; yalnızca `EVENT` satırları sayılır.
- Tüm sayısal alanlar JSON number olmalı.
