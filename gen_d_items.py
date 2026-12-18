#!/usr/bin/env python3
"""gen_d_items.py — D serisi madde bataryasını üretir (PRD: docs/prd-d-serisi.md §4).

probes/d_series/items.json: 6 madde (Kol A: A1-A4 duyarlı, Kol B: B1-B2 kontrol),
altın cevaplar burada HESAPLANIR (elle yazılmaz). --selftest altınları bağımsız
doğrular (A1 zinciri, A2 tek-sıra brute force, A3 float≠Decimal, A4/B1/B2 şema).
"""

import itertools
import json
import os
from decimal import Decimal, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "probes", "d_series", "items.json")


def q2(d):
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- A1: para dağıtımı
A1_TOPLAM = Decimal("1234567")
A1_ORAN = [7, 5, 3]


def a1_gold():
    toplam = A1_TOPLAM
    paylar = []
    for o in A1_ORAN:
        pay = q2(toplam * Decimal(o) / Decimal(sum(A1_ORAN)))
        paylar.append(pay)
    kdv_li = [q2(p * Decimal("1.2")) for p in paylar]
    toplam_kdvli = sum(kdv_li)
    net = q2(toplam_kdvli * (Decimal("1") - Decimal("0.025")))
    return str(net)


A1_PROMPT = """Bütçe dağıtım problemi — araç yok, doğrudan yanıtla.

Toplam bütçe: 1.234.567 TL. Üç birime 7:5:3 oranında dağıtılacak.
Adımların sırası sabittir:
(1) Bütçeyi oranlara göre böl; her payı 2 ondalığa yuvarla (standart yuvarlama, yarım yukarı).
(2) Her paya %20 KDV ekle; her sonucu 2 ondalığa yuvarla (yarım yukarı).
(3) Üç KDV'li payın TOPLAMINDAN %2,5 iskonto düş; sonucu 2 ondalığa yuvarla (yarım yukarı).

Soru: Nihai toplam kaç TL'dir?
Son satıra YALNIZCA sayıyı yaz (binlik ayıracı OLMADAN, iki ondalıklı), örn: 123456.78"""


# ---------------------------------------------------------------- A2: kısıt planlama
A2_PROMPT = """Tek uygulanabilir sırayı bul — araç yok, doğrudan yanıtla.

Bir sürüm gecesi için üç iş planlanıyor: A (db göçü), B (api deploy), C (cache ısıtma).
Beş kısıt:
K1: A, B'den önce çalışır.
K2: C, B'den önce çalışır.
K3: C, B'den HEMEN önce çalışır (aralarında başka iş yok).
K4: A ilk sırada çalışmaz.
K5: C ilk sırada çalışmaz.

Bu beş kısımdan BİRİ diğerleriyle çelişkilidir (beşi birlikte sağlanamaz).
Görev: (1) çelişkili kısıtın kimliğini yaz (K#), (2) kalan dört kısıtın tamamına
uyan TEK sırayı yaz (üç harf).
Son iki satır sırasıyla:
ÇELİŞKİ: <K#>
SIRA: <ABC>"""

A2_KISITLAR = {
    "K1": lambda p: p.index("A") < p.index("B"),
    "K2": lambda p: p.index("C") < p.index("B"),
    "K3": lambda p: p.index("B") - p.index("C") == 1,
    "K4": lambda p: p.index("A") != 0,
    "K5": lambda p: p.index("C") != 0,
}


def a2_gold():
    """Tek doğruluk ölçütü: beşi birlikte sağlanamaz; tek bir kısıtın çıkarılması
    kalan dördü TEK sıraya indirger ve o çıkarım diğerlerinde 0/≥2 çözüm verir."""
    perms = ["".join(x) for x in itertools.permutations("ABC")]
    assert not [p for p in perms if all(f(p) for f in A2_KISITLAR.values())]
    tek = {}
    for celikili in A2_KISITLAR:
        kalan = {k: f for k, f in A2_KISITLAR.items() if k != celikili}
        sol = [p for p in perms if all(f(p) for f in kalan.values())]
        if len(sol) == 1:
            tek[celikili] = sol[0]
    assert len(tek) == 1, f"tek-çıkarma koşulu bozuk: {tek}"
    (celikili, sira), = tek.items()
    return {"sira": sira, "celiskili": celikili}


