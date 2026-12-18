#!/usr/bin/env python3
"""Skorlama + rapor: JSON bataryasi, eksenler, yazma, logprob proxy, eslestirilmis istatistik."""
import argparse
import glob
import json
import math
import os
import statistics as st
from collections import defaultdict

SHORT = {"qwen38_ud_q2_kxl_nomtp_262k": "Q2", "qwen38_ud_q4_kxl_nomtp_262k": "Q4",
         "qwen38_ud_q8_kxl_nomtp_248k": "Q8"}


def lab(m, phases=None):
    s = m.lower().replace("-", "_").replace(".", "_")
    if s in SHORT:
        return SHORT[s]
    return s[:12]


def load(run_dir):
    rows = defaultdict(list)
    for f in glob.glob(os.path.join(run_dir, "*", "*.jsonl")):
        if any(x in os.path.basename(f) for x in (".superseded.", ".broken.", ".dupes.")):
            continue
        for line in open(f, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            rows[r.get("phase")].append(r)
    return rows


def binom_cdf(n, k):
    return sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)


def mcnemar(a, b):
    """a,b: eslesmis 0/1 listeleri. Iki yonlu kesin p."""
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    n01 = sum(1 for x, y in pairs if x == 1 and y == 0)
    n10 = sum(1 for x, y in pairs if x == 0 and y == 1)
    n = n01 + n10
    if n == 0:
        return None, n01, n10
    return round(min(1.0, 2 * binom_cdf(n, min(n01, n10))), 4), n01, n10


def wilson(k, n):
    if not n:
        return (0.0, 0.0)
    p = k / n
    z = 1.96
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (round(100 * (c - m) / d, 1), round(100 * (c + m) / d, 1))


def median(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 1) if xs else None


