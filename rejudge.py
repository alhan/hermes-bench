"""rejudge.py — kayıtlı C çıktılarını hakem v2 (biçimden bağımsız alıntı eşleştirme) ile yeniden puanla.

Model koşusu yapmaz; yalnız `C/work/PRD_v2.md` + `arch_spec.json` üzerinde hakemi çağırır,
`judge.json` ve `score_report.json` içindeki `C_rubric_judge` / `raw` / `final` alanlarını günceller,
model aggregate'lerini ve lider tablosunu yeniden üretir.

Kullanım:
  .venv/bin/python rejudge.py --run-id 20261123_fix3 [--judge-model deepseek-v4-pro]
"""

import argparse
import glob
import json
import os
import sys

import judge as judge_mod
import runner
import scorer


def read_key(profile):
    path = os.path.join(runner.profile_home(profile), ".env")
    return runner._read_env_key(path, "DEEPSEEK_API_KEY") or ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--profile", default="bench")
    ap.add_argument("--judge-model", default="deepseek-v4-pro")
    ap.add_argument("--judge-base-url", default="https://api.deepseek.com/v1")
    ap.add_argument("--only", default="", help="model dizini filtresi (alt dize)")
    args = ap.parse_args()

    run_dir = os.path.join(runner.RESULTS, args.run_id)
    key = read_key(args.profile)
    aggs, skipped, invalid = [], [], []

    for model_dir in sorted(glob.glob(os.path.join(run_dir, "*"))):
        if not os.path.isdir(model_dir):
            continue
        mid = os.path.basename(model_dir)
        if args.only and args.only not in mid:
            continue
        if os.path.exists(os.path.join(model_dir, "skipped.json")):
            skipped.append(json.load(open(os.path.join(model_dir, "skipped.json"))))
            continue

        reports = []
        for sp in sorted(glob.glob(os.path.join(model_dir, "run*", "score_report.json"))):
            rd = os.path.dirname(sp)
            rep = json.load(open(sp))
            prd_path = os.path.join(rd, "C", "work", "PRD_v2.md")
            spec_path = os.path.join(rd, "C", "work", "arch_spec.json")
            if not (os.path.exists(prd_path) and os.path.exists(spec_path)):
                continue
            prd = open(prd_path).read()
            spec = open(spec_path).read()
            old = rep.get("judge_score")
            score, detail = judge_mod.judge(
                prd, spec, args.judge_base_url, key, args.judge_model,
                blind_terms=[rep.get("model"), rep.get("provider"), os.path.dirname(prd_path)],
            )
            detail["rubric"] = "v2-md-insensitive"
            detail["previous_score"] = old
            with open(os.path.join(rd, "judge.json"), "w") as f:
                json.dump({"model": args.judge_model, "score": score, "detail": detail},
                          f, ensure_ascii=False, indent=2)

            if "C_rubric_judge" in (rep.get("phases") or {}):
                rep["phases"]["C_rubric_judge"] = score
            rep["judge_score"] = score
            rep["judge_model"] = args.judge_model
            fresh = scorer.final_score(rep["phases"], {}, rep["penalties"])
            rep["raw"] = fresh["raw"]
            rep["final"] = fresh["final"]
            with open(sp, "w") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
            reports.append(rep)
            print(f"  {mid}/{os.path.basename(rd)}: hakem {old} -> {score} (final {rep['final']})")

        if not reports:
            continue
        if not reports[0].get("valid", True):
            invalid.append({"model_id": mid, "reason": "endpoint yanıt vermedi (tool çağrısı 0)"})
            continue
        agg = runner.aggregate_reports(reports)
        agg["model_id"] = mid
        agg["model"] = reports[0].get("model")
        agg["provider"] = reports[0].get("provider")
        with open(os.path.join(model_dir, "aggregate.json"), "w") as f:
            json.dump(agg, f, ensure_ascii=False, indent=2)
        aggs.append(agg)
        print(f"  => {mid}: final ort {agg['final_mean']} ±{agg['final_ci95']} (hakem {agg['judge_mean']})")

    runner.write_leaderboard(run_dir, aggs, skipped, invalid)
    print(f"\nLider tablosu: {os.path.join(run_dir, 'summary_leaderboard.md')}")


if __name__ == "__main__":
    sys.exit(main())
