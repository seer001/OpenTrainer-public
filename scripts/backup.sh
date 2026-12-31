#!/usr/bin/env bash
set -euo pipefail
umask 077

APP_SUPPORT="${OPENTRAINER_APP_SUPPORT:-$HOME/Library/Application Support/OpenTrainer}"
RUNTIME_BIN="${OPENTRAINER_RUNTIME_BIN:-$APP_SUPPORT/runtime/current/bin/opentrainer}"
CONFIG_PATH="${OPENTRAINER_CONFIG_PATH:-$APP_SUPPORT/config.toml}"
BACKUP_DIR="${OPENTRAINER_BACKUP_DIR:-$APP_SUPPORT/backups}"

if [ ! -x "$RUNTIME_BIN" ]; then
  echo "error: isolated runtime not found: $RUNTIME_BIN" >&2
  exit 1
fi

exec "$RUNTIME_BIN" \
  --config "$CONFIG_PATH" \
  backup --out "$BACKUP_DIR" --keep 8
