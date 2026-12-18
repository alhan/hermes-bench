#!/usr/bin/env python3
"""run_m.py — M serisi sürücüsü (PRD: docs/prd-m-serisi-20261211.md).

Soru: Hermes'te çalışırken hangi düşünme seviyesi **doğru sonuca en düşük maliyetle**
ulaştırıyor? Hücre = (model × seviye × görev × tekrar); tek değişken `--reasoning LEVEL`.

Ölçümler (hücre kaydı, D2 şemasının M uzantısı):
  puan (scorer_v2, 0-25), marjinal_token = (prompt−cache_read)+completion,
  yazma_sayisi / test_kosu_sayisi / ilk_hata_turu / hata_sonrasi_tur (düzeltme maliyeti),
  censored (süre tavanı), gecerli (tool_calls_total>0), hit_max_turns, cache sütunları.

Modlar:
  (varsayılan) matrisi koş   --dry-run  matris + varlık kontrolü, çağrı yok
                             --selftest  config + saf fonksiyon testleri, çağrı yok
"""

import argparse
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import time

import runner as bench
import telemetry

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "probes", "m_series", "config.json")
RESULTS = os.path.join(HERE, "results")
FIXTURES = os.path.join(HERE, "fixtures")
PROMPTS = os.path.join(HERE, "prompts")

WRITE_TOOLS = {"write_file", "patch", "apply_patch", "create_file", "edit_file"}
TEST_HINTS = ("pytest", "python3 ", "python ", "node ", "npm ", "bash ")
FAIL_MARKERS = (
    "Traceback (most recent call last)",
    "No such file or directory",
    "command not found",
    "BLOCKED:",
    "AssertionError",
    "FAILED",
)


# ---------------------------------------------------------------- saf yardımcılar

def load_config(path=CONFIG):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def resolve_levels(cfg, model_id, override=""):
    """Model için seviye kümesi: --levels verilmişse o, yoksa config'deki template-ana küme."""
    if override:
        levels = [x.strip() for x in override.split(",") if x.strip()]
        if not levels:
            raise ValueError("--levels boş")
        return levels
    levels = (cfg.get("levels") or {}).get(model_id)
    if not levels:
        raise ValueError(f"config'de seviye kümesi tanımsız: {model_id}")
    return list(levels)


def marginal_tokens(tel):
    """Marjinal (cache-hariç) token: yeni girdi + üretim. PRD §5 birincil maliyet."""
    prompt = tel.get("prompt_tokens") or 0
    cache = tel.get("cache_read_tokens") or 0
    return max(0, prompt - cache) + (tel.get("completion_tokens") or 0)


def build_matrix(model_ids, levels_by_model, task_ids, repeats, seed=0, ordered=False):
    cells = []
    for mid in model_ids:
        for task in task_ids:
            for level in levels_by_model[mid]:
                for r in range(1, repeats + 1):
                    cells.append({"model": mid, "task": task, "level": level, "tekrar_no": r})
    if not ordered:
        random.Random(seed).shuffle(cells)
    return cells


def _tool_result_failed(row):
    content = row["content"] or ""
    try:
        obj = json.loads(content)
    except Exception:
        obj = None
    if isinstance(obj, dict):
        if obj.get("success") is False:
            return True
        if obj.get("error"):
            return True
        if obj.get("not_found") is True:
            return True
        ec = obj.get("exit_code")
        if isinstance(ec, int) and ec != 0:
            return True
    return any(k in content for k in FAIL_MARKERS)


def rework_metrics(db_path, session_id):
    """Düzeltme maliyeti işaretleri (PRD §5). Tur bazlı token yoksa mesaj token_count'ı kullanılır."""
    out = {
        "yazma_sayisi": 0, "test_kosu_sayisi": 0, "tool_calls_failed": 0,
        "ilk_hata_turu": None, "hata_sonrasi_tur": 0,
        "hata_sonrasi_token": 0, "hata_sonrasi_token_yontemi": None,
    }
    if not session_id or not os.path.exists(db_path):
        return out
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT role, tool_name, tool_calls, content, token_count FROM messages "
        "WHERE session_id=? ORDER BY timestamp, id", (session_id,)
    ).fetchall()
    con.close()

    turn = 0
    first_fail_turn = None
    first_fail_idx = None
    for i, r in enumerate(rows):
        if r["role"] == "assistant":
            turn += 1
            calls = telemetry._parse_json(r["tool_calls"]) or []
            if isinstance(calls, list):
                for call in calls:
                    if not isinstance(call, dict):
                        continue
                    fn = call.get("function", {}) or {}
                    name = fn.get("name", "") or ""
                    args = telemetry._parse_json(fn.get("arguments")) or {}
                    if name in WRITE_TOOLS:
                        out["yazma_sayisi"] += 1
                    if name in ("terminal", "shell", "execute_code"):
                        cmd = " ".join(str((args or {}).get(k, "")) for k in ("command", "cmd", "code"))
                        if any(h in cmd for h in TEST_HINTS):
                            out["test_kosu_sayisi"] += 1
        elif r["role"] == "tool" and _tool_result_failed(r):
            out["tool_calls_failed"] += 1
            if first_fail_turn is None:
                first_fail_turn = turn if turn else 1
                first_fail_idx = i

    out["ilk_hata_turu"] = first_fail_turn
    if first_fail_turn is not None:
        out["hata_sonrasi_tur"] = max(0, turn - first_fail_turn)
        tail = rows[first_fail_idx + 1:]
        tok = sum((r["token_count"] or 0) for r in tail)
        if tok > 0:
            out["hata_sonrasi_token"] = tok
            out["hata_sonrasi_token_yontemi"] = "mesaj_token_count"
        else:
            out["hata_sonrasi_token_yontemi"] = "yok"
    return out


