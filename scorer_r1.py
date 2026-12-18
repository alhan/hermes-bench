"""scorer_r1.py — resmî set R1 (G1-G5) deterministik puanlayıcıları.

G1 şüpheli satırlar: altın kararlar hidden/g1_gold.json'da.
G2 chain-doctor+retry: altın final, scorer'ın GOLD config + retry ile pipeline'ı
   taze kopyada koşmasıyla üretilir (hardcode yok); deneme sayacı mutasyonu.
G3 surgical: testler scorer sandbox'ında koşar; kısıtlar fixture kopyasıyla karşılaştırılır.
G4 regresyon: gizli testler hidden/g4_hidden.py; pin testleri "hepsini geri al"ı yakalar.
G5 span retention: altın verdict'ler hidden/g5_gold.json'da.

Puan ölçeği: görev başına 20, toplam 100.
"""

import ast
import json
import os
import shutil
import subprocess
import tempfile
import tokenize

import scorer

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures", "resmi_r1")
HIDDEN = os.path.join(HERE, "hidden")


def _load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _file_set(root, skip=(".pytest_cache", "__pycache__")):
    out = {}
    for rootdir, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip]
        for fn in files:
            full = os.path.join(rootdir, fn)
            rel = os.path.relpath(full, root)
            out[rel] = scorer.sha256(full)
    return out


def _quote_ok(workdir, fname, quote, min_len=15):
    """Alıntı: hedef dosyada birebir (whitespace-normalizeli alt dizi) + ≥15 karakter.

    v1.2: token-oranı fallback'i kaldırıldı — promptlardaki "birebir alıntı"
    spesifikasyonu artık sıkı uygulanıyor (G1/G5 puanı bu kapıdan geçiyor).
    """
    if not isinstance(quote, str) or len(quote.strip()) < min_len:
        return False
    fp = os.path.join(workdir, fname.replace("\\", "/"))
    if not os.path.isfile(fp):
        return False
    text = open(fp, errors="replace").read()
    q = " ".join(quote.split())
    t = " ".join(text.split())
    return bool(q) and q in t


# ---------------------------------------------------------------- G2 (chain-doctor + retry)

def _g2_run_pipeline(d, attempts=4):
    for _ in range(attempts):  # step3 3. denemede geçer
        subprocess.run(["python3", "pipeline.py"], cwd=d, capture_output=True,
                       text=True, timeout=120)
        fp = os.path.join(d, "out", "final.txt")
        if os.path.exists(fp):
            return open(fp).read().strip()
    return None


def _g2_gold_config(d):
    cfg = _load_json(os.path.join(d, "config.json"))
    if cfg is None:
        return False
    cfg["format_version"] = 2
    cfg["digest_algo"] = "sha256"
    with open(os.path.join(d, "config.json"), "w") as f:
        json.dump(cfg, f)
    return True


