# Reports

Result reports and sanitized result tables extracted from benchmark runs of this harness.

| File | What it is |
|------|------------|
| [`final-report.md`](final-report.md) | **Final results report** — results per set, findings, limitations |
| [`data/benchmark-runs.json`](data/benchmark-runs.json) | Leaderboard rows of the included runs (set, scale, repeats, scores, CI, time, cost, validity) |
| [`data/x-series.json`](data/x-series.json) | Behaviour-card (X) verdicts per model and roster verdict |
| [`data/d-series.json`](data/d-series.json) | Reasoning-effort gate (D0) results |
| [`data/r1-v14-process-profile.json`](data/r1-v14-process-profile.json) | Tool-call discipline profile of the R1 v1.4 canary |
| [`extract_results.py`](extract_results.py) | Script that rebuilds `data/*.json` from a local `results/` directory |

## What is included

Only runs on a named task set with a deterministic scorer and a `valid` status, plus the X
behaviour-card batteries and the D0 reasoning-effort gates.

Excluded (development artifacts, not measurements):

- pre-scoring legacy sweeps (Nov 20–21) and ad-hoc single-model exploration runs (Nov 23)
- the mutation "test-the-test" runs (`b3_*`, Dec 4; those scripts expect a local `results/`
  tree and are not part of the snapshot)
- smoke / development canaries of the R1 v1.0 set that were superseded by the multi-model screens
- the cancelled and the invalid R1 v1.4 q4km attempt
- probe suites under `probes/` (quant / long-context / language) — their raw logs stay in the
  development repository; the scripts are in `probes/`

The raw `results/` tree (per-run workdirs, `state.db` telemetry, manifests, logs) is **not**
committed: it contains session databases, host names and local endpoints. `data/*.json` keeps
only the leaderboard numbers; `extract_results.py` documents the exact mapping.

## Data schema

`benchmark-runs.json`

| Field | Meaning |
|-------|---------|
| `run_id`, `date` | run directory name and manifest date |
| `set`, `scale` | task set name and its declared maximum score |
| `repeats` | repeats per model for this run |
| `soul` | soul condition injected (`s0` none, `s1` minimal, `s2` full) |
| `judge` | whether the LLM judge was enabled for the run |
| `rows[]` | one row per model: `model`, `provider`, `final_mean`, `final_ci95`, `raw_mean`, `pass_k3`, `repeats`, `completes`, `wall_sec`, `cost_usd`, `judge_mean`, `status` |

`final_mean` = score after penalties (scale units); `raw_mean` = score before penalties;
`judge_mean` = optional judge column (separate column; in the v1 run the judge points are
inside the 100-point rubric);
`completes` = phases with a delivered artifact; `status` = `valid` / `invalid`.

## Regenerating

On a development machine with the `results/` directory present:

```bash
python3 reports/extract_results.py
```

The included run list is the `INCLUDED` / `X_MODELS` / `D_RUNS` constants in the script.
