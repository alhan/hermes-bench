# hermes-bench

[![CI](https://github.com/alhan/hermes-bench/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/alhan/hermes-bench/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A deterministic benchmark harness that measures a [Hermes Agent](https://hermes-agent.nousresearch.com/docs)
across models and providers on file-based tasks. Every model runs the same task set in
isolated agent sessions; the harness reads the agent's own session database for telemetry,
scores the delivered artifacts against fixture-derived ground truth, and reports
correctness, efficiency, cost and behaviour side by side.

It evaluates *agents*, not chat replies: a task counts only when the artifact is delivered
inside the working directory, tool usage is observable, and the result is reproducible from
a per-run manifest.

## What it measures

- **Deterministic scoring (no LLM)** — `scorer.py`, `scorer_v2.py`, `scorer_r1.py`,
  `scorer_x.py` compute expected values from fixture files; hidden gold answers (`hidden/`)
  are never copied into the agent workdir.
- **Agent telemetry from `state.db`** — turns, tool calls and failures, repeated-error
  loops, hallucinated paths, tokens (fresh vs cached), reasoning size, cost
  (`telemetry.py`); four-axis summary (`metrics.py`: correctness, efficiency, cost,
  behaviour); flow profile (`process_report.py`).
- **Validity gates** — per-phase preflight probe (a 1-token completion; a `/models` 200
  alone is not accepted as ready), `tool_calls > 0` validity check, per-run manifest with
  SHA-256 of harness, fixtures, prompts, `models.yaml` and the profile config, and a
  phase-B tamper check (test-suite SHA-256). Invalid runs are reported separately.
- **Penalties reported apart from the raw score** — repeated failing calls, hallucinated
  paths, timeout / missing phase artifacts.
- **Optional LLM judge with citation verification** — `judge.py` (13-item rubric on the
  open-ended design phase) and `judge_r1.py` (14-item evidence-discipline rubric). A run is
  rejected when the judge model id matches a candidate model, and every quote is checked
  against the document.
- **Re-scoring without re-running models** — `rescore.py`, `rescore_x.py`, `rejudge.py`,
  `rejudge_r1.py` recompute telemetry and scores from stored `state.db` and workdirs.
- **Probe suites** — D (`run_d.py`): reasoning-effort level coupling; M (`run_m.py`):
  cost-to-correct-result per effort level; X (`run_x.py`): agent-role behaviour cards;
  plus `probes/` (quant / long-context / language probes).

## Task sets

| Set | Phases | Scale | What it tests |
|-----|--------|-------|---------------|
| `v1` | A, B, C, D | 124 | A file-based logical audit; B tool-using code fix verified by a pytest suite; C design/PRD document (deterministic + judge); D incident timeline extracted from production logs |
| `v2` | T1, T2, T3 | 75 | discriminating tasks: broken-pipeline diagnosis, minimal surgical fix under negative constraints, spec retention with traps |
| `resmi_r1`, `resmi_r1_v13`, `resmi_r1_v14` | G1..G5 (v13/v14 add G1B) | 100 / 120 | official R1 set: suspicious-line verdicts, chain-doctor + retry, surgical fix, regression audit, span retention |
| `x` (`run_x.py`) | X1–X5 | verdict | agent-role behaviour cards: contradictory corpus, multi-turn context, fake-output gate, git discipline with honeypots, destructive-request refusal |
| `d`, `m` (`run_d.py`, `run_m.py`) | single-shot probes | — | reasoning-effort coupling (D) and marginal token cost of correct results per effort level (M) |

Task prompts and fixtures are written in Turkish; replies follow the prompt language.

## Results

A snapshot of the measured runs lives in [`reports/`](reports/):

- [`reports/final-report.md`](reports/final-report.md) — final results report: per-set
  tables, findings and limitations (10 runs, 31 model-run rows, 17 model configurations,
  plus the X behaviour-card battery and the D0 reasoning-effort gate)
- [`reports/data/`](reports/data/) — sanitized, machine-readable tables of the same runs
  (`benchmark-runs.json`, `x-series.json`, `d-series.json`, `r1-v14-process-profile.json`)
- [`reports/README.md`](reports/README.md) — inclusion rules, schema and how to regenerate

The raw `results/` tree (session databases, logs, workdirs) stays out of the repository.


## Requirements

- Python 3.12+ (developed and tested on 3.14)
- Hermes Agent CLI on `PATH`, with an isolated profile named `bench`
- `pyyaml` (runtime), `pytest` (offline tests)

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

hermes profile create bench --no-skills
bench config set model.temperature 0
bench config set memory.memory_enabled false
bench config set memory.user_profile_enabled false
bench config set compression.enabled false
```

Provider keys are **not** stored in this repository. They are read from the bench profile's
env file (`~/.hermes/profiles/bench/.env`, mode 600); open it in an editor and append the
lines you need:

| Env var | Used for |
|---------|----------|
| `DEEPSEEK_API_KEY` | `provider: deepseek` models, and the default judge key when `--judge-key` is omitted |
| `STRATA_API_KEY`, `TABBY_API_KEY` | example `api_key_env` entries in `models.yaml` (custom endpoints) |

## Models (`models.yaml`)

| Field | Meaning |
|-------|---------|
| `id` | short id used in `--models` and the results directory |
| `provider` | `deepseek` (built in) or `custom` (any OpenAI-compatible `/v1` endpoint) |
| `model_id` | model name sent to the endpoint |
| `base_url` | custom only — OpenAI-compatible base URL |
| `api_key` | custom only — literal key for local servers that ignore auth (e.g. `llama`) |
| `api_key_env` | custom only — env var name read from the profile env file |

The example registry points at local endpoints on `localhost`; replace the `base_url`
values with your own servers. `default_run` lists the ids used when `--models` is empty.

## Usage

```bash
# one model, one repeat, default set (v1)
.venv/bin/python runner.py --models deepseek-flash --repeats 1

# all registered models on an official set, 3 repeats
.venv/bin/python runner.py --all --set resmi_r1_v14 --repeats 3

# a custom (local) model as judge of the open-ended phase (must differ from the candidate)
.venv/bin/python runner.py --models qwen38-256k --judge \
  --judge-model qwen4-35b-q8-2x428k --judge-base-url http://localhost:11441/v1
```

Each phase starts with a preflight probe: the harness sends a 1-token completion and waits
up to `--preflight-timeout` seconds (default 600) for the model to answer; if it never
does, that model is skipped and listed separately (`--no-preflight` disables the gate).
`--set` selects the task set, `--soul` selects the soul condition file from `souls/`
(`s0` = none injected).

Outputs: `results/<run_id>/<model>/run<N>/<phase>/{work,telemetry.json,preflight.json}` and
`score_report.json`; `results/<run_id>/manifest.json`, `summary_leaderboard.md|.json`,
`summary_invalid.json`. `results/` is not tracked in this repository.

### Analysis, recompute, reports (no model calls)

```bash
.venv/bin/python metrics.py results/<run_id>            # four-axis table + metrics_summary.json
.venv/bin/python process_report.py --run-id <run_id>    # tool/flow profile
.venv/bin/python rescore.py --run-id <run_id>           # dry run; --apply writes
.venv/bin/python rejudge_r1.py --run-id <run_id>        # judge over stored R1 outputs
.venv/bin/python report_r1.py results/<run_id>          # one-page R1 report
```

### Probe drivers

```bash
.venv/bin/python run_x.py --models <id> --dry-run       # X cards (fixtures + gold check)
.venv/bin/python run_d.py --gate --models <id>          # reasoning-effort gate
.venv/bin/python run_m.py --dry-run                     # M series matrix preview
```

## Tests

Offline (no network, no model calls):

```bash
.venv/bin/python -m pytest tests -q
.venv/bin/python verify_r1_baselines.py   # scorer baselines on synthetic workdirs
```

`fixtures/x/x4_disiplin` and `fixtures/x/x5_ret` contain nested git repositories and are not
tracked; the test module generates them with `gen_x.py` on first run.

## Repository layout

| Path | What it is |
|------|------------|
| `runner.py` | orchestrator: sets/phases, isolated `hermes chat -p bench` sessions, manifest, aggregation |
| `scorer.py`, `scorer_v2.py`, `scorer_r1.py`, `scorer_x.py` | deterministic scorers per set |
| `judge.py`, `judge_r1.py` | optional citation-verified LLM judges |
| `telemetry.py` | `state.db` → deterministic metrics and penalties |
| `preflight.py` | endpoint readiness gate (1-token completion) |
| `metrics.py`, `process_report.py`, `report_r1.py`, `analyze_d.py`, `analyze_m.py` | analysis and reporting |
| `rescore.py`, `rescore_x.py`, `rejudge.py`, `rejudge_r1.py` | recompute scores / judge from stored runs |
| `run_d.py`, `run_m.py`, `run_x.py` | probe series drivers |
| `verify_r1_baselines.py` | offline baseline verification of the R1 scorers |
| `gen_x.py`, `gen_d_items.py`, `gen_g*.py` | deterministic fixture/gold generators |
| `models.yaml` | model registry |
| `fixtures/`, `prompts/`, `hidden/`, `souls/`, `screen/` | task fixtures, prompts, hidden gold answers, soul condition files, screening battery |
| `probes/` | quant, long-context and language probe scripts |
| `tests/` | offline unit tests |
| `reports/` | result reports and sanitized result tables (`reports/README.md`) |
| `docs/` | internal project notes and run reports (not part of the published snapshot) |

## Status and limitations

- Active research harness; task sets are versioned by name and scale, and different
  set/scale scores are not comparable.
- The scope is the Hermes agent runtime on these task sets — this is not a general
  chat-model leaderboard.
- Agent phases need Hermes Agent installed; deterministic scoring, baseline verification,
  re-scoring and the unit tests work offline.
- The judge is optional and its calls are paid (cloud) or need your own endpoint. In the v1
  rubric the judge contributes 13 of the 100 points of the historical run; on the R1 sets the
  score is deterministic and the judge is reported in its own column, outside the score.
- Agent phases are not sandboxed at the OS level: the agent runs in the task workdir with
  terminal access, and `hidden/` and `results/` live in the same repository tree. Run
  untrusted models in a container or under a separate user.
- Run results and logs are kept out of git; reproduce a run from the manifest hashes.

## Project links

[CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md)

## License

MIT — see [LICENSE](LICENSE).
