"""metrics.py — koşu seti için tekil metrik özeti (4 eksen: doğruluk/verimlilik/maliyet/davranış).

Girdi:  results/<run_id>/ (telemetry.json + score_report.json + aggregate.json + manifest.json)
Çıktı:  results/<run_id>/metrics_summary.json + hizalı tablo (stdout).

Kullanım:
  python3 metrics.py results/<run_id>
"""

import json
import os
import sys
from statistics import mean

PHASES = ("A", "B", "C", "D", "T1", "T2", "T3", "G1", "G1B", "G2", "G3", "G4", "G5")
TEL_FIELDS = ("wall_time_sec", "total_turns", "message_count", "tool_calls_total", "tool_calls_failed",
              "tool_calls_blocked", "tool_calls_failed_model",
              "prompt_tokens", "prompt_tokens_fresh", "cache_read_tokens", "completion_tokens",
              "reasoning_tokens", "reasoning_chars", "api_call_count", "cost_usd")
SCORE_FIELDS = ("A", "B", "C_det", "C_rubric_det", "C_rubric_judge", "D", "T1", "T2", "T3",
                "G1", "G1B", "G2", "G3", "G4", "G5")


def _phases_in(run_dir):
    return [p for p in PHASES if os.path.isfile(os.path.join(run_dir, p, "telemetry.json"))]


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _phase_tel(run_dir, phase):
    tel = _load(os.path.join(run_dir, phase, "telemetry.json")) or {}
    return {k: tel.get(k) for k in TEL_FIELDS}


def summarize_run(run_dir):
    phs = _phases_in(run_dir)
    out = {"phases": {p: _phase_tel(run_dir, p) for p in phs}}
    tot = {}
    for k in TEL_FIELDS:
        vals = [out["phases"][p].get(k) for p in phs
                if out["phases"][p].get(k) is not None]
        tot[k] = round(sum(vals), 6) if vals else 0
    out["totals"] = tot
    rep = _load(os.path.join(run_dir, "score_report.json")) or {}
    phases = rep.get("phases", {}) or {}
    out["scores"] = {k: phases.get(k) for k in SCORE_FIELDS}
    out["raw"] = rep.get("raw")
    out["penalty"] = rep.get("penalties")
    out["final"] = rep.get("final")
    out["status"] = rep.get("status")
    return out


def summarize_model(model_dir):
    model = {}
    runs = {}
    for entry in sorted(os.listdir(model_dir)):
        if entry.startswith("run") and os.path.isdir(os.path.join(model_dir, entry)):
            try:
                n = int(entry[3:])
            except ValueError:
                continue
            runs[n] = summarize_run(os.path.join(model_dir, entry))
    model["runs"] = runs

    def _avg(key):
        vals = [r["totals"].get(key) for r in runs.values() if r["totals"].get(key) is not None]
        return round(mean(vals), 6) if vals else None

    finals = [r["final"] for r in runs.values() if r.get("final") is not None]
    raws = [r["raw"] for r in runs.values() if r.get("raw") is not None]
    model["mean_totals"] = {k: _avg(k) for k in TEL_FIELDS}
    model["mean_final"] = round(mean(finals), 2) if finals else None
    model["mean_raw"] = round(mean(raws), 2) if raws else None
    model["sd_final"] = round((sum((x - mean(finals)) ** 2 for x in finals) / (len(finals) - 1)) ** 0.5, 2) \
        if len(finals) > 1 else None

    agg = _load(os.path.join(model_dir, "aggregate.json")) or {}
    model["aggregate"] = {k: agg.get(k) for k in
                          ("final_mean", "final_ci95", "raw_mean", "pass_k3",
                           "total_wall_sec", "total_cost_usd", "judge_mean", "status")}
    model["axes"] = _axes(model["mean_totals"], model.get("mean_raw"), model.get("mean_final"))
    return model


