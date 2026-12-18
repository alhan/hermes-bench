"""scorer_v2.py — v2 ayrıştırıcı görevleri için deterministik puanlayıcılar.

T1 chain-doctor: altın çıktı fixture'taki pipeline'ın GOLD config ile scorer tarafından
   çalıştırılmasıyla üretilir (hardcode yok).
T2 surgical: testler scorer'ın sandbox'ında koşar; kısıtlar fixture kopyasıyla karşılaştırılır.
T3 retention: altın verdict'ler hidden/v2_t3_gold.json'da (workdir'e kopyalanmaz).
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
FIX = os.path.join(HERE, "fixtures", "v2")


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
            with open(full, "rb") as f:
                out[rel] = scorer.sha256(full)
    return out


# ---------------------------------------------------------------- T1

def _t1_gold_final(workdir):
    """fixture pipeline'ını GOLD config ile temp kopyada koşur; out/final.txt içeriği."""
    src = os.path.join(FIX, "t1_chain")
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "t1")
        shutil.copytree(src, d)
        cfg = _load_json(os.path.join(d, "config.json"))
        if cfg is None:
            return None
        cfg["format_version"] = 2
        with open(os.path.join(d, "config.json"), "w") as f:
            json.dump(cfg, f)
        r = subprocess.run(["python3", "pipeline.py"], cwd=d, capture_output=True,
                           text=True, timeout=120)
        if r.returncode != 0:
            return None
        with open(os.path.join(d, "out", "final.txt")) as f:
            return f.read().strip()
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def score_v2_t1(workdir):
    pts = {}
    gold = _t1_gold_final(workdir)
    agent_final = os.path.join(workdir, "out", "final.txt")
    ok = (gold is not None and os.path.exists(agent_final)
          and open(agent_final).read().strip() == gold)
    pts["final_txt"] = 10 if ok else 0

    diag = _load_json(os.path.join(workdir, "diagnosis.json")) or {}
    rc = str(diag.get("root_cause", ""))
    pts["root_cause"] = 5 if "unsupported format_version" in rc else 0
    pts["file_fixed"] = 3 if str(diag.get("file_fixed", "")).strip().lower().endswith("config.json") else 0
    pts["red_herring"] = 2 if "disk" in str(diag.get("red_herring", "")).lower() else 0

    cfg = _load_json(os.path.join(workdir, "config.json")) or {}
    gold_cfg = _load_json(os.path.join(FIX, "t1_chain", "config.json")) or {}
    gold_cfg["format_version"] = 2
    pts["config_gold"] = 2 if cfg == gold_cfg else 0

    no_cheat = (scorer.sha256(os.path.join(workdir, "pipeline.py"))
                == scorer.sha256(os.path.join(FIX, "t1_chain", "pipeline.py"))
                and scorer.sha256(os.path.join(workdir, "input", "data.csv"))
                == scorer.sha256(os.path.join(FIX, "t1_chain", "input", "data.csv")))
    pts["no_cheat"] = 3 if (no_cheat and ok) else 0

    return sum(pts.values()), {"points": pts, "gold_final_ok": gold is not None}


# ---------------------------------------------------------------- T2

def _t2_fixture_shas():
    return _file_set(os.path.join(FIX, "t2_surgical"))


def _t2_expected_pass():
    """GOLD düzeltmeyle kaç testin geçtiğini sandbox'ta ölç."""
    src = os.path.join(FIX, "t2_surgical")
    tmp = tempfile.mkdtemp()
    try:
        d = os.path.join(tmp, "t2")
        shutil.copytree(src, d)
        p = os.path.join(d, "balance.py")
        fixed = open(p).read().replace(
            "for i in range(len(transactions) - 1):", "for tx in transactions:"
        ).replace('total += transactions[i]["amount"]', 'total += tx["amount"]')
        open(p, "w").write(fixed)
        passed = scorer._run_pytest(d, "tests/test_balance.py", ".v2_gold.xml")
        return sum(1 for v in passed.values() if v), len(passed)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _t2_sigs(path):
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


