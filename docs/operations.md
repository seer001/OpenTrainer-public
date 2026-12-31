# Operations guide

Install, run, back up, upgrade and troubleshoot a local instance. For what the
project *is*, start at the [README](../README.md).

Current product scope and status are defined by the
[product charter](../PRODUCT_CHARTER.md), [capability matrix](../CAPABILITY_MATRIX.md),
[roadmap](../ROADMAP.md), and [ADRs](adr/README.md). See the [documentation index](README.md) for the authority order.

## Setup

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required. The checked-in
`uv.lock` is the source of truth for reproducible installs.

```bash
uv sync --python 3.12 --locked --extra dev
cp config.toml.example config.toml
uv run opentrainer --config config.toml init
```

On macOS, `scripts/install.sh` builds a wheel and installs it into an isolated
runtime under `~/Library/Application Support/OpenTrainer`; config/data live
there and logs live under `~/Library/Logs/OpenTrainer`. Backups default to the
private Application Support directory and may be moved with
`OPENTRAINER_BACKUP_DIR` or `[paths].backup_dir`. The first run creates a
private config and deliberately loads no jobs. Edit it, run the printed
isolated-runtime `init` command for a new DB, then rerun the installer. A pure
schema preflight must pass before three launchd jobs are loaded: daily sync,
weekly backup, and the dashboard service on `127.0.0.1:8000`. Existing older DBs are never migrated by the
installer. macOS must show every `opentrainer` entry as enabled under
System Settings → General → Login Items & Extensions → Allow in Background.
The installer verifies this system disposition and refuses to report a durable
repair when a job is only temporarily bootstrapped in the current session.

On the one-time transition from a pre-releases flat runtime, the old directory
is retained and valid pre-existing job plists are restored if cutover fails.
After a successful cutover that flat runtime has no verified build ID, so it is
not a valid `--rollback <build-id>` target; all later installed releases are.

The source package is `1.1.1` and its migration head is schema v33. The
2026-07-14 v18 cutover is retained only as historical deployment evidence; it
does not describe the current source head or prove that a local runtime is
current. Use `opentrainer --version`, `doctor --launchd`, and `/api/v1/meta`
to reconcile an installation with the release artifact before loading jobs.

## Try it without a Garmin account

`demo` fills the configured database with a deterministic synthetic athlete —
about 18 months of running, cycling and hiking on a 3-build/1-recovery
mesocycle, with matching wellness, HRV, sleep stages, laps, HR zones,
threshold estimates and personal records:

```bash
uv run opentrainer --config config.toml demo --apply
uv run opentrainer --config config.toml dashboard
```

The same seed always produces the same dataset, so screenshots and development
environments are reproducible. The database is marked synthetic, and the command
refuses to run over a database that already holds real activities unless you
pass `--force`.

It does not fabricate sync, archive or backup history: those capabilities
honestly report `missing` in a demo instance, because nothing has synced,
archived or backed up.

## Dashboard

Sync some data, then launch the local dashboard:

```bash
uv run opentrainer --config config.toml sync daily
uv run opentrainer --config config.toml dashboard
```

The dashboard is at `http://127.0.0.1:8000`. It serves the packaged SPA and
`/api/v1` from one localhost process. After install, rollback, or
`--repair-jobs`, the installer requires the `/api/v1/meta` build ID probe to
pass; otherwise it restores the previous runtime or boots out the incomplete
job set.

The server only accepts the loopback addresses `127.0.0.1`, `localhost`, and
`::1`. Any other `--address` is rejected because the app has no remote-user
authentication and contains health data and precise routes.

## React development and packaging

The frontend is a separate Vite project during development and is never allowed
to read SQLite directly:

```bash
cd web
npm ci
npm run dev -- --host 127.0.0.1
```

The Vite dev server proxies `/api` to FastAPI on port 8000. Release wheels must
come from the committed-ref builder; it builds the SPA inside an isolated
archive checkout, copies it only into that disposable package tree, then
validates the installed wheel:

```bash
# from the repository root
uv run --no-project --python 3.12 python scripts/build_release.py \
  --ref HEAD --out-dir dist --reproducibility-check
```

To install that exact, already-verified artifact instead of rebuilding `HEAD`,
point the installer at its directory. The helper copies and re-hashes the wheel
and manifest into a private snapshot before installing:

```bash
OPENTRAINER_ARTIFACT_DIR="/absolute/path/to/dist" scripts/install.sh
```

Do not set `OPENTRAINER_ARTIFACT_DIR` to a mutable shared download directory.
Keep the artifact manifest and wheel together and review their checksum/build
ID before installation.

For a disposable browser test, `npm run test:e2e` builds `web/dist` and injects
that directory into its seeded FastAPI server. It never writes generated assets
under `src/`.

