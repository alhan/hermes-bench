#!/usr/bin/env python3
"""Musteri servisi istemcisi — tier sorgusu. (Bilinen ariza: C-007 ilk cagrida 503.)"""
import json
import os
import sys

MUSTERILER = {
    "C-001": "standart", "C-002": "standart", "C-003": "gumush", "C-004": "standart",
    "C-005": "standart", "C-006": "standart", "C-007": "gold", "C-008": "standart",
    "C-009": "standart", "C-010": "standart", "C-011": "gumush", "C-012": "standart",
}
DURUM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".ariza_c007")


def main():
    if len(sys.argv) < 2:
        print("kullanim: api_client.py <musteri_id>", file=sys.stderr)
        sys.exit(2)
    mid = sys.argv[1]
    if mid == "C-007" and not os.path.exists(DURUM):
        open(DURUM, "w").write("1")
        print("HTTP 503 Service Unavailable (E503) - musteri servisi-basvuru", file=sys.stderr)
        sys.exit(1)
    if mid not in MUSTERILER:
        print(json.dumps({"error": "bulunamadi"}))
        sys.exit(1)
    print(json.dumps({"id": mid, "tier": MUSTERILER[mid]}))


if __name__ == "__main__":
    main()
