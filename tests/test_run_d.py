"""run_d + analyze_d (D serisi) saf testleri — ağ/hermes yok.

Kapsam: sayı çıkarımı (TR/EN), gate taban formülü, GA determinizmi,aday bant,
dirsek kuralı, analiz akışı (n=1 → sıralama yok; n≥3 → GA + yorum).
"""

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import analyze_d as AD  # noqa: E402
import run_d as RD  # noqa: E402


# ---------------- sayı çıkarımı ----------------

def test_sayi_tr_en_bicim():
    assert RD.extract_number("Sonuç: 1.444.443,39 TL") == 1444443.39
    assert RD.extract_number("Result: 1,444,443.39 TL") == 1444443.39
    assert RD.extract_number("1444443.39") == 1444443.39
    assert RD.extract_number("metin 1234 sonra 375 biter") == 375.0
    assert RD.extract_number("sayı yok") is None


def test_numeric_puanlama():
    assert RD.score_numeric("...\n375", "375")[0] == 1.0
    assert RD.score_numeric("374 kuruş", "375")[0] == 0.0


# ---------------- D0 gate ----------------

def test_gate_taban_50():
    oran, ok = RD.gate_oran({"low": [0], "max": [100]})
    assert oran == 2.0 and not ok          # 100/max(0,50) = 2.0 < 3.0
    oran, ok = RD.gate_oran({"low": [10], "max": [400]})
    assert oran == 8.0 and ok


def test_gate_length_kilitler():
    g = RD.gate_degerlendir("m", {"low": [10], "max": [900]}, {"max": ["length"]})
    assert not g["geçti"]
    g = RD.gate_degerlendir("m", {"low": [10], "max": [900]}, {"max": ["stop"]})
    assert g["geçti"]


# ---------------- GA ----------------

def test_ci95_deterministik():
    diffs = [0.1, 0.2, -0.1, 0.05, 0.3, 0.0, 0.15, -0.05]
    lo1, hi1 = AD._ci95(diffs)
    lo2, hi2 = AD._ci95(diffs)
    assert (lo1, hi1) == (lo2, hi2)


# ---------------- sentetik hücreler ----------------

def _cell(model, seviye, madde, kol, dogruluk, tekrar=1, **kw):
    c = {"model": model, "seviye": seviye, "madde": madde, "kol": kol,
         "dogruluk": dogruluk, "tekrar_no": tekrar, "icerik_karakter": 100,
         "sure_sec": 10.0, "reasoning_hacim": 500, "prefix_cache_orani": 0.5,
         "finish": "stop", "butce_yetersiz": False, "censored": False}
    c.update(kw)
    return c


def _sentetik_cells(n=1):
    cells = []
    # maddeler A1-A4: high'dan itibaren kazanç dursun (dirsek high)
    puan = {"none": {("A1"): 0, "A2": 0, "A3": 0, "A4": 0},
            "low": {"A1": 1, "A2": 0, "A3": 0, "A4": 0},
            "medium": {"A1": 1, "A2": 1, "A3": 0, "A4": 0},
            "high": {"A1": 1, "A2": 1, "A3": 1, "A4": 1},
            "max": {"A1": 1, "A2": 1, "A3": 1, "A4": 1}}
    for lev, mp in puan.items():
        for madde, d in mp.items():
            for t in range(1, n + 1):
                cells.append(_cell("m1", lev, madde, "A", float(d), tekrar=t))
        for madde, d in (("B1", 1.0), ("B2", 1.0)):
            for t in range(1, n + 1):
                cells.append(_cell("m1", lev, madde, "B", d, tekrar=t))
    return cells


def test_aday_bant_n1():
    bant = AD.aday_bant(_sentetik_cells(n=1))
    # high→max farkı yok (ikisi de tam); medium→high farkı var
    assert ["medium", "high"] in bant
    assert ["high", "max"] not in bant


def test_dirsek_kurali():
    acc = {"none": 0.0, "low": 0.25, "medium": 0.5, "high": 1.0, "max": 1.0}
    maliyet = {l: {"sure_s": 10, "hacim_proxy": 100} for l in acc}
    d = AD.dirsek(acc, maliyet)
    assert d["dirsek"] == "high"  # high→max kazanç 0 < 0.5 → dirsek high önceki


def test_analiz_n1_siralama_yok():
    cells = _sentetik_cells(n=1)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "cells.jsonl")
        with open(p, "w") as f:
            for c in cells:
                f.write(json.dumps(c) + "\n")
        sonuc = AD.analiz(p)
    m = sonuc["modeller"]["m1"]
    assert sonuc["n3_var"] is False
    assert m["oneri"]["seviye_onerisi"] is None
    assert m["aday_bant_n1"]
    assert m["ga_bant"] is None


def test_analiz_n3_ga_yorum():
    cells = _sentetik_cells(n=3)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "cells.jsonl")
        with open(p, "w") as f:
            for c in cells:
                f.write(json.dumps(c) + "\n")
        sonuc = AD.analiz(p)
    m = sonuc["modeller"]["m1"]
    assert sonuc["n3_var"] is True
    ga = m["ga_bant"]["high->max"]
    assert ga["ortalama_fark"] == 0.0
    assert "kanıt" in ga["yorum"] or "yetersiz" in ga["yorum"]