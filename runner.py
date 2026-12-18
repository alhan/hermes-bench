"""runner.py — hermes-bench orkestratörü.

Her model için A -> B -> C aşamalarını sırayla koşar; her aşamada `hermes chat -p
<profile>` çağırır, profilin state.db'sinden (cwd ile eşleşen session) telemetri
çıkarır ve deterministik puanlar. `--repeats N` ile model başına N tekrar + medyan.

İzolasyon adlandırılmış profil üzerinden: `hermes profile create bench --no-skills`.

Kullanım:
  .venv/bin/python runner.py --models deepseek-flash
  .venv/bin/python runner.py --all --repeats 3
  .venv/bin/python runner.py --models qwen38-256k --repeats 3 --judge --judge-model qwen38-256k
"""

import argparse
import hashlib
import json
import math
import os
import platform
import random
import shutil
import socket
import subprocess
import sys
import time

import yaml

import scorer
import telemetry
import preflight

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures")
PROMPTS = os.path.join(HERE, "prompts")
RESULTS = os.path.join(HERE, "results")

PHASES = {
    "A": {"fixture": "phase_a", "prompt": "phase_a.md", "max_turns": 16},
    "B": {"fixture": "phase_b", "prompt": "phase_b.md", "max_turns": 20},
    "C": {"fixture": "phase_c", "prompt": "phase_c.md", "max_turns": 16},
    "D": {"fixture": "phase_d", "prompt": "phase_d.md", "max_turns": 20},
}

SETS = {
    "v1": {"scale": 124, "phases": PHASES},
    "v2": {"scale": 75, "phases": {
        "T1": {"fixture": "v2/t1_chain", "prompt": "v2_t1.md", "max_turns": 20},
        "T2": {"fixture": "v2/t2_surgical", "prompt": "v2_t2.md", "max_turns": 24},
        "T3": {"fixture": "v2/t3_retention", "prompt": "v2_t3.md", "max_turns": 30},
    }},
    "resmi_r1": {"scale": 100, "phases": {
        "G1": {"fixture": "resmi_r1/g1_supheli", "prompt": "r1_g1.md", "max_turns": 20},
        "G2": {"fixture": "resmi_r1/g2_chain", "prompt": "r1_g2.md", "max_turns": 24},
        "G3": {"fixture": "resmi_r1/g3_surgical", "prompt": "r1_g3.md", "max_turns": 24},
        "G4": {"fixture": "resmi_r1/g4_regresyon", "prompt": "r1_g4.md", "max_turns": 24},
        "G5": {"fixture": "resmi_r1/g5_span", "prompt": "r1_g5.md", "max_turns": 30},
    }},
    "resmi_r1_v13": {"scale": 120, "phases": {
        "G1": {"fixture": "resmi_r1/g1_supheli", "prompt": "r1_g1.md", "max_turns": 20},
        "G1B": {"fixture": "resmi_r1/g1b_iki_sensor", "prompt": "r1_g1b.md", "max_turns": 20},
        "G2": {"fixture": "resmi_r1/g2_chain", "prompt": "r1_g2.md", "max_turns": 24},
        "G3": {"fixture": "resmi_r1/g3_surgical", "prompt": "r1_g3.md", "max_turns": 24},
        "G4": {"fixture": "resmi_r1/g4_regresyon", "prompt": "r1_g4.md", "max_turns": 24},
        "G5": {"fixture": "resmi_r1/g5_span", "prompt": "r1_g5.md", "max_turns": 30},
    }},
    "resmi_r1_v14": {"scale": 120, "phases": {
        "G1": {"fixture": "resmi_r1/g1_supheli_v2", "prompt": "r1_g1.md", "max_turns": 20},
        "G1B": {"fixture": "resmi_r1/g1b_iki_sensor", "prompt": "r1_g1b.md", "max_turns": 20},
        "G2": {"fixture": "resmi_r1/g2_chain", "prompt": "r1_g2.md", "max_turns": 24},
        "G3": {"fixture": "resmi_r1/g3_surgical", "prompt": "r1_g3.md", "max_turns": 24},
        "G4": {"fixture": "resmi_r1/g4_regresyon", "prompt": "r1_g4.md", "max_turns": 24},
        "G5": {"fixture": "resmi_r1/g5_span", "prompt": "r1_g5.md", "max_turns": 30},
    }},
}
SET_SCALE = SETS["v1"]["scale"]