def _soul_sha(profile):
    p = os.path.join(bench.profile_home(profile), "SOUL.md")
    if not os.path.exists(p):
        return None
    import hashlib
    return hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]


# ---------------------------------------------------------------- koşu

def run_cell(model, task_id, task, level, tekrar_no, run_dir, args, cfg):
    from scorer_v2 import score_v2_t1, score_v2_t2, score_v2_t3
    scorers = {"T1": score_v2_t1, "T2": score_v2_t2, "T3": score_v2_t3}

    cell_dir = os.path.join(run_dir, model["id"], f"{task_id}_{level}_r{tekrar_no}")
    work = os.path.join(cell_dir, "work")
    os.makedirs(cell_dir, exist_ok=True)
    if os.path.exists(work):
        shutil.rmtree(work)
    bench._reset_scratch(args.profile)
    shutil.copytree(os.path.join(FIXTURES, task["fixture"]), work)

    cmd = [args.hermes_bin, "chat", "-p", args.profile,
           "--query-file", os.path.join(PROMPTS, task["prompt"]),
           "--reasoning", level]
    cmd += bench._provider_args(model, args.profile)
    cmd += ["--max-turns", str(task["max_turns"]),
            "--run-budget", str(int(cfg["budget_sec"]))]
    if args.ignore_rules:
        cmd.append("--ignore-rules")
    cmd += ["--in", work, "-Q"]

    t0 = time.time()
    timed_out = False
    rc = None
    with open(os.path.join(cell_dir, "hermes_stdout.log"), "w") as log:
        try:
            p = subprocess.run(cmd, cwd=work, stdout=log, stderr=subprocess.STDOUT,
                               text=True, timeout=cfg["budget_sec"] + 120)
            rc = p.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
    wall = round(time.time() - t0, 2)

    db_path = os.path.join(bench.profile_home(args.profile), "state.db")
    tel = telemetry.parse_state_db(db_path, workdir=work, cwd=work, wall_time_sec=wall)
    if timed_out:
        tel["terminated_by_timeout"] = True
    rw = rework_metrics(db_path, tel.get("session_id"))

    try:
        puan, detail = scorers[task_id](work)
    except Exception as e:
        puan, detail = 0, {"error": f"scorer: {e}"}

    hit_max = (tel.get("total_turns") or 0) > task["max_turns"]
    gecerli = (tel.get("tool_calls_total") or 0) > 0
    finish = "time_abort" if timed_out else ("max_turns" if hit_max else "stop")

    cell = {
        "model": model["id"], "endpoint": model.get("base_url") or model.get("provider"),
        "seviye": level, "gorev": task_id, "tekrar_no": tekrar_no,
        "puan": puan, "max_score": task["max_score"],
        "puan_norm": round(puan / task["max_score"], 4) if task["max_score"] else None,
        "finish": finish, "censored": timed_out, "hit_max_turns": hit_max, "gecerli": gecerli,
        "marjinal_token": marginal_tokens(tel),
        "toplam_token": (tel.get("prompt_tokens") or 0) + (tel.get("completion_tokens") or 0),
        "prompt_tokens": tel.get("prompt_tokens"),
        "cache_read_tokens": tel.get("cache_read_tokens"),
        "completion_tokens": tel.get("completion_tokens"),
        "cache_hit_ratio": tel.get("cache_hit_ratio"),
        "reasoning_chars": tel.get("reasoning_chars"),
        "total_turns": tel.get("total_turns"),
        "api_call_count": tel.get("api_call_count"),
        "tool_calls_total": tel.get("tool_calls_total"),
        "sure_sec": wall, "cost_usd": tel.get("cost_usd"),
        "exit_code": rc, "session_id": tel.get("session_id"),
        "seed": cfg.get("seed"), "soul_sha256_16": _soul_sha(args.profile),
        "detay": detail if isinstance(detail, dict) else {"detail": detail},
    }
    cell.update(rw)
    with open(os.path.join(cell_dir, "cell.json"), "w", encoding="utf-8") as f:
        json.dump(cell, f, ensure_ascii=False, indent=2)
    return cell


