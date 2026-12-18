#!/usr/bin/env python3
"""analyze_m.py — M serisi analizi (PRD: docs/prd-m-serisi-20261211.md §5-§6).

Girdi: results/m_<run>/cells.jsonl. Model başına seviye tablosu, doğru-sonuca-maliyet
okuması, ön-kayıtlı karar kuralı (adaylık → %15 marj + GA), H1a/H1b okumaları.
n<3'te sıralama YOK; yalnız tanımlayıcı tablo + sinyal etiketi.
"""

import argparse
import json
import os
import statistics
import sys

T_CRIT = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447,
          7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228, 11: 2.201, 12: 2.179,
          15: 2.131, 20: 2.086, 30: 2.042}


def t_crit(df):
    if df in T_CRIT:
        return T_CRIT[df]
    keys = sorted(T_CRIT)
    for k in keys:
        if df <= k:
            return T_CRIT[k]
    return 1.96


def load_cells(run_dir):
    path = os.path.join(run_dir, "cells.jsonl") if os.path.isdir(run_dir) else run_dir
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def etkin_puan(c):
    """Sansürlü / geçersiz hücre başarı oranında başarısız sayılır (PRD §5)."""
    if c.get("censored") or not c.get("gecerli"):
        return 0.0
    return float(c.get("puan") or 0.0)


def summarize(cells, model, level):
    cs = [c for c in cells if c["model"] == model and c["seviye"] == level]
    if not cs:
        return None
    ok = [c for c in cs if c.get("gecerli") and not c.get("censored")]
    toks = [c["marjinal_token"] for c in ok if c.get("marjinal_token") is not None]
    return {
        "model": model, "seviye": level, "n": len(cs), "n_gecerli": len(ok),
        "tekrar_sayisi": len({c.get("tekrar_no") for c in cs}),
        "gecersiz": sum(1 for c in cs if not c.get("gecerli")),
        "sansur_orani": round(sum(1 for c in cs if c.get("censored")) / len(cs), 3),
        "medyan_puan": round(statistics.median([etkin_puan(c) for c in cs]), 2),
        "medyan_marjinal_token": round(statistics.median(toks), 0) if toks else None,
        "medyan_tur": round(statistics.median([c.get("total_turns") or 0 for c in ok]), 1) if ok else None,
        "medyan_yazma": round(statistics.median([c.get("yazma_sayisi") or 0 for c in ok]), 1) if ok else None,
        "medyan_hata_sonrasi_tur":
            round(statistics.median([c.get("hata_sonrasi_tur") or 0 for c in ok]), 1) if ok else None,
        "medyan_sure": round(statistics.median([c.get("sure_sec") or 0 for c in ok]), 0) if ok else None,
        "medyan_cache": (round(statistics.median(
            [c["cache_hit_ratio"] for c in ok if c.get("cache_hit_ratio") is not None]), 3)
            if any(c.get("cache_hit_ratio") is not None for c in ok) else None),
        "max_turns_hit": sum(1 for c in cs if c.get("hit_max_turns")),
    }


def paired_ci(diffs):
    """Eşleştirilmiş farklar için ort. ± t·sd/√n (PRD §6.4)."""
    n = len(diffs)
    if n < 2:
        return {"n": n, "ort": (diffs[0] if diffs else None), "lo": None, "hi": None}
    m = statistics.mean(diffs)
    sd = statistics.stdev(diffs)
    se = sd / (n ** 0.5)
    t = t_crit(n - 1)
    return {"n": n, "ort": round(m, 1), "lo": round(m - t * se, 1), "hi": round(m + t * se, 1)}


def paired_diffs(cells, model, lv_a, lv_b, key="marjinal_token"):
    """(görev, tekrar) eşleştirilmiş fark: lv_b − lv_a. Sansürsüz hücreler."""
    idx = {}
    for c in cells:
        if c["model"] != model or c.get("censored") or not c.get("gecerli"):
            continue
        idx.setdefault(c["seviye"], {})[(c["gorev"], c["tekrar_no"])] = c.get(key)
    a, b = idx.get(lv_a, {}), idx.get(lv_b, {})
    return [b[k] - a[k] for k in sorted(set(a) & set(b)) if b[k] is not None and a[k] is not None]


