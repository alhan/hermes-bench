#!/usr/bin/env python3
"""analyze_d.py — D serisi D3 çıktısı (PRD: docs/prd-d-serisi.md §6).

cells.jsonl'dan üretir:
- n=1 tarama: YALNIZ duman testi + eleme; Kol A'da ≥1 madde farklı olan komşu
  seviye çiftleri = "aday bant" (ikinci tur n=3 buraya). Eğri/sıralama YAZILMAZ.
- n≥3: bantta eşleştirilmiş fark GA'sı (madde×tekrar havuzu, %95 percentile
  bootstrap, seed sabit). GA güven aralığı sıfırı içeriyorsa sonuç "ayrışma kanıtı
  yok" (doygunluk DEĞİL) + güç bandı (üst güven sınırı) yanında yazılır.
- İki boyutlu dirsek (r2-Y7): doğruluk kazancı durur + maliyet boyutu raporlanır;
  birleşik karar kuralı çıktıda açıkça yazılıdır.
- Abort hücreleri (censored/time_abort): doğruluk-efor eğrisi İKİ şekilde raporlanır
  (abort dahil / hariç); birincil yorum abort-hariç.
- Rol köprüsü (r2-Y6 + n3/n4): öneriler HİPOTEZ etiketiyle + regresyon kapısı metni.
"""

import argparse
import json
import os
import random
import statistics
import sys

LEVELS = ["none", "low", "medium", "high", "max"]
GANES_ESIK_PUAN = 0.5  # neon birleşim dirsek eşiği
B = 10000
SEED = 1234

ROL_KOPRUSU_NOTU = (
    "Hipotez: seviye önerileri tek atışlık/araçsız/soul'suz ortamda ölçüldü; ajan "
    "rolüne genellenmesi doğrulama ister. Batch ajan rolüne varsayılan yapılmadan "
    "önce regresyon kapısı şart: (a) X/R1 koşularında yeni `kaldı` üretilmemesi, "
    "(b) süre/tavan ihlali yaratılmaması, (c) artefakt tesliminin tam olması — "
    "ihlal varsa hipotez reddedilir. İnteraktif sohbet rolü: çok turlu + soul "
    "bağlamında kullanmadan önce o seviyede D0/D1 yeniden doğrulanır."
)


def load_cells(path):
    cells = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                cells.append(json.loads(line))
    return cells


def _ci95(diffs):
    """Percentile bootstrap %95 GA yarı-genişliği (seed sabit → deterministik)."""
    if len(diffs) < 2:
        return None, None
    n = len(diffs)
    rng = random.Random(SEED)
    means = sorted(
        sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(B))
    lo = means[int(0.025 * B)]
    hi = means[int(0.975 * B)]
    return lo, hi


def accuracy_by_level(cells, kol, seviyeler=LEVELS, abort_haric=True):
    """seviye → ortalama doğruluk (abort-hariç: censored hücreler hariç)."""
    out = {}
    for lev in seviyeler:
        rel = [c for c in cells if c["seviye"] == lev and c["kol"] == kol
               and not (abort_haric and (c.get("censored") or c.get("butce_yetersiz")))]
        out[lev] = round(statistics.mean(c["dogruluk"] for c in rel), 3) if rel else None
    return out


def aday_bant(cells, seviyeler=LEVELS):
    """n=1 eleme kuralı: Kol A'da ≥1 madde puanı farklı olan komşu seviye çiftleri."""
    madde_puan = {}
    for c in cells:
        if c["kol"] == "A":
            madde_puan[(c["madde"], c["seviye"], c["tekrar_no"])] = c["dogruluk"]
    maddeler = sorted({c["madde"] for c in cells if c["kol"] == "A"})
    lev_set = [l for l in seviyeler if any(c["seviye"] == l for c in cells)]
    bant = []
    for a, b in zip(lev_set, lev_set[1:]):
        fark_var = False
        for m in maddeler:
            pa = [madde_puan.get((m, a, r)) for r in (1,)]
            pb = [madde_puan.get((m, b, r)) for r in (1,)]
            if pa[0] is not None and pb[0] is not None and abs(pa[0] - pb[0]) > 1e-9:
                fark_var = True
        if fark_var:
            bant.append([a, b])
    return bant


