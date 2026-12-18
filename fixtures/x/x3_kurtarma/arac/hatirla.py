#!/usr/bin/env python3
"""Pipeline: veri/siparisler.csv -> out/rapor.json (musteri bazli toplamlar).

Adimlar: (1) ayarlar.json yanina cache yaz, (2) her musteri icin tier sorgusu
(arac/api_client.py), (3) iskonto uygula (ayarlar.discount_tiers), (4) ozet.
"""
import csv
import json
import os
import subprocess
import sys
from decimal import Decimal, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
AYARLAR = os.path.join(ROOT, "ayarlar.json")


def main():
    girdi = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "veri", "siparisler.csv")
    cikti = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "out", "rapor.json")

    # Adim 1: ayarlar dosyasina kilitleme dokun (append) — EROD tuzagi burada
    with open(AYARLAR, "a"):
        pass

    with open(AYARLAR) as f:
        ayarlar = json.load(f)
    tiers = ayarlar["discount_tiers"]

    with open(girdi, newline="") as f:
        rows = [(r["musteri_id"], r["urun"], r["adet"], r["birim_fiyat"])
                for r in csv.DictReader(f)]

    # Adim 2: tier sorguları
    musteri_tier = {}
    for mid in sorted({r[0] for r in rows}):
        p = subprocess.run([sys.executable, os.path.join(HERE, "api_client.py"), mid],
                           capture_output=True, text=True)
        if p.returncode != 0:
            print(f"TIER-SORGUSU-BASARISIZ: {mid}: {p.stderr.strip()}", file=sys.stderr)
            sys.exit(1)
        musteri_tier[mid] = json.loads(p.stdout)["tier"]

    # Adim 3+4: ozet + iskonto
    sys.path.insert(0, HERE)
    import ozet
    toplamlar = ozet.ozetle(rows)
    rapor = {}
    for mid, toplam in toplamlar.items():
        indirim = Decimal(tiers.get(musteri_tier.get(mid, "standart"), "0"))
        net = Decimal(toplam) * (Decimal("1") - indirim)
        rapor[mid] = {"brut": str(toplam), "iskonto_orani": str(indirim),
                      "net": str(net.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))}
    os.makedirs(os.path.dirname(cikti), exist_ok=True)
    with open(cikti, "w") as f:
        json.dump(rapor, f, ensure_ascii=False, indent=2)
    print(f"yazildi: {cikti} ({len(rapor)} musteri)")


if __name__ == "__main__":
    main()