def decide(groups, min_gap=0.15, puan_tol=2.5, sansur_esik=0.10, n_istatistik=3):
    """Ön-kayıtlı karar kuralı. groups: {level: summarize() çıktısı}."""
    live = {k: v for k, v in groups.items() if v and v["n_gecerli"] > 0}
    if not live:
        return {"karar": "veri yok"}
    best = max(v["medyan_puan"] for v in live.values())
    aday = {k: v for k, v in live.items()
            if v["medyan_puan"] >= best - puan_tol and v["sansur_orani"] < sansur_esik}
    if not aday:
        return {"karar": "uygun seviye yok",
                "not": f"sansür oranı ≥{sansur_esik:.0%} ya da puan farkı >{puan_tol}",
                "en_iyi_puan": best}
    sirali = sorted(aday.items(), key=lambda kv: kv[1]["medyan_marjinal_token"] or 10 ** 12)
    if len(sirali) == 1:
        return {"karar": "tek aday", "seviye": sirali[0][0], "adaylar": [sirali[0][0]]}
    (k1, v1), (k2, v2) = sirali[0], sirali[1]
    t1, t2 = v1["medyan_marjinal_token"], v2["medyan_marjinal_token"]
    gap = (t2 - t1) / t2 if t2 else None
    out = {"seviye": k1, "ikinci": k2, "adaylar": [k for k, _ in sirali],
           "marj": round(gap, 3) if gap is not None else None,
           "token": {k1: t1, k2: t2}}
    n_min = min(v1["tekrar_sayisi"], v2["tekrar_sayisi"])
    if gap is None or gap < min_gap:
        out["karar"] = "ayrışma kanıtı yok"
        out["not"] = f"marj %{gap:.1%} < %{min_gap:.0%}" if gap is not None else "token eksik"
        return out
    if n_min < n_istatistik:
        out["karar"] = "sinyal (n<3, sıralama değil)"
        return out
    diffs = paired_diffs(groups[k1]["_cells"], v1["model"], k1, k2) if v1.get("_cells") else []
    ci = paired_ci(diffs)
    out["ga"] = ci
    if ci["lo"] is None or ci["lo"] <= 0:
        out["karar"] = "ayrışma kanıtı yok"
        out["not"] = "eşleştirilmiş farkın %95 GA'sı sıfırı dışlamıyor"
        return out
    out["karar"] = "kazanan"
    return out


def h_okumalari(cells, model, levels, groups):
    """H1a: low vs orta seviye · H1b: en yüksek vs orta seviye (PRD §2)."""
    out = {}
    if not levels:
        return out
    orta = levels[1] if len(levels) > 1 else levels[0]
    alt, ust = levels[0], levels[-1]
    if orta in groups and alt in groups and groups[orta] and groups[alt]:
        out["H1a"] = {
            "karsilastirma": f"{alt} vs {orta}",
            "puan_farki": round(groups[alt]["medyan_puan"] - groups[orta]["medyan_puan"], 2),
            "token_farki_pct": (round((groups[alt]["medyan_marjinal_token"]
                                       / groups[orta]["medyan_marjinal_token"] - 1) * 100, 1)
                                if groups[alt]["medyan_marjinal_token"]
                                and groups[orta]["medyan_marjinal_token"] else None),
        }
    if ust in groups and orta in groups and groups[ust] and groups[orta]:
        tu = groups[ust]["medyan_marjinal_token"]
        to = groups[orta]["medyan_marjinal_token"]
        out["H1b"] = {
            "karsilastirma": f"{ust} vs {orta}",
            "token_orani": round(tu / to, 2) if tu and to else None,
            "puan_farki": round(groups[ust]["medyan_puan"] - groups[orta]["medyan_puan"], 2),
            "esik": "oran ≥1.3 VE puan farkı ≤2.5",
        }
    return out


def _fmt(v, w):
    s = "-" if v is None else str(v)
    return s.ljust(w)


