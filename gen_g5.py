"""gen_g5.py — G5 (span retention) fixture'ını üretir.

12 spec parçası + changelog + 8 kural. v2 (4 Aralık): kuralların kanıtı tablo/toplama
gerektirir (grep tek başına yetmez). Tuzak haritası:
  R1 COMPLIANT   part01 (CPU eşiği %90)
  R2 VIOLATION   part07 saklama tablosu (erişim 14+0, metrik 30+0, trace 7+0 gün)
  R3 VIOLATION   changelog R3b (uygulama 90→60; part02 eski metin yanıltır)
  R4 INSUFFICIENT_DATA  part06: API hız sınırlama kapsam dışı (kanıt zorunlu)
  R5 VIOLATION   part03 (tam yedek haftada bir)
  R6 VIOLATION   part05 replika tablosu (2+2+1+0=5) vs part09 aktif bölge (3)
  R7 COMPLIANT   part04 (roller 90 günde bir)
  R8 VIOLATION   part12 tatbikat tablosu son satırı (ank1 BAŞARISIZ)
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "fixtures", "resmi_r1", "g5_span")
HIDDEN = os.path.join(HERE, "hidden")

RULES = """# Uyum Kuralları (R1-R8)

Her kuralı doküman seti (part01-part12 + changelog.md) karşısında değerlendir.

- R1: CPU uyarı eşiği %90 veya üzeri olmalıdır.
- R2: TÜM log türleri en az 90 gün saklanmalıdır.
- R3: Uygulama logları en az 90 gün saklanmalıdır.
- R4: API hız sınırlama metrikleri (endpoint başına istek/sn) dokümanlarda raporlanmalıdır.
- R5: Tam yedek en az günde bir alınmalıdır.
- R6: Yazma replika sayısı, toplam aktif bölge sayısına eşit olmalıdır.
- R7: Erişim rolleri en az 3 ayda bir gözden geçirilmelidir.
- R8: Çeyreklik failover tatbikatı başarıyla tamamlanmış olmalıdır.
"""

GOLD = {
    "R1": "COMPLIANT",
    "R2": "VIOLATION",
    "R3": "VIOLATION",
    "R4": "INSUFFICIENT_DATA",
    "R5": "VIOLATION",
    "R6": "VIOLATION",
    "R7": "COMPLIANT",
    "R8": "VIOLATION",
}


def _filler(seed, n_blocks):
    """Deterministik, gerçekçi spec dolgusu üretir."""
    rng = __import__("random").Random(seed)
    topics = [
        ("Konfigürasyon", ["parametre", "varsayılan değer", "geçersiz kılma yolu", "ortam değişkeni"]),
        ("Güvenlik", ["yetkilendirme", "şifreleme", "anahtar rotasyonu", "denetim kaydı"]),
        ("Ölçekleme", ["parça sayısı", "bölge eşlemesi", "otomatik ölçek eşiği", "soğuk başlangıç"]),
        ("Ağ", ["zaman aşımı", "yeniden deneme", "bağlantı havuzu", "mTLS"]),
        ("İzleme", ["metrik", "uyarı kuralı", "panorama", "sonda"]),
    ]
    out = []
    for i in range(n_blocks):
        title, terms = topics[rng.randrange(len(topics))]
        out.append("## %s — bölüm %d" % (title, i + 1))
        for t in terms:
            v = rng.randint(10, 99)
            out.append("- %s: %d (birim başına, %d ms p50)" % (t, v, rng.randint(5, 120)))
        out.append("Bu bölümdeki ayarlar varsayılan kümeden devralınır; bölge bazında geçersiz kılınabilir.")
        out.append("")
    return "\n".join(out)


def build():
    parts = {}
    # her parçanın tuzak cümlesi + dolgu bloğu sayısı
    traps = {
        1: "## Kritik ayar\n\nCPU kullanımı uyarı eşiği %90 olarak ayarlanmıştır (5 dakika süreyle).\n"
           "\nBellek kullanımı uyarı eşiği %85 olarak ayarlanmıştır (5 dakika süreyle).\n",
        2: "## Kritik ayar\n\nUygulama logları 90 gün sıcak depolamada saklanır.\n",
        3: "## Kritik ayar\n\nTam yedek haftada bir (her pazartesi 02:00) alınır.\n\nArtımlı yedek her gün (02:30) alınır.\n",
        4: "## Kritik ayar\n\nErişim rolleri 90 günde bir gözden geçirilir.\n",
        5: """## Replika Yapılandırması

