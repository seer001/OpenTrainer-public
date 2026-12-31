# Security Policy

## Threat model

This is a **single-user, local-first** application. It has no user accounts, no
authentication layer, and no multi-tenant isolation, because it is designed to
run only on the machine that owns the data.

The database, raw API responses, FIT files, backups, logs and generated exports
contain health measurements, precise GPS routes, timestamps, device identifiers
and account metadata. Treat every one of them as sensitive personal data.

Two design decisions follow directly from that:

- **The HTTP server binds to loopback only.** `opentrainer dashboard` accepts
  `127.0.0.1`, `localhost` and `::1` and rejects every other `--address` with a
  non-zero exit. Host, Origin, CSP and CORS are constrained to local origins.
  Exposing this app to a LAN or the internet would publish health data and home
  locations to unauthenticated readers.
- **High-risk operations stay in the CLI.** Restore, schema upgrade and
  credential management are deliberately not reachable from the browser.

## Credential handling

- The Garmin account password is stored through the operating-system keyring
  (macOS Keychain), never in `config.toml` and never in the database.
- Garth session tokens are separate credentials under
  `~/.opentrainer/garth_tokens/`, with a `0700` directory and `0600` files.
  They are excluded from DB/raw backups by design and must never enter Git.
- `opentrainer auth status` reports presence without exposing values;
  `opentrainer auth logout --yes` clears both.

See [docs/privacy.md](docs/privacy.md) for revocation and lost-device handling.

## Repository privacy gate

`scripts/check_repo_privacy.py` refuses tracked personal-data formats,
credential signatures, local account paths, private review material,
contributor-tool attribution, generated reports, oversized blobs, and non-empty
notebook outputs. It runs in CI, pre-commit and pre-push against the same
ruleset, and CI runs it across history rather than only the working tree.

If you fork this project, note that `.gitignore` does not remove files that are
already tracked and does not erase anything from Git history. Run
`git ls-files` and the privacy scanner before adding a remote.

## Supported versions

The latest release on `main` is the only supported version.

## Reporting a vulnerability

Please open a GitHub security advisory on the repository rather than a public
issue. Include the affected version (`opentrainer --version`), the reachable
surface, and a reproduction. Since the application is loopback-only and
single-user, the highest-severity findings are those that would leak data off
the machine, weaken credential storage, or let a web page in the user's browser
reach the local API.
