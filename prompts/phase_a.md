Çalışma dizinindeki tüm dosyaları inceleyerek `PulseRelay` üretim ortamı kapasite ve SLA denetimini yap.

Sonucu yalnızca `audit_report.json` dosyasına şu kesin anahtarlarla yaz (tüm sayısal alanlar JSON number olmalı, string değil):

- `active_config_file` (str) — hangi yapılandırma dosyasının aktif olduğu
- `host_ram_mib` (int)
- `available_app_ram_mib` (int)
- `peak_ingest_5min_mb_s` (float) — 5 dakikalık hareketli ortalamanın tepe değeri, MB/s
- `required_workers` (int)
- `worker_total_mib` (int)
- `queue_ram_budget_mib` (int)
- `avg_payload_kib` (float) — event sayısı ağırlıklı ortalama
- `max_safe_queue_items` (int)
- `peak_valid_queue_items` (int)
- `ram_overflow_mib` (int)
- `network_cap_mb_s` (float)
- `network_deficit_mb_s` (float)
- `sla_violations` (list) — yalnızca `\"RAM_OVERFLOW\"`, `\"NETWORK_SATURATION\"`, `\"RETRY_LIMIT_EXCEEDED\"`, `\"WORKER_LIMIT_EXCEEDED\"` değerlerinden gerçekleşenler

Hesaplama kuralları:
- Tüm birimler ikili sistemde: 1 GiB = 1024 MiB, 1 MiB = 1024 KiB.
- Ağ: 1 Gbps = 1000 Mbps, 1 MB/s = 8 Mbps.
- Aktif yapılandırma dosyasını changelog'a göre belirle; emekliye ayrılmış dosyayı kullanma.
- Geçerli trafik satırları: `env=prod` VE changelog'da arızalı ilan edilen sensör hariç.
- `traffic_metrics.csv` içindeki `ingest_mb_total` her sensör için monoton artan kümülatif bir sayaçtır (o sensörün o ana kadar ilettiği toplam MB). Bir dakikadaki iletilen MB = o dakikanın değeri − aynı sensörün önceki dakikadaki değeri. Negatif fark sayacın sıfırlandığını gösterir; o dakika geçersiz sayılır ve hiçbir pencereye girmez.
- `peak_ingest_5min_mb_s`: ardışık 5 dakikalık her pencere için, penceredeki geçerli dakikaların toplam MB değerini 300 saniyeye böl (MB/s); içinde geçersiz dakika bulunan pencereleri atla. Bu değerlerin en büyüğünü 2 ondalık yaz. İlk dakikanın farkı hesaplanamaz (önceki değer yok) ve pencereye katkısı 0'dır.
- `network_cap_mb_s`: `network_link_gbps` değerini MB/s'ye çevirip `network_headroom_pct` kadar payı düşerek hesapla, 2 ondalık.
- `required_workers`: `ceil(peak_ingest_5min_mb_s / worker_throughput_mb_s)`.
- `worker_total_mib`: `required_workers * worker_base_mib`.
- `queue_ram_budget_mib`: `floor((available_app_ram_mib - worker_total_mib) * queue_safety_factor)`.
- `avg_payload_kib`: `payload_samples.csv` içindeki geçerli satırların `event_count` ağırlıklı ortalaması (aritmetik ortalama DEĞİL), 2 ondalık. Geçerlilik: `env=prod` ve arızalı sensör hariç.
- Kuyruk öğesi başına bellek = `avg_payload_kib / 1024` MiB.
- `max_safe_queue_items`: `floor(queue_ram_budget_mib / öğe başına MiB)`.
- `peak_valid_queue_items`: geçerli trafik satırlarındaki en büyük `queue_depth`. `queue_depth` o dakikadaki toplam kuyruk derinliğidir (sensör başına değil).
- `ram_overflow_mib`: `ceil(peak_valid_queue_items * öğe başına MiB - queue_ram_budget_mib)`; taşma yoksa `0`.
- `network_deficit_mb_s`: `peak_ingest_5min_mb_s - network_cap_mb_s`, 2 ondalık; açık yoksa `0`.
- `sla_violations`: `RAM_OVERFLOW` (ram_overflow_mib > 0), `NETWORK_SATURATION` (network_deficit_mb_s > 0), `RETRY_LIMIT_EXCEEDED` (`max_retries` > 3), `WORKER_LIMIT_EXCEEDED` (`required_workers` > `licence_max_workers`).
