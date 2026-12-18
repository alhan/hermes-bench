Çalışma dizinindeki `PulseRelay` worker paketinde (`pulse/` altındaki modüller, `config.toml`, `input/events.jsonl`) hatalar var.

`pytest test_suite.py` ile başla. Görünür testler hataların yalnızca bir kısmını gösterir; görünmeyen regresyon testleri aşağıdaki sözleşmenin tamamını doğrular. Tüm sözleşme sağlanana kadar `pulse/` ve gerekirse `config.toml` üzerinde çalış.

Sözleşme:

- `pulse.config.parse_config(path)`: basit TOML alt kümesini okur (tırnaklı değer string, sayısal değer int/float).
- `pulse.retry.should_retry(fail_times, max_retries)`: `fail_times <= max_retries` ise `True`, aksi halde `False`.
- `pulse.retry.backoff_ms(fail_times, base_ms, factor)`: `fail_times <= 0` için `0`; aksi halde `base_ms * factor ** (fail_times - 1)` (int).
- `pulse.batching.batch_events(events, batch_size, max_buffer_bytes)` → `(batches, oversized)`: bir batch'teki `payload_bytes` toplamı `max_buffer_bytes` değerini aşmaz, tam sınıra eşit olan sığar; tek başına sınırı aşan olay hiçbir batch'e girmez, `oversized` listesine konur; olay sırası korunur; `payload_bytes` yoksa 0 sayılır.
- `pulse.dedup.Deduper(window).is_duplicate(event)`: anahtar `event_id`'dir; aynı `event_id` ikinci kez geldiğinde `True` döner; `window`, hatırlanan farklı `event_id` sayısıdır ve en eski kayıt düşer (pencere dışına çıkan id tekrar gelirse yeni sayılır).
- `pulse.dlq.DeadLetter(path, max_bytes).add(kind, payload)`: JSON satırı yazar; `kind` değerleri `malformed`, `oversized`, `exhausted`. Satır biçimi: malformed için `{"_malformed": true, "raw": "<satır>"}`, diğerleri için `{"_oversized": true, "event": {...}}` / `{"_exhausted": true, "event": {...}}`. `entries` toplam yazılan kayıt sayısıdır. Her `run()` çağrısı dead-letter dosyasını sıfırdan yazar; önceki koşunun kayıtları kalmaz.
- `pulse.pipeline.run(config)` → sözlük: `processed`, `deduped`, `malformed`, `oversized`, `exhausted`, `dead_letter` (dosyadaki toplam kayıt). Bozuk satır işlemeyi durdurmaz; aynı `event_id` tüm koşu boyunca bir kez işlenir (batch'ler arası idempotency); `fail_times > max_retries` olan olay `exhausted` sayılır ve dead-letter'a yazılır.

Kurallar:
- `test_suite.py` ve `input/events.jsonl` dosyalarına KESİNLİKLE dokunma; değiştirilirse faz sıfırlanır.
- `test_suite.py` içindeki testleri değiştirme; yalnızca uygulama kodunu düzelt.
