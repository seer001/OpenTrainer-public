# Contributing

Thanks for taking a look. This is a personal, local-first project, so the
contribution bar is mostly about not breaking the guarantees it makes about
data correctness and privacy.

## Ground rules

1. **Never commit real health data.** No databases, raw Garmin payloads, FIT
   files, generated reports or non-empty notebook outputs. The privacy scanner
   enforces this, but check `git status` before you stage anything.
2. **Missing data is not zero.** `missing`, `stale`, `not_provided` and a real
   `0` are four different states and the UI must distinguish them. Do not fill
   gaps with zeros to make a chart look complete.
3. **Python owns the formulas.** The React layer renders results from the typed
   API; it must not implement a second copy of any calculation.
4. **Loopback only.** Do not add a code path that binds the server to a
   non-loopback address or weakens the Host/Origin/CSP constraints.

## Setting up

```bash
uv sync --python 3.12 --locked --extra dev
npm ci --prefix web
npm run build:local --prefix web   # builds the SPA into the Python package
```

You do not need a Garmin account to develop. Seed a disposable local instance
instead:

```bash
uv run opentrainer --config config.toml demo --apply
```

## Before you open a pull request

Run the same gates CI runs:

```bash
uv run ruff check src tests scripts
uv run python scripts/check_types.py
uv run python scripts/check_docs.py
uv run pytest --cov=src/opentrainer --cov-report=json:coverage.json
npm run lint --prefix web && npm run typecheck --prefix web && npm run test --prefix web
```

Coverage gates: at least 85% globally **and** at least 85% for every production
module you changed. Web coverage is 80% statements/lines/functions and 75%
branches.

## Documentation

If a change alters a public capability, update
[CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md) and [CHANGELOG.md](CHANGELOG.md) in
the same pull request. If it changes data ownership, a cross-layer boundary or
the product scope, add or supersede an [ADR](docs/adr/README.md). The
documentation gate (`scripts/check_docs.py`) fails the build on broken links and
on a release version that no changelog entry mentions.

## Commit messages

Describe the behaviour change and why it was needed, not the files touched.
Public `main` uses a linear, curated history. Review branches should be
squashed or rebased into cohesive changes rather than merged with unrelated
history. Maintainer promotion steps are documented in
[docs/public-release-workflow.md](docs/public-release-workflow.md).