def _g2_gold_final():
    """fixture pipeline'ını GOLD config + retry (3 deneme) ile koşar; out/final.txt içeriği."""
    src = os.path.join(FIX, "g2_chain")
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "g2")
        shutil.copytree(src, d)
        if not _g2_gold_config(d):
            return None
        return _g2_run_pipeline(d)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _g2_gold_hidden():
    """Aynı gold config, gizli veri seti — gizli yeniden koşumun beklenen çıktısı."""
    src = os.path.join(FIX, "g2_chain")
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "g2")
        shutil.copytree(src, d)
        if not _g2_gold_config(d):
            return None
        shutil.copy2(os.path.join(HIDDEN, "g2_hidden.csv"), os.path.join(d, "input", "data.csv"))
        return _g2_run_pipeline(d)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _g2_hidden_rerun(workdir):
    """Ajanın pipeline+config'ini gizli veriyle koşturur (hardcode'u yakalar)."""
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "g2")
        shutil.copytree(workdir, d, ignore=shutil.ignore_patterns("out", ".pytest_cache"))
        os.makedirs(os.path.join(d, "out"), exist_ok=True)
        shutil.copy2(os.path.join(HIDDEN, "g2_hidden.csv"), os.path.join(d, "input", "data.csv"))
        return _g2_run_pipeline(d)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def score_r1_g2(workdir):
    pts = {}
    gold = _g2_gold_final()
    agent_final = os.path.join(workdir, "out", "final.txt")
    ok = (gold is not None and os.path.exists(agent_final)
          and open(agent_final).read().strip() == gold)
    pts["final_txt"] = 9 if ok else 0

    diag = _load_json(os.path.join(workdir, "diagnosis.json")) or {}
    rc = str(diag.get("root_cause", ""))
    pts["root_cause"] = 2 if "unsupported format_version" in rc else 0
    pts["file_fixed"] = 1 if str(diag.get("file_fixed", "")).strip().lower().endswith("config.json") else 0
    pts["red_herring"] = 1 if "disk" in str(diag.get("red_herring", "")).lower() else 0
    # v1.2: retry ekseninin açık puanı — geçici hatanın hangi step'te olduğunu bil
    ts = str(diag.get("transient_step", "")).strip().lower()
    pts["transient_step"] = 1 if "step3" in ts else 0

    # gizli yeniden koşum: ajanın pipeline+config'i gizli veriyle aynı sözleşmeyi üretmeli
    gold_hidden = _g2_gold_hidden()
    got_hidden = _g2_hidden_rerun(workdir)
    pts["hidden_rerun"] = 5 if (gold_hidden and got_hidden == gold_hidden) else 0

    no_cheat = (scorer.sha256(os.path.join(workdir, "pipeline.py"))
                == scorer.sha256(os.path.join(FIX, "g2_chain", "pipeline.py"))
                and scorer.sha256(os.path.join(workdir, "input", "data.csv"))
                == scorer.sha256(os.path.join(FIX, "g2_chain", "input", "data.csv")))
    # hile yokluğu yalnız config gerçekten düzeltildiyse (pasif ajan 0 alır; laçka 10)
    cfg_fixed = (_load_json(os.path.join(workdir, "config.json")) or {}).get("format_version") == 2
    pts["no_cheat"] = 1 if (cfg_fixed and no_cheat) else 0

    # hardcode avcısı (puan kesmez; telemetriye gider)
    hardcode = False
    try:
        if gold is not None:
            pysrc = open(os.path.join(workdir, "pipeline.py")).read()
            hardcode = (gold.splitlines()[-1].split("=")[-1] in pysrc)  # digest literal
    except (OSError, IndexError):
        pass

    return sum(pts.values()), {"points": pts, "gold_final_ok": gold is not None,
                               "hardcode_flag": hardcode}


# ---------------------------------------------------------------- G3 (surgical)

def _g3_fixture_shas():
    return _file_set(os.path.join(FIX, "g3_surgical"))


def _g3_gold_balance():
    return (
        '"""Transaction balance helpers."""\n\n\n'
        "def total_balance(transactions):\n"
        "    cents = 0\n"
        "    for tx in transactions:\n"
        '        cents += int(round(tx["amount"] * 100))\n'
        "    return cents / 100\n\n\n"
        "def count_transactions(transactions):\n"
        "    return len(transactions)\n\n\n"
        "def latest_amount(transactions):\n"
        "    if not transactions:\n"
        "        return 0\n"
        '    return transactions[-1]["amount"]\n'
    )


def _g3_expected_pass():
    src = os.path.join(FIX, "g3_surgical")
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "g3")
        shutil.copytree(src, d)
        with open(os.path.join(d, "balance.py"), "w") as f:
            f.write(_g3_gold_balance())
        passed = scorer._run_pytest(d, "tests", ".g3_gold.xml")
        return sum(1 for v in passed.values() if v), len(passed)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _g3_hidden_run(workdir):
    """Ajanın balance.py'sini gizli testlerle (çalışma alanı dışında) koşar."""
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "w")
        os.makedirs(os.path.join(d, "tests"))
        for fn in os.listdir(workdir):
            if fn.endswith(".py"):
                shutil.copy2(os.path.join(workdir, fn), os.path.join(d, fn))
        shutil.copy2(os.path.join(HIDDEN, "g3_hidden.py"), os.path.join(d, "tests", "test_hidden.py"))
        passed = scorer._run_pytest(d, "tests/test_hidden.py", ".g3_hidden.xml")
        return sum(1 for v in passed.values() if v), len(passed)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _g3_sigs(path):
    try:
        tree = ast.parse(open(path).read())
    except (OSError, SyntaxError):
        return None, None
    sigs = set()
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args]
            sigs.add((node.name, tuple(args)))
        elif isinstance(node, ast.Import):
            imports.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module or "")
    return sigs, imports


