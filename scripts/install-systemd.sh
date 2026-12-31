#!/usr/bin/env bash
# Install OpenTrainer's scheduled jobs as systemd *user* units on Linux.
#
# User units, not system units: the data is one person's health history, it
# lives in that person's home directory, and the credentials live in their
# keyring. A system-wide daemon would need access to all of that as root.
#
# This sets up scheduling only. It does not build an isolated runtime or manage
# release artefacts the way the macOS installer does — it points systemd at the
# checkout and the interpreter you already use.
#
#   ./scripts/install-systemd.sh                 # install and start
#   ./scripts/install-systemd.sh --uninstall     # remove
#   ./scripts/install-systemd.sh --status        # what is loaded and when it next runs
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNITS=(
  opentrainer-daily.service opentrainer-daily.timer
  opentrainer-backup.service opentrainer-backup.timer
  opentrainer-dashboard.service
)
TIMERS=(opentrainer-daily.timer opentrainer-backup.timer)

die() { echo "error: $*" >&2; exit 1; }

command -v systemctl >/dev/null 2>&1 \
  || die "systemctl not found. This script is for systemd Linux; see docs/getting-started.md for other options."

# A user manager must actually be running, which it is not over a plain SSH
# session without lingering enabled. Saying so now beats a confusing failure.
systemctl --user show-environment >/dev/null 2>&1 \
  || die "no systemd user session. Log in graphically, or run: loginctl enable-linger \"$USER\""

case "${1:-install}" in
  --status)
    systemctl --user list-timers 'opentrainer-*' --all || true
    systemctl --user --no-pager status opentrainer-dashboard.service || true
    exit 0
    ;;
  --uninstall)
    for timer in "${TIMERS[@]}"; do
      systemctl --user disable --now "$timer" 2>/dev/null || true
    done
    systemctl --user disable --now opentrainer-dashboard.service 2>/dev/null || true
    for unit in "${UNITS[@]}"; do rm -f "$UNIT_DIR/$unit"; done
    systemctl --user daemon-reload
    echo "ok removed OpenTrainer user units"
    exit 0
    ;;
  install) ;;
  *) die "unknown argument: $1" ;;
esac

CONFIG_PATH="${OPENTRAINER_CONFIG:-$PROJECT_DIR/config.toml}"
[ -f "$CONFIG_PATH" ] \
  || die "config not found: $CONFIG_PATH. Copy config.toml.example to config.toml first."

# Prefer an installed entry point; fall back to the uv-managed virtualenv that
# the getting-started guide creates.
if command -v opentrainer >/dev/null 2>&1; then
  RUNTIME_BIN="$(command -v opentrainer)"
elif [ -x "$PROJECT_DIR/.venv/bin/opentrainer" ]; then
  RUNTIME_BIN="$PROJECT_DIR/.venv/bin/opentrainer"
else
  die "opentrainer not found on PATH or in .venv. Run: uv sync --python 3.12 --locked --extra dev"
fi

BACKUP_DIR="${OPENTRAINER_BACKUP_DIR:-$HOME/.local/share/opentrainer/backups}"
mkdir -p "$BACKUP_DIR" && chmod 700 "$BACKUP_DIR"

# The dashboard needs the packaged frontend; without it the service would
# restart-loop instead of telling anyone why.
"$RUNTIME_BIN" --config "$CONFIG_PATH" doctor >/dev/null 2>&1 || {
  echo "warning: doctor reported problems. Fix them before relying on the schedule:" >&2
  "$RUNTIME_BIN" --config "$CONFIG_PATH" doctor || true
}

mkdir -p "$UNIT_DIR"
for unit in "${UNITS[@]}"; do
  sed -e "s|__PROJECT_DIR__|$PROJECT_DIR|g" \
      -e "s|__CONFIG_PATH__|$CONFIG_PATH|g" \
      -e "s|__RUNTIME_BIN__|$RUNTIME_BIN|g" \
      -e "s|__BACKUP_DIR__|$BACKUP_DIR|g" \
      "$PROJECT_DIR/scripts/systemd/$unit" > "$UNIT_DIR/$unit"
  chmod 600 "$UNIT_DIR/$unit"
done

systemctl --user daemon-reload
for timer in "${TIMERS[@]}"; do systemctl --user enable --now "$timer"; done
systemctl --user enable --now opentrainer-dashboard.service

echo "ok installed OpenTrainer user units into $UNIT_DIR"
echo "   dashboard: http://127.0.0.1:8000"
echo "   daily sync 05:30, weekly backup Sunday 06:30"
echo
echo "Your session must survive logout for the timers to fire while you are away:"
echo "   loginctl enable-linger \"$USER\""
echo "Check status with: $0 --status"
