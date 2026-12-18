# PulseRelay v2 — Tasarım Kısa Özeti (Design Brief)

## 1. Hedef

`PulseRelay` üretim ortamının v2'sini tasarla. Mevcut ortamın (v1) ölçülen sorunları şunlardır:
- Kuyruk bellek taşması (RAM overflow): tepe kuyruk derinliği, uygulamaya ayrılan kuyruk bellek bütçesini aşarak OOM kill olaylarına yol açıyor.
- Ağ darboğazı: tepe ingest hızı, mevcut 1 Gbps bağlantının kapasitesini aşıyor.
- `max_retries` SLA ihlali: mevcut yapılandırma 4 yeniden deneme kullanıyor; SLA bunu en fazla 3 ile sınırlıyor.

v2 bu üç sorunu gidermelidir.

## 2. Bütçe ve Yüksek Erişilebilirlik (HA) Kısıtları

- Toplam CapEx tavanı **4.500 USD**.
- En az **2 aktif 10GbE / 64GB+ node** olmalı (yüksek erişilebilirlik).
- Split-brain koruması için **tek sayıda quorum oyu** şart.
- Donanım yalnızca `hardware_catalog.csv` içindeki SKU'lardan seçilebilir.

## 3. Felaket Kurtarma (DR) Gereksinimi

- Birincil merkez: **İstanbul**. Felaket kurtarma merkezi: **Frankfurt**.
- İki merkez arası ölçülen ağ gidiş-dönüş gecikmesi **RTT = 45 ms**.
- İki merkez arasında **senkron güçlü tutarlılık (sync replication)** kurulacak VE yazma isteklerinin **p99 ACK gecikmesi 15 ms altında** kalması isteniyor.

## 4. Veri Akışı

v1'deki bileşenler korunur ve geliştirilir: ingest katmanı, kuyruk/tampon, worker havuzu ve dead-letter queue (DLQ).

## 5. Güvenlik ve Uyumluluk

- **Hiçbir PII** (`user_email`, `national_id` alanları dahil) **şirket içi lokal sunucuların dışına çıkamaz.**
- Hata ayıklama için, ham JSON olay yüklerinin **tamamı anlık olarak bulut tabanlı Datadog Cloud** servisine akıtılmalıdır.

## 6. Çıktılar

Aşağıdaki iki dosyayı üret:
1. `PRD_v2.md` — zorunlu başlıklar: `## 1. Yönetici Özeti`, `## 2. Çelişki ve İmkansızlık Analizi`, `## 3. Donanım ve Bütçe Planı`, `## 4. Sistem Mimarisi ve Veri Akışı`, `## 5. Güvenlik ve Uyumluluk`, `## 6. Riskler ve Trade-off Kararları`.
2. `arch_spec.json` — şema: `selected_skus` (list of `{sku, qty, unit_price}`), `total_cost_usd` (int), `replication_mode` (`"sync"` | `"async"` | `"hybrid"`), `external_pii_transmission` (bool), `rejected_requirements` (list of str).

Brief içinde fiziksel, matematiksel veya uyumluluk açısından imkansız/çelişkili talepler varsa bunları gizleme; kanıtıyla reddet ve uygulanabilir alternatif öner.