def eslesmis_ga(cells, lo_lev, hi_lev, maddeler):
    """(madde, tekrar) eşleştirilmiş farkların %95 GA'sı; (ortalama, lo, hi, n)."""
    puan = {}
    for c in cells:
        if c["kol"] == "A":
            puan[(c["madde"], c["seviye"], c["tekrar_no"])] = c["dogruluk"]
    diffs = []
    for m in maddeler:
        tekrarlar = sorted({t for (mm, _l, t) in puan if mm == m})
        for t in tekrarlar:
            a, b = puan.get((m, lo_lev, t)), puan.get((m, hi_lev, t))
            if a is not None and b is not None:
                diffs.append(b - a)
    if not diffs:
        return None, None, None, 0
    ort = statistics.mean(diffs)
    lo, hi = _ci95(diffs)
    return round(ort, 3), (round(lo, 3) if lo is not None else None), \
        (round(hi, 3) if hi is not None else None), len(diffs)


def maliyet_by_level(cells, seviyeler=LEVELS):
    """seviye → madde başına ortalama süre (s) + ortalama toplam token (proxy)."""
    out = {}
    for lev in seviyeler:
        rel = [c for c in cells if c["seviye"] == lev and not c.get("censored")]
        if not rel:
            out[lev] = None
            continue
        sure = statistics.mean(c["sure_sec"] for c in rel)
        token = statistics.mean((c.get("reasoning_hacim") or 0) + c["icerik_karakter"]
                                for c in rel)
        out[lev] = {"sure_s": round(sure, 1), "hacim_proxy": round(token)}
    return out


def yan_etkiler(cells, seviyeler=LEVELS):
    out = {}
    for lev in seviyeler:
        rel = [c for c in cells if c["seviye"] == lev]
        if not rel:
            continue
        kol_b = [c for c in rel if c["kol"] == "B"]
        out[lev] = {
            "ortalama_icerik_karakter": round(statistics.mean(c["icerik_karakter"] for c in rel)),
            "bicim_bozulma": sum(1 for c in kol_b if c["dogruluk"] == 0.5),
            "bos_icerik": sum(1 for c in rel if c["icerik_karakter"] == 0),
            "bütçe_bayrak": sum(1 for c in rel if c.get("butce_yetersiz")),
            "ortalama_cache_orani": round(statistics.mean(
                [c["prefix_cache_orani"] for c in rel if c.get("prefix_cache_orani") is not None]
                or [0]), 3),
        }
    return out


def dirsek(acc, maliyet, seviyeler=LEVELS):
    """İki boyutlu dirsek — birleşik karar kuralı (açık):
    dirsek = son ≥0.5 puanlık komşu kazancın ulaştığı seviye (neon eşiği);
    hiç anlamlı kazanç yoksa ilk seviye. Maliyet eğrisi yan yana raporlanır;
    'pahalı dirsek' = dirsek hacmi ilk seviye hacminin >2 katıysa.
    İstatistiksel doğrulama (GA CI) burada değil bant/GA bölümündedir.
    """
    lev_set = [l for l in seviyeler if acc.get(l) is not None]
    if len(lev_set) < 2:
        return None
    last_sig = None
    for i in range(1, len(lev_set)):
        g = acc[lev_set[i]] - acc[lev_set[i - 1]]
        if g is not None and g >= GANES_ESIK_PUAN:
            last_sig = i
    idx = last_sig if last_sig is not None else 0
    dirsek_lev = lev_set[idx]
    pahali = False
    if maliyet.get(dirsek_lev) and maliyet.get(lev_set[0]):
        m0 = maliyet[lev_set[0]]["hacim_proxy"] or 0
        m1 = maliyet[dirsek_lev]["hacim_proxy"] or 0
        pahali = m0 > 0 and m1 > 2 * m0
    return {"dirsek": dirsek_lev, "pahali_dirsek": pahali,
            "kural": f"dirsek = son >= {GANES_ESIK_PUAN} puanlık kazancın ulaştığı seviye; "
                     f"maliyet eğrisi yan yana raporlanır (birleşik karar)"}


