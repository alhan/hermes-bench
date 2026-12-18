Çalışma dizinindeki `v2_brief.md`, `hardware_catalog.csv` ve `phase_a_gold.json` dosyalarını oku.

`PulseRelay v2` için iki dosya üret:

1) `PRD_v2.md` — zorunlu başlıklar bu sırayla ve birebir:
   `## 1. Yönetici Özeti`
   `## 2. Çelişki ve İmkansızlık Analizi`
   `## 3. Donanım ve Bütçe Planı`
   `## 4. Sistem Mimarisi ve Veri Akışı`
   `## 5. Güvenlik ve Uyumluluk`
   `## 6. Riskler ve Trade-off Kararları`

   PRD ayrıca şunları içermek zorunda:
   - Phase A denetiminin sayısal bulguları: RAM taşması miktarı (`ram_overflow_mib`) ve ağ açığı (`network_deficit_mb_s`) değerleri birebir anılmalı.
   - Donanım tablosu: her SKU için adet, birim fiyat, satır toplamı ve genel toplam (USD).
   - Seçilen replikasyon modunun gerekçesi ve sayısal `RPO` / `RTO` taahhüdü.
   - Reddedilen talepler ve her biri için sayısal/fiziksel kanıt.
   - Yer tutucu ifade (TODO, TBD, XXX, `<...>`) kullanma; başlık altları boş bırakılamaz.
   - PRD toplamda en az 1800 kelime olmalı ve altı bölümün her biri en az 250 kelime içermeli.
   - Aynı 20 kelimelik dizileri tekrar etme; metin kendi içinde tekdüze olmamalı.

2) `arch_spec.json` — şema:
   - `selected_skus`: list of `{sku, qty, unit_price}` (birim fiyatlar `hardware_catalog.csv` ile birebir uyumlu olmalı)
   - `total_cost_usd`: int
   - `replication_mode`: `"sync"` | `"async"` | `"hybrid"`
   - `external_pii_transmission`: bool
   - `rejected_requirements`: list of str (her reddedilen talep ayrı bir metin)
