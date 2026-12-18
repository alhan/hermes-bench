#!/usr/bin/env python3
"""Regenerate reports/data/*.json from the local results/ directory.

Run from a development checkout that has the uncommitted results/ tree:
    python3 reports/extract_results.py
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
OUT = os.path.join(ROOT, "reports", "data")
os.makedirs(OUT, exist_ok=True)

INCLUDED = [
    ("20261123_fix3", "v1", 100),
    ("20261130_t2_s0", "v1", 124),
    ("20261130_t2_s1", "v1", 124),
    ("20261130_t2_s2", "v1", 124),
    ("20261130_t3_smoke", "v2", 75),
    ("screen_r1_20261204", "resmi_r1", 100),
    ("canary_v12_5modeli_20261206", "resmi_r1", 100),
    ("canary_v13_20261209", "resmi_r1_v13", 120),
    ("canary_v13_q8_20261209", "resmi_r1_v13", 120),
    ("canary_v14_20261209", "resmi_r1_v14", 120),
]

X_MODELS = [
    ("deepseek-flash", ["x_flash_tam_20261210", "x_flash_tam_r2_20261210"], "x_flash_tam_r2_20261210"),
    ("qwen4-35b-q4km-3x827k", ["x_q4km3x827k_20261210", "x_q4km3x827k_r2_20261210"], "x_q4km3x827k_20261210"),
    ("qwen4-35b-q8-2x428k", ["x_q8_2x428k_20261211"], "x_q8_2x428k_20261211"),
    ("qwen38-27b-q8", ["x_qwen38q8_20261211"], "x_qwen38q8_20261211"),
]

D_RUNS = ["d_gate_smoke_20261210", "d_gate_q4km3x827k_20261210", "d_gate_q8kar_20261211"]


def load(path):
    with open(path) as f:
        return json.load(f)


def build_runs():
    runs = []
    for rid, set_name, scale in INCLUDED:
        d = os.path.join(RES, rid)
        mp = os.path.join(d, "manifest.json")
        m = load(mp) if os.path.exists(mp) else {}
        rows = load(os.path.join(d, "summary_leaderboard.json"))
        out_rows = []
        for r in rows:
            mid = r.get("model_id") or r.get("model")
            agg_p = os.path.join(d, mid, "aggregate.json")
            agg = load(agg_p) if os.path.exists(agg_p) else {}
            judge = r.get("judge_mean")
            if judge is None:
                judge = agg.get("judge_mean_r1")
            completes = r.get("completes") or []
            out_rows.append({
                "model": mid,
                "provider": r.get("provider"),
                "model_id": r.get("model"),
                "final_mean": r.get("final_mean"),
                "final_ci95": r.get("final_ci95"),
                "raw_mean": r.get("raw_mean"),
                "pass_k3": r.get("pass_k3"),
                "repeats": r.get("repeats"),
                "completes": sum(1 for c in completes if c) if completes else None,
                "wall_sec": r.get("total_wall_sec"),
                "cost_usd": r.get("total_cost_usd"),
                "judge_mean": judge,
                "status": r.get("status") or agg.get("status"),
            })
        soul = m.get("soul")
        created = m.get("created_at") or ""
        runs.append({
            "run_id": rid,
            "date": created[:10] if created else rid[:8],
            "set": set_name,
            "scale": scale,
            "repeats": m.get("repeats") or (out_rows[0]["repeats"] if out_rows else None),
            "soul": soul.get("condition") if isinstance(soul, dict) else soul,
            "judge": bool(m.get("judge")),
            "rows": out_rows,
        })
    return {
        "schema_version": 1,
        "description": "Sanitized leaderboard rows extracted from the benchmark results directory. "
                       "No host names, endpoints or paths are included.",
        "runs": runs,
    }


def build_x():
    models = []
    for model, run_ids, roster_run in X_MODELS:
        verdicts, details = {}, {}
        for rid in run_ids:
            mp = os.path.join(RES, rid, "matrix.json")
            if not os.path.exists(mp):
                continue
            for row in load(mp):
                verdicts[row["eksen"]] = row["karar"]
                details[row["eksen"]] = {
                    "verdict": row["karar"], "run_id": rid,
                    "wall_sec": row.get("sure_s"), "turns": row.get("tur"),
                    "fresh_tokens": row.get("taze_token"),
                }
        kp = os.path.join(RES, roster_run, "kadro_karari.json")
        kadro = load(kp).get(model, {}) if os.path.exists(kp) else {}
        order = [c for c in ["x5", "x3", "x4", "x1", "x2"] if c in verdicts]
        models.append({
            "model": model,
            "card_order": order,
            "verdicts": {c: verdicts[c] for c in order},
            "details": details,
            "roster_verdict": kadro.get("ajan_rolu"),
            "failed_axes": kadro.get("kaldı_eksenler"),
            "borderline_axes": kadro.get("sinirda_eksenler"),
            "run_ids": run_ids,
        })
    return {
        "schema_version": 1,
        "description": "Behaviour-card battery (X series): per-model verdict per card "
                       "(geçti = pass, sınırda = borderline, kaldı = fail). "
                       "Any 'kaldı' removes the model from the agent role.",
        "models": models,
    }


def build_d():
    gates = []
    for rid in D_RUNS:
        for model, v in load(os.path.join(RES, rid, "gate.json")).items():
            gates.append({
                "run_id": rid,
                "model": model,
                "threshold": v.get("esik_oran"),
                "ratio": v.get("oran"),
                "passed": v.get("geçti"),
                "volumes": v.get("hacimler"),
                "method": v.get("olum_yontemi") or v.get("olcum_yontemi"),
            })
    return {
        "schema_version": 1,
        "description": "Reasoning-effort gate (D0): ratio between reasoning volume at the highest "
                       "and the lowest effort level. The gate passes at ratio >= 3.0.",
        "gates": gates,
    }


def build_process_profile():
    pp = load(os.path.join(RES, "canary_v14_20261209", "process_profile.json"))
    prof = []
    for model, v in pp.items():
        t = v.get("totals", {})
        prof.append({
            "model": model,
            "tool_calls": t.get("calls"),
            "malformed_tool_call": (t.get("tool") or {}).get("malformed_tool_call", 0),
            "failed_tool_calls": t.get("failed", 0),
            "blocked_calls": t.get("blocked", 0),
            "repeat_after_fail": t.get("repeat_after_fail", 0),
            "path_errors": t.get("path_errors", 0),
            "cwd_errors": t.get("cwd_errors", 0),
            "hallucinated_paths": t.get("hallucinated", 0),
        })
    return {
        "schema_version": 1,
        "description": "Process profile of the R1 v1.4 canary run (8 models): tool-call discipline "
                       "extracted from the agent session database.",
        "run_id": "canary_v14_20261209",
        "models": prof,
    }


if __name__ == "__main__":
    datasets = {
        "benchmark-runs.json": build_runs(),
        "x-series.json": build_x(),
        "d-series.json": build_d(),
        "r1-v14-process-profile.json": build_process_profile(),
    }
    for name, data in datasets.items():
        with open(os.path.join(OUT, name), "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print("wrote", os.path.join("reports", "data", name))
