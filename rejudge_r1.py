"""rejudge_r1.py — kayıtlı R1 koşularına hakem rubriği uygular (model yeniden koşmaz).

Her model/tekrar için faz çıktılarından paket kurar, ds-pro'ya tek çağrı yapar,
`judge_r1.json` yazar ve `score_report.json` + `aggregate.json` içine AYRI sütun ekler.
Ham/final skora (120 ölçeği) dokunmaz.

Kullanım:
  .venv/bin/python rejudge_r1.py --run-id canary_v13_20261209
  .venv/bin/python rejudge_r1.py --run-id X --dry-run      # paket boyutlarını bas, çağrı yapma
"""

import argparse
import glob
import json
import os
import sys

import judge_r1
import runner


def read_key(profile):
    return runner._read_env_key(os.path.join(runner.profile_home(profile), ".env"), "DEEPSEEK_API_KEY") or ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--profile", default="bench")
    ap.add_argument("--judge-model", default="deepseek-v4-pro")
    ap.add_argument("--judge-base-url", default="https://api.deepseek.com/v1")
    ap.add_argument("--only", default="", help="model dizini filtresi (alt dize)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    run_dir = os.path.join(runner.RESULTS, args.run_id)
    key = "" if args.dry_run else read_key(args.profile)

    print(f"Hakem: {args.judge_model} | rubrik: r1-v1 ({len(judge_r1.RUBRIC_R1)} madde)")
    for model_dir in sorted(glob.glob(os.path.join(run_dir, "*"))):
        if not os.path.isdir(model_dir):
            continue
        mid = os.path.basename(model_dir)
        if args.only and args.only not in mid:
            continue
        for sp in sorted(glob.glob(os.path.join(model_dir, "run*", "score_report.json"))):
            rd = os.path.dirname(sp)
            rep = json.load(open(sp))
            bundle, used = judge_r1.build_bundle(rd)
            if args.dry_run:
                print(f"  {mid}/{os.path.basename(rd)}: {len(bundle)} karakter, {len(used)} dosya")
                print("    " + ", ".join(used))
                continue
            if not bundle:
                print(f"  {mid}/{os.path.basename(rd)}: artefakt yok, atlandı")
                continue

            score, detail = judge_r1.judge_r1(
                bundle, args.judge_base_url, key, args.judge_model,
                blind_terms=[mid, rep.get("provider"), rd],
            )
            detail["bundle_files"] = used
            detail["bundle_chars"] = len(bundle)
            detail["previous_score"] = rep.get("judge_score")
            with open(os.path.join(rd, "judge_r1.json"), "w") as f:
                json.dump({"model": args.judge_model, "score": score, "detail": detail},
                          f, ensure_ascii=False, indent=2)

            rep["judge_score_r1"] = score
            rep["judge_r1_max"] = detail["max"]
            rep["judge_r1_model"] = args.judge_model
            with open(sp, "w") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)

            failed = [c for c, v in detail.get("items", {}).items() if not v["pass"]]
            print(f"  {mid}/{os.path.basename(rd)}: {score}/{detail['max']}  eksik: {', '.join(failed) or '-'}")

        agg_path = os.path.join(model_dir, "aggregate.json")
        if args.dry_run or not os.path.exists(agg_path):
            continue
        scores = [json.load(open(p))["judge_score_r1"]
                  for p in sorted(glob.glob(os.path.join(model_dir, "run*", "score_report.json")))
                  if json.load(open(p)).get("judge_score_r1") is not None]
        if not scores:
            continue
        agg = json.load(open(agg_path))
        agg["judge_mean_r1"] = round(sum(scores) / len(scores), 2)
        agg["judge_scores_r1"] = scores
        with open(agg_path, "w") as f:
            json.dump(agg, f, ensure_ascii=False, indent=2)
        print(f"  => {mid}: hakem R1 ort {agg['judge_mean_r1']}/{len(judge_r1.RUBRIC_R1)}")


if __name__ == "__main__":
    sys.exit(main())