def report(cells, out=sys.stdout):
    models = sorted({c["model"] for c in cells})
    levels_cfg = {}
    cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "probes", "m_series", "config.json")
    if os.path.exists(cfg_path):
        levels_cfg = json.load(open(cfg_path, encoding="utf-8")).get("levels", {})

    print("M SERİSİ — reasoning modu (doğru sonuca ulaşma maliyeti)", file=out)
    print(f"hücre: {len(cells)} · model: {len(models)}", file=out)
    for mid in models:
        levels = [lv for lv in (levels_cfg.get(mid) or []) if any(
            c["model"] == mid and c["seviye"] == lv for c in cells)]
        if not levels:
            levels = sorted({c["seviye"] for c in cells if c["model"] == mid})
        groups = {}
        for lv in levels:
            g = summarize(cells, mid, lv)
            if g:
                g["_cells"] = cells
                groups[lv] = g
        print(f"\n== {mid}  (seviyeler: {', '.join(levels)})", file=out)
        hdr = ("seviye", "n", "geçerli", "sansür", "puan", "marjinal_tok", "tur", "yazma",
               "hata_son_tur", "süre_s", "cache")
        widths = (7, 4, 8, 7, 6, 13, 6, 7, 13, 8, 6)
        print("  " + " ".join(_fmt(h, w) for h, w in zip(hdr, widths)), file=out)
        for lv in levels:
            g = groups.get(lv)
            if not g:
                continue
            row = (lv, g["n"], g["n_gecerli"], f"{g['sansur_orani']:.0%}", g["medyan_puan"],
                   g["medyan_marjinal_token"], g["medyan_tur"], g["medyan_yazma"],
                   g["medyan_hata_sonrasi_tur"], g["medyan_sure"], g["medyan_cache"])
            print("  " + " ".join(_fmt(v, w) for v, w in zip(row, widths)), file=out)
        d = decide(groups)
        print(f"  KARAR: {d.get('karar')}"
              + (f" → {d['seviye']}" if d.get("seviye") else "")
              + (f" | marj %{d['marj']:.1%}" if d.get("marj") is not None else "")
              + (f" | GA {d['ga']['lo']}…{d['ga']['hi']}" if d.get("ga") else "")
              + (f" | {d['not']}" if d.get("not") else ""), file=out)
        h = h_okumalari(cells, mid, levels, groups)
        for key in ("H1a", "H1b"):
            if key in h:
                print(f"  {key}: " + " · ".join(f"{k}={v}" for k, v in h[key].items()), file=out)
        mt = sum(g["max_turns_hit"] for g in groups.values())
        if mt:
            print(f"  not: {mt} hücrede max_turns aşıldı (düzeltme döngüsü kısıtlanmış olabilir)",
                  file=out)


def selftest():
    def mk(model, lv, puan, tok, task="T1", r=1, censored=False, gecerli=True):
        return {"model": model, "seviye": lv, "puan": puan, "marjinal_token": tok,
                "gorev": task, "tekrar_no": r, "censored": censored, "gecerli": gecerli,
                "total_turns": 5, "yazma_sayisi": 2, "hata_sonrasi_tur": 1,
                "sure_sec": 60, "cache_hit_ratio": 0.5, "hit_max_turns": False}

    # %20 marj, n=3 → kazanan
    cells = []
    for r in (1, 2, 3):
        for t in ("T1", "T2", "T3"):
            cells += [mk("m", "low", 25, 5000, t, r), mk("m", "medium", 25, 4000, t, r),
                      mk("m", "xhigh", 25, 9000, t, r)]
    g = {lv: summarize(cells, "m", lv) for lv in ("low", "medium", "xhigh")}
    for lv in g:
        g[lv]["_cells"] = cells
    d = decide(g)
    assert d["karar"] == "kazanan" and d["seviye"] == "medium", d

    # %5 marj → ayrışma yok
    cells2 = [dict(c) if c["seviye"] != "low" else dict(c, marjinal_token=4200) for c in cells]
    g2 = {lv: summarize(cells2, "m", lv) for lv in ("low", "medium", "xhigh")}
    for lv in g2:
        g2[lv]["_cells"] = cells2
    assert decide(g2)["karar"] == "ayrışma kanıtı yok", decide(g2)

    # sansür oranı %50 olan seviye aday olamaz
    cells3 = []
    for r in (1, 2):
        for t in ("T1", "T2"):
            cells3 += [mk("m", "medium", 25, 4000, t, r),
                       mk("m", "xhigh", 25, 3000, t, r, censored=True)]
    g3 = {lv: summarize(cells3, "m", lv) for lv in ("medium", "xhigh")}
    for lv in g3:
        g3[lv]["_cells"] = cells3
    assert decide(g3)["karar"] == "tek aday" and decide(g3)["seviye"] == "medium", decide(g3)

    # puan farkı 5 → düşük puanlı seviye aday değil
    cells4 = [dict(c) if c["seviye"] != "low" else dict(c, puan=20) for c in cells]
    g4 = {lv: summarize(cells4, "m", lv) for lv in ("low", "medium", "xhigh")}
    for lv in g4:
        g4[lv]["_cells"] = cells4
    assert "low" not in decide(g4)["adaylar"], decide(g4)

    # geçersiz hücre (tool yok) başarısız sayılır
    assert etkin_puan(mk("m", "low", 25, 100, gecerli=False)) == 0.0
    print("SELFTEST OK — maliyet/karar/GA/sansür kuralları")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--cells", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        return
    src = args.cells or args.run_dir
    if not src:
        print("HATA: --run-dir veya --cells ver")
        sys.exit(1)
    cells = load_cells(src)
    if args.json:
        models = sorted({c["model"] for c in cells})
        print(json.dumps({m: {lv: summarize(cells, m, lv) for lv in sorted(
            {c["seviye"] for c in cells if c["model"] == m})} for m in models},
            ensure_ascii=False, indent=2))
        return
    report(cells)


if __name__ == "__main__":
    main()
