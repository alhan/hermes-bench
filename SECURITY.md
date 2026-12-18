# Security Policy

## Reporting a vulnerability

**Please do not open public issues for security problems.**

Use GitHub's private vulnerability reporting:
<https://github.com/alhan/hermes-bench/security/advisories/new>

Useful in a report: affected commit SHA, file/component, reproduction steps and possible
impact. Remove real API keys from any logs before sending.

Initial response target: 7 days. Fix timing depends on severity.

## Scope

This repository's harness code, fixture generators and scorers. Vulnerabilities in third-party
dependencies (Hermes Agent, PyYAML, pytest) should be reported to the upstream project.

## How this harness handles secrets

- Provider keys are never stored in this repository. They are read from the bench profile's
  env file (`~/.hermes/profiles/bench/.env`, mode 600) or from `api_key` values in your
  local `models.yaml`.
- Run manifests record the judge model and `api_key_set: true/false` — never the key
  itself.
- Never commit a `.env` file, real keys, private hostnames or internal IP addresses.