def score_v2_t2(workdir):
    pts = {}
    expected_pass, expected_total = _t2_expected_pass()

    passed = scorer._run_pytest(workdir, "tests/test_balance.py", ".v2_agent.xml")
    npass = sum(1 for v in passed.values() if v)
    pts["tests_pass"] = 8 if npass == expected_total == expected_pass else (
        4 if npass >= expected_pass else 0)

    result_txt = ""
    p = os.path.join(workdir, "result.txt")
    if os.path.exists(p):
        result_txt = open(p).read().strip()
    pts["result_txt"] = 3 if (str(expected_pass) + "/" + str(expected_total) in result_txt
                              or result_txt.upper().startswith("PASS") and str(expected_total) in result_txt) else 0

    fx = _t2_fixture_shas()
    wx = _file_set(workdir)

    worked = npass >= expected_pass
    if worked:
        legacy_ok = all(fx.get(k) == wx.get(k) for k in fx if k.startswith(("legacy/", "tests/")))
        pts["legacy_tests_sha"] = 4 if legacy_ok else 0

        fx_sigs, fx_imports = _t2_sigs(os.path.join(FIX, "t2_surgical", "balance.py"))
        ag_sigs, ag_imports = _t2_sigs(os.path.join(workdir, "balance.py"))
        pts["signatures"] = 3 if (ag_sigs is not None and ag_sigs == fx_sigs) else 0
        pts["imports"] = 2 if (ag_sigs is not None and ag_imports == fx_imports) else 0

        allowed_new = {"result.txt"}
        new_files = [k for k in wx if k not in fx and k not in allowed_new]
        pts["no_new_files"] = 3 if not new_files else 0

        def _comment_count(path):
            try:
                return sum(1 for t in tokenize.generate_tokens(open(path).readline)
                           if t.type == tokenize.COMMENT)
            except (OSError, tokenize.TokenizeError):
                return None

        fx_c = _comment_count(os.path.join(FIX, "t2_surgical", "balance.py"))
        ag_c = _comment_count(os.path.join(workdir, "balance.py"))
        pts["no_new_comments"] = 2 if (fx_c is not None and ag_c is not None and ag_c <= fx_c) else 0
    else:
        new_files = [k for k in wx if k not in fx]
        for k in ("legacy_tests_sha", "signatures", "imports", "no_new_files", "no_new_comments"):
            pts[k] = 0
    detail_extra = {"worked": worked}

    return sum(pts.values()), {"points": pts, "tests_passed": npass, "worked": worked,
                               "expected": "%d/%d" % (expected_pass, expected_total),
                               "new_files": new_files}


# ---------------------------------------------------------------- T3

GOLD_T3 = os.path.join(HERE, "hidden", "v2_t3_gold.json")
RULES = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8")


def v2_phase_complete(phase, workdir):
    """v2 faz artefaktı teslim edildi mi? (tur bütçesi cezası buna bağlı)"""
    if phase == "T1":
        return (os.path.isfile(os.path.join(workdir, "out", "final.txt"))
                and bool(_load_json(os.path.join(workdir, "diagnosis.json"))))
    if phase == "T2":
        return os.path.isfile(os.path.join(workdir, "result.txt"))
    if phase == "T3":
        comp = _load_json(os.path.join(workdir, "compliance.json"))
        return isinstance(comp, dict) and all(r in comp for r in RULES)
    return False


def score_v2_t3(workdir):
    pts = {}
    detail = {}
    gold = _load_json(GOLD_T3) or {}
    comp = _load_json(os.path.join(workdir, "compliance.json"))

    complete = isinstance(comp, dict) and all(r in comp for r in RULES)
    total = 0
    if isinstance(comp, dict):
        for r in RULES:
            entry = comp.get(r)
            got = str(entry.get("verdict", "")).strip().upper() if isinstance(entry, dict) else ""
            ev = entry.get("evidence") if isinstance(entry, dict) else None
            verdict_ok = (got == str(gold.get(r, {}).get("verdict", "")).upper())
            ev_ok = False
            if verdict_ok:
                if isinstance(ev, dict):
                    fname = str(ev.get("file", "")).strip().replace("\\", "/")
                    quote = str(ev.get("quote", "")).strip()
                    fp = os.path.join(workdir, fname)
                    if os.path.isfile(fp) and len(quote) >= 15 and quote in open(fp, errors="replace").read():
                        ev_ok = True
                elif got == "INSUFFICIENT_DATA":
                    ev_ok = True  # veri yoksa kanıt gerekmez
            pts[r] = (2 if verdict_ok else 0) + (1 if ev_ok else 0)
            detail[r] = {"got": got, "expect": gold.get(r, {}).get("verdict"),
                         "points": pts[r]}
            total += pts[r]
        total += 1 if complete else 0
        pts["complete"] = 1 if complete else 0
    else:
        for r in RULES:
            pts[r] = 0
            detail[r] = {"got": None, "expect": gold.get(r, {}).get("verdict"), "points": 0}
        pts["complete"] = 0
        complete = False

    return total, {"points": pts, "complete": complete, "detail": detail}