def pct(k, n):
    return round(100.0 * k / n, 1) if n else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    rows = load(a.run)
    models = sorted({r["model"] for ph in rows for r in rows[ph]})
    L = [("Model", "n", "JSON strict %", "alan doğruluğu %", "reasoning tok (med)", "reasoning sn (med)",
          "içerik tok (med)", "kesilen %")]
    out = []
    out.append("# Quant Arıza Haritası — koşu raporu\n")
    out.append("Koşu: `%s` · modeller: %s\n" % (a.run, ", ".join(models)))

    # ---- 1. JSON bataryasi
    out.append("\n## 1. JSON bataryası\n")
    out.append("| model | görev | kol | n | strict JSON % | alan doğruluğu % | kesilen | reasoning tok (med) | reasoning sn (med) |")
    out.append("|---|---|---|---|---|---|---|---|---|")
    per_task = defaultdict(list)
    for r in rows.get("json", []):
        per_task[(r["model"], r["json_task"], r["arm"])].append(r)
    json_summary = {}
    for (m, tid, arm), rs in sorted(per_task.items()):
        n = len(rs)
        strict = sum(1 for r in rs if r.get("json_strict"))
        okf = sum(r.get("ok", 0) for r in rs)
        nf = sum(r.get("n_fields", 0) for r in rs) or 1
        cut = sum(1 for r in rs if r.get("finish") in ("length", "time_abort") or r.get("aborted"))
        out.append("| %s | %s | %s | %d | %.0f | %.0f | %d | %s | %s |" % (
            lab(m), tid, arm, n, pct(strict, n), pct(okf, nf), cut,
            median([r.get("reasoning_tokens_exact") for r in rs]),
            median([r.get("reasoning_sec") for r in rs])))
        json_summary[(m, tid, arm)] = {"n": n, "strict": strict, "ok": okf, "fields": nf, "cut": cut}

    # ---- 2. Eksenler
    out.append("\n## 2. Arıza eksenleri\n")
    out.append("| eksen | " + " | ".join(lab(m) for m in models) + " |")
    out.append("|---|" + "---|" * len(models))
    axes = defaultdict(lambda: defaultdict(list))
    for r in rows.get("axes", []):
        axes[r["axis"]][r["model"]].append(r)
    for ax in sorted(axes):
        cells = []
        for m in models:
            rs = axes[ax].get(m, [])
            if not rs:
                cells.append("-")
                continue
            if ax == "f4_length":
                inr = sum(1 for r in rs if r.get("len_in_range"))
                cells.append("%d/%d aralık · kelime med %s" % (inr, len(rs), median([r.get("words") for r in rs])))
            elif ax == "f8_tools":
                cells.append("%.0f%% (n=%d)" % (pct(sum(r.get("ok", 0) for r in rs), len(rs)), len(rs)))
            else:
                okf = sum(r.get("ok", 0) for r in rs)
                nf = sum(r.get("n_fields", 0) for r in rs) or 1
                cells.append("%.0f%% (n=%d)" % (pct(okf, nf), len(rs)))
        out.append("| %s | %s |" % (ax, " | ".join(cells)))

    # ---- 3. Yazma
    out.append("\n## 3. Yazma (sınırsız bütçe)\n")
    out.append("| model | görev | n | kelime (med) | aralıkta % | başlık 4/4 % | JSON son satır % | reasoning tok (med) | reasoning sn (med) | toplam sn (med) | kesilen |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|")
    wr = defaultdict(list)
    for r in rows.get("write", []):
        wr[(r["model"], r["task"])].append(r)
    for (m, t), rs in sorted(wr.items()):
        n = len(rs)
        out.append("| %s | %s | %d | %s | %.0f | %.0f | %.0f | %s | %s | %s | %d |" % (
            lab(m), t, n, median([r.get("words") for r in rs]),
            pct(sum(1 for r in rs if r.get("len_in_range")), n),
            pct(sum(1 for r in rs if r.get("headings_ok")), n),
            pct(sum(1 for r in rs if r.get("json_ok")), n),
            median([r.get("reasoning_tokens_exact") for r in rs]),
            median([r.get("reasoning_sec") for r in rs]),
            median([r.get("total_sec") for r in rs]),
            sum(1 for r in rs if r.get("aborted"))))

    # ---- 4. logprob proxy
    lps = rows.get("logprob", [])
    if lps:
        out.append("\n## 4. Mekanik proxy (greedy logprob)\n")
        out.append("| model | mean logprob | ppl proxy | n token |")
        out.append("|---|---|---|---|")
        bym = defaultdict(list)
        for r in lps:
            bym[r["model"]].append(r)
        for m in models:
            rs = bym.get(m, [])
            if rs:
                out.append("| %s | %s | %s | %s |" % (lab(m), median([r.get("mean_logprob") for r in rs]),
                                                      median([r.get("perplexity_proxy") for r in rs]),
                                                      median([r.get("n_tokens") for r in rs])))
        ref = [m for m in models if lab(m) == "Q8"]
        if ref:
            refm = ref[0]
            refmap = {r["task"]: r.get("tokens") or [] for r in bym[refm]}
            out.append("\nQ8'e göre greedy pozisyon uyumu (ilk min(len) token):\n")
            out.append("| model | uyum % |")
            out.append("|---|---|")
            for m in models:
                if m == refm:
                    continue
                tot = same = 0
                for r in bym[m]:
                    t = r.get("tokens") or []
                    u = refmap.get(r["task"]) or []
                    k = min(len(t), len(u))
                    tot += k
                    same += sum(1 for i in range(k) if t[i] == u[i])
                out.append("| %s | %.1f |" % (lab(m), pct(same, tot) if tot else 0))

    # ---- 5. eslestirilmis karsilastirma
    out.append("\n## 5. Eşleştirilmiş karşılaştırma (JSON strict)\n")
    out.append("| görev/kol | çift | A ok | B ok | A>B | B>A | McNemar p |")
    out.append("|---|---|---|---|---|---|---|")
    keys = sorted({(tid, arm) for (_m, tid, arm) in per_task})
    for tid, arm in keys:
        for i in range(len(models)):
            for j in range(i + 1, len(models)):
                A = {r["repeat"]: int(bool(r.get("json_strict"))) for r in per_task.get((models[i], tid, arm), [])}
                B = {r["repeat"]: int(bool(r.get("json_strict"))) for r in per_task.get((models[j], tid, arm), [])}
                reps = sorted(set(A) & set(B))
                if not reps:
                    continue
                av = [A[k] for k in reps]
                bv = [B[k] for k in reps]
                p, n01, n10 = mcnemar(av, bv)
                out.append("| %s/%s | %s-%s | %d/%d | %d/%d | %d | %d | %s |" % (
                    tid, arm, lab(models[i]), lab(models[j]), sum(av), len(reps), sum(bv), len(reps),
                    n01, n10, "-" if p is None else p))

    # ---- 6. kesme / hata ozeti
    allrows = [r for ph in rows for r in rows[ph]]
    ab = sum(1 for r in allrows if r.get("aborted"))
    ln = sum(1 for r in allrows if r.get("finish") == "length")
    out.append("\n## 6. Kesme ve hata özeti\n")
    out.append("- satır: %d · aborted: %d · finish=length: %d" % (len(allrows), ab, ln))
    errs = defaultdict(int)
    for r in allrows:
        f = str(r.get("finish"))
        if f.startswith("error") or f in ("None", "null"):
            errs[f] += 1
    if errs:
        out.append("- hatalar: " + ", ".join("%s=%d" % (k, v) for k, v in errs.items()))
    out.append("\n## 7. KLD (P1)\n")
    out.append("Sunucuda `llama-perplexity` (build 1431) `--help` dahi segfault veriyor; alternatif build yok. "
               "P1 mekanik ölçümü atlandı, yerine §4 logprob proxy koşuldu. Sunucu tarafı düzeltilirse "
               "`kld_ladder.sh` ile ayrıca çalıştırılabilir.\n")

    text = "\n".join(out)
    outp = a.out or os.path.join(a.run, "rapor.md")
    os.makedirs(os.path.dirname(outp), exist_ok=True)
    open(outp, "w", encoding="utf-8").write(text + "\n")
    print(text)
    print("\nRAPOR:", outp)


if __name__ == "__main__":
    main()