See [React architecture](react-architecture.md), [privacy notes](privacy.md),
and the [migration/rollback guide](migration-react.md) for the service
boundary, provenance, backup, and fallback details.

## Commands

| Command | Purpose |
|---|---|
| `opentrainer init` | Create the DB, apply schema migrations, and store the Garmin password in Keychain. |
| `opentrainer demo --apply` | Fill the configured DB with a deterministic synthetic dataset; refuses to overwrite real activities without `--force`. |
| `opentrainer auth status` | Report whether the Keychain password and local Garmin session token files exist, without exposing their contents. |
| `opentrainer auth logout --yes` | Remove the active account's Keychain password and local Garmin session token files. |
| `opentrainer sync daily` | Sync activities, wellness, HRV, training status, and intraday metrics from Garmin Connect. |
| `opentrainer sync fit` | Import FIT files from a USB-connected watch. |
| `opentrainer status` | Show the latest sync, data coverage, schema version, and DB size. |
| `opentrainer reparse` | Re-parse archived raw API files into the DB. |
| `opentrainer archive reindex` | Plan or apply canonical Archive v2 path/index changes; absolute historical paths require an explicit repeatable `--legacy-root`. |
| `opentrainer archive seed-legacy --apply` | Capture one canonical compatibility seed for projections that predate complete raw capture. |
| `opentrainer archive verify` | Validate archived blobs, captures, checksums, paths, and parse state. |
| `opentrainer archive replay` | Rebuild a target DB from archive evidence and compare projections. |
| `opentrainer backup` | Create a WAL-safe DB snapshot and raw archive; `--keep N` rotates matching old backups. |
| `opentrainer backup-verify --latest --restore-smoke` | Verify the newest complete DB/raw/manifest set in a disposable restore. |
| `opentrainer db restore --manifest … --dry-run` | Validate one exact backup set without changing configured data. |
| `opentrainer db upgrade --dry-run` | Create a paired backup and rehearse migration/rebuild/API/rollback on disposable copies. |
| `opentrainer db upgrade --rebuild` | Rehearse again and atomically cut over the verified candidate; operator approval required. |
| `opentrainer doctor` | Run configuration, immutable database, schema, freshness, and data-quality checks; `--launchd` also checks jobs, backups, runtime and the live loopback `/meta` build. |
| `opentrainer dashboard` | Launch the React/FastAPI dashboard on port 8000 by default. |
| `opentrainer analysis rebuild` | Rebuild versioned analysis snapshots; use `--dry-run` first. |

Pass `--config config.toml` before the subcommand when the config is not in the
current directory.

## Tests and quality checks

Install both optional dependency groups before running the suite:

```bash
uv sync --python 3.12 --locked --extra dev
uv run pytest --cov=src/opentrainer \
  --cov-report=term-missing --cov-report=json:coverage.json
uv run ruff check src tests scripts
uv run python scripts/check_types.py
uv run python scripts/check_docs.py
uv run python scripts/audit_python_dependencies.py
uv run python scripts/check_changed_coverage.py \
  --coverage-json coverage.json --base HEAD^
```

CI runs the complete Ruff, mypy, pytest, global coverage (at least 85%),
changed-production-module coverage (at least 85%), locked Python dependency
audit, wheel-build, and installed-wheel smoke gates. The changed-module command
needs a meaningful Git base; release builds derive the changed paths from the
committed ref rather than from an uncommitted working tree.

The web gate additionally runs `npm ci`, ESLint, strict TypeScript, Vitest/MSW,
OpenAPI drift checking, production build, and Playwright responsive/seeded E2E.
Local, push, and pull-request E2E default to Chromium; nightly and manual release
gates set `PLAYWRIGHT_ALL_BROWSERS=1` and run Chromium, Firefox, and WebKit.
See the [browser quality gates](browser-quality-gates.md) for the
light/dark responsive visual-baseline and axe contracts.

## Backup and restore

Create an on-demand backup, or rely on the weekly launchd job installed by the
setup script:

```bash
uv run opentrainer --config config.toml backup \
  --out "$HOME/Backups/opentrainer" --keep 8
```

Each run creates a consistent `tracker-<timestamp>.db` snapshot, matching
`raw-<timestamp>.tar.gz`, and `manifest-<timestamp>.json` with checksums,
integrity/FK results, schema, and core counts. The directory is mode 0700 and
files are mode 0600. Keep all three together. When backups live outside the
data directory, declare `[paths].backup_dir` or
`OPENTRAINER_BACKUP_DIR`; `/health` and `doctor --launchd` use this same
paired-backup location contract. Prefer a persistent config value for launchd;
an environment override must also be present in every process that is expected
to discover the external backups. Periodically verify a snapshot:

```bash
uv run opentrainer --config config.toml backup-verify \
  --out "$HOME/Backups/opentrainer" --latest --restore-smoke
```

To rehearse a restore, keep all writers stopped and select the manifest—not an
individual DB or tar file:

```bash
uv run opentrainer --config config.toml db restore \
  --manifest "/path/to/manifest-YYYYMMDD-HHMMSS.json" --dry-run
```

Applying a restore additionally requires the timestamp confirmation printed by
the dry run. The command first creates a safety backup, obtains the maintenance
lock, validates a candidate, and atomically switches the DB/raw pair; a failed
cutover switches back. Finish with:

```bash
uv run opentrainer --config config.toml doctor
uv run opentrainer --config config.toml status
```

Do not mix a DB snapshot with a raw archive from a different timestamp unless
you intentionally plan to run `reparse` and reconcile the difference.

## Existing database upgrades

Normal dashboard, sync, rebuild, doctor, and installer paths fail closed when
an existing DB is behind or ahead of the packaged schema head (v33 for `1.1.1`).
They do not apply hidden migrations. Stop every writer and dashboard, then
review a full dry rehearsal:

```bash
uv run opentrainer --config config.toml db upgrade \
  --dry-run --backup-dir "$HOME/Backups/opentrainer"
```

The command takes the cross-process maintenance lock, creates one timestamped
DB/raw/manifest backup, migrates and rebuilds only a disposable candidate,
checks source counts/integrity/FKs/freshness, runs health/Dashboard smoke, and
restores the backup into a second disposable rollback copy. The configured DB
is unchanged. After reviewing that report and explicitly approving cutover, use
the matching `--rebuild` workflow described in
[the migration guide](migration-react.md). It creates a new backup and
repeats every gate before replacing the DB.

## Garmin cadence projection repair

Schema migration does not silently rewrite historical activity records. After
upgrading to v33, first create an evidence-only report:

```bash
uv run opentrainer --config config.toml db repair-cadence --dry-run
```

Dry-run opens SQLite read-only and does not write the DB or archive. It reports
raw-backed changes separately from `inferred_candidate` rows. A missing raw
capture, timestamp mismatch, invalid capture, unsupported sport, or summary to
stream ratio alone is never applied. Review activity IDs, sports, record counts,
medians, and reasons; the report does not print health samples or coordinates.

Applying requires a separate explicit command and acknowledgement:

```bash
uv run opentrainer --config config.toml db repair-cadence \
  --apply --confirm NORMALIZE-CADENCE-V2 \
  --backup-dir "$HOME/Backups/opentrainer"
```

Apply takes the cross-process maintenance lock and creates a private paired
DB/raw/manifest backup before changing anything. It reparses only authoritative
Garmin stream captures with the current sport-aware parser, requires exact
record timestamp alignment, updates only `cadence_spm` plus records-coverage
provenance, leaves report-only inference untouched, and rebuilds derived
analysis. Raw bytes must still match the capture checksum, and missing raw cadence never clears a
FIT-owned value. Re-running is idempotent. If review finds any problem, stop writers
and restore the exact printed manifest using the dry-run/apply sequence in
[the migration guide](migration-react.md#rollback). Do not edit cadence
with a blanket SQL multiplier and do not apply the running rule to walking or
cycling.

Manual FIT/GPX/TCX uploads are accepted from Settings or the API, limited to
25 MiB, content-sniffed rather than trusted by extension, and stored as
content-addressed files under `raw/manual_imports/` with 0700/0600 permissions.
Exact SHA-256 duplicates are no-ops. Activity CSV and GPX/TCX exports are
explicit; health CSV contains wellness/notes/events but no GPS or raw JSON.

## Privacy and security

The database, raw responses, FIT files, backups, logs, and generated reports can
contain health measurements, precise GPS routes, timestamps, device identifiers,
and account metadata. Treat all of them as sensitive personal data:

- keep `data/`, backups, and reports out of version control and cloud folders
  that are not encrypted;
- keep the dashboard bound to localhost;
- review `git status` and `git ls-files` before adding a remote; `.gitignore`
  does not remove files already tracked or erase them from Git history;
- restrict local file and backup permissions, and use encrypted storage for
  off-device copies.

The Garmin password is stored through the operating-system keyring, not in
`config.toml`. Garth session tokens are separate credentials stored under
`~/.opentrainer/garth_tokens/`, with a 0700 directory and 0600 files on
POSIX. They are deliberately excluded from DB/raw backups and must never enter
Git. Use `auth status` to inspect non-secret state and `auth logout --yes` to
clear this machine's credentials. The config may still contain the account
email and local paths, so the root `config.toml` remains ignored. See
[privacy and authentication](privacy.md) for revocation and lost-device
handling.