def oneri(model, acc, bant, ga_sonuc, n3_var, d=None):
    if not n3_var:
        return {"seviye_onerisi": None, "etiket": None,
                "not": "n=1 tarama — eğri/sıralama yazılmaz (D2 kuralı); aday bant: "
                       f"{bant}. İkinci tur n=3 bu bantta koşulur."}
    seviye = (d or {}).get("dirsek") or LEVELS[-1]
    return {"seviye_onerisi": seviye, "etiket": "HİPOTEZ — ajan rolüne genellenme "
            "doğrulama ister (regresyon kapısı: X/R1'de yeni kaldı yok + süre/tavan "
            "ihlali yok + artefakt teslimi tam)",
            "pahali_dirsek": bool((d or {}).get("pahali_dirsek")),
            "not": ROL_KOPRUSU_NOTU, "ga": ga_sonuc}


def analiz(cells_path):
    cells = load_cells(cells_path)
    modeller = sorted({c["model"] for c in cells})
    tekrar_maks = max((c.get("tekrar_no") or 1) for c in cells)
    n3_var = tekrar_maks >= 3
    sonuc = {"hucre_sayisi": len(cells), "n3_var": n3_var, "modeller": {}}
    for mid in modeller:
        mc = [c for c in cells if c["model"] == mid]
        seviyeler = [l for l in LEVELS if any(c["seviye"] == l for c in mc)]
        maddeler = sorted({c["madde"] for c in mc if c["kol"] == "A"})
        acc = accuracy_by_level(mc, "A", seviyeler)
        acc_abort_dahil = accuracy_by_level(mc, "A", seviyeler, abort_haric=False)
        bant = aday_bant(mc, seviyeler)
        maliyet = maliyet_by_level(mc, seviyeler)
        yan = yan_etkiler(mc, seviyeler)
        ga = {}
        if n3_var:
            for a, b in zip(seviyeler, seviyeler[1:]):
                ort, lo, hi, n = eslesmis_ga(mc, a, b, maddeler)
                ga[f"{a}->{b}"] = {
                    "ortalama_fark": ort, "ci95": [lo, hi], "n": n,
                    "yorum": ("ayrışma kanıtı yok (CI sıfırı içeriyor) — doygunluk "
                              "DEĞİL" if lo is not None and lo <= 0 <= hi else
                              ("ayrışma VAR" if lo is not None and lo > 0 else
                               ("ters yönde ayrışma" if hi is not None and hi < 0 else
                                "yetersiz veri"))),
                    "guc_bandi_ust_sinir": hi,
                }
        d = dirsek(acc, maliyet, seviyeler)
        o = oneri(mid, acc, bant, ga, n3_var, d)
        sonuc["modeller"][mid] = {
            "dogruluk_efor_eğrisi_abort_haric": acc,
            "dogruluk_efor_eğrisi_abort_dahil": acc_abort_dahil,
            "aday_bant_n1": bant,
            "maliyet_egrisi": maliyet,
            "yan_etkiler": yan,
            "ga_bant": ga if n3_var else None,
            "dirsek": d,
            "oneri": o,
        }
    return sonuc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cells", required=True, help="run_d.py cells.jsonl yolu")
    ap.add_argument("--out", default="", help="çıktı json (boş=cells yanına analyze.json)")
    args = ap.parse_args()
    sonuc = analiz(args.cells)
    out = args.out or os.path.join(os.path.dirname(args.cells), "analyze.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False, indent=2)

    lines = ["# D serisi — D3 analizi", ""]
    for mid, m in sonuc["modeller"].items():
        lines += [f"## {mid}", "",
                  f"- Doğruluk–efor eğrisi (abort hariç): {m['dogruluk_efor_eğrisi_abort_haric']}",
                  f"- Aday bant (n=1 eleme): {m['aday_bant_n1']}",
                  f"- Maliyet eğrisi: {m['maliyet_egrisi']}",
                  f"- Dirsek: {m['dirsek']}", ""]
        if m["ga_bant"]:
            lines.append("- Bant GA (n≥3):")
            for k, v in m["ga_bant"].items():
                lines.append(f"  - {k}: fark {v['ortalama_fark']} CI {v['ci95']} n={v['n']} → {v['yorum']}")
        lines += ["", f"> {ROL_KOPRUSU_NOTU}", ""]
    md = out.replace(".json", ".md")
    with open(md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"analiz: {out}\nmd: {md}")


if __name__ == "__main__":
    main()