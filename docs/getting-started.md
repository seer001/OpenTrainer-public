# Getting started

From a fresh clone to a dashboard with your own data in it. Works on macOS,
Linux and Windows; where a step differs by platform, all three are shown.

If you only want to look around, the [demo](#2-look-around-with-demo-data) needs
no account of any kind and takes about two minutes.

---

## Before you start

You need two things installed:

| | What | Why |
|---|---|---|
| **Python 3.12** with [uv](https://docs.astral.sh/uv/) | The analysis core and API | `uv` also manages the Python version, so you do not have to |
| **Node.js 24+** | Building the web interface | Only needed once, and again when you update |

Installing `uv`:

```bash
# macOS and Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

```powershell
# Windows (PowerShell)
irm https://astral.sh/uv/install.ps1 | iex
```

You do **not** need a Garmin account, a watch, or any account at all to get
started. Those are optional sources, added later.

---

## 1. Set up the project

```bash
git clone https://github.com/seer001/OpenTrainer-public.git
cd opentrainer
uv sync --python 3.12 --locked --extra dev
npm ci --prefix web && npm run build:local --prefix web
```

On Windows use PowerShell and the same commands — `uv` and `npm` behave the
same there.

The last line builds the web interface into the Python package. Release
downloads ship it prebuilt; a source clone does not, which is why this step
exists.

Then create your configuration:

```bash
cp config.toml.example config.toml       # macOS, Linux
```

```powershell
Copy-Item config.toml.example config.toml   # Windows
```

`config.toml` is gitignored. It holds paths and, if you connect Garmin, your
account email — never a password.

> **Windows: how to write a path.** TOML treats backslashes inside double
> quotes as escape sequences, so `"C:\Users\you\opentrainer"` fails to parse
> with a message about hex values. Use forward slashes —
> `"C:/Users/you/opentrainer"` — which Windows accepts, or single quotes, which
> take the text literally: `'C:\Users\you\opentrainer'`.

---

## 2. Look around with demo data

Before connecting anything real, fill the database with a synthetic athlete:

```bash
uv run opentrainer --config config.toml demo --apply
uv run opentrainer --config config.toml dashboard
```

Open <http://127.0.0.1:8000>.

You get about 18 months of a plausible training history — a 3-build/1-recovery
mesocycle with running, cycling and hiking, matching sleep, HRV and resting
heart rate, plus an activated half-marathon plan. Every number comes from a
seeded generator, so it is reproducible and it is nobody's real data.

Things worth clicking:

- **儀表板** — switch between 每日 / 每週 / 每月 / 近 30 天 in the top right
- **表現分析 → 訓練負荷** — CTL, ATL and TSB over time; the sawtooth in ATL is
  the recovery week in each four-week block
- **訓練計畫** — the generated plan, its current phase, and the next 14 days
- **恢復** — note that sync, archive and backup honestly report `missing`. The
  demo does not fabricate a sync history it never had

When you are done, the demo database is just a file. Delete `data/tracker.db`
to start clean, or keep it — the next step refuses to overwrite real data but
will happily replace a demo.

---

## 3. Put your own data in

Three ways, and they combine. Pick whichever you have.

### A. Connect Garmin

The fullest source: activities, per-second streams, laps, heart-rate zones,
sleep, HRV, resting heart rate, training status and threshold estimates.

Edit `config.toml` and set your account email:

```toml
[garmin]
email = "you@example.com"
```

Then initialise and sync:

```bash
uv run opentrainer --config config.toml init        # prompts for your password
uv run opentrainer --config config.toml sync daily
```

Your password goes into the operating system's credential store — macOS
Keychain, Windows Credential Manager, or the Secret Service / KWallet on Linux
— never into `config.toml` and never into the database.

> **Linux note.** Headless machines often have no Secret Service running, and
> `keyring` will fail. Either install one (`gnome-keyring`, `kwallet`) and
> unlock it, or use a headless backend such as
> [`keyrings.alt`](https://pypi.org/project/keyrings.alt/) — understanding that
> the latter stores the password with weaker protection than a real keyring.

The first sync backfills from `[sync].backfill_since`, so it can take a while.
Later runs only fetch recent days plus a short overlap window.

### B. Import files

FIT, GPX and TCX are the common language of Garmin, Polar, Suunto, COROS, Wahoo
and Zwift. Any of them can be uploaded from **設定 → 資料可攜性**, or from the
command line:

```bash
uv run opentrainer --config config.toml sync fit    # from a USB-connected watch
```

Files are content-addressed, so importing the same one twice is a no-op rather
than a duplicate.

### C. Enter it by hand

No device needed at all.

- **設定 → 個人檔案** — height, birth date, sex, max and resting heart rate.
  Every field is optional; each one shows what would be derived from your data
  if you leave it blank.
- **恢復 → 身體組成** — weight, body fat, muscle mass, body water, BMI. Only
  weight is required, because a bathroom scale gives one number. If you stated
  a height, BMI is worked out for you.
- **活動 → 手動新增活動** — a session no device recorded. Only the date, time
  and sport are required.

Anything you leave blank stays *missing*, not zero. That distinction runs
through the whole application.

---

## 4. Rebuild the analysis

Adding data does not silently rewrite your history. New data marks the derived
analysis stale and the dashboard says so; you decide when to recompute:

```bash
uv run opentrainer --config config.toml analysis rebuild --dry-run
uv run opentrainer --config config.toml analysis rebuild
```

---

## 5. Keep it up to date automatically

Optional. Everything works fine run by hand.

Each platform gets three jobs: a daily sync at 05:30, a weekly paired backup on
Sunday at 06:30, and the dashboard on `127.0.0.1:8000`. They run as you, not as
a system service, because the data is yours and the credentials are in your
keyring.

### macOS

```bash
./scripts/install.sh
```

The first run creates a private configuration and deliberately loads no jobs.
Review it, then run the installer again to load them. macOS will ask you to
allow background execution — every `opentrainer` entry under
**System Settings → General → Login Items & Extensions** must be enabled, and
the installer refuses to claim success while any of them is not.

The macOS installer also builds an isolated runtime with atomic release
switching and rollback. Linux and Windows get scheduling only, against the
checkout you already have.

### Linux (systemd)

```bash
./scripts/install-systemd.sh
./scripts/install-systemd.sh --status
```

For the timers to fire while you are logged out:

```bash
loginctl enable-linger "$USER"
```

### Windows (Task Scheduler)

```powershell
.\scripts\windows\Install-OpenTrainer.ps1
.\scripts\windows\Install-OpenTrainer.ps1 -Status
```

If PowerShell refuses to run the script, allow local scripts for your user:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

---

## 6. Check on it

```bash
uv run opentrainer --config config.toml status    # coverage, schema, last sync
uv run opentrainer --config config.toml doctor    # configuration and data-quality checks
```

On macOS, `doctor --launchd` additionally checks the scheduled jobs, the
backups and the running dashboard build. That flag is macOS-specific; use
`install-systemd.sh --status` or `Install-OpenTrainer.ps1 -Status` elsewhere.

---

## Where your data lives

Everything stays on your machine. With the default configuration:

```
config.toml          your settings (gitignored)
data/tracker.db      the SQLite database
data/raw/            archived source payloads, content-addressed
data/logs/           run logs
```

The macOS installer moves these under
`~/Library/Application Support/OpenTrainer` so they survive a checkout being
deleted. On Linux and Windows the checkout is the home of your data unless you
point `[paths]` somewhere else — worth doing if you might delete the folder.

Treat all of it as sensitive: it holds health measurements, precise GPS routes
and device identifiers. See [privacy and authentication](privacy.md) and
[SECURITY.md](../SECURITY.md).

---

## When something goes wrong

| Symptom | Cause | Fix |
|---|---|---|
| `The web interface has not been built` | Source clone with no frontend build | `npm ci --prefix web && npm run build:local --prefix web` |
| `No DB. Run 'opentrainer init'` | No database yet | `uv run opentrainer --config config.toml init` |
| Dashboard shows *分析快照已過期* | New data since the last analysis | `analysis rebuild` |
| `keyring` errors on Linux | No Secret Service in the session | Install and unlock `gnome-keyring`, or see the Linux note above |
| `Could not parse config.toml … Invalid hex value` | A Windows path in double quotes | Use forward slashes, or single quotes — see the Windows note above |
| Sync fails with an authentication error | Session tokens expired or MFA | Re-run `init`; check `auth status` |
| Port 8000 already taken | Another process, or a second instance | `dashboard --port 8010` |

`--address` only accepts `127.0.0.1`, `localhost` and `::1`. Anything else is
rejected outright: there is no authentication, and the data is health
measurements and home locations.

---

## Next

- [Operations guide](operations.md) — backups, restores, schema upgrades, releases
- [Product charter](../PRODUCT_CHARTER.md) — scope and non-negotiables
- [ADRs](adr/README.md) — why the architecture is the way it is
- [Contributing](../CONTRIBUTING.md) — the gates to run before a pull request