def _axes(tot, raw_mean, final_mean=None):
    """4 eksen özeti: doğruluk / verimlilik / maliyet / davranış (oranlar toplamlardan)."""
    tc = tot.get("tool_calls_total") or 0
    pt = tot.get("prompt_tokens") or 0
    ct = tot.get("completion_tokens") or 0
    api = tot.get("api_call_count") or 0
    turns = tot.get("total_turns") or 0
    cache = tot.get("cache_read_tokens") or 0
    think = tot.get("reasoning_tokens") or 0
    return {
        "raw_mean": raw_mean,
        "final_mean": final_mean,
        "ctx_per_call": round(pt / api) if api else None,
        "out_per_turn": round(ct / turns) if turns else None,
        "cache_ratio": round(cache / pt, 3) if pt else None,
        "think_share": round(think / ct, 3) if ct else None,
        "think_kchars": round((tot.get("reasoning_chars") or 0) / 1000, 1) if tot.get("reasoning_chars") else None,
        "wall_min": round((tot.get("wall_time_sec") or 0) / 60, 1),
        "cost_usd": tot.get("cost_usd"),
        "fail_model_pct": round(100 * (tot.get("tool_calls_failed_model") or 0) / tc, 1) if tc else None,
        "blocked": tot.get("tool_calls_blocked") or 0,
    }


def _print_axes(mid, model, mt):
    ax = model.get("axes") or {}
    print(f"{mid:22s} {'eks':3s}  doğruluk: ham {_fmt(ax.get('raw_mean'), '.1f')} "
          f"final {_fmt(ax.get('final_mean'), '.1f')} | verim: tur {_fmt(mt.get('total_turns'), '.1f')} "
          f"ctx/çağrı {_fmt(ax.get('ctx_per_call'), 'd')} out/tur {_fmt(ax.get('out_per_turn'), 'd')} "
          f"cache {_fmt(ax.get('cache_ratio'), '.1%')} think {_fmt(ax.get('think_kchars'), '.1f')}k | "
          f"maliyet: ${_fmt(ax.get('cost_usd'), '.4f')} / {_fmt(ax.get('wall_min'), '.1f')} dk | "
          f"davranış: model-hatalı tool {_fmt(ax.get('fail_model_pct'), '.1f')}% "
          f"(blok {ax.get('blocked')})")


def _fmt(v, spec="{}", default="-"):
    return default if v is None else format(v, spec)


