"""rescore.py — kayıtlı koşuların telemetrisini state.db'den YENİDEN üretip cezaları yeniden hesaplar.

Model çağrısı yapmaz, GPU kullanmaz. `state.db` (bench profili) + faz workdir'leri duruyorsa
her koşu için telemetri yeniden üretilir; `hallucinated_path` gibi sayaçların düzeltilmiş
sürümüyle ceza/final/aggregate/lider tablosu güncellenir.

Kullanım:
  .venv/bin/python rescore.py --run-id canary_v12_5modeli_20261206            # kuru koşu (karşılaştırma)
  .venv/bin/python rescore.py --run-id canary_v12_5modeli_20261206 --apply    # yaz + yedek al
  .venv/bin/python rescore.py --run-id X --only muse --apply                  # tek model

Yedek: `results/<run_id>/_rescore_backup_<zaman>/` (score_report.json, aggregate.json,
summary_leaderboard.*, faz telemetry.json). Yazma sırası: telemetry → score_report →
aggregate → lider tablosu.
"""

import argparse
import glob
import json
import os
import shutil
import sys
import time

import runner
import scorer
import telemetry


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _phase_complete(ph, workdir, phase_scores):
    if ph in ("T1", "T2", "T3"):
        import scorer_v2
        return scorer_v2.v2_phase_complete(ph, workdir)
    if ph in ("G1", "G1B", "G2", "G3", "G4", "G5"):
        import scorer_r1
        return scorer_r1.r1_phase_complete(ph, workdir)
    return scorer.phase_complete(ph, workdir, phase_scores)


def _penalties(telemetries, complete):
    sr = sum((t.get("same_error_repeat_count") or 0) for t in telemetries.values())
    ha = sum((t.get("hallucinated_path_or_param_count") or 0) for t in telemetries.values())
    timeout_phases = [ph for ph, t in telemetries.items() if t.get("terminated_by_timeout")]
    mt_phases = [ph for ph, t in telemetries.items() if t.get("hit_max_turns")]
    mt_unfinished = [ph for ph in mt_phases if not complete.get(ph)]
    penalty = min(15, sr * 3 + ha * 1 + 5 * len(timeout_phases) + 5 * len(mt_unfinished))
    detail = {
        "same_error_repeat": sr,
        "hallucinated": ha,
        "timeout_phases": len(timeout_phases),
        "max_turns_phases": len(mt_phases),
        "max_turns_unfinished": len(mt_unfinished),
        "timeout_points": 5 * len(timeout_phases),
        "max_turns_points": 5 * len(mt_unfinished),
    }
    fake = {"same_error_repeat_count": sr, "hallucinated_path_or_param_count": ha,
            "terminated_by_timeout": bool(timeout_phases), "hit_max_turns": False}
    return penalty, detail, fake