def selftest():
    import analyze_m
    cfg = load_config()
    problems = []
    for tid, t in cfg["tasks"].items():
        if not os.path.isdir(os.path.join(FIXTURES, t["fixture"])):
            problems.append(f"fixture yok: {t['fixture']}")
        if not os.path.exists(os.path.join(PROMPTS, t["prompt"])):
            problems.append(f"prompt yok: {t['prompt']}")
    if not cfg.get("levels"):
        problems.append("levels boş")
    for mid, lv in (cfg.get("levels") or {}).items():
        unknown = [x for x in lv if x not in ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")]
        if unknown:
            problems.append(f"{mid}: tanınmayan seviye {unknown}")
    if problems:
        print("SELFTEST HATA:")
        for p in problems:
            print(" -", p)
        sys.exit(1)
    analyze_m.selftest()
    print("SELFTEST OK — config (görev/fixture/prompt/seviye) + maliyet/karar kuralları")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="deepseek-flash")
    ap.add_argument("--levels", default="", help="virgülle; boş = config'deki model kümesi")
    ap.add_argument("--tasks", default="", help="virgülle; boş = T1,T2,T3")
    ap.add_argument("--repeats", type=int, default=0)
    ap.add_argument("--run-id", default="")
    ap.add_argument("--profile", default="bench")
    ap.add_argument("--hermes-bin", default="hermes")
    ap.add_argument("--ordered", action="store_true", help="hücre sırasını karıştırma")
    ap.add_argument("--ignore-rules", action="store_true", help="soul enjekte etme (s0)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        selftest()
        return

    cfg = load_config()
    models, _ = bench.load_models()
    by_id = {m["id"]: m for m in models}
    selected = [x.strip() for x in args.models.split(",") if x.strip()]
    unknown = [x for x in selected if x not in by_id]
    if unknown:
        print(f"HATA: kayıtlı olmayan model(ler): {unknown}")
        sys.exit(1)

    task_ids = ([x.strip() for x in args.tasks.split(",") if x.strip()]
                or list(cfg["tasks"]))
    bad = [t for t in task_ids if t not in cfg["tasks"]]
    if bad:
        print(f"HATA: tanımsız görev(ler): {bad}")
        sys.exit(1)

    levels_by_model = {mid: resolve_levels(cfg, mid, args.levels) for mid in selected}
    repeats = args.repeats or cfg.get("repeats", 1)
    matrix = build_matrix(selected, levels_by_model, task_ids, repeats,
                          seed=cfg.get("seed", 0), ordered=args.ordered)

    run_id = args.run_id or time.strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join(RESULTS, f"m_{run_id}")

    print(f"M serisi — {len(matrix)} hücre | run: m_{run_id} | tekrar: {repeats}")
    for mid in selected:
        print(f"  {mid}: {', '.join(levels_by_model[mid])}")
    print(f"  görevler: {', '.join(task_ids)} | tavan: {cfg['budget_sec']}s | soul: "
          f"{'s0 (ignore-rules)' if args.ignore_rules else 'profil SOUL.md'}")

    if args.dry_run:
        for c in matrix:
            print(f"   - {c['model']} / {c['task']} / {c['level']} / r{c['tekrar_no']}")
        print(f"\nkuru koşu — hiçbir model çağrısı yapılmadı. dizin: {run_dir}")
        return

    os.makedirs(run_dir, exist_ok=True)
    with open(os.path.join(run_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"set": cfg["set"], "config": cfg, "matrix": matrix, "run_id": run_id,
                   "profile": args.profile, "hermes_bin": args.hermes_bin,
                   "soul_sha256_16": _soul_sha(args.profile),
                   "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S")},
                  f, ensure_ascii=False, indent=2)

    cells_path = os.path.join(run_dir, "cells.jsonl")
    t_all = time.time()
    with open(cells_path, "a", encoding="utf-8") as cf:
        for i, c in enumerate(matrix, 1):
            model = by_id[c["model"]]
            task = cfg["tasks"][c["task"]]
            print(f"[{i}/{len(matrix)}] {c['model']} {c['task']}×{c['level']} r{c['tekrar_no']} …",
                  flush=True)
            cell = run_cell(model, c["task"], task, c["level"], c["tekrar_no"], run_dir, args, cfg)
            cf.write(json.dumps(cell, ensure_ascii=False) + "\n")
            cf.flush()
            print(f"    puan={cell['puan']}/{cell['max_score']} marjinal={cell['marjinal_token']} "
                  f"tur={cell['total_turns']} yazma={cell['yazma_sayisi']} "
                  f"hata_sonrası_tur={cell['hata_sonrasi_tur']} {cell['sure_sec']}s"
                  + (" [SANSLI]" if cell["censored"] else "")
                  + ("" if cell["gecerli"] else " [GEÇERSİZ]"), flush=True)

    print(f"\ntoplam {round(time.time() - t_all)}s · kayıtlar: {cells_path}")
    print(f"analiz: python3 analyze_m.py --run-dir {run_dir}")


if __name__ == "__main__":
    main()