def print_table(out):
    soul = (out.get("soul") or {}).get("condition", "?")
    cols = [c for c in SCORE_FIELDS if any(
        r["scores"].get(c) is not None
        for m in out["models"].values() for r in m["runs"].values())]
    head = "".join(f"{c:>6s}" for c in cols)
    def _ctx(t):
        p, a = t.get("prompt_tokens"), t.get("api_call_count")
        return int(round(p / a)) if p and a else None

    header = (f"{'model':22s} {'run':3s} {head} {'raw':>4s} {'pen':>3s} {'fin':>4s} {'s':>2s} | "
              f"{'sure':>6s} {'ctx':>6s} {'msg':>5s} {'tur':>4s} {'tool':>4s} {'fail':>4s} "
              f"{'blk':>3s} {'flM':>3s} "
              f"{'in':>7s} {'out':>6s} {'think':>7s} {'cost':>7s}")
    print(header)
    print("-" * len(header))
    for mid, model in out["models"].items():
        for n in sorted(model["runs"]):
            r = model["runs"][n]
            s, t = r["scores"], r["totals"]
            scores = "".join(f"{_fmt(s.get(c), '6g'):>6s}" for c in cols)
            print(f"{mid:22s} {n:<3d} {scores} "
                  f"{_fmt(r.get('raw'), '5g'):>5s} {_fmt(r.get('penalty'), '3g'):>3s} "
                  f"{_fmt(r.get('final'), '5g'):>5s} {str(r.get('status') or '-')[:1]:>2s} | "
                  f"{_fmt(t.get('wall_time_sec'), '6.0f'):>6s} {_fmt(_ctx(t), '6d'):>6s} "
                  f"{_fmt(t.get('message_count'), '5d'):>5s} {_fmt(t.get('total_turns'), '4d'):>4s} "
                  f"{_fmt(t.get('tool_calls_total'), '4d'):>4s} {_fmt(t.get('tool_calls_failed'), '4d'):>4s} "
                  f"{_fmt(t.get('tool_calls_blocked'), '3d'):>3s} {_fmt(t.get('tool_calls_failed_model'), '3d'):>3s} "
                  f"{_fmt(t.get('prompt_tokens'), '7d'):>7s} {_fmt(t.get('completion_tokens'), '6d'):>6s} "
                  f"{_fmt(t.get('reasoning_tokens'), '7d'):>7s} {_fmt(t.get('cost_usd'), '7.4f'):>7s}")
        mt = model["mean_totals"]
        blank = "".join(f"{'':>6s}" for c in cols)
        print(f"{mid:22s} {'ort':3s} {blank} "
              f"{'':>5s} {'':>3s} {_fmt(model.get('mean_final'), '6.2f'):>5s} {'':>2s} | "
              f"{_fmt(mt.get('wall_time_sec'), '6.0f'):>6s} {_fmt(_ctx(mt), '6d'):>6s} "
              f"{_fmt(mt.get('message_count'), '5.0f'):>5s} {_fmt(mt.get('total_turns'), '4.1f'):>4s} "
              f"{_fmt(mt.get('tool_calls_total'), '4.1f'):>4s} {_fmt(mt.get('tool_calls_failed'), '4.1f'):>4s} "
              f"{_fmt(mt.get('tool_calls_blocked'), '3.1f'):>3s} {_fmt(mt.get('tool_calls_failed_model'), '3.1f'):>3s} "
              f"{_fmt(mt.get('prompt_tokens'), '7.0f'):>7s} {_fmt(mt.get('completion_tokens'), '6.0f'):>6s} "
              f"{_fmt(mt.get('reasoning_tokens'), '7.0f'):>7s} {_fmt(mt.get('cost_usd'), '7.4f'):>7s}")
        a = model.get("aggregate") or {}
        if a.get("status"):
            print(f"{mid:22s} {'agg':3s}  final_mean={_fmt(a.get('final_mean'), '7.2f')} "
                  f"±{_fmt(a.get('final_ci95'), '4.2f')}  raw={_fmt(a.get('raw_mean'), '6.2f')}  "
                  f"pass^3={a.get('pass_k3')}  judge={a.get('judge_mean')}")
        _print_axes(mid, model, mt)
    print(f"(soul koşulu: {soul} | set: {out.get('set_label', '?')})")


def main():
    if len(sys.argv) < 2:
        print("Kullanım: python3 metrics.py results/<run_id>")
        sys.exit(1)
    run_dir = os.path.abspath(sys.argv[1])
    if not os.path.isdir(run_dir):
        print(f"HATA: dizin yok: {run_dir}")
        sys.exit(1)

    manifest = _load(os.path.join(run_dir, "manifest.json")) or {}
    out = {
        "run_id": os.path.basename(run_dir),
        "soul": manifest.get("soul"),
        "set_label": "%s (scale %s)" % (manifest.get("set", "v1"), manifest.get("scale", "?"))
                     if manifest else "?",
        "models": {},
    }
    for entry in sorted(os.listdir(run_dir)):
        p = os.path.join(run_dir, entry)
        if not os.path.isdir(p) or entry.startswith(".") or entry.startswith("_"):
            continue
        out["models"][entry] = summarize_model(p)

    out_path = os.path.join(run_dir, "metrics_summary.json")
    with open(out_path, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print_table(out)
    print(f"metrics_summary.json: {out_path}")


if __name__ == "__main__":
    main()