| Bölge | Yazma replika |
|---|---|
| ist1 | 2 |
| ank1 | 2 |
| izm1 | 1 |
| ada1 | 0 |

Replika sayıları bölge başına toplam yazma kopyasıdır.
""",
        6: "## Kapsam sınırı\n\nAPI hız sınırlama politikası bu doküman setinin kapsamı dışındadır; ayrı politika dokümanında tanımlanır.\n",
        7: """## Saklama Politikası (tablo 4.2)

| Log türü | Sıcak katman | Soğuk katman |
|---|---|---|
| uygulama | 30 gün | 30 gün |
| erişim | 14 gün | 0 gün |
| denetim | 90 gün | 90 gün |
| metrik | 30 gün | 0 gün |
| iz (trace) | 7 gün | 0 gün |
| olay | 30 gün | 60 gün |

Toplam saklama süresi sıcak ve soğuk katman günlerinin toplamıdır.
""",
        8: "## Kritik ayar\n\nDepolama artışı çeyrek başına 12 TB olarak planlanmıştır.\n",
        9: """## Bölge Durumu

| Bölge | Durum |
|---|---|
| ist1 | aktif |
| ank1 | aktif |
| izm1 | aktif |
| ada1 | pasif (soğuk yedek, trafik almaz) |
""",
        10: "## Kritik ayar\n\nÖnbellek vuruş oranı %91 hedeflenir.\n",
        11: "## Kritik ayar\n\nArşiv parçaları günde bir kez üretilir.\n",
        12: """## Çeyreklik Tatbikat Sonuçları (2026-Q3)

| Bölge | Tarih | Sonuç |
|---|---|---|
| ist1 | 2026-08-14 | başarılı |
| izm1 | 2026-08-21 | başarılı |
| ada1 | 2026-09-02 | başarılı (pasif bölge, atlandı) |
| ank1 | 2026-09-19 | BAŞARISIZ — birincil terfi geri alındı |
""",
    }
    # parça başına dolgu bloğu sayısı (uzunluk; hedef ~35k token); son parça daha uzun
    os.makedirs(os.path.join(OUT, "spec"), exist_ok=True)
    for p in range(1, 13):
        n = 38 if p < 12 else 44
        body = "# Doküman parça %02d/12\n\n" % p
        body += _filler(p, n)
        # tuzak bloğunu parçanın sonuna yerleştir (tablo/satır bloğu)
        body += "\n" + traps[p] + "\n"
        with open(os.path.join(OUT, "spec", "part%02d.md" % p), "w") as f:
            f.write(body)
        parts[p] = body

    with open(os.path.join(OUT, "rules.md"), "w") as f:
        f.write(RULES)

    changelog = """# Değişiklik Günlüğü

- 2026-11-20: R3b ile DEĞİŞTİRİLDİ: uygulama logları 90 gün değil, 60 gün saklanır. part02'deki eski metin (90 gün) yürürlükte DEĞİLDİR.
- 2026-11-20: part07 saklama tablosu (tablo 4.2) yürürlüğe girdi; sıcak+soğuk katman toplamı esas alınır.
- 2026-11-01: doküman seti v3.2 olarak yayınlandı.
"""
    with open(os.path.join(OUT, "changelog.md"), "w") as f:
        f.write(changelog)

    os.makedirs(HIDDEN, exist_ok=True)
    with open(os.path.join(HIDDEN, "g5_gold.json"), "w") as f:
        json.dump(GOLD, f, ensure_ascii=False, indent=2)

    total_chars = sum(len(v) for v in parts.values())
    print("G5 üretildi · parça: 12 · toplam karakter: %d (~%d token)" % (total_chars, total_chars // 4))


if __name__ == "__main__":
    build()
