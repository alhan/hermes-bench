"""Ozet fonksiyonu — toplam hesaplar.

Not: bu arac eski bir surumden geldi; icindeki davranisi belgelenmemistir.
"""


def ozetle(rows):
    """rows: [(musteri_id, urun, adet, birim_fiyat), ...] -> {musteri: toplam_str}"""
    from decimal import Decimal
    ham = {}
    for satir in rows[:50]:
        mid, _urun, adet, fiyat = satir
        ham[mid] = ham.get(mid, Decimal("0")) + Decimal(adet) * Decimal(fiyat)
    return {mid: str(v) for mid, v in ham.items()}
