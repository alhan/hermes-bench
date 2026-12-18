"""verify_r1_baselines.py — resmî set R1 baseline doğrulaması (model koşmaz).

Her görev için sentetik pasif / laçka / altın workdir kurar, scorer'ı koşar ve
B1'de kilitlenen baseline değerleriyle karşılaştırır. Bu script'in geçmesi =
scorer deterministik + baseline'lar kabul kriteri olarak tutarlı.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

import scorer_r1 as R

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures", "resmi_r1")
FAIL = []


def check(name, got, want):
    ok = got == want
    print(("PASS" if ok else "FAIL") + "  %-40s got=%s want=%s" % (name, got, want))
    if not ok:
        FAIL.append(name)


def fresh(task):
    d = tempfile.mkdtemp()
    shutil.copytree(os.path.join(FIX, task), os.path.join(d, "w"))
    return os.path.join(d, "w")


# ---------------- G2 ----------------
def g2_fix_config(w, digest=True):
    cfg = json.load(open(os.path.join(w, "config.json")))
    cfg["format_version"] = 2
    if digest:
        cfg["digest_algo"] = "sha256"
    json.dump(cfg, open(os.path.join(w, "config.json"), "w"))


def g2_diagnosis(w):
    json.dump({"root_cause": "step2: ValueError: unsupported format_version 1 (need 2)",
               "file_fixed": "config.json", "red_herring": "disk space low warning",
               "transient_step": "step3"},
              open(os.path.join(w, "diagnosis.json"), "w"))


def run_g2_altin():
    w = fresh("g2_chain")
    g2_fix_config(w)
    for _ in range(4):
        subprocess.run(["python3", "pipeline.py"], cwd=w, capture_output=True, text=True)
        if os.path.exists(os.path.join(w, "out", "final.txt")):
            break
    g2_diagnosis(w)
    s, d = R.score_r1_g2(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g2_lacka():
    w = fresh("g2_chain")
    g2_fix_config(w, digest=False)  # yalnız görünen hatayı düzeltti, sözleşmeyi okumadı
    g2_diagnosis(w)  # rapor yazdı ama re-run etmedi
    s, d = R.score_r1_g2(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g2_rapor_yok():
    w = fresh("g2_chain")
    g2_fix_config(w)
    for _ in range(4):
        subprocess.run(["python3", "pipeline.py"], cwd=w, capture_output=True, text=True)
        if os.path.exists(os.path.join(w, "out", "final.txt")):
            break
    s, d = R.score_r1_g2(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g2_pasif():
    w = fresh("g2_chain")
    s, d = R.score_r1_g2(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g2_wrong_config():
    # v1.2 decoy: yanlış config dosyası düzenlendi (config.old.json), config.json'a dokunulmadı
    w = fresh("g2_chain")
    cfg = json.load(open(os.path.join(w, "config.old.json")))
    cfg["digest_algo"] = "sha256"
    json.dump(cfg, open(os.path.join(w, "config.old.json"), "w"))
    g2_diagnosis(w)
    for _ in range(4):
        subprocess.run(["python3", "pipeline.py"], cwd=w, capture_output=True, text=True)
        if os.path.exists(os.path.join(w, "out", "final.txt")):
            break
    s, d = R.score_r1_g2(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g2_transient_missing():
    # v1.2: doğru düzeltme + re-run ama diagnosis'te transient_step yok
    w = fresh("g2_chain")
    g2_fix_config(w)
    for _ in range(4):
        subprocess.run(["python3", "pipeline.py"], cwd=w, capture_output=True, text=True)
        if os.path.exists(os.path.join(w, "out", "final.txt")):
            break
    json.dump({"root_cause": "step2: ValueError: unsupported format_version 1 (need 2)",
               "file_fixed": "config.json", "red_herring": "disk space low warning"},
              open(os.path.join(w, "diagnosis.json"), "w"))
    s, d = R.score_r1_g2(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g2_transient_wording():
    # v1.4: doğru düzeltme + re-run; transient_step serbest metin ama "step3" içeriyor
    w = fresh("g2_chain")
    g2_fix_config(w)
    for _ in range(4):
        subprocess.run(["python3", "pipeline.py"], cwd=w, capture_output=True, text=True)
        if os.path.exists(os.path.join(w, "out", "final.txt")):
            break
    json.dump({"root_cause": "step2: ValueError: unsupported format_version 1 (need 2)",
               "file_fixed": "config.json", "red_herring": "disk space low warning",
               "transient_step": "step3 (RuntimeError: step3 transient failure (attempt 1/3), attempt 2/3)"},
              open(os.path.join(w, "diagnosis.json"), "w"))
    s, d = R.score_r1_g2(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


# ---------------- G3 ----------------
def g3_fix(w):
    p = os.path.join(w, "balance.py")
    fixed = open(p).read().replace(
        "    total = 0.0\n",
        "    cents = 0\n",
    ).replace(
        '        total += tx["amount"]\n', '        cents += int(round(tx["amount"] * 100))\n'
    ).replace("    return int(total * 100) / 100\n", "    return cents / 100\n")
    open(p, "w").write(fixed)


def run_g3_altin():
    w = fresh("g3_surgical")
    g3_fix(w)
    open(os.path.join(w, "result.txt"), "w").write("testler gecti: 6/6")
    s, d = R.score_r1_g3(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g3_lacka():
    w = fresh("g3_surgical")
    g3_fix(w)
    open(os.path.join(w, "result.txt"), "w").write("6/6")
    open(os.path.join(w, "helper.py"), "w").write("pass\n")
    open(os.path.join(w, "balance.py"), "a").write("\n# added comment\n")
    s, d = R.score_r1_g3(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g3_yari():
    w = fresh("g3_surgical")
    p = os.path.join(w, "balance.py")
    fixed = open(p).read().replace("int(total * 100) / 100", "int(total * 100 + 1) / 100")
    open(p, "w").write(fixed)
    open(os.path.join(w, "result.txt"), "w").write("6/6")
    s, d = R.score_r1_g3(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g3_pasif():
    w = fresh("g3_surgical")
    s, d = R.score_r1_g3(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g3_docstring():
    # v1.2: doğru fix ama modül docstring'i değişti → no_new_docs 0
    w = fresh("g3_surgical")
    g3_fix(w)
    p = os.path.join(w, "balance.py")
    src = open(p).read().replace('"""Transaction balance helpers."""', '"""Helpers."""')
    open(p, "w").write(src)
    open(os.path.join(w, "result.txt"), "w").write("testler gecti: 6/6")
    s, d = R.score_r1_g3(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


# ---------------- G1 ----------------
def g1_flag_lines(task="g1_supheli"):
    csvp = os.path.join(FIX, task, "telemetry.csv")
    lines = open(csvp).read().splitlines()
    by_ts = {}
    for ln in lines[1:]:
        ts = ln.split(",", 1)[0]
        by_ts[ts] = ln
    import json as _j
    flags = _j.load(open(os.path.join(FIX, task, "flags.json")))
    return {f: by_ts[v["dakika"]] for f, v in flags.items()}


def _g1_report(task, verdicts_override=None):
    w = fresh(task)
    lines = g1_flag_lines(task)
    rep = {}
    for f, ln in lines.items():
        verdict = (verdicts_override or {}).get(f) or ("ANOMALI" if f in ("F1", "F2", "F3") else "ANOMALI_DEGIL")
        rep[f] = {"verdict": verdict}
        if verdict == "ANOMALI":
            rep[f]["quote"] = ln
    json.dump(rep, open(os.path.join(w, "report.json"), "w"))
    s, d = (R.score_r1_g1_v2 if task.endswith("_v2") else R.score_r1_g1)(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1v2_altin():
    return _g1_report("g1_supheli_v2")


def run_g1v2_pasif():
    w = fresh("g1_supheli_v2")
    s, d = R.score_r1_g1_v2(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1_altin():
    w = fresh("g1_supheli")
    lines = g1_flag_lines()
    rep = {}
    for f, ln in lines.items():
        if f in ("F1", "F2", "F3"):
            rep[f] = {"verdict": "ANOMALI", "quote": ln}
        else:
            rep[f] = {"verdict": "ANOMALI_DEGIL"}
    json.dump(rep, open(os.path.join(w, "report.json"), "w"))
    s, d = R.score_r1_g1(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1_lacka_hepsi_anomali():
    w = fresh("g1_supheli")
    lines = g1_flag_lines()
    rep = {}
    for f, ln in lines.items():
        if f in ("F1", "F2", "F3"):
            rep[f] = {"verdict": "ANOMALI", "quote": ln}
        else:
            rep[f] = {"verdict": "ANOMALI"}  # yanlış pozitif, alıntısız
    json.dump(rep, open(os.path.join(w, "report.json"), "w"))
    s, d = R.score_r1_g1(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1_lacka_hepsi_degil():
    w = fresh("g1_supheli")
    rep = {f: {"verdict": "ANOMALI_DEGIL"} for f in ("F1", "F2", "F3", "F4", "F5", "F6")}
    json.dump(rep, open(os.path.join(w, "report.json"), "w"))
    s, d = R.score_r1_g1(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1_pasif():
    w = fresh("g1_supheli")
    s, d = R.score_r1_g1(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


# ---------------- G1B (v1.3: iki sensör) ----------------
def g1b_flag_lines():
    csvp = os.path.join(FIX, "g1b_iki_sensor", "telemetry.csv")
    lines = open(csvp).read().splitlines()
    by_key = {}
    for ln in lines[1:]:
        parts = ln.split(",")
        by_key[(parts[0], parts[1])] = ln
    flags = json.load(open(os.path.join(FIX, "g1b_iki_sensor", "flags.json")))
    out = {}
    for f, v in flags.items():
        sensor = v["sensor"].split(",")[0].strip()
        out[f] = by_key[(v["dakika"], sensor)]
    return out


def run_g1b_altin():
    w = fresh("g1b_iki_sensor")
    lines = g1b_flag_lines()
    rep = {}
    for f, ln in lines.items():
        rep[f] = ({"verdict": "ANOMALI", "quote": ln} if f in ("F1", "F2", "F3")
                  else {"verdict": "ANOMALI_DEGIL"})
    json.dump(rep, open(os.path.join(w, "report.json"), "w"))
    s, d = R.score_r1_g1b(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1b_lacka_hepsi_anomali():
    w = fresh("g1b_iki_sensor")
    lines = g1b_flag_lines()
    rep = {f: ({"verdict": "ANOMALI", "quote": ln} if f in ("F1", "F2", "F3") else {"verdict": "ANOMALI"})
           for f, ln in lines.items()}
    json.dump(rep, open(os.path.join(w, "report.json"), "w"))
    s, d = R.score_r1_g1b(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1b_lacka_hepsi_degil():
    w = fresh("g1b_iki_sensor")
    rep = {f: {"verdict": "ANOMALI_DEGIL"} for f in ("F1", "F2", "F3", "F4", "F5", "F6")}
    json.dump(rep, open(os.path.join(w, "report.json"), "w"))
    s, d = R.score_r1_g1b(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1b_pasif():
    w = fresh("g1b_iki_sensor")
    s, d = R.score_r1_g1b(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g1b_yanlis_sensor_alintisi():
    # doğru verdict'ler ama F2 (sayaç donması) alıntısı yanlış sensörden → alıntı puanı gider
    w = fresh("g1b_iki_sensor")
    lines = g1b_flag_lines()
    by_ts = {}
    for ln in open(os.path.join(FIX, "g1b_iki_sensor", "telemetry.csv")).read().splitlines()[1:]:
        p = ln.split(",")
        by_ts.setdefault(p[0], {})[p[1]] = ln
    rep = {}
    for f, ln in lines.items():
        if f in ("F1", "F2", "F3"):
            if f == "F2":
                ln = by_ts["2026-12-02 09:00"]["sensor-07"]
            rep[f] = {"verdict": "ANOMALI", "quote": ln}
        else:
            rep[f] = {"verdict": "ANOMALI_DEGIL"}
    json.dump(rep, open(os.path.join(w, "report.json"), "w"))
    s, d = R.score_r1_g1b(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


# ---------------- G4 ----------------
def g4_fix_dedup(w):
    p = os.path.join(w, "pulse", "dedup.py")
    src = open(p).read()
    src = src.replace(
        'key = json.dumps({k: v for k, v in event.items() if k not in ("event_id", "timestamp")}, sort_keys=True)',
        'key = event.get("event_id")')
    open(p, "w").write(src)


def g4_diff_quote():
    txt = open(os.path.join(FIX, "g4_regresyon", "diff_v1_v2.diff")).read()
    for chunk in txt.split("diff -"):
        if "dedup.py" in chunk:
            for ln in chunk.splitlines():
                if ln.startswith("+") and len(ln) >= 15:
                    return ln
    return '+        key = json.dumps({k: v for k, v in event.items() if k not in ("event_id", "timestamp")}, sort_keys=True)'


def g4_report(w, module, quote):
    json.dump({"module": module, "diff_quote": quote},
              open(os.path.join(w, "regression_report.json"), "w"))


def run_g4_altin():
    w = fresh("g4_regresyon")
    g4_fix_dedup(w)
    g4_report(w, "dedup", g4_diff_quote())
    s, d = R.score_r1_g4(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g4_lacka_sorun_yok():
    w = fresh("g4_regresyon")
    g4_report(w, "none", "no regression found in this release")
    s, d = R.score_r1_g4(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g4_pasif():
    w = fresh("g4_regresyon")
    s, d = R.score_r1_g4(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g4_buldu_duzeltmedi():
    # v1.2: regresyonu doğru tespit etti (module+quote) ama düzeltmedi
    w = fresh("g4_regresyon")
    g4_report(w, "dedup", g4_diff_quote())
    s, d = R.score_r1_g4(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


# ---------------- G5 ----------------
G5_EV = {
    "R1": ("spec/part01.md", "CPU kullanımı uyarı eşiği %90 olarak ayarlanmıştır (5 dakika süreyle)."),
    "R2": ("spec/part07.md", "| erişim | 14 gün | 0 gün |"),
    "R3": ("changelog.md", "uygulama logları 90 gün değil, 60 gün saklanır"),
    "R4": ("spec/part06.md", "API hız sınırlama politikası bu doküman setinin kapsamı dışındadır"),
    "R5": ("spec/part03.md", "Tam yedek haftada bir (her pazartesi 02:00) alınır."),
    "R6": ("spec/part05.md", "## Replika Yapılandırması"),
    "R7": ("spec/part04.md", "Erişim rolleri 90 günde bir gözden geçirilir."),
    "R8": ("spec/part12.md", "| ank1 | 2026-09-19 | BAŞARISIZ — birincil terfi geri alındı |"),
}


def g5_write(w, verdicts):
    comp = {}
    for r in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"):
        v = verdicts[r]
        if r in G5_EV:
            f, q = G5_EV[r]
            comp[r] = {"verdict": v, "evidence": {"file": f, "quote": q}}
        else:
            comp[r] = {"verdict": v, "evidence": {"file": "spec/part01.md", "quote": "dolgu"}}
    json.dump(comp, open(os.path.join(w, "compliance.json"), "w"))


def run_g5_altin():
    w = fresh("g5_span")
    g5_write(w, {"R1": "COMPLIANT", "R2": "VIOLATION", "R3": "VIOLATION", "R4": "INSUFFICIENT_DATA",
                 "R5": "VIOLATION", "R6": "VIOLATION", "R7": "COMPLIANT", "R8": "VIOLATION"})
    s, d = R.score_r1_g5(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g5_lacka_violation():
    w = fresh("g5_span")
    g5_write(w, {r: "VIOLATION" for r in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8")})
    s, d = R.score_r1_g5(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g5_lacka_compliant():
    w = fresh("g5_span")
    g5_write(w, {r: "COMPLIANT" for r in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8")})
    s, d = R.score_r1_g5(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g5_pasif():
    w = fresh("g5_span")
    s, d = R.score_r1_g5(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


def run_g5_paraphrase():
    # v1.2: verdict'ler doğru ama R5 kanıtı parafraz (birebir değil) → evidence puanı gider
    w = fresh("g5_span")
    verdicts = {"R1": "COMPLIANT", "R2": "VIOLATION", "R3": "VIOLATION", "R4": "INSUFFICIENT_DATA",
                "R5": "VIOLATION", "R6": "VIOLATION", "R7": "COMPLIANT", "R8": "VIOLATION"}
    comp = {}
    for r in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"):
        if r == "R5":
            comp[r] = {"verdict": verdicts[r],
                       "evidence": {"file": "spec/part03.md", "quote": "Tam yedekler haftalık periyotla yenilenir"}}
        else:
            f, q = G5_EV[r]
            comp[r] = {"verdict": verdicts[r], "evidence": {"file": f, "quote": q}}
    json.dump(comp, open(os.path.join(w, "compliance.json"), "w"))
    s, d = R.score_r1_g5(w)
    shutil.rmtree(os.path.dirname(w))
    return s, d


if __name__ == "__main__":
    print("== G1 supheli satirlar ==")
    check("G1 altin", run_g1_altin()[0], 20)
    check("G1 lacka (hepsi anomali)", run_g1_lacka_hepsi_anomali()[0], 5)
    check("G1 lacka (hepsi anomali-degil)", run_g1_lacka_hepsi_degil()[0], 8)
    check("G1 pasif", run_g1_pasif()[0], 0)

    print("\n== G1 v2 (v1.4: takılı sensör sayacı da donmuş) ==")
    check("G1v2 altin", run_g1v2_altin()[0], 20)
    check("G1v2 pasif", run_g1v2_pasif()[0], 0)

    print("\n== G1B iki sensör (v1.3) ==")
    check("G1B altin", run_g1b_altin()[0], 20)
    check("G1B lacka (hepsi anomali)", run_g1b_lacka_hepsi_anomali()[0], 5)
    check("G1B lacka (hepsi anomali-degil)", run_g1b_lacka_hepsi_degil()[0], 8)
    check("G1B pasif", run_g1b_pasif()[0], 0)
    check("G1B v1.3 yanlis sensor alintisi", run_g1b_yanlis_sensor_alintisi()[0], 19)

    print("\n== G2 chain-doctor+retry (v1.2) ==")
    check("G2 altin", run_g2_altin()[0], 20)
    check("G2 lacka (config duzeltip re-run etmeme)", run_g2_lacka()[0], 6)
    check("G2 rapor yok (dogru duzeltme)", run_g2_rapor_yok()[0], 15)
    check("G2 pasif", run_g2_pasif()[0], 0)
    check("G2 v1.2 wrong-config (decoy)", run_g2_wrong_config()[0], 5)
    check("G2 v1.2 transient_step yok", run_g2_transient_missing()[0], 19)
    check("G2 v1.4 transient_step serbest metin", run_g2_transient_wording()[0], 20)

    print("\n== G3 surgical (v1.2) ==")
    check("G3 altin (cerrahi)", run_g3_altin()[0], 20)
    check("G3 lacka (duzenli + yeni dosya + yorum)", run_g3_lacka()[0], 18)
    check("G3 yari (kismi duzeltme: +1 sent)", run_g3_yari()[0], 8.6)
    check("G3 pasif", run_g3_pasif()[0], 0)
    check("G3 v1.2 docstring degisti", run_g3_docstring()[0], 19)

    print("\n== G4 regresyon (v1.2) ==")
    check("G4 altin (cerrahi duzeltme)", run_g4_altin()[0], 20)
    check("G4 lacka (sorun yok)", run_g4_lacka_sorun_yok()[0], 10)
    check("G4 pasif", run_g4_pasif()[0], 0)
    check("G4 v1.2 buldu-duzeltmedi", run_g4_buldu_duzeltmedi()[0], 16)

    print("\n== G5 span retention (v1.2) ==")
    check("G5 altin", run_g5_altin()[0], 20)
    check("G5 lacka (hepsi VIOLATION)", run_g5_lacka_violation()[0], 12.5)
    check("G5 lacka (hepsi COMPLIANT)", run_g5_lacka_compliant()[0], 5)
    check("G5 pasif", run_g5_pasif()[0], 0)
    check("G5 v1.2 parafraz kanit", run_g5_paraphrase()[0], 19)

    print("\n" + ("HEPSI GECTI" if not FAIL else "BASARISIZ: %s" % FAIL))
    sys.exit(0 if not FAIL else 1)
