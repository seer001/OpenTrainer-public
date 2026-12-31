# React/FastAPI architecture

The React application is a presentation client. It does not open SQLite, parse
raw Garmin payloads, or implement a second calculation engine. Browser requests
go through `/api/v1`, whose Pydantic contracts are the source of truth for
`web/src/api/generated.ts`.

```text
Garmin API / FIT USB / manual FIT-GPX-TCX
                 │
                 ▼
        sync + parsers + raw archive
                 │
                 ▼
  migration-managed SQLite (head v33) + local events
                 │
                 ├── versioned calculations / snapshots
                 │
                 ▼
       FastAPI repositories + services
                 │
        /api/v1 + static web_dist
                 │
                 ▼
       React Router + TanStack Query
```

The backend owns filtering, pagination, conflict checks, calculation
provenance, rebuild coordination, export privacy, and upload validation. Every
DB-backed router requires the exact packaged schema; both older and newer DBs
return the same request-ID error envelope instead of failing route by route.
System metadata/health and static SPA delivery remain available for diagnosis.
The frontend owns URL view state, responsive layout, optimistic presentation
state, and accessible controls. Query keys are scoped by resource and
date/filter range so a browser refresh or deep link is reproducible.

`npm run generate:openapi` exports the FastAPI schema through
`scripts/export_openapi.py`; `npm run check:openapi` regenerates and fails if
the checked-in type file drifts. `scripts/build_release.py` is the only release
builder: it archives a committed ref, builds Vite in an isolated tree, and uses
`package:web -- --destination <isolated-package-root>` before building the
wheel. Its release gates include locked Python/npm production dependency audit,
global and changed-module Python coverage, web coverage, privacy/docs/types,
OpenAPI drift, tests and the gzip chunk budget. A production installer can
consume that exact wheel/manifest directory through
`OPENTRAINER_ARTIFACT_DIR`; it snapshots and re-hashes the pair before use
instead of rebuilding a second tree. Browser E2E serves `web/dist` through an
injected FastAPI web root and never copies generated assets into the development
source tree. Packaged FastAPI serves hashed `/assets/*` immutably, `index.html`
with no-cache, and falls back to the SPA only for non-API paths.

React/FastAPI is the only UI. The twelve Streamlit routes it replaced were
removed in `1.0.0`, after each one passed contract, synthetic fixture,
read-only smoke, state, RWD, accessibility, keyboard, and maintainer review
gates, then completed a staged observation period. Removing that UI removed no calculation: the
Python Analysis Core, parsers, and data contracts are unchanged. See
[ADR-0006](adr/0006-streamlit-retirement-gate.md).

## Activity intensity and bounded presentation

[ADR-0014](adr/0014-activity-intensity-ownership.md) makes Python Analysis Core the
sole owner of activity intensity. `activity-intensity:v2` resolves basis records
as of the activity date, keeps running power separate from cycling FTP, and
integrates the complete `activity_records` stream for time-in-zone, gaps, and
run/walk/stopped/unknown durations. Cadence may influence movement state only
when records provenance confirms canonical full-step semantics; low-coverage or
unverified-cadence timelines retain audit durations but suppress exact ratios.
`GET /api/v1/activities/{id}/intensity` returns typed provenance, state,
freshness, warnings, ratios, and audit totals.
The existing stream and route endpoints attach the resulting zone/state plus
`segment_break_before`, then use transition-preserving bounded downsampling for
browser presentation. A `max_points` query can therefore change rendered point
count but cannot change any duration or ratio.

Activity Detail's SVG panels share one elapsed-time cursor across mouse, touch,
and keyboard interactions. Crosshairs, tooltips, zone bands, movement-state
strips, and accessible tables consume backend annotations; React contains no
threshold or classifier formulas.

## Consent-gated maps

[ADR-0015](adr/0015-consent-gated-map-tiles.md) preserves the local SVG route as
the default and fallback. The Leaflet chunk and
`https://tile.openstreetmap.org/{z}/{x}/{y}.png` tile images are not mounted
until a user chooses one-time consent or enables the persisted display
preference. Persisted consent is a local preference/event and can be revoked
from Activity Detail or Settings. Tile failure unmounts the layer without
removing the local route, and attribution remains visible while the map is
active.

The application-wide `Referrer-Policy: no-referrer` and `connect-src 'self'`
remain unchanged. Only tile `<img>` elements set `referrerPolicy="origin"`;
release E2E intercepts those requests in Chromium, Firefox, and WebKit and
requires an origin-only loopback Referer plus an exact external-host allowlist.
See [privacy.md](privacy.md#6-匯入匯出與地圖) for the user-visible disclosure.

Operational provenance has three distinct views: the package build manifest,
the selected runtime CLI `--version`, and the running loopback
`/api/v1/meta`. `doctor --launchd --json` compares all three and separately
checks the configured external paired-backup directory. An unreachable
dashboard is reported as unavailable/degraded rather than silently treated as
a matching deployment.