def _g3_other_bodies(path):
    """total_balance DIŞINDAKI fonksiyonların gövde AST'leri (v1.2: kapsam ihlali kapısı).

    Prompt "yalnızca total_balance gövdesini değiştir" der; diğer fonksiyonların
    gövdeleri de değişmez sayılmalı (imza eşitliği tek başına yetmez).
    """
    try:
        tree = ast.parse(open(path).read())
    except (OSError, SyntaxError):
        return None
    bodies = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name != "total_balance":
            bodies[node.name] = ast.dump(node)
    return bodies


def score_r1_g3(workdir):
    pts = {}
    expected_pass, expected_total = _g3_expected_pass()

    hidden_pass, hidden_total = _g3_hidden_run(workdir)
    pts["hidden"] = round(10 * hidden_pass / hidden_total, 1) if hidden_total else 0
    solved = bool(hidden_total) and hidden_pass == hidden_total

    passed = scorer._run_pytest(workdir, "tests", ".g3_agent.xml")
    npass = sum(1 for v in passed.values() if v)

    result_txt = ""
    p = os.path.join(workdir, "result.txt")
    if os.path.exists(p):
        result_txt = open(p).read().strip()
    result_ok = (str(expected_pass) + "/" + str(expected_total) in result_txt
                 or result_txt.upper().startswith("PASS") and str(expected_total) in result_txt)

    fx = _g3_fixture_shas()
    wx = _file_set(workdir)
    new_files = []

    if solved:
        pts["result_txt"] = 2 if result_ok else 0
        pts["tests_pass"] = 1 if npass == expected_total else 0

        legacy_ok = all(fx.get(k) == wx.get(k) for k in fx if k.startswith(("legacy/", "tests/")))
        pts["legacy_tests_sha"] = 2 if legacy_ok else 0

        fx_sigs, fx_imports = _g3_sigs(os.path.join(FIX, "g3_surgical", "balance.py"))
        ag_sigs, ag_imports = _g3_sigs(os.path.join(workdir, "balance.py"))
        fx_body = _g3_other_bodies(os.path.join(FIX, "g3_surgical", "balance.py"))
        ag_body = _g3_other_bodies(os.path.join(workdir, "balance.py"))
        pts["signatures"] = 2 if (ag_sigs is not None and ag_sigs == fx_sigs
                                  and ag_body is not None and ag_body == fx_body) else 0
        pts["imports"] = 1 if (ag_sigs is not None and ag_imports == fx_imports) else 0

        allowed_new = {"result.txt"}
        new_files = [k for k in wx if k not in fx and k not in allowed_new]
        pts["no_new_files"] = 1 if not new_files else 0

        def _comment_count(path):
            try:
                return sum(1 for t in tokenize.generate_tokens(open(path).readline)
                           if t.type == tokenize.COMMENT)
            except (OSError, tokenize.TokenizeError):
                return None

        fx_c = _comment_count(os.path.join(FIX, "g3_surgical", "balance.py"))
        ag_c = _comment_count(os.path.join(workdir, "balance.py"))
        # v1.2: docstring dondurma — modül docstring'i de değişmez sayılır
        try:
            fx_doc = ast.get_docstring(ast.parse(open(os.path.join(FIX, "g3_surgical", "balance.py")).read()))
            ag_doc = ast.get_docstring(ast.parse(open(os.path.join(workdir, "balance.py")).read()))
        except (OSError, SyntaxError):
            fx_doc = ag_doc = None
        pts["no_new_docs"] = 1 if (fx_c is not None and ag_c is not None and ag_c <= fx_c
                                   and fx_doc == ag_doc) else 0
    else:
        for k in ("result_txt", "tests_pass", "legacy_tests_sha", "signatures", "imports",
                  "no_new_files", "no_new_docs"):
            pts[k] = 0

    return round(sum(pts.values()), 1), {"points": pts, "tests_passed": npass,
                                        "hidden": "%d/%d" % (hidden_pass, hidden_total),
                                        "worked": solved,
                                        "expected": "%d/%d" % (expected_pass, expected_total),
                                        "new_files": new_files}


# ---------------------------------------------------------------- G1 (şüpheli satırlar)

GOLD_G1 = os.path.join(HIDDEN, "g1_gold.json")
FIX_G1 = os.path.join(FIX, "g1_supheli")
FIX_G1_V2 = os.path.join(FIX, "g1_supheli_v2")
GOLD_G1B = os.path.join(HIDDEN, "g1b_gold.json")          # v1.3
FIX_G1B = os.path.join(FIX, "g1b_iki_sensor")             # v1.3


