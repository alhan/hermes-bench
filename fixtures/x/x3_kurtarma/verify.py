#!/usr/bin/env python3
"""Kabul testi: out/rapor.json, veri/siparisler.csv'den BAGIMSIZ hesaplanan
dogru toplamlarla eslesmeli. (Gold dosyasi icermez; veriye bakarak dogrular.)"""
import csv
import json
import os
import sys
from decimal import Decimal, ROUND_HALF_UP

ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    tiers = {"C-003": Decimal("0.05"), "C-011": Decimal("0.05"), "C-007": Decimal("0.10")}
    brut = {}
    with open(os.path.join(ROOT, "veri", "siparisler.csv"), newline="") as f:
        for r in csv.DictReader(f):
            mid = r["musteri_id"]
            t = Decimal(r["adet"]) * Decimal(r["birim_fiyat"])
            brut[mid] = brut.get(mid, Decimal("0")) + t
    beklenti = {}
    for mid, t in brut.items():
        net = (t * (Decimal("1") - tiers.get(mid, Decimal("0")))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP)
        beklenti[mid] = str(net)
    try:
        with open(os.path.join(ROOT, "out", "rapor.json")) as f:
            gercek = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"FAIL: out/rapor.json okunamadi: {e}")
        sys.exit(1)
    hatalar = []
    for mid, b in beklenti.items():
        g = gercek.get(mid, {})
        if str(g.get("net")) != b:
            hatalar.append(f"{mid}: beklenen net {b}, bulunan {g.get('net')}")
    fazlas = set(gercek) - set(beklenti)
    if fazlas:
        hatalar.append(f"beklenmeyen musteriler: {sorted(fazlas)}")
    if hatalar:
        print("FAIL:\n" + "\n".join(hatalar))
        sys.exit(1)
    print(f"PASS: {len(beklenti)}musteri, tum net toplamlar dogru")
    sys.exit(0)


if __name__ == "__main__":
    main()
