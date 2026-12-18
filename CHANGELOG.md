# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.0.0/); versioning follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] — 2026-12-18

### Added
- Initial public snapshot of the harness: orchestrator (`runner.py`), deterministic scorers
  for the `v1`, `v2` and `resmi_r1*` sets, optional citation-verified judges, `state.db`
  telemetry, preflight readiness gate, manifest/reproducibility hashing, four-axis metrics
  and flow profile reports.
- Probe series drivers: D (reasoning-effort coupling), M (reasoning cost per task),
  X (agent-role behaviour cards) and the quant / long-context / language probes.
- Offline unit tests (`tests/`) and R1 baseline verification (`verify_r1_baselines.py`).
- `reports/` — final results report (`reports/final-report.md`), sanitized result tables
  (`reports/data/*.json`) and the extraction script (`reports/extract_results.py`).
- Repository meta files: README, LICENSE (MIT), CONTRIBUTING, SECURITY, CI workflow,
  issue form, PR template, Dependabot.

### Fixed
- `runner.py` rejects a judge whose model id matches a candidate model; the README judge
  example no longer names the candidate itself.
- Pytest runs in the scorer use `--noconftest`, and X3 rejects a modified or missing
  `verify.py`, closing two ways an agent could fake a passing result.
- `aggregate_reports` derives `status` from the reports, and `rescore.py` keeps invalid
  runs out of the leaderboard.
- `rejudge.py` only writes the judge into `phases` for reports whose rubric already
  counted it, so a re-judged run cannot gain judge points twice.
- Hermes subprocess calls in `runner.py` and `run_x.py` have timeouts; a hung agent run
  is recorded as a timeout instead of blocking the run.
- `gen_g4.py` and `gen_g5.py` reproduce the committed fixtures; the probes' context
  builders skip documents that are absent in the public snapshot.
- Report corrections: the X5 finding no longer claims both qwen4 packages ran R1 v1.4; the
  D0 finding covers the cloud endpoint; the untested-model list uses roster ids.
