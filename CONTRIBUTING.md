# Contributing

Issues and pull requests are welcome.

This repository is a **snapshot** of an upstream development repository: `main` always
holds a single snapshot commit, so git history is not continuous here. Incoming pull
requests are reviewed and, if accepted, re-applied upstream and published in the next
snapshot.

## Before you open a PR

1. Run the offline test suite — it must stay green (no network in tests):

   ```bash
   python -m pip install -r requirements.txt
   python -m pytest tests -q
   python verify_r1_baselines.py
   ```

2. Keep changes small and focused; use [Conventional Commits](https://www.conventionalcommits.org/)
   prefixes (`feat:`, `fix:`, `docs:`, `test:`).

3. Changing a task set changes its identity: fixtures feed into the run manifest SHA-256,
   so previous results become historical. Add a new set name + scale instead of editing an
   existing set in place when scores are meant to stay comparable.

4. **Never** put API keys, `.env` content, private hostnames, internal IPs or personal
   paths into code, fixtures, tests, issues or PRs. Use placeholders (`http://localhost:...`,
   `test-key`).

5. If behaviour or the CLI changes, update `README.md` and `CHANGELOG.md`
   (Keep a Changelog format).

## License

By contributing you agree that your contribution is licensed under the MIT License
(see [LICENSE](LICENSE)).
