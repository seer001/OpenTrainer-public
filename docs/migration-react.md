# React cutover and rollback guide

文件角色：操作指南。2026-07-14 的版本、backup stamp 與完成紀錄是歷史部署證據；
目前 runtime 狀態應以 CLI version、`/meta` build ID、schema、doctor 與
[CHANGELOG](../CHANGELOG.md) 共同確認。產品能力與 legacy 退役狀態以
[能力矩陣](../CAPABILITY_MATRIX.md) 及
[ADR-0006](adr/0006-streamlit-retirement-gate.md) 為準。

The migration was additive: existing sync, raw archives and SQLite migrations
were never rewritten for React. The Streamlit fallback that this guide refers
to was retired in `1.0.0`; the DB and runtime procedures below are unchanged
and remain the supported path.

The initial production cutover completed on 2026-07-14. At that point the
canonical runtime, config, schema-v18 database, and raw archive moved under
`~/Library/Application Support/OpenTrainer`; the project `config.toml` points
there. The former workspace `data/tracker.db` and `data/raw` remain retained as
a safety copy rather than being deleted. On 2026-07-25 the formal v18→v24
rehearsal, rollback smoke, atomic cutover, Archive v2 activation and empty-DB
replay all completed. Active runtime identity must still be checked from the
release manifest, CLI, `/meta` and doctor rather than inferred from this guide.

The cutover backup `20260714-004340`, post-sync backup `20260714-005018`, and
controlled launchd backups including the final canonical-state backup
`20260714-010429` are retained together under `~/Backups/opentrainer`. Each
manifest's DB/raw checksums, integrity check, foreign keys, and private 0700/0600
permissions were verified.

Schema v18 added the singleton analysis source/built revision guard. Schema
v19–v24 add Archive v2, durable jobs/cursors, local event ledger, lap/active-plan
constraints, PR UTC normalization, and tag archive state. Normal DB-backed API,
sync, dashboard, analysis rebuild, doctor, and installer paths fail closed on a
schema older or newer than the packaged head; only explicit `db upgrade` may
migrate an existing DB.

## Copy-only rehearsal

Maintainers can exercise the production-shaped source without creating even a
maintenance lock beside it. The command below fingerprints the configured DB,
WAL/SHM, and raw tree, creates a WAL-safe standalone copy in `/private/tmp`, and
confines all SQLite opens, locks, migrations, rebuild, API smoke, and rollback
restore to that workspace:

```bash
PYTHONPATH=src .venv/bin/python scripts/rehearse_upgrade_copy.py \
  --config config.toml \
  --workspace "/private/tmp/opentrainer-rehearsal-$(date +%s)" \
  --as-of 2026-07-13
```

This is evidence gathering only. It does not create the required cutover backup.

## Approved production upgrade

1. Stop the dashboard, every CLI/API writer, and scheduled jobs. Confirm no
   `sync_runs.status='running'` row remains. Do not load launchd jobs as part of
   a DB upgrade.
2. Verify the newest complete paired backup before touching the source DB:

   ```bash
   uv run opentrainer backup-verify \
     --out "$HOME/Backups/opentrainer" --latest --restore-smoke
   ```

3. Review a non-cutover rehearsal. It creates a new private paired backup and
   manifest, then uses that exact pair for disposable migration/rebuild/API and
   rollback smoke:

   ```bash
   uv run opentrainer --config config.toml db upgrade \
     --dry-run --backup-dir "$HOME/Backups/opentrainer"
   ```

4. Verify the report reaches v24, integrity `ok`, zero FK violations, no
   source-count decreases, freshness `current`, health/Dashboard smoke `ok`,
   rollback smoke `ok`, and target unchanged at its source schema. Keep its three same-stamp
   backup files.
5. After explicit approval, keep all writers stopped and execute the cutover.
   This creates another same-stamp DB/raw/manifest set, repeats all rehearsal
   gates, and only then atomically replaces the DB with the verified candidate:

   ```bash
   uv run opentrainer --config config.toml db upgrade \
     --rebuild --backup-dir "$HOME/Backups/opentrainer"
   ```

6. Build and validate the exact committed release from the repository root:

   ```bash
   uv run --no-project --python 3.12 python scripts/build_release.py \
     --ref HEAD --out-dir dist --reproducibility-check
   ```

   Install that same artifact rather than rebuilding the working tree:

   ```bash
   OPENTRAINER_ARTIFACT_DIR="$PWD/dist" scripts/install.sh
   ```

   The installer validates the manifest, copies wheel/manifest to a private
   snapshot and re-hashes it before installation. It stages `web_dist` only
   inside the builder's disposable archive checkout.
7. Run the installed `opentrainer doctor --launchd --json`. Confirm the
   runtime CLI and live loopback `/api/v1/meta` both report the artifact build
   ID. A stopped dashboard is an explicit degraded probe, not a successful
   build match.
8. Check Dashboard, Activities → detail → back, Performance, Recovery, Planning,
   Settings, import/export, and the sync freshness indicator. Confirm the latest
   daily snapshot covers the current Asia/Taipei local date and source/built
   revisions match.

## Archive v2 activation after the v24 cutover

If historical `raw_files.path` values are absolute and point at a retained old
raw tree, declare that exact tree explicitly. Reindex never trusts arbitrary
absolute paths and never falls back from a relative path to a legacy root:

```bash
opentrainer --config config.toml archive reindex --dry-run \
  --legacy-root "/absolute/path/to/retained/legacy/raw"
opentrainer --config config.toml archive reindex --apply \
  --legacy-root "/absolute/path/to/retained/legacy/raw"
```

The dry-run must report zero blocked items before apply. Canonical blobs are
always written beneath the configured current raw root; the legacy source files
are retained. Then capture the compatibility projection seed, verify every
blob, and prove an empty-DB replay:

```bash
opentrainer --config config.toml archive seed-legacy --apply
opentrainer --config config.toml archive verify
opentrainer --config config.toml archive replay \
  --target-db "/private/tmp/opentrainer-replay.db"
```

`archive seed-legacy --apply` is a one-time compatibility operation. If a valid
seed already exists, do not run it again blindly; verify and replay the existing
ledger instead.

Keep the replay DB as short-lived verification evidence only. Do not remove the
old raw tree until replay succeeds and two later complete backup cycles have
also passed verification.

The dashboard command after a successful DB cutover is:

```bash
uv run opentrainer --config config.toml dashboard --ui react
```

The `--rebuild` command is the production cutover. Running `analysis rebuild`
directly is not a substitute for schema migration.

## Rollback

If only the React build or API is unhealthy while DB validation remains good,
roll the runtime back to the previous verified release rather than the
database:

```bash
OPENTRAINER_ARTIFACT_DIR="" scripts/install.sh --rollback <build-id>
```

For a DB rollback, stop every writer and select exactly one manifest timestamp.
First run the disposable verification:

```bash
uv run opentrainer --config config.toml db restore \
  --manifest "$HOME/Backups/opentrainer/manifest-<stamp>.json" --dry-run
```

Then apply only after reviewing the report, using the exact timestamp printed
by the manifest:

```bash
uv run opentrainer --config config.toml db restore \
  --manifest "$HOME/Backups/opentrainer/manifest-<stamp>.json" \
  --apply --confirm "<stamp>" \
  --backup-dir "$HOME/Backups/opentrainer"
```

The command creates a pre-restore safety backup, takes the maintenance lock,
validates the candidate and atomically replaces the DB/raw pair. A failed
cutover switches back. Never replay old `-wal`/`-shm` files against a restored
DB and never mix timestamps. Finish with:

```bash
uv run opentrainer --config config.toml doctor
uv run opentrainer --config config.toml status
```

The upgrade implementation also exercises rollback on a disposable copy; real
restore remains an explicit CLI-only operator action.

## Launchd installation

The installer uses an isolated wheel runtime and these defaults:

- runtime/config/data: `~/Library/Application Support/OpenTrainer`
- logs: `~/Library/Logs/OpenTrainer`
- backups: private Application Support backup directory by default; set
  `[paths].backup_dir` for a persistent external location, or
  `OPENTRAINER_BACKUP_DIR` for processes that inherit the override
- agents: `~/Library/LaunchAgents`

It rejects Documents/Desktop/Downloads runtime paths, creates a config without
loading jobs on first run, performs a pure schema preflight, then uses
`launchctl bootout`, `bootstrap gui/$UID`, and `print`. The second run loads
three jobs: scheduled daily/backup plus the persistent loopback-only dashboard
service on `127.0.0.1:8000`. Installer, rollback, and repair require the
`/api/v1/meta` build probe to pass; failure restores the previous `current`
release or reports the incomplete set. They also verify macOS
Background Task Management with the official
`SMAppService.statusForLegacyPlist` API; every `opentrainer` legacy agent
must be enabled. If any item requires approval, enable all
`opentrainer` entries in System Settings → General → Login Items &
Extensions → Allow in Background, then run `scripts/install.sh --repair-jobs`.
The daily agent combines `RunAtLoad` with its 05:30 calendar interval so an
allowed job catches up immediately after login. Verify plist/state, scheduled
last exit, service running state, latest successful daily run, external backup
freshness, runtime CLI build and both live probes with
`opentrainer doctor --launchd --json`.
Installing or loading jobs is separate from—and must follow approval
for—production data migration.

For the one-time move from the historical flat `runtime/bin` layout, installer
failure restores every valid pre-existing plist and boots out newly introduced
services. The flat directory remains available as evidence, but a successful
cutover cannot later select it with `--rollback <build-id>` because it has no
verified release build ID. Complete the live probes before accepting that first
cutover; subsequent `releases/<build-id>` deployments support normal rollback.

The two scheduled jobs passed controlled smokes during the historical
2026-07-14 v18 installation, but that result is not current evidence. `0.2.0`
release acceptance requires one backup kickstart followed by verify/restore
smoke, then one daily kickstart, with no retry loop. A first failure is preserved
in logs and the affected scheduled job is booted out. Only terminal exit 0 plus
`doctor --launchd --json` status `ok` counts as restored scheduling.

## `0.2.0` release checklist

These are invariant release gates. Completion is attested by the annotated tag,
matching artifact/runtime build ID and live doctor result; the list is not used
as mutable deployment state:

- All Git refs pass privacy scan; final release SHA is fixed.
- Locked Python and npm production dependencies pass security audit.
- Python global and changed-module coverage are at least 85%; web coverage
  meets the configured statements/lines/functions/branches thresholds.
- Ruff, domain mypy, docs, retirement registry, OpenAPI, lint/typecheck and
  all unit/integration suites pass on the release SHA.
- Chromium/Firefox/WebKit seeded E2E, axe, keyboard, overflow and
  light/dark 390/768/1440 visual contracts pass on that SHA.
- Reproducible wheel contains migrations 001–024, build manifest and
  `web_dist/index.html`; installed-wheel SPA/API smoke passes.
- Latest formal DB/raw/manifest set passes verify and restore smoke.
- v18→v24 candidate rehearsal, cutover and automatic rollback evidence pass.
- Installer consumes the exact builder artifact; runtime CLI, Settings and
  live `/meta` build IDs agree.
- The dashboard service probe passes; controlled daily and backup kickstarts
  pass once; doctor reports current.
- Changelog release entry and annotated tag are created only after the live
  gates pass.
