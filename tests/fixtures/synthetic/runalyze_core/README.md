# Runalyze Free Core synthetic fixtures

These fixtures are entirely synthetic and contain no Garmin payloads, GPS
coordinates, athlete identifiers, or copied personal data. They are the stable
input set for the Phase 0 calculation contract tests.

- `activities.json` contains one steady run, one interval-style run summary,
  one trail run with grade-adjusted pace, and one cycling activity. The
  activity rows exercise the legacy TRIMP and effective VO₂max paths.
- `daily_load.json` is a seven-day load series with rest days. It fixes the
  legacy CTL/ATL/TSB and monotony/strain outputs.
- `marathon_runs.json` is a four-week endurance window with five runs and a
  deterministic longest-run component for the public proxy.
- `recovery.json` is deliberately stale as of `2026-06-10`; it verifies that
  missing or stale recovery inputs remain unknown rather than becoming a fake
  neutral score.

Golden values are intentionally asserted in tests rather than calculated from
the implementation under test. A formula change must either preserve these
legacy values or be accompanied by a new algorithm version and an explicit
contract update.