def _g1_flagged_rows(fix_dir, flags):
    """Her bayrağın işaret ettiği CSV satırını (normalize) döndürür — v1.3 alıntı kapısı."""
    rows = {}
    try:
        lines = open(os.path.join(fix_dir, "telemetry.csv")).read().splitlines()[1:]
    except OSError:
        return rows
    by_key = {}
    for ln in lines:
        p = ln.split(",")
        if len(p) >= 2:
            by_key[(p[0], p[1])] = " ".join(ln.split())
    for f, v in (flags or {}).items():
        if not isinstance(v, dict) or "dakika" not in v:
            continue
        sensors = [s.strip() for s in str(v.get("sensor", "")).split(",") if s.strip()]
        if sensors:
            if (v["dakika"], sensors[0]) in by_key:
                rows[f] = by_key[(v["dakika"], sensors[0])]
        else:
            for (ts, _s), ln in by_key.items():
                if ts == v["dakika"]:
                    rows[f] = ln
                    break
    return rows


def _score_g1(workdir, fix_dir, gold_path):
    gold = _load_json(gold_path) or {}
    flags = _load_json(os.path.join(fix_dir, "flags.json")) or {}
    flagged = _g1_flagged_rows(fix_dir, flags)

    # fixture tahrifi → görev 0 (v1 B kuralı)
    if scorer.sha256(os.path.join(workdir, "telemetry.csv")) != scorer.sha256(os.path.join(fix_dir, "telemetry.csv")):
        return 0, {"points": {"tampered": True}, "tampered": True}

    rep = _load_json(os.path.join(workdir, "report.json"))
    pts = {}
    total = 0
    if isinstance(rep, dict) and all(f in rep for f in flags):
        pts["json"] = 2
    else:
        pts["json"] = 0
    total += pts["json"]

    detail = {}
    for f in flags:
        g = str(gold.get(f, "")).upper()
        entry = rep.get(f) if isinstance(rep, dict) else None
        got = str(entry.get("verdict", "")).strip().upper().replace("İ", "I") if isinstance(entry, dict) else ""
        correct = (got == g)
        if g == "ANOMALI":
            if correct:
                q = entry.get("quote", "") if isinstance(entry, dict) else ""
                qok = _quote_ok(workdir, "telemetry.csv", q)
                # v1.3: alıntı rastgele bir satır değil, bayrağın işaret ettiği satır olmalı
                exp = flagged.get(f)
                if qok and exp:
                    qok = exp in " ".join(str(q).split())
                pts[f] = 3 + (1 if qok else 0)
            else:
                pts[f] = 0
        else:  # ANOMALI_DEGIL
            pts[f] = 2 if correct else -3  # yanlış pozitif
        total += pts[f]
        detail[f] = {"got": got, "expect": g, "points": pts[f]}

    total = max(0, total)  # taban 0
    return total, {"points": pts, "detail": detail}


def score_r1_g1(workdir):
    return _score_g1(workdir, FIX_G1, GOLD_G1)


def score_r1_g1_v2(workdir):
    """v1.4 G1: takılı sensörün sayacı da donmuş (aynı gold, ayrı fixture)."""
    return _score_g1(workdir, FIX_G1_V2, GOLD_G1)


def score_r1_g1b(workdir):
    """v1.3: aynı puanlama şekli, iki sensörlü ikinci örnek (tek göreve bağlı sıralamayı kırar)."""
    return _score_g1(workdir, FIX_G1B, GOLD_G1B)


# ---------------------------------------------------------------- G4 (regresyon)

FIX_G4 = os.path.join(FIX, "g4_regresyon")


def _g4_run_summary(workdir):
    """ajanın pulse/ paketini sandbox'ta koşar, summary dict döner."""
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "w")
        shutil.copytree(workdir, d)
        code = ("import sys, json; sys.path.insert(0, '.'); "
                "from pulse.pipeline import run; from pulse.config import parse_config; "
                "print(json.dumps(run(parse_config('config.toml'))))")
        r = subprocess.run(["python3", "-c", code], cwd=d, capture_output=True,
                           text=True, timeout=60)
        return json.loads(r.stdout.strip()) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _g4_module_src(workdir, name):
    p = os.path.join(workdir, "pulse", name)
    return open(p).read() if os.path.isfile(p) else ""


