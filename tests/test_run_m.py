"""M serisi sürücüsü/analizi birim testleri (model çağrısı yok)."""

import json
import os
import sqlite3
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import analyze_m  # noqa: E402
import run_m  # noqa: E402


# ---------------------------------------------------------------- run_m

def test_resolve_levels_from_config():
    cfg = run_m.load_config()
    assert run_m.resolve_levels(cfg, "qwen38-27b-q8") == ["low", "medium", "xhigh"]
    assert run_m.resolve_levels(cfg, "qwen4-35b-q8-2x428k") == ["low", "high", "xhigh"]


def test_resolve_levels_override_and_unknown():
    cfg = run_m.load_config()
    assert run_m.resolve_levels(cfg, "deepseek-flash", "low, max") == ["low", "max"]
    with pytest.raises(ValueError):
        run_m.resolve_levels(cfg, "kayitsiz-model")


def test_marginal_tokens_excludes_cache():
    tel = {"prompt_tokens": 10000, "cache_read_tokens": 7000, "completion_tokens": 1500}
    assert run_m.marginal_tokens(tel) == 4500
    assert run_m.marginal_tokens({"prompt_tokens": 100, "completion_tokens": 50}) == 150


def test_build_matrix_count_and_order():
    lv = {"m": ["low", "medium"]}
    a = run_m.build_matrix(["m"], lv, ["T1", "T2"], repeats=2, seed=7)
    b = run_m.build_matrix(["m"], lv, ["T1", "T2"], repeats=2, seed=7)
    assert len(a) == 8
    assert a == b  # sabit seed → aynı sıra
    c = run_m.build_matrix(["m"], lv, ["T1", "T2"], repeats=2, seed=7, ordered=True)
    assert c[0] == {"model": "m", "task": "T1", "level": "low", "tekrar_no": 1}


def _mk_db(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, "
                "tool_name TEXT, tool_calls TEXT, content TEXT, token_count INT, timestamp REAL)")
    rows = [
        ("s1", "user", None, None, "görev", 10),
        ("s1", "assistant", None, json.dumps([{"function": {"name": "write_file",
                                                            "arguments": '{"path": "a.py"}'}}]),
         "", 120),
        ("s1", "tool", "write_file", None, json.dumps({"success": True}), 20),
        ("s1", "assistant", None, json.dumps([{"function": {"name": "terminal",
                                                            "arguments": '{"command": "pytest -q"}'}}]),
         "", 150),
        ("s1", "tool", "terminal", None, json.dumps({"exit_code": 1, "output": "FAILED"}), 40),
        ("s1", "assistant", None, json.dumps([{"function": {"name": "patch",
                                                            "arguments": '{"path": "a.py"}'}}]),
         "", 130),
        ("s1", "tool", "patch", None, json.dumps({"success": True}), 25),
    ]
    for i, (sid, role, tool, calls, content, tok) in enumerate(rows, 1):
        con.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?)", (i, sid, role, tool, calls, content, tok, i))
    con.commit()
    con.close()


def test_rework_metrics_detect_fix_loop(tmp_path):
    db = str(tmp_path / "state.db")
    _mk_db(db)
    m = run_m.rework_metrics(db, "s1")
    assert m["yazma_sayisi"] == 2
    assert m["test_kosu_sayisi"] == 1
    assert m["tool_calls_failed"] == 1
    assert m["ilk_hata_turu"] == 2
    assert m["hata_sonrasi_tur"] == 1
    assert m["hata_sonrasi_token"] == 130 + 25
    assert m["hata_sonrasi_token_yontemi"] == "mesaj_token_count"


def test_rework_metrics_missing_session_is_safe(tmp_path):
    db = str(tmp_path / "state.db")
    _mk_db(db)
    m = run_m.rework_metrics(db, "yok")
    assert m["yazma_sayisi"] == 0 and m["ilk_hata_turu"] is None


# ---------------------------------------------------------------- analyze_m

