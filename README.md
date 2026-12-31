# OpenTrainer

**Own your training data.** OpenTrainer keeps your workouts and wellness history
on your own machine, computes the training-science metrics the platforms do not
expose, and serves the whole thing from a private `127.0.0.1` dashboard.

There is no OpenTrainer account, hosted server, or telemetry. Core data stays
on your machine. Network access occurs only for sources you configure, such as
Garmin sync, and for explicitly enabled OpenStreetMap tiles.

It is built to outlive whichever platform you use today: activities carry the
identity of *whichever* source they came from, the raw payloads are archived
before they are parsed so the database can be rebuilt from scratch, and every
session can be entered by hand if you have no device at all.

[![CI](https://github.com/seer001/OpenTrainer-public/actions/workflows/ci.yml/badge.svg)](https://github.com/seer001/OpenTrainer-public/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![React 19](https://img.shields.io/badge/react-19-blue)
![License MIT](https://img.shields.io/badge/license-MIT-green)

**繁體中文說明：[README.zh-TW.md](README.zh-TW.md)**

---

## Why this exists

Two problems, and they compound.

**Your data lives somewhere you do not control.** Watch vendors and training
platforms hold years of your history in their accounts, in their formats, under
their terms. Switching watches means starting over. A shutdown means losing it.

**The platforms show you what you did, not what it meant.** How the load is
accumulating, whether the ratio between recent and chronic training is heading
somewhere injurious, whether your aerobic threshold is actually moving, and what
to do next week because of all that.

The metrics that answer the second question — TRIMP, CTL/ATL/TSB,
acute-to-chronic ratio, monotony and strain, effective VO₂max,
lactate-threshold trends, grade-adjusted pace, cycling TSS and intensity factor
— are well documented in the training-science literature and computable from
data those platforms already hold. OpenTrainer computes them on your machine,
keeps them versioned, and never pretends to know something it does not.

## Try it in two minutes, no account needed

```bash
uv sync --python 3.12 --locked --extra dev
npm ci --prefix web && npm run build:local --prefix web
cp config.toml.example config.toml
uv run opentrainer --config config.toml demo --apply
uv run opentrainer --config config.toml dashboard
```

Then open `http://127.0.0.1:8000`. The second line builds the web interface into
the Python package; release wheels ship it prebuilt, a source checkout does not.

New here? **[docs/getting-started.md](docs/getting-started.md)** walks through
the whole thing, including connecting a real account afterwards.

`demo` generates a deterministic synthetic athlete: about 18 months on a
3-build/1-recovery mesocycle, with matching wellness, HRV, sleep stages, laps,
heart-rate zones, threshold estimates, personal records and an activated
half-marathon training plan. The same seed always produces the same dataset.

It refuses to run over a database that already holds real activities, and it
does not fabricate sync, archive or backup history — a demo instance honestly
reports those as `missing`.

## What it does

### Where your data can come from

| Source | Status | Notes |
|---|---|---|
| **Garmin Connect** | Implemented | Full daily sync: activities, streams, laps, zones, wellness, HRV, sleep, training status, thresholds |
| **FIT / GPX / TCX files** | Implemented | The common language of Garmin, Polar, Suunto, COROS, Wahoo and Zwift. Upload, or import from a USB-connected watch |
| **Manual entry** | Implemented | Sessions no device saw, plus body composition from a scale or an InBody report. No device required at all |
| **Strava** | Planned | Broadest reach — almost every watch syncs to it — but it exposes no sleep, HRV or resting heart rate, so recovery analysis would stay blank |
| **Apple Health / Google** | Not planned | Neither offers a server API a desktop app can read. Google Fit's REST API shut down in June 2025; HealthKit and Health Connect are on-device only |

Activities carry `(source, source_activity_id)`, so a second provider has
somewhere to record its own identity instead of colliding with the first. When
two sources describe the same workout, the duplicate is *shown* rather than
silently merged — a person can resolve a visible duplicate, but not a session
that was quietly overwritten. See
[ADR-0010](docs/adr/0010-provider-neutral-activity-identity.md).

### Automatic daily ingestion

A launchd job syncs every morning. Each data domain and date has a **durable
job item and cursor**, so a partial failure resumes exactly where it stopped
rather than restarting or silently skipping a day. Analysis snapshots are only
rebuilt once every item for the day has succeeded.

Every external payload is **archived before it is parsed**, content-addressed by
SHA-256. That makes the archive the source of truth rather than the database:
`archive replay` can rebuild the entire SQLite projection from an empty file and
reconcile counts, natural keys, coverage and aggregates against the original.

### Training analysis

| Domain | What it computes |
|---|---|
| Training load | TRIMP, CTL, ATL, TSB, per-sport CTL, acute-to-chronic ratio, monotony, strain |
| Fitness | Garmin and effective VO₂max, marathon shape, Daniels-equivalent paces, race prognosis |
| Running form | Cadence, stride length, vertical oscillation and ratio, ground contact time and balance, running power, grade-adjusted pace |
| Thresholds | LTHR, lactate-threshold pace and power, DFA α1 HRV thresholds |
| Cycling | FTP provenance, TSS, intensity factor, zone distribution |
| Recovery | Resting HR, HRV, sleep and sleep debt, weight and body fat, combined with acute load |
| Reports | Weekly load and ramp, statistics, year-over-year, personal records, group comparison |
| Body composition | Weight, body fat, muscle mass, body water, BMI — entered by hand, BMI derived from a stated height when a scale does not report one |

### Training plan generation

An **Adaptive Hybrid Periodization** engine uses explicit, testable rules to
build a full periodized plan from a goal race and date. It picks build blocks
by ability residual, sizes weekly load against your actual CTL, respects a load
governor, and adapts the prescription to daily readiness derived from HRV,
resting HR, sleep, body battery and TSB. It reports goal feasibility with an
explicit confidence index rather than a promise.

### Missing data is never zero

`current`, `stale`, `missing`, `not_provided` and a real `0` are five different
states, and the interface distinguishes all of them. A day with no HRV reading
shows a gap, not a zero. A device that cannot record R-R intervals reports
`not_provided` and does not drag down overall health. Every analysis panel
carries its coverage ratio, algorithm version and the reason for any shortfall.

This is the design decision the project is most opinionated about: an analytics
tool that quietly fills gaps with zeros will eventually tell you a lie about
your own body.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        G[Garmin Connect API]
        F[FIT · GPX · TCX files]
        M[Manual entry]
        S[Strava — planned]:::planned
    end
    subgraph "Archive Core"
        C[Capture service<br/>archive-before-parse]
        B[(Content-addressed<br/>blobs + captures)]
        L[(Local event ledger)]
    end
    subgraph "Analysis Core (Python)"
        P[Parsers]
        MET[Metrics · load · fitness<br/>thresholds · recovery]
        SN[(Versioned snapshots)]
    end
    subgraph Experience
        A[FastAPI /api/v1<br/>typed DTOs]
        R[React 19 SPA]
    end
    D[(SQLite)]

    G --> C
    F --> C
    S -.-> C
    M --> L
    C --> B
    B --> P
    P --> D
    L --> D
    D --> MET
    MET --> SN
    SN --> A
    D --> A
    A --> R
    B -.replay.-> D

    classDef planned stroke-dasharray: 5 5
```

Three layers with hard boundaries:

- **Archive Core** owns durable ingestion, whatever the source. External
  payloads are archived first and parsed second; every local write — a manual
  activity, a body measurement, a profile edit — appends an immutable,
  idempotently replayable event. Adding a provider is an adapter plus an entry
  in a source vocabulary, not a schema migration.
- **Analysis Core** owns every formula. It is pure Python over pandas, IO-free at
  the metric level, and unit-testable. Results are stored as versioned snapshots
  stamped with an algorithm version so a formula change invalidates rather than
  silently rewrites history.
- **Experience** is a React 19 SPA over a typed FastAPI boundary. The frontend
  never reads SQLite and never reimplements a calculation.

See [ADR-0001](docs/adr/0001-three-layer-product.md) for why, and
[docs/react-architecture.md](docs/react-architecture.md) for the service
boundary.

## Engineering notes

The parts of this codebase I would actually want to talk about:

**Replay as the correctness proof.** Because every payload is archived before it
is parsed, the database is a projection rather than the record. `archive replay`
rebuilds it from scratch into a disposable copy and reconciles it against the
original. Historical rows that predate complete raw capture are marked
`legacy_db_seed` rather than being passed off as original Garmin payloads, so
archive coverage honestly reports as `partial`.

**Retiring a UI without retiring the logic.** This project ran a Streamlit
frontend and a React one side by side while migrating. Rather than deleting
pages when the replacement "looked done",
[ADR-0006](docs/adr/0006-streamlit-retirement-gate.md) defined a default-deny,
machine-checked gate: per-route API contract tests, synthetic-fixture parity,
six UI states, responsive, accessibility, and keyboard evidence, followed by a
staged observation period. Version `1.0.0` removed all twelve routes while
leaving every Python calculation untouched.

**Fail-closed operations.** Schema drift, missing background permissions, an
unverified build artifact, or a live `/meta` build that disagrees with the
package all stop the operation instead of degrading quietly. Restores and schema
upgrades rehearse the whole thing on disposable copies — including the rollback
— before touching the real database.

**Release reproducibility.** Wheels are built from a committed git ref inside a
disposable checkout, and the same commit unpacked into two temporary directories
must hash identically. The CLI, the wheel manifest, the installed runtime, the
Settings page and `/api/v1/meta` all report the same build ID, or the install
is not considered successful.

## Quality gates

Every one of these runs in CI and blocks the build:

| Gate | Threshold |
|---|---|
| Python tests | Full `pytest` suite |
| Python coverage | ≥ 85% global **and** ≥ 85% for every changed production module |
| Web tests | Full Vitest + MSW suite, ≥ 80% statements/lines/functions, ≥ 75% branches |
| Types | `mypy` over all of `src`, `--strict` on archive, sync jobs and API schemas |
| Lint | `ruff` and `eslint --max-warnings=0` |
| Browser | Playwright at 390/768/1440; Chromium on PRs, plus Firefox and WebKit nightly |
| Accessibility | `axe` on every top-level route, zero critical or serious |
| Bundle | 160 KiB gzip hard budget |
| Dependencies | `pip-audit` over the locked production graph, `npm audit` over production deps |
| Privacy | A history scanner that rejects personal-data formats, secrets, local paths, private review material, and contributor-tool attribution |
| Docs | Broken relative links and an unreleased version with no changelog entry fail the build |

## Privacy model

The database, raw responses, FIT files, backups and exports contain health
measurements, precise GPS routes, timestamps and device identifiers.

- The server binds to loopback only. Any other `--address` is **rejected**, not
  warned about.
- The Garmin password lives in the OS keyring, never in config or the database.
  Session tokens live in a `0700` directory with `0600` files and are excluded
  from backups by design.
- Restore, schema upgrade and credential management are CLI-only, deliberately
  not reachable from a browser.

See [SECURITY.md](SECURITY.md) and [docs/privacy.md](docs/privacy.md).

## Platform support

| | macOS | Linux | Windows |
|---|---|---|---|
| Core, API, dashboard, all CLI commands | ✅ | ✅ | ✅ |
| Full test suite in CI ‡ | ✅ | ✅ | ✅ |
| Credential storage | Keychain | Secret Service / KWallet † | Credential Manager |
| Scheduled sync, backup, dashboard | launchd | systemd user units | Task Scheduler |
| Isolated runtime with atomic release switching and rollback | ✅ | — | — |

† A headless Linux box often has no Secret Service running; see
[getting started](docs/getting-started.md) for the options.

‡ Tests for behaviour a platform cannot have skip on that platform: launchd
and the isolated runtime's symlink layout off macOS, POSIX permission bits on
Windows, where `chmod` only toggles a read-only flag. Everything else runs
everywhere.

Every row is verified by a CI job on that operating system. Linux runs on every
push; the platform-specific matrices run on pull requests, scheduled checks,
manual dispatches, and release tags. The isolated-runtime installer is
macOS-only; Linux and Windows get scheduling against the checkout, which is the
part that makes daily sync automatic.

Setup for all three is in **[docs/getting-started.md](docs/getting-started.md)**.

## Documentation

| Document | Purpose |
|---|---|
| **[Getting started](docs/getting-started.md)** | **First-time setup on macOS, Linux and Windows** |
| [Operations guide](docs/operations.md) | Install, sync, back up, upgrade, troubleshoot |
| [Product charter](PRODUCT_CHARTER.md) | Scope, non-negotiables, definition of done |
| [Capability matrix](CAPABILITY_MATRIX.md) | Per-capability owner, status and gaps |
| [Roadmap](ROADMAP.md) | Currently approved work only |
| [ADRs](docs/adr/README.md) | Cross-layer contracts and accepted decisions |
| [Changelog](CHANGELOG.md) | User-visible changes per release |
| [Contributing](CONTRIBUTING.md) | Ground rules and the gates to run locally |

Governance documents are maintained in Traditional Chinese; the README and
architecture notes are in English.

## License

[MIT](LICENSE). This is a personal project and is not affiliated with,
endorsed by, or supported by Garmin.