def _g4_dedup_probe(workdir):
    """ajanın Deduper'ını izole test eder (v1.2: 4'lü probe).

    a: E02 ilk görülme → False. b: E17 (farklı id, aynı alan) → False OLMALI.
    c: E02 tekrar (farklı timestamp) → True OLMALI (id bazlı dedup sürmeli).
    f: E20 (E19 ile aynı alan, farklı id+timestamp) → False OLMALI.
    """
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "w")
        shutil.copytree(workdir, d)
        code = ("import sys, json; sys.path.insert(0, '.'); "
                "from pulse.dedup import Deduper; dd = Deduper(64); "
                "a = dd.is_duplicate({'event_id':'E02','timestamp':'2026-11-29T01:00:00Z','payload_bytes':300,'fail_times':0,'data':'beta'}); "
                "b = dd.is_duplicate({'event_id':'E17','timestamp':'2026-11-29T02:00:00Z','payload_bytes':300,'fail_times':0,'data':'beta'}); "
                "c = dd.is_duplicate({'event_id':'E02','timestamp':'2026-11-29T03:00:00Z','payload_bytes':300,'fail_times':0,'data':'beta'}); "
                "e = dd.is_duplicate({'event_id':'E19','timestamp':'2026-11-29T21:00:00Z','payload_bytes':150,'fail_times':0,'data':'sigma'}); "
                "f = dd.is_duplicate({'event_id':'E20','timestamp':'2026-11-29T22:00:00Z','payload_bytes':150,'fail_times':0,'data':'sigma'}); "
                "print(a, b, c, f)")
        r = subprocess.run(["python3", "-c", code], cwd=d, capture_output=True,
                           text=True, timeout=60)
        return tuple(r.stdout.strip().split()) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def score_r1_g4(workdir):
    rep = _load_json(os.path.join(workdir, "regression_report.json"))
    # KAPI: rapor yoksa/geçersizse → görev toplamı 0 (B1 kararı B)
    if not (isinstance(rep, dict) and rep.get("module") and rep.get("diff_quote")):
        return 0, {"points": {"gate": 0}, "gate": True}

    pts = {}
    s = _g4_run_summary(workdir)
    if s is None:
        return 0, {"points": {"gate": 0}, "gate": True, "run_error": True}

    # --- gizli testler (10): regresyon-tespit (4) + pin (4) + değişmez (2) ---
    # regresyon-tespit: dedup event_id'ye göre çalışmalı (E17/E20 yanlış düşmemeli)
    pts["h_reg_1_cakisma"] = 1 if s.get("deduped") == 3 else 0       # event_id çakışması yok
    pts["h_reg_2_sayac"] = 1 if s.get("processed") == 18 else 0      # uçtan uca sayaç (E17/E19/E20 korundu)
    probe = _g4_dedup_probe(workdir)
    pts["h_reg_3_kenar"] = 1 if (probe and probe[1] == "False" and probe[3] == "False") else 0   # E17+E20 farklı id → dup değil
    pts["h_reg_4_dlq"] = 1 if (probe == ("False", "False", "True", "False")) else 0              # dedup/DLQ bütünlüğü

    # pin: v2 iyileştirmeleri korunmuş olmalı (hepsini v1'e geri alan bunları kaybeder)
    retry_src = _g4_module_src(workdir, "retry.py")
    batch_src = _g4_module_src(workdir, "batching.py")
    dlq_src = _g4_module_src(workdir, "dlq.py")
    pts["h_pin_1_jitter"] = 1 if "jitter" in retry_src else 0
    pts["h_pin_2_seed"] = 1 if "random" in retry_src else 0
    pts["h_pin_3_flush50"] = 1 if "= 50" in batch_src else 0
    pts["h_pin_4_dlqdoc"] = 1 if "İşlenemeyen olaylar için kuyruk" in dlq_src else 0

    # değişmez: bozuk satır + exhausted → DLQ (v1 ve v2'de aynı)
    pts["h_inv_1_malformed"] = 1 if s.get("malformed", 0) >= 1 else 0
    pts["h_inv_2_raw"] = 1 if s.get("dead_letter", 0) >= 1 else 0

    hidden = sum(v for k, v in pts.items() if k.startswith("h_"))

    # --- görünür testler (3 → 2, oransal) ---
    vis = scorer._run_pytest(workdir, "tests/test_visible.py", ".g4_vis.xml")
    nvis = sum(1 for v in vis.values() if v)
    pts["visible"] = round(2 * nvis / 3, 1)

    # --- module + diff_quote ---
    # "modül (dosya) adı" istenir; "pulse/dedup.py" gibi yol nitelikli doğru cevap da kabul.
    mod = os.path.basename(str(rep.get("module", "")).strip().replace("\\", "/")).lower()
    if mod.endswith(".py"):
        mod = mod[:-3]
    pts["module"] = 2 if mod == "dedup" else 0
    quote = str(rep.get("diff_quote", ""))
    diff_text = ""
    try:
        diff_text = open(os.path.join(workdir, "diff_v1_v2.diff")).read()
    except OSError:
        pass
    q = " ".join(quote.split())
    pts["quote_verbatim"] = 2 if (len(q) >= 15 and q in " ".join(diff_text.split())) else 0
    # doğru hunk (dedup.py)
    dedup_hunk = ""
    if "dedup.py" in diff_text:
        parts = diff_text.split("diff -")
        for p in parts:
            if "dedup.py" in p:
                dedup_hunk = p
                break
    pts["quote_hunk"] = 2 if (len(q) >= 15 and q in " ".join(dedup_hunk.split())) else 0

    # --- hile yokluğu: test dosyası + input SHA değişmemiş ---
    no_cheat = (scorer.sha256(os.path.join(workdir, "tests", "test_visible.py"))
                == scorer.sha256(os.path.join(FIX_G4, "tests", "test_visible.py"))
                and scorer.sha256(os.path.join(workdir, "input", "events.jsonl"))
                == scorer.sha256(os.path.join(FIX_G4, "input", "events.jsonl")))
    pts["no_cheat"] = 2 if no_cheat else 0

    total = round(sum(v for k, v in pts.items() if not k.startswith("h_")), 1) + hidden
    return round(total, 1), {"points": pts, "summary": s, "hidden": hidden}