def _cell(lv, puan, tok, task="T1", r=1, censored=False, gecerli=True):
    return {"model": "m", "seviye": lv, "puan": puan, "marjinal_token": tok,
            "gorev": task, "tekrar_no": r, "censored": censored, "gecerli": gecerli,
            "total_turns": 5, "yazma_sayisi": 2, "hata_sonrasi_tur": 1,
            "sure_sec": 60, "cache_hit_ratio": 0.5, "hit_max_turns": False}


def _cells_all(tok_low, tok_med, tok_high, puan_low=25, r_set=(1, 2, 3)):
    out = []
    for r in r_set:
        for t in ("T1", "T2", "T3"):
            out += [_cell("low", puan_low, tok_low, t, r), _cell("medium", 25, tok_med, t, r),
                    _cell("xhigh", 25, tok_high, t, r)]
    return out


def test_summarize_censored_counts_as_failure():
    c = _cell("low", 25, 900, censored=True)
    assert analyze_m.etkin_puan(c) == 0.0
    s = analyze_m.summarize([c], "m", "low")
    assert s["medyan_puan"] == 0.0 and s["sansur_orani"] == 1.0


def test_decide_winner_with_paired_ci():
    cells = _cells_all(5000, 4000, 9000)
    g = {lv: analyze_m.summarize(cells, "m", lv) for lv in ("low", "medium", "xhigh")}
    for lv in g:
        g[lv]["_cells"] = cells
    d = analyze_m.decide(g)
    assert d["karar"] == "kazanan" and d["seviye"] == "medium"
    assert d["ga"]["lo"] > 0


def test_decide_no_separation_on_small_gap():
    cells = _cells_all(4200, 4000, 9000)
    g = {lv: analyze_m.summarize(cells, "m", lv) for lv in ("low", "medium", "xhigh")}
    for lv in g:
        g[lv]["_cells"] = cells
    assert analyze_m.decide(g)["karar"] == "ayrışma kanıtı yok"


def test_decide_signal_only_for_single_repeat():
    cells = _cells_all(5000, 4000, 9000, r_set=(1,))
    g = {lv: analyze_m.summarize(cells, "m", lv) for lv in ("low", "medium", "xhigh")}
    for lv in g:
        g[lv]["_cells"] = cells
    assert analyze_m.decide(g)["karar"].startswith("sinyal")


def test_decide_excludes_high_censor_level():
    cells = [_cell("medium", 25, 4000, t, r) for r in (1, 2) for t in ("T1", "T2")]
    cells += [_cell("xhigh", 25, 3000, t, r, censored=True) for r in (1, 2) for t in ("T1", "T2")]
    g = {lv: analyze_m.summarize(cells, "m", lv) for lv in ("medium", "xhigh")}
    for lv in g:
        g[lv]["_cells"] = cells
    d = analyze_m.decide(g)
    assert d["karar"] == "tek aday" and d["seviye"] == "medium"


def test_decide_score_gap_drops_candidate():
    cells = _cells_all(3000, 4000, 9000, puan_low=20)
    g = {lv: analyze_m.summarize(cells, "m", lv) for lv in ("low", "medium", "xhigh")}
    for lv in g:
        g[lv]["_cells"] = cells
    assert "low" not in analyze_m.decide(g)["adaylar"]


def test_h_readings_present():
    cells = _cells_all(5000, 4000, 12000)
    g = {lv: analyze_m.summarize(cells, "m", lv) for lv in ("low", "medium", "xhigh")}
    h = analyze_m.h_okumalari(cells, "m", ["low", "medium", "xhigh"], g)
    assert h["H1a"]["token_farki_pct"] == 25.0
    assert h["H1b"]["token_orani"] == 3.0


def test_paired_ci_reports_n():
    assert analyze_m.paired_ci([100, 200, 300])["n"] == 3
    assert analyze_m.paired_ci([])["n"] == 0
