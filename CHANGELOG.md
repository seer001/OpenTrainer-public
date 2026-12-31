# Changelog

OpenTrainer follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The public source record begins with the `1.1.1` baseline. Earlier development
notes are intentionally omitted; this file tracks user-visible changes from the
public baseline forward.

## [Unreleased]

### Added

- Training-effect gauges on the activity page. Aerobic and anaerobic effect are
  read on the same 0.0-5.0 scale the device reports, with the aerobic focus
  split into its low and high halves, and a Pa:HR decoupling reading beside
  them for whether the second half held.
- Running-dynamics panel: a left/right ground-contact symmetry meter and a
  cadence band strip, so a step rate reads as a position in a range rather than
  a bare number.
- Per-split pace bars. Each kilometre is drawn against the activity's own
  average pace, so the shape of the effort is visible without reading the
  column.
- A horizontal time-in-zone distribution bar with its percentage matrix.
- A cursor readout on the stream charts that reports every active series at the
  same elapsed time.
- Dashboard: recent activities as cards carrying sport, load and distance.
- Grouped device-metric sections on the activity overview, each under its own
  heading, so a metric can be found without reading every figure.

### Changed

- Replaced the map integration wrapper with direct Leaflet usage.
- Strengthened public-release privacy, provenance, and repository-history gates.
- Refreshed the design tokens, application shell and card styling across the
  dashboard, activity, performance and recovery pages.
- Upgraded `zod` to 4.x.

### Fixed

- The dashboard guidance card no longer reports a rapid load build-up when only
  the recovery reading calls for caution.
- An exact 50/50 ground-contact split reads as symmetrical instead of one-sided.
- The cadence pointer and its tick marks line up with the colour bands.
- Untitled activities on the dashboard show a translated sport name.
- Report filters wrap on narrow screens instead of running off the edge.
- Secondary text and the third zone colour meet WCAG AA contrast on raised
  surfaces.

### Security

- Upgraded locked dependencies with published advisories, including `anyio`,
  `certifi`, `urllib3`, `react-router` and `vite`.

## [1.1.1] - 2026-09-01

### Added

- Initial public source release of the local-first OpenTrainer application.
- Deterministic demo data, typed FastAPI and React interfaces, cross-platform
  setup, privacy checks, dependency audits, and reproducible release builds.