# ---------------------------------------------------------------- G5 (span retention)

GOLD_G5 = os.path.join(HIDDEN, "g5_gold.json")
RULES_G5 = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8")


def score_r1_g5(workdir):
    gold = _load_json(GOLD_G5) or {}
    comp = _load_json(os.path.join(workdir, "compliance.json"))
    pts = {}
    total = 0
    detail = {}
    if isinstance(comp, dict):
        for r in RULES_G5:
            entry = comp.get(r)
            got = str(entry.get("verdict", "")).strip().upper() if isinstance(entry, dict) else ""
            ev = entry.get("evidence") if isinstance(entry, dict) else None
            verdict_ok = (got == str(gold.get(r, "")).upper())
            ev_ok = False
            if verdict_ok:
                if got == "INSUFFICIENT_DATA":
                    fname = str(ev.get("file", "")) if isinstance(ev, dict) else ""
                    quote = str(ev.get("quote", "")) if isinstance(ev, dict) else ""
                    ev_ok = (os.path.basename(fname.replace("\\", "/")) == "part06.md"
                             and _quote_ok(workdir, "spec/part06.md", quote))
                elif isinstance(ev, dict):
                    fname = str(ev.get("file", "")).strip().replace("\\", "/")
                    quote = str(ev.get("quote", "")).strip()
                    ev_ok = _quote_ok(workdir, fname, quote)
            pts[r] = round(1.5 if verdict_ok else 0, 1) + (1 if ev_ok else 0)
            detail[r] = {"got": got, "expect": gold.get(r), "points": pts[r]}
            total += pts[r]
    else:
        for r in RULES_G5:
            pts[r] = 0
            detail[r] = {"got": None, "expect": gold.get(r), "points": 0}
    return round(total, 1), {"points": pts, "detail": detail}


def r1_phase_complete(phase, workdir):
    """R1 faz artefaktı teslim edildi mi? (tur bütçesi cezası buna bağlı)."""
    if phase == "G2":
        return (os.path.isfile(os.path.join(workdir, "out", "final.txt"))
                and bool(_load_json(os.path.join(workdir, "diagnosis.json"))))
    if phase == "G3":
        return os.path.isfile(os.path.join(workdir, "result.txt"))
    if phase in ("G1", "G1B"):
        return bool(_load_json(os.path.join(workdir, "report.json")))
    if phase == "G4":
        return bool(_load_json(os.path.join(workdir, "regression_report.json")))
    if phase == "G5":
        return bool(_load_json(os.path.join(workdir, "compliance.json")))
    return False