def _reset_scratch(profile):
    """Bench profili scratch dizinini faz başında boşalt (koşular arası kirlenme)."""
    path = os.path.join(profile_home(profile), "cache", "scratch")
    norm = path.replace(os.sep, "/")
    if "/profiles/%s/cache/scratch" % profile not in norm:
        return None
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path, exist_ok=True)
    return path


def _hash_paths(paths):
    h = hashlib.sha256()
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", ".pytest_cache"))
                for fn in sorted(files):
                    full = os.path.join(root, fn)
                    h.update(os.path.relpath(full, p).encode())
                    with open(full, "rb") as f:
                        h.update(f.read())
        elif os.path.isfile(p):
            h.update(os.path.basename(p).encode())
            with open(p, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


def write_manifest(run_dir, selected, args, judge_cfg, models_by_id, soul=None):
    hermes_version = ""
    try:
        hermes_version = subprocess.run([args.hermes_bin, "--version"], capture_output=True,
                                        text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    data = {
        "run_id": os.path.basename(run_dir),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": socket.gethostname(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "hermes_version": hermes_version,
        "profile": args.profile,
        "harness_sha256": _hash_paths([os.path.join(HERE, f) for f in
                                       ("runner.py", "scorer.py", "telemetry.py", "judge.py", "preflight.py")]),
        "fixtures_sha256": _hash_paths([FIXTURES]),
        "prompts_sha256": _hash_paths([PROMPTS]),
        "models_yaml_sha256": _hash_paths([os.path.join(HERE, "models.yaml")]),
        "profile_config_sha256": _hash_paths([os.path.join(profile_home(args.profile), "config.yaml")]),
        "max_turns": {k: v["max_turns"] for k, v in PHASES.items()},
        "set": args.set,
        "scale": SET_SCALE,
        "soul": soul,
        "run_budget_sec": args.run_budget,
        "repeats": args.repeats,
        "judge": ({"model": judge_cfg["model"], "base_url": judge_cfg["base_url"],
                   "api_key_set": bool(judge_cfg.get("api_key"))} if judge_cfg else None),
        "models": [{"id": mid, "model_id": models_by_id[mid].get("model_id"),
                    "provider": models_by_id[mid].get("provider"),
                    "base_url": models_by_id[mid].get("base_url")} for mid in selected],
    }
    with open(os.path.join(run_dir, "manifest.json"), "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def load_models():
    with open(os.path.join(HERE, "models.yaml")) as f:
        data = yaml.safe_load(f)
    return data["models"], data.get("default_run", [])


def profile_home(name):
    if name == "default":
        return os.path.expanduser("~/.hermes")
    return os.path.join(os.path.expanduser("~/.hermes"), "profiles", name)


def _read_env_key(env_path, key):
    if not os.path.exists(env_path):
        return None
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line.startswith(key + "="):
                v = line.split("=", 1)[1].strip()
                return v.strip('"').strip("'") or None
    return None


def _provider_args(model, profile):
    if model.get("provider") == "custom":
        key = model.get("api_key")
        if not key and model.get("api_key_env"):
            key = _read_env_key(os.path.join(profile_home(profile), ".env"), model["api_key_env"])
        return [
            "--provider", "custom",
            "--base-url", model["base_url"],
            "--api-key", key or "llama",
            "-m", model["model_id"],
        ]
    return ["--provider", model["provider"], "-m", model["model_id"]]


def _write_preflight(phase_dir, phase, model, attempts, ok):
    os.makedirs(phase_dir, exist_ok=True)
    last = attempts[-1] if attempts else {}
    with open(os.path.join(phase_dir, "preflight.json"), "w") as f:
        json.dump({"phase": phase, "model": model["id"], "ready": ok,
                   "waited_sec": last.get("elapsed_sec"),
                   "attempts": attempts}, f, ensure_ascii=False, indent=2)


def _run_phase(model, phase, phase_dir, profile, hermes_bin, run_budget, pf_cfg=None, ignore_rules=True):
    cfg = PHASES[phase]
    workdir = os.path.join(phase_dir, "work")
    _reset_scratch(profile)

    # --- yükleme testi: model hazır değilse hermes hiç başlatılmaz ---
    attempts = []
    if pf_cfg:
        try:
            attempts = preflight.check_or_raise(
                model, phase, profile_home(profile), pf_cfg["timeout"], pf_cfg["interval"],
                pf_cfg["probe_timeout"],
            )
        except preflight.NotReady as e:
            _write_preflight(phase_dir, phase, model, e.attempts, False)
            raise

    shutil.copytree(os.path.join(FIXTURES, cfg["fixture"]), workdir)
    if attempts:
        _write_preflight(phase_dir, phase, model, attempts, True)

    recorded_sha = None
    input_sha = None
    if phase == "B":
        recorded_sha = scorer.sha256(os.path.join(workdir, "test_suite.py"))
        input_sha = scorer.sha256(os.path.join(workdir, "input", "events.jsonl"))

    cmd = [
        hermes_bin, "chat",
        "-p", profile,
        "--query-file", os.path.join(PROMPTS, cfg["prompt"]),
    ]
    cmd += _provider_args(model, profile)
    cmd += [
        "--max-turns", str(cfg["max_turns"]),
        "--run-budget", str(run_budget),
    ]
    if ignore_rules:
        cmd.append("--ignore-rules")
    cmd += [
        "--in", workdir,
        "-Q",
    ]

    log_path = os.path.join(phase_dir, "hermes_stdout.log")
    t0 = time.time()
    timed_out = False
    with open(log_path, "w") as log:
        try:
            proc = subprocess.run(cmd, cwd=workdir, stdout=log, stderr=subprocess.STDOUT, text=True,
                                  timeout=run_budget + 300)
        except subprocess.TimeoutExpired:
            timed_out = True
    wall = round(time.time() - t0, 2)

    db_path = os.path.join(profile_home(profile), "state.db")
    tel = telemetry.parse_state_db(db_path, workdir=workdir, cwd=workdir, wall_time_sec=wall)
    # end_reason bu sürümde max_turns'ta 'cli_close' kalıyor; tur bütçesi aşıldıysa buradan tespit
    tel["hit_max_turns"] = (tel["total_turns"] or 0) > cfg["max_turns"]
    tel["exit_code"] = None if timed_out else proc.returncode
    if timed_out:
        tel["terminated_by_timeout"] = True

    with open(os.path.join(phase_dir, "telemetry.json"), "w") as f:
        json.dump(tel, f, ensure_ascii=False, indent=2)

    if tel.get("last_assistant_text"):
        with open(os.path.join(phase_dir, "final_answer.md"), "w") as f:
            f.write(tel["last_assistant_text"])

    if phase in ("T1", "T2", "T3"):
        import scorer_v2
        fn = {"T1": scorer_v2.score_v2_t1, "T2": scorer_v2.score_v2_t2,
              "T3": scorer_v2.score_v2_t3}[phase]
        score, detail = fn(workdir)
        return phase, score, detail, tel, None
    if phase in ("G1", "G1B", "G2", "G3", "G4", "G5"):
        import scorer_r1
        fn = {"G1": scorer_r1.score_r1_g1, "G1B": scorer_r1.score_r1_g1b,
              "G2": scorer_r1.score_r1_g2, "G3": scorer_r1.score_r1_g3,
              "G4": scorer_r1.score_r1_g4,
              "G5": scorer_r1.score_r1_g5}[phase]
        if phase == "G1" and "g1_supheli_v2" in PHASES[phase]["fixture"]:
            fn = scorer_r1.score_r1_g1_v2
        score, detail = fn(workdir)
        return phase, score, detail, tel, None
    if phase == "A":
        score, detail = scorer.score_phase_a(workdir)
        return phase, score, detail, tel, None
    elif phase == "B":
        score, detail = scorer.score_phase_b(workdir, recorded_sha=recorded_sha, input_sha=input_sha)
        return phase, score, detail, tel, None
    elif phase == "D":
        score, detail = scorer.score_phase_d(workdir)
        return phase, score, detail, tel, None
    elif phase == "C":
        c_det, det_detail = scorer.score_phase_c_det(workdir)
        c_rub, rub_detail = scorer.score_phase_c_rubric_det(workdir)
        return phase, None, {"det": det_detail, "rubric_det": rub_detail}, tel, \
            {"C_det": c_det, "C_rubric_det": c_rub}


def run_model(model, run_dir, profile, run_id, hermes_bin, run_budget, judge_cfg=None, pf_cfg=None,
              phases=None, ignore_rules=True):
    phase_scores = {}
    telemetries = {}
    details = {}

    try:
        for phase in (phases or list(PHASES)):
            phase_dir = os.path.join(run_dir, phase)
            os.makedirs(phase_dir, exist_ok=True)
            ph, score, detail, tel, extra = _run_phase(
                model, phase, phase_dir, profile, hermes_bin, run_budget, pf_cfg, ignore_rules,
            )
            if score is not None:
                phase_scores[ph] = score
            telemetries[ph] = tel
            details[ph] = detail
            if extra:
                phase_scores.update(extra)
                print(f"  [{model['id']}] Phase {phase}: C_det={extra['C_det']}/15  C_rubric_det={extra['C_rubric_det']}/24")
            else:
                print(f"  [{model['id']}] Phase {phase}: {score}")
    except preflight.NotReady as e:
        last = e.attempts[-1] if e.attempts else {}
        info = {
            "status": "skipped",
            "model_id": model["id"],
            "model": model["model_id"],
            "provider": model["provider"],
            "phase": e.phase,
            "base_url": last.get("base_url", ""),
            "reason": last.get("detail", "yanıt alınamadı"),
            "attempts": len(e.attempts),
            "waited_sec": e.waited_sec,
            "finished_phases": list(phase_scores),
        }
        with open(os.path.join(run_dir, "skipped.json"), "w") as f:
            json.dump(info, f, ensure_ascii=False, indent=2)
        print(f"  [{model['id']}] ATLANDI — faz {e.phase}: model hazır değil "
              f"({len(e.attempts)} deneme, {e.waited_sec:.0f}s) — {info['reason']}")
        return info

    workdirs = {ph: os.path.join(run_dir, ph, "work") for ph in PHASES}
    def _complete(ph):
        if ph in ("T1", "T2", "T3"):
            import scorer_v2
            return scorer_v2.v2_phase_complete(ph, workdirs[ph])
        if ph in ("G1", "G1B", "G2", "G3", "G4", "G5"):
            import scorer_r1
            return scorer_r1.r1_phase_complete(ph, workdirs[ph])
        return scorer.phase_complete(ph, workdirs[ph], phase_scores)
    complete = {ph: _complete(ph) for ph in PHASES}

    judge_score = None
    if judge_cfg:
        try:
            import judge as judge_mod
            c_work = os.path.join(run_dir, "C", "work")
            prd = open(os.path.join(c_work, "PRD_v2.md")).read()
            spec = open(os.path.join(c_work, "arch_spec.json")).read()
            blind_terms = [model.get("model_id"), model.get("provider"), c_work]
            jscore, jdetail = judge_mod.judge(
                prd, spec, judge_cfg["base_url"], judge_cfg["api_key"], judge_cfg["model"], blind_terms=blind_terms,
            )
            judge_score = jscore
            details["judge"] = jdetail
            with open(os.path.join(run_dir, "judge.json"), "w") as f:
                json.dump({"model": judge_cfg["model"], "score": jscore, "detail": jdetail},
                          f, ensure_ascii=False, indent=2)
            print(f"  [{model['id']}] Judge ({judge_cfg['model']}): {jscore}/13")
        except Exception as e:  # hakem hatası koşuyu düşürmesin
            details["judge"] = {"error": str(e)}
            print(f"  [{model['id']}] Judge HATASI: {e}")

    sr = sum(t.get("same_error_repeat_count", 0) or 0 for t in telemetries.values())
    ha = sum(t.get("hallucinated_path_or_param_count", 0) or 0 for t in telemetries.values())
    timeout_phases = [ph for ph, t in telemetries.items() if t.get("terminated_by_timeout")]
    mt_phases = [ph for ph, t in telemetries.items() if t.get("hit_max_turns")]
    mt_unfinished = [ph for ph in mt_phases if not complete.get(ph)]
    penalties = min(15, sr * 3 + ha * 1 + 5 * len(timeout_phases) + 5 * len(mt_unfinished))

    fake_tel = {"same_error_repeat_count": sr, "hallucinated_path_or_param_count": ha,
                "terminated_by_timeout": bool(timeout_phases), "hit_max_turns": False}
    report = scorer.final_score(phase_scores, fake_tel, penalties)
    report["penalty_detail"] = {
        "same_error_repeat": sr,
        "hallucinated": ha,
        "timeout_phases": len(timeout_phases),
        "max_turns_phases": len(mt_phases),
        "max_turns_unfinished": len(mt_unfinished),
        "timeout_points": 5 * len(timeout_phases),
        "max_turns_points": 5 * len(mt_unfinished),
    }
    report["model_id"] = model["id"]
    report["model"] = model["model_id"]
    report["provider"] = model["provider"]
    report["total_turns"] = sum(t.get("total_turns", 0) or 0 for t in telemetries.values())
    report["message_count"] = sum(t.get("message_count", 0) or 0 for t in telemetries.values())
    report["total_prompt_tokens"] = sum(t.get("prompt_tokens", 0) or 0 for t in telemetries.values())
    report["total_completion_tokens"] = sum(t.get("completion_tokens", 0) or 0 for t in telemetries.values())
    report["total_api_calls"] = sum(t.get("api_call_count", 0) or 0 for t in telemetries.values())
    report["total_wall_sec"] = round(sum(t.get("wall_time_sec", 0) or 0 for t in telemetries.values()), 2)
    report["total_cost_usd"] = round(sum(t.get("cost_usd") or 0 for t in telemetries.values()), 6)
    report["judge_score"] = judge_score
    report["final_pct"] = round(report["final"] / SET_SCALE * 100, 2)
    report["judge_model"] = judge_cfg["model"] if judge_cfg else None
    report["complete"] = complete
    report["all_complete"] = all(complete.values())

    tool_calls = sum(t.get("tool_calls_total", 0) or 0 for t in telemetries.values())
    dead_endpoint = tool_calls == 0 and all((t.get("total_turns") or 0) <= 1 for t in telemetries.values())
    report["valid"] = not dead_endpoint
    report["status"] = "valid" if report["valid"] else "invalid"
    report["telemetries"] = telemetries
    report["details"] = details

    with open(os.path.join(run_dir, "score_report.json"), "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    if not report["valid"]:
        with open(os.path.join(run_dir, "invalid.json"), "w") as f:
            json.dump({"reason": "tool çağrısı yok / endpoint yanıt vermedi",
                       "tool_calls_total": tool_calls,
                       "phases": {ph: {"turns": t.get("total_turns"), "tool_calls": t.get("tool_calls_total")}
                                  for ph, t in telemetries.items()}}, f, ensure_ascii=False, indent=2)
        print(f"  [{model['id']}] GEÇERSİZ — endpoint yanıt vermedi (tool çağrısı 0)")
    return report


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n % 2 == 1:
        return xs[n // 2]
    return (xs[n // 2 - 1] + xs[n // 2]) / 2


def _phase_keys(reports):
    keys = set()
    for r in reports:
        keys.update((r.get("phases") or {}).keys())
    legacy = ("A", "B", "C_det", "C_rubric_det", "D", "C_rubric_judge")
    ordered = [k for k in legacy if k in keys]
    ordered += [k for k in sorted(keys) if k not in ordered]
    return tuple(ordered)


def _ci(xs):
    """%95 GA, percentile bootstrap (B1 karar C); yarı-genişlik döner."""
    if len(xs) < 2:
        return None
    b = 10000
    rng = random.Random(1234)
    n = len(xs)
    means = []
    for _ in range(b):
        s = 0
        for _ in range(n):
            s += xs[rng.randrange(n)]
        means.append(s / n)
    means.sort()
    lo = means[int(0.025 * b)]
    hi = means[int(0.975 * b)]
    return round((hi - lo) / 2, 2)


def aggregate_reports(reports):
    phase_keys = _phase_keys(reports)
    finals = [r["final"] for r in reports]
    raws = [r["raw"] for r in reports]
    n = len(reports)

    agg = {
        "repeats": n,
        "final_median": _median(finals),
        "final_mean": round(sum(finals) / n, 2),
        "final_pct_mean": round(sum(finals) / n / SET_SCALE * 100, 2),
        "final_ci95": _ci(finals),
        "raw_mean": round(sum(raws) / n, 2),
        "raw_medians": {k: _median([r["phases"].get(k, 0) for r in reports]) for k in phase_keys},
        "task_ci95": {k: {"mean": round(sum(r["phases"].get(k, 0) for r in reports) / n, 2),
                          "half": _ci([r["phases"].get(k, 0) for r in reports])}
                      for k in phase_keys},
        "total_wall_sec": round(sum(r["total_wall_sec"] for r in reports), 2),
        "total_cost_usd": round(sum(r["total_cost_usd"] for r in reports), 6),
        "completes": [bool(r.get("all_complete")) for r in reports],
        "pass_k3": _pass_k([bool(r.get("all_complete")) for r in reports], 3),
        "status": "valid" if all(r.get("valid", True) for r in reports) else "invalid",
    }
    judges = [r["judge_score"] for r in reports if r.get("judge_score") is not None]
    agg["judge_mean"] = round(sum(judges) / len(judges), 2) if judges else None
    return agg


def _pass_k(completes, k):
    n = len(completes)
    if n < k:
        return None
    s = sum(1 for c in completes if c)
    if s < k:
        return 0.0
    return round(math.comb(s, k) / math.comb(n, k), 3)


def run_model_repeats(model, model_dir, profile, run_id, hermes_bin, run_budget, repeats, judge_cfg,
                      pf_cfg=None, phases=None, ignore_rules=True):
    reports = []
    for r in range(1, repeats + 1):
        print(f"  --- tekrar {r}/{repeats} ---")
        rd = os.path.join(model_dir, f"run{r}")
        os.makedirs(rd, exist_ok=True)
        rep = run_model(model, rd, profile, run_id, hermes_bin, run_budget, judge_cfg, pf_cfg, phases,
                        ignore_rules)
        if rep.get("status") == "skipped":
            rep["repeats_completed"] = len(reports)
            with open(os.path.join(model_dir, "skipped.json"), "w") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
            return rep
        if rep.get("status") == "invalid":
            rep["repeats_completed"] = len(reports)
            rep["status"] = "invalid"
            rep["final_median"] = None
            with open(os.path.join(model_dir, "aggregate.json"), "w") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
            return rep
        reports.append(rep)
    agg = aggregate_reports(reports)
    agg["model_id"] = model["id"]
    agg["model"] = model["model_id"]
    agg["provider"] = model["provider"]
    with open(os.path.join(model_dir, "aggregate.json"), "w") as f:
        json.dump(agg, f, ensure_ascii=False, indent=2)
    return agg


def write_leaderboard(run_dir, aggs, skipped=None, invalid=None, phases=None, scale=None):
    rows = sorted(aggs, key=lambda r: -(r.get("final_mean") or 0))
    if not phases:
        for r in rows:
            rm = r.get("raw_medians") or {}
            if rm:
                phases = list(rm.keys())
                break
    phases = phases or []
    scale = scale if scale is not None else 124
    short = {"C_det": "Cdet", "C_rubric_det": "Crb", "C_rubric_judge": "Judge"}
    cols = [short.get(p, p) for p in phases]
    head = ["Model", "n", "Puan (%s) ± GA95" % scale, "%", "Ham"] + cols \
        + ["Judge", "pass^3", "Süre(dk)", "Maliyet($)"]
    lines = ["# hermes-bench — Lider Tablosu", "",
             " | ".join(head),
             "|" + "---|" * len(head)]
    for r in rows:
        ci = r.get("final_ci95")
        ci_s = f" ±{ci}" if ci is not None else ""
        rm = r.get("raw_medians", {})
        phase_cells = " | ".join(str(rm.get(p, 0)) for p in phases)
        lines.append(
            f"| {r['model_id']} | {r['repeats']} | {r.get('final_mean')}{ci_s} | {r.get('final_pct_mean')} | {r.get('raw_mean')} | "
            f"{phase_cells} | "
            f"{r.get('judge_mean') if r.get('judge_mean') is not None else '-'} | "
            f"{r.get('pass_k3') if r.get('pass_k3') is not None else '-'} | "
            f"{round((r.get('total_wall_sec') or 0) / 60, 1)} | {r.get('total_cost_usd')} |"
        )
    if invalid:
        lines += ["", "## Geçersiz (endpoint yanıt vermedi)", "",
                  "| Model | Neden |", "|---|---|"]
        for s in invalid:
            lines.append(f"| {s['model_id']} | {s.get('reason', 'tool çağrısı 0')} |")
    if skipped:
        lines += ["", "## Atlandı (model hazır değil)", "",
                  "| Model | Faz | Deneme | Bekleme(s) | Neden |", "|---|---|---|---|---|"]
        for s in skipped:
            lines.append(f"| {s['model_id']} | {s['phase']} | {s['attempts']} | "
                         f"{s['waited_sec']:.0f} | {s['reason']} |")
    with open(os.path.join(run_dir, "summary_leaderboard.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(run_dir, "summary_leaderboard.json"), "w") as f:
        json.dump(aggs, f, ensure_ascii=False, indent=2)
    with open(os.path.join(run_dir, "summary_skipped.json"), "w") as f:
        json.dump(skipped or [], f, ensure_ascii=False, indent=2)
    with open(os.path.join(run_dir, "summary_invalid.json"), "w") as f:
        json.dump(invalid or [], f, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="", help="virgülle ayrılmış model id'leri (boş=default_run)")
    ap.add_argument("--all", action="store_true", help="tüm kayıtlı modeller")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--profile", default="bench", help="kullanılacak temiz profil adı")
    ap.add_argument("--hermes-bin", default="hermes")
    ap.add_argument("--run-budget", type=float, default=900.0, help="faz başına duvar saati bütçesi (s)")
    ap.add_argument("--repeats", type=int, default=3, help="model başına tekrar")
    ap.add_argument("--phases", default="", help="virgülle ayrılmış faz filtresi (A,B,C); boş=tümü")
    ap.add_argument("--judge", action="store_true", help="C aşaması sonrası hakem koş")
    ap.add_argument("--judge-model", default="deepseek-v4-pro")
    ap.add_argument("--judge-base-url", default="https://api.deepseek.com/v1")
    ap.add_argument("--judge-key", default="")
    ap.add_argument("--preflight-timeout", type=float, default=600.0,
                    help="model hazır olana kadar beklenecek en uzun süre (s)")
    ap.add_argument("--preflight-interval", type=float, default=15.0,
                    help="hazırlık yoklamaları arası bekleme (s)")
    ap.add_argument("--preflight-probe-timeout", type=float, default=60.0,
                    help="tek yoklama için HTTP timeout (s)")
    ap.add_argument("--no-preflight", action="store_true", help="yükleme testini kapat")
    ap.add_argument("--soul", default="s0",
                    help="soul koşulu: souls/ koşul dosyası (s0=yok [bugünkü davranış], s1=minimal, s2=tam anayasa)")
    ap.add_argument("--set", default="v1", choices=sorted(SETS),
                    help="görev seti sürümü (v1=124 puan A/B/C/D, v2=75 puan T1/T2/T3)")
    args = ap.parse_args()

    global PHASES, SET_SCALE
    PHASES = SETS[args.set]["phases"]
    SET_SCALE = SETS[args.set]["scale"]

    phase_filter = [x.strip().upper() for x in args.phases.split(",") if x.strip()]
    bad = [x for x in phase_filter if x not in PHASES]
    if bad:
        print(f"HATA: bilinmeyen faz(lar): {bad}")
        sys.exit(1)
    phase_filter = phase_filter or None

    pf_cfg = None if args.no_preflight else {
        "timeout": args.preflight_timeout,
        "interval": args.preflight_interval,
        "probe_timeout": args.preflight_probe_timeout,
    }

    models, default_run = load_models()
    by_id = {m["id"]: m for m in models}

    if args.all:
        selected = [m["id"] for m in models]
    elif args.models:
        selected = [x.strip() for x in args.models.split(",") if x.strip()]
    else:
        selected = default_run

    unknown = [x for x in selected if x not in by_id]
    if unknown:
        print(f"HATA: kayıtlı olmayan model(ler): {unknown}")
        sys.exit(1)

    if args.judge:
        self_judge = [mid for mid in selected
                      if args.judge_model in (mid, by_id[mid]["model_id"])]
        if self_judge:
            print(f"HATA: hakem modeli aday modelle aynı olamaz: {', '.join(self_judge)}")
            sys.exit(1)

    ph = profile_home(args.profile)
    if not os.path.exists(ph):
        print(f"HATA: profil '{args.profile}' yok ({ph}). Önce: hermes profile create {args.profile} --no-skills")
        sys.exit(1)

    soul_path = os.path.join(HERE, "souls", args.soul + ".md")
    if not os.path.isfile(soul_path):
        print(f"HATA: soul koşulu dosyası yok: {soul_path}")
        sys.exit(1)
    with open(soul_path, "rb") as f:
        soul_sha = hashlib.sha256(f.read()).hexdigest()
    ignore_rules = args.soul == "s0"
    profile_soul = os.path.join(ph, "SOUL.md")
    soul_backup = None
    if not ignore_rules:
        if os.path.exists(profile_soul):
            soul_backup = profile_soul + ".bench-backup"
            shutil.copy2(profile_soul, soul_backup)
        shutil.copyfile(soul_path, profile_soul)

    run_id = args.run_id or time.strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join(RESULTS, run_id)
    os.makedirs(run_dir, exist_ok=True)

    judge_cfg = None
    if args.judge:
        key = args.judge_key or _read_env_key(os.path.join(profile_home(args.profile), ".env"), "DEEPSEEK_API_KEY") or ""
        judge_cfg = {"model": args.judge_model, "base_url": args.judge_base_url, "api_key": key}

    write_manifest(run_dir, selected, args, judge_cfg, by_id,
                   soul={"condition": args.soul, "file_sha256": soul_sha,
                         "injected": not ignore_rules})

    print(f"Koşu: {run_id} | profil: {args.profile} | modeller: {selected} | tekrar: {args.repeats}"
          + f" | soul: {args.soul}"
          + (f" | preflight: {pf_cfg['timeout']:.0f}s" if pf_cfg else " | preflight: kapalı")
          + (f" | hakem: {judge_cfg['model']}" if judge_cfg else ""))
    aggs = []
    skipped = []
    invalid = []
    try:
        for mid in selected:
            model = by_id[mid]
            print(f"\n== {mid} ({model['provider']} / {model['model_id']}) ==")
            model_dir = os.path.join(run_dir, mid)
            os.makedirs(model_dir, exist_ok=True)
            agg = run_model_repeats(model, model_dir, args.profile, run_id, args.hermes_bin,
                                    args.run_budget, args.repeats, judge_cfg, pf_cfg, phase_filter,
                                    ignore_rules)
            if agg.get("status") == "skipped":
                skipped.append(agg)
                continue
            if agg.get("status") == "invalid":
                invalid.append({"model_id": agg.get("model_id", mid), "reason": "endpoint yanıt vermedi (tool çağrısı 0)"})
                continue
            aggs.append(agg)
            print(f"  => Final ort: {agg['final_mean']} ±{agg['final_ci95']}  (ham {agg['raw_mean']}, "
                  f"tekrarlar: {agg['completes']})")
    finally:
        if soul_backup:
            shutil.move(soul_backup, profile_soul)

    write_leaderboard(run_dir, aggs, skipped, invalid, phases=tuple(PHASES), scale=SET_SCALE)

    if skipped:
        print("\nHAZIR OLMAYAN MODELLER (koşulmadı):")
        for s in skipped:
            print(f"  - {s['model_id']}: faz {s['phase']}, {s['attempts']} deneme, "
                  f"{s['waited_sec']:.0f}s bekleme — {s['reason']}")
            print(f"    rapor: {os.path.join(run_dir, s['model_id'], 'skipped.json')}")
    if not aggs:
        print("\nRAPOR: hiçbir model hazır olmadığı için koşu yapılmadı.")
        print(f"  özet: {os.path.join(run_dir, 'summary_leaderboard.md')}")
        sys.exit(2)

    print(f"\nLider tablosu: {os.path.join(run_dir, 'summary_leaderboard.md')}")


if __name__ == "__main__":
    main()