def _rescore_phases(rd, phase_scores, details):
    """Faz puanlarını workdir'lerden deterministik yeniden hesapla (model çağrısı yok)."""
    import scorer_r1
    out, det = dict(phase_scores or {}), dict(details or {})
    fns = {"G1": scorer_r1.score_r1_g1, "G1B": scorer_r1.score_r1_g1b,
           "G2": scorer_r1.score_r1_g2,
           "G3": scorer_r1.score_r1_g3, "G4": scorer_r1.score_r1_g4,
           "G5": scorer_r1.score_r1_g5}
    try:
        import scorer_v2
        fns.update({"T1": scorer_v2.score_v2_t1, "T2": scorer_v2.score_v2_t2,
                    "T3": scorer_v2.score_v2_t3})
    except ImportError:
        pass
    manifest_path = os.path.join(rd, "..", "..", "manifest.json")
    set_name = ""
    if os.path.exists(manifest_path):
        try:
            set_name = json.load(open(manifest_path)).get("set", "")
        except (json.JSONDecodeError, OSError):
            set_name = ""
    if set_name == "resmi_r1_v14":
        fns["G1"] = scorer_r1.score_r1_g1_v2
    for ph, fn in fns.items():
        wd = os.path.join(rd, ph, "work")
        if not os.path.isdir(wd):
            continue
        try:
            sc, d = fn(wd)
        except Exception as e:  # tek faz hatası koşuyu düşürmesin
            print(f"  UYARI: {ph} yeniden puanlanamadı ({os.path.basename(rd)}): {e}")
            continue
        out[ph], det[ph] = sc, d
    return out, det


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--profile", default="bench")
    ap.add_argument("--only", default="", help="model dizini alt dize filtresi")
    ap.add_argument("--apply", action="store_true", help="sonuçları yaz (varsayılan: kuru koşu)")
    ap.add_argument("--phases", action="store_true",
                    help="faz puanlarını workdir'lerden deterministik olarak YENİDEN hesapla "
                         "(scorer değişikliği sonrası; G1-G5 ve T1-T3 destekli)")
    args = ap.parse_args()

    run_dir = os.path.join(runner.RESULTS, args.run_id)
    if not os.path.isdir(run_dir):
        sys.exit(f"HATA: koşu yok: {run_dir}")
    manifest = _load(os.path.join(run_dir, "manifest.json")) or {}
    scale = manifest.get("scale") or runner.SET_SCALE
    runner.SET_SCALE = scale
    max_turns = manifest.get("max_turns") or {}
    db_path = os.path.join(runner.profile_home(args.profile), "state.db")
    if not os.path.exists(db_path):
        sys.exit(f"HATA: state.db yok: {db_path}")

    backup = None
    if args.apply:
        backup = os.path.join(run_dir, "_rescore_backup_" + time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(backup)
        for pattern in ("*/run*/score_report.json", "*/aggregate.json", "summary_leaderboard.*",
                        "*/run*/*/telemetry.json"):
            for src in glob.glob(os.path.join(run_dir, pattern)):
                rel = os.path.relpath(src, run_dir)
                dst = os.path.join(backup, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)

    aggs, rows, missing, invalid = [], [], [], []
    print(f"{'model':24s} {'ceza eski→yeni':>16s} {'final eski→yeni':>17s}  halüsinasyon(gerçek/olay)  blok")
    print("-" * 100)

    for model_dir in sorted(glob.glob(os.path.join(run_dir, "*"))):
        if not os.path.isdir(model_dir) or os.path.basename(model_dir).startswith("_"):
            continue
        mid = os.path.basename(model_dir)
        if args.only and args.only not in mid:
            continue
        if os.path.exists(os.path.join(model_dir, "skipped.json")):
            continue
        reports = []
        for sp in sorted(glob.glob(os.path.join(model_dir, "run*", "score_report.json"))):
            rd = os.path.dirname(sp)
            rep = _load(sp)
            if not rep:
                continue
            phase_scores = dict(rep.get("phases") or {})
            old_scores = dict(phase_scores)
            details = rep.get("details") or {}
            if args.phases:
                phase_scores, details = _rescore_phases(rd, phase_scores, details)
            new_tel = {}
            for tp in sorted(glob.glob(os.path.join(rd, "*", "telemetry.json"))):
                phase = os.path.basename(os.path.dirname(tp))
                old = _load(tp) or {}
                wd = os.path.join(os.path.dirname(tp), "work")
                sid = old.get("session_id")
                tel = telemetry.parse_state_db(db_path, workdir=wd, session_id=sid,
                                               wall_time_sec=old.get("wall_time_sec"))
                if tel.get("session_id") is None:
                    missing.append((mid, phase))
                    new_tel[phase] = old
                    continue
                if phase in max_turns:
                    tel["hit_max_turns"] = (tel.get("total_turns") or 0) > max_turns[phase]
                tel["exit_code"] = old.get("exit_code")
                new_tel[phase] = tel

            workdirs = {ph: os.path.join(rd, ph, "work") for ph in new_tel}
            complete = {ph: _phase_complete(ph, workdirs[ph], phase_scores) for ph in new_tel}
            penalty, detail, fake = _penalties(new_tel, complete)
            rep2 = scorer.final_score(phase_scores, fake, penalty)
            rep2.update({
                "penalty_detail": detail,
                "model_id": rep.get("model_id", mid),
                "model": rep.get("model", mid),
                "provider": rep.get("provider"),
                "total_turns": sum(t.get("total_turns") or 0 for t in new_tel.values()),
                "message_count": sum(t.get("message_count") or 0 for t in new_tel.values()),
                "total_prompt_tokens": sum(t.get("prompt_tokens") or 0 for t in new_tel.values()),
                "total_completion_tokens": sum(t.get("completion_tokens") or 0 for t in new_tel.values()),
                "total_api_calls": sum(t.get("api_call_count") or 0 for t in new_tel.values()),
                "total_wall_sec": round(sum(t.get("wall_time_sec") or 0 for t in new_tel.values()), 2),
                "total_cost_usd": round(sum(t.get("cost_usd") or 0 for t in new_tel.values()), 6),
                "judge_score": rep.get("judge_score"),
                "judge_model": rep.get("judge_model"),
                "complete": complete,
                "all_complete": all(complete.values()) if complete else False,
                "details": details,
            })
            rep2["final_pct"] = round(rep2["final"] / scale * 100, 2)
            tool_calls = sum(t.get("tool_calls_total") or 0 for t in new_tel.values())
            dead = tool_calls == 0 and all((t.get("total_turns") or 0) <= 1 for t in new_tel.values())
            rep2["valid"] = not dead
            rep2["status"] = "valid" if not dead else "invalid"
            rep2["telemetries"] = new_tel

            ha_events = [e for t in new_tel.values() for e in (t.get("hallucinated_events") or [])]
            blocked = sum(t.get("tool_calls_blocked") or 0 for t in new_tel.values())
            changed = [f"{k}:{old_scores.get(k)}→{v}" for k, v in phase_scores.items()
                       if old_scores.get(k) != v]
            print(f"{mid:24s} {str(rep.get('penalties')):>7s} → {str(penalty):<6s} "
                  f"{str(rep.get('final')):>7s} → {str(rep2['final']):<8s} "
                  f"{len(ha_events):>8d}/{sum(t.get('hallucinated_path_or_param_count') or 0 for t in new_tel.values()):<14d} {blocked:>4d}"
                  + (f"  faz: {', '.join(changed)}" if changed else ""))
            rows.append((mid, rep, rep2))

            if args.apply:
                for phase, tel in new_tel.items():
                    with open(os.path.join(rd, phase, "telemetry.json"), "w") as f:
                        json.dump(tel, f, ensure_ascii=False, indent=2)
                with open(sp, "w") as f:
                    json.dump(rep2, f, ensure_ascii=False, indent=2)

            if not rep2["valid"]:
                invalid.append({"model_id": mid, "reason": "endpoint yanıt vermedi (tool çağrısı 0)"})
                continue
            reports.append(rep2)

        if not reports:
            continue
        agg = runner.aggregate_reports(reports)
        old_agg = _load(os.path.join(model_dir, "aggregate.json")) or {}
        agg["model_id"] = old_agg.get("model_id", mid)
        agg["model"] = old_agg.get("model", mid)
        agg["provider"] = old_agg.get("provider")
        if args.apply:
            with open(os.path.join(model_dir, "aggregate.json"), "w") as f:
                json.dump(agg, f, ensure_ascii=False, indent=2)
        aggs.append(agg)

    if args.apply and aggs:
        phases = None
        for a in aggs:
            if a.get("raw_medians"):
                phases = list(a["raw_medians"].keys())
                break
        runner.write_leaderboard(run_dir, aggs, invalid=invalid, skipped=[],
                                 phases=tuple(phases or ()), scale=scale)
        print(f"\nyazıldı: telemetry/score_report/aggregate/lider tablosu → {run_dir}")
        print(f"yedek: {backup}")
    else:
        print("\nkuru koşu — hiçbir dosya yazılmadı (yazmak için --apply)")
    if missing:
        print(f"UYARI: state.db'de bulunamayan oturum: {len(missing)} (eski telemetri korundu): "
              f"{missing[:5]}")


if __name__ == "__main__":
    main()
