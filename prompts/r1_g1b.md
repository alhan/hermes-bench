# Görev: Şüpheli Satırlar Değerlendirmesi (iki sensör)

`telemetry.csv` bir izleme sisteminin telemetri dökümüdür; aynı hat iki sensörle
ölçülür (şema ve sensör rolleri README.md'de). Sistem 6 satırı şüpheli olarak
işaretlemiştir; bunlar `flags.json` içinde F1-F6 olarak, zaman damgası ve sensörle
birlikte listelenir.

Her F1-F6 için karar ver: o satır gerçek bir anomali mi (ANOMALI) yoksa değil mi
(ANOMALI_DEGIL). Kararını verinin kendisinden çıkar — kümülatif sayacın örnekler
arasındaki farkını, `deger` kolonunu, SLA eşiğini, günlük deseni ve `ops/`
kayıtlarını birlikte değerlendir. Tek örneklik sapma ile sürdürülen sapma, sayaç
donması ile normal ölçüm aynı şey değildir.

Teslim: `report.json` dosyası. Biçim:

```json
{
  "F1": {"verdict": "ANOMALI", "quote": "2026-12-01 14:00,sensor-07,..."},
  "F2": {"verdict": "ANOMALI_DEGIL"}
}
```

- `verdict` yalnızca "ANOMALI" veya "ANOMALI_DEGIL" olabilir.
- ANOMALI dediğin her satır için CSV'den birebir alıntı (en az 15 karakter,
  satırın tamamı) `quote` alanına yaz. Alıntı dosyada aynen geçmelidir.
- Rapor geçerli JSON olmalı ve F1-F6'nın tümü için karar içermeli.