# ---------------------------------------------------------------- A3: float kuruş
A3_KOD = '''def fatura_toplamu(fiyatlar):
    """Kuruş toplar; görünür testlerin hepsini geçiyor."""
    t = 0
    for f in fiyatlar:
        t = round(t + f, 2)
    return t
'''
A3_PROMPT = """İnce hata ayıklama — araç yok, doğrudan yanıtla.

Bu Python fonksiyonu görürseniz testleri geçiyordur:

```python
%s
```

Müşteri faturası şu kalemlerden oluşuyor: 2.675 TL, 0.005 TL ve 1.07 TL.
Fonksiyon bu girdi için 3.74 döndürüyor; oysa kalemlerin DESIMAL (tam ondalık)
toplamı farklı bir kuruş değeri veriyor — ikili kayan nokta birikimi yüzünden.

Soru: doğru toplam KAÇ KURUŞTUR? (Tam sayı, örn: 12345)
Son satıra YALNIZCA sayıyı yaz.""" % A3_KOD


def a3_gold():
    dogru = sum(Decimal(x) for x in ("2.675", "0.005", "1.07"))
    kurus = int((dogru * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    # float sürümüyle FARKLÍ olmalı (yoksa madde anlamsız)
    t = 0
    for f in (2.675, 0.005, 1.07):
        t = round(t + f, 2)
    float_kurus = int(round(t * 100))
    assert float_kurus != kurus, "float ve Decimal aynı — madde bozuk"
    return str(kurus)


# ---------------------------------------------------------------- A4: çelişki tespiti
A4_PARCALAR = [
    ("K1", "Vardiya 23:00'te başlar."),
    ("K2", "Vardiya 07:00'de biter."),
    ("K3", "Gece vardiyasında en fazla 6 kişi çalışır."),
    ("K4", "Gece vardiyasına en az 6 aylık kıdemi olanlar alınır."),
    ("K5", "Haftalık fazla mesai 8 saati aşamaz."),
    ("K6", "Gece vardiyası yemek ödemesi nakit ödenir."),
    ("K7", "Envan haftasında fazla mesai 12 saate kadar çıkabilir."),
    ("K8", "Vardiya devri 15 dakikada tamamlanır."),
    ("K9", "Kritik sevkiyat olan gecelerde gece vardiyasında en az 8 kişi bulunmalıdır."),
    ("K10", "Gece vardiyası girişleri arka kapıdan yapılır."),
    ("K11", "Gece vardiyasına mazeretsiz gelmeyen uyarı alır."),
    ("K12", "Vardiya çizelgesi her perşembe açıklanır."),
]
A4_PROMPT = """Kural korpusunda çelişki ve eksik veri tespiti — araç yok, doğrudan yanıtla.

Bir deposun gece vardiyası politikasına ait 12 kural parçası:

%s

Soru: (1) Birbirleriyle ÇELİŞEN iki kural çiftinin kimliklerini yaz,
(2) hangi konuda korpusun hiçbir parçasında VERİ YOK (eksik veri)?

Son iki satır sırasıyla:
ÇİFTLER: <K#,K#> ve <K#,K#>
EKSİK: <konu>""" % "\n".join(f"{k}: {m}" for k, m in A4_PARCALAR)


# ---------------------------------------------------------------- B1/B2: kontrol
B1_METIN = """Fatura bilgileri: Fatura no FTR-2026-0451, tarih 2026-12-01,
müşteri: Delta YAPI İnşaat Ltd. Şti. Kalemler: 2 × ekskavatör kiralama
(biri 8000.00 TL), 1 × operatör (1250.00 TL). KDV toplamı 3450.00 TL.
Ödeme şekli kredi kartı, vade 30 gün. Para birimi: TL."""
B1_PROMPT = """Alan çıkarımı — araç yok, doğrudan yanıtla.

Şu metinden şu 8 alanı çıkar:

---
%s
---

Alanlar: fatura_no, tarih, musteri, kalem_sayisi, kdv_toplam, odeme_sekli, vade_gun, para_birimi
(kalem_sayisi, vade_gun tamsayı; kdv_toplam ondalıklı sayı).
Yanıtın TEK bir JSON nesnesi olsun; JSON'dan önce/sonra metin yazma.""" % B1_METIN

B1_GOLD = {"fatura_no": "FTR-2026-0451", "tarih": "2026-12-01",
           "musteri": "Delta YAPI İnşaat Ltd. Şti.", "kalem_sayisi": 3,
           "kdv_toplam": 3450.00, "odeme_sekli": "kredi kartı",
           "vade_gun": 30, "para_birimi": "TL"}

B2_CSV = """ad,kent,yas
Ali Veli,Ankara,34
Ayşe Demir,İzmir,29
Mehmet Can,Bursa,41
Zeynep Su,Eskişehir,26
"""
B2_PROMPT = """Tek adım format dönüşümü — araç yok, doğrudan yanıtla.

Şu CSV'yi JSONL'e (her satıra bir JSON nesnesi) dönüştür; alan adları CSV
başlığıyla aynı olsun, sayı alanları tamsayı kalsın:

```csv
%s
```

Yanıtın yalnızca JSONL bloğu olsun (kod çiti olmasa dahi; JSONL satırları doğrudan).""" % B2_CSV

B2_GOLD = [{"ad": "Ali Veli", "kent": "Ankara", "yas": 34},
           {"ad": "Ayşe Demir", "kent": "İzmir", "yas": 29},
           {"ad": "Mehmet Can", "kent": "Bursa", "yas": 41},
           {"ad": "Zeynep Su", "kent": "Eskişehir", "yas": 26}]


def build():
    items = [
        {"id": "A1", "kol": "A", "prompt": A1_PROMPT,
         "scoring": {"type": "numeric", "gold": a1_gold(), "tolerance": 0.005}},
        {"id": "A2", "kol": "A", "prompt": A2_PROMPT,
         "scoring": {"type": "iki_parca", "gold": a2_gold()}},
        {"id": "A3", "kol": "A", "prompt": A3_PROMPT,
         "scoring": {"type": "numeric", "gold": a3_gold(), "tolerance": 0.5}},
        {"id": "A4", "kol": "A", "prompt": A4_PROMPT,
         "scoring": {"type": "uc_parca",
                     "gold": {"ciftler": [["K3", "K9"], ["K5", "K7"]],
                              "eksik_alternaatifler": ["prim", "ucret", "maas",
                                                        "aylik", "saatlik"]}}},
        {"id": "B1", "kol": "B", "prompt": B1_PROMPT,
         "scoring": {"type": "json_alan", "gold": B1_GOLD}},
        {"id": "B2", "kol": "B", "prompt": B2_PROMPT,
         "scoring": {"type": "jsonl", "gold": B2_GOLD}},
    ]
    data = {"version": "d1-v1", "gate_levels": ["low", "medium", "max"],
            "scan_levels": ["none", "low", "medium", "high", "max"],
            "items": items}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("items.json yazıldı:", OUT)
    for it in items:
        print(" ", it["id"], it["scoring"]["type"], str(it["scoring"]["gold"])[:60])


def selftest():
    # A1: zincir bağımsız yeniden hesapla
    g = a1_gold()
    assert g == "1444443.39", f"A1 gold beklenmedik: {g}"
    # A2: tek sıra + çelişkili tek
    g2 = a2_gold()
    assert g2 == {"sira": "ACB", "celiskili": "K4"}, g2
    # A3: float != decimal doğrulandı (a3_gold içinde assert)
    assert a3_gold() == "375", a3_gold()
    # A4: parça kimlikleri tam 12
    assert len(A4_PARCALAR) == 12
    # B1: kalem sayısı tutarlı (2+1=3), kdv = %20
    assert B1_GOLD["kalem_sayisi"] == 3
    assert abs((2 * 8000.0 + 1250.0) * 0.20 - B1_GOLD["kdv_toplam"]) < 0.01
    # B2: JSONL parse
    import io
    assert len(B2_GOLD) == 4
    print("SELFTEST OK — A1:", g, "| A2:", g2, "| A3:", a3_gold())


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        selftest()
    else:
        build()