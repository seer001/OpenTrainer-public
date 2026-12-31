#!/usr/bin/env bash
set -euo pipefail
umask 077

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RELEASE_BUILDER="${OPENTRAINER_RELEASE_BUILDER:-$PROJECT_DIR/scripts/build_release.py}"
INSTALL_HELPER="${OPENTRAINER_INSTALL_HELPER:-$PROJECT_DIR/scripts/install_runtime.py}"
INSTALL_PYTHON="${OPENTRAINER_INSTALL_PYTHON:-python3}"
RELEASE_REF="${OPENTRAINER_RELEASE_REF:-HEAD}"
ARTIFACT_DIR="${OPENTRAINER_ARTIFACT_DIR:-}"
APP_SUPPORT="${OPENTRAINER_APP_SUPPORT:-$HOME/Library/Application Support/OpenTrainer}"
RUNTIME_DIR="${OPENTRAINER_RUNTIME_DIR:-$APP_SUPPORT/runtime}"
RELEASES_DIR="$RUNTIME_DIR/releases"
CURRENT_LINK="$RUNTIME_DIR/current"
CONFIG_PATH="${OPENTRAINER_CONFIG_PATH:-$APP_SUPPORT/config.toml}"
DATA_DIR="${OPENTRAINER_DATA_DIR:-$APP_SUPPORT/data}"
RAW_DIR="${OPENTRAINER_RAW_DIR:-$DATA_DIR/raw}"
BACKUP_DIR="${OPENTRAINER_BACKUP_DIR:-$APP_SUPPORT/backups}"
LOG_DIR="${OPENTRAINER_LOG_DIR:-$HOME/Library/Logs/OpenTrainer}"
LAUNCH_AGENTS="${OPENTRAINER_LAUNCH_AGENTS:-$HOME/Library/LaunchAgents}"
RUNTIME_BIN="$CURRENT_LINK/bin/opentrainer"
LAUNCHCTL="${OPENTRAINER_LAUNCHCTL:-launchctl}"
PLUTIL="${OPENTRAINER_PLUTIL:-/usr/bin/plutil}"
SWIFT="${OPENTRAINER_SWIFT:-/usr/bin/swift}"
BACKGROUND_CHECKER="${OPENTRAINER_BACKGROUND_CHECKER:-$PROJECT_DIR/scripts/check_background_items.swift}"
DOMAIN="gui/$(id -u)"
JOBS="daily backup dashboard"

MODE="install"
ROLLBACK_BUILD_ID=""
case "${1:-}" in
  "")
    ;;
  --rollback)
    if [ "$#" -ne 2 ] || [ -z "${2:-}" ]; then
      echo "usage: scripts/install.sh [--rollback <build-id> | --repair-jobs]" >&2
      exit 2
    fi
    MODE="rollback"
    ROLLBACK_BUILD_ID="$2"
    ;;
  --repair-jobs)
    if [ "$#" -ne 1 ]; then
      echo "usage: scripts/install.sh [--rollback <build-id> | --repair-jobs]" >&2
      exit 2
    fi
    MODE="repair-jobs"
    ;;
  -h|--help)
    echo "usage: scripts/install.sh [--rollback <build-id> | --repair-jobs]"
    exit 0
    ;;
  *)
    echo "error: unknown installer argument: $1" >&2
    echo "usage: scripts/install.sh [--rollback <build-id> | --repair-jobs]" >&2
    exit 2
    ;;
esac

is_protected_user_folder() {
  case "$1/" in
    "$HOME/Documents/"*|"$HOME/Desktop/"*|"$HOME/Downloads/"*) return 0 ;;
    *) return 1 ;;
  esac
}

for path in "$APP_SUPPORT" "$RUNTIME_DIR" "$CONFIG_PATH" "$DATA_DIR" "$RAW_DIR" "$BACKUP_DIR" "$LOG_DIR"; do
  if is_protected_user_folder "$path"; then
    echo "error: launchd runtime/config/data cannot live in a protected user folder: $path" >&2
    echo "Use ~/Library/Application Support and ~/Library/Logs instead." >&2
    exit 1
  fi
done

if ! command -v "$INSTALL_PYTHON" >/dev/null 2>&1; then
  echo "error: Python 3 is required for installer verification" >&2
  exit 1
fi
if [ ! -f "$INSTALL_HELPER" ]; then
  echo "error: installer verification helper not found: $INSTALL_HELPER" >&2
  exit 1
fi
if ! command -v "$LAUNCHCTL" >/dev/null 2>&1; then
  echo "error: launchctl is required on macOS" >&2
  exit 1
fi
if [ ! -x "$PLUTIL" ]; then
  echo "error: plutil is required on macOS" >&2
  exit 1
fi
if [ ! -x "$SWIFT" ] || [ ! -f "$BACKGROUND_CHECKER" ]; then
  echo "error: Swift ServiceManagement checker is required to verify macOS " \
    "background permissions" >&2
  exit 1
fi
if [ "$MODE" = "install" ] && ! command -v uv >/dev/null 2>&1; then
  echo "error: uv is required. Install it from https://docs.astral.sh/uv/" >&2
  exit 1
fi

for directory in "$APP_SUPPORT" "$RUNTIME_DIR" "$RELEASES_DIR" "$DATA_DIR" "$RAW_DIR" "$BACKUP_DIR" "$LOG_DIR" "$LAUNCH_AGENTS"; do
  mkdir -p "$directory"
done
chmod 700 "$APP_SUPPORT" "$RUNTIME_DIR" "$RELEASES_DIR" "$DATA_DIR" "$RAW_DIR" "$BACKUP_DIR" "$LOG_DIR"

BUILD_DIR="$(mktemp -d "${TMPDIR:-/tmp}/opentrainer-install.XXXXXX")"
INSTALL_LOCK="$RUNTIME_DIR/.installer-lock"
LOCK_HELD=0
STAGING_RELEASE=""
CREATED_RELEASE=""
OLD_CURRENT_BUILD_ID=""
SWITCHED=0
LEGACY_FLAT_RUNTIME=0

atomic_select_release() {
  build_id="$1"
  "$INSTALL_PYTHON" "$INSTALL_HELPER" select-release \
    --runtime-dir "$RUNTIME_DIR" \
    --build-id "$build_id"
}

restore_previous_current() {
  set +e
  if [ -n "$OLD_CURRENT_BUILD_ID" ]; then
    "$INSTALL_PYTHON" "$INSTALL_HELPER" select-release \
      --runtime-dir "$RUNTIME_DIR" \
      --build-id "$OLD_CURRENT_BUILD_ID"
  elif [ -L "$CURRENT_LINK" ]; then
    rm -f "$CURRENT_LINK"
  fi
  set -e
}

render_jobs() {
  rendered_jobs="$BUILD_DIR/rendered-jobs"
  mkdir -p "$rendered_jobs"
  for job in $JOBS; do
    label="com.user.opentrainer.$job"
    source_plist="$PROJECT_DIR/scripts/launchd/$label.plist"
    destination_plist="$LAUNCH_AGENTS/$label.plist"
    temporary_plist="$rendered_jobs/$label.plist"
    if ! sed \
      -e "s|__RUNTIME_BIN__|$RUNTIME_BIN|g" \
      -e "s|__CONFIG_PATH__|$CONFIG_PATH|g" \
      -e "s|__APP_SUPPORT__|$APP_SUPPORT|g" \
      -e "s|__LOG_DIR__|$LOG_DIR|g" \
      -e "s|__BACKUP_DIR__|$BACKUP_DIR|g" \
      "$source_plist" > "$temporary_plist"; then
      return 1
    fi
    "$PLUTIL" -lint "$temporary_plist" >/dev/null || return 1
    chmod 600 "$temporary_plist" || return 1
  done
  for job in $JOBS; do
    label="com.user.opentrainer.$job"
    destination_plist="$LAUNCH_AGENTS/$label.plist"
    temporary_plist="$rendered_jobs/$label.plist"
    mv "$temporary_plist" "$destination_plist" || return 1
  done
}

reload_jobs() {
  render_jobs || return 1
  for job in $JOBS; do
    label="com.user.opentrainer.$job"
    "$LAUNCHCTL" bootout "$DOMAIN/$label" >/dev/null 2>&1 || true
  done
  for job in $JOBS; do
    label="com.user.opentrainer.$job"
    destination_plist="$LAUNCH_AGENTS/$label.plist"
    "$LAUNCHCTL" bootstrap "$DOMAIN" "$destination_plist" || return 1
    "$LAUNCHCTL" print "$DOMAIN/$label" >/dev/null || return 1
  done
}

bootout_jobs() {
  for job in $JOBS; do
    label="com.user.opentrainer.$job"
    "$LAUNCHCTL" bootout "$DOMAIN/$label" >/dev/null 2>&1 || true
  done
}

capture_previous_jobs() {
  previous_dir="$BUILD_DIR/previous-jobs"
  mkdir -p "$previous_dir"
  for job in $JOBS; do
    label="com.user.opentrainer.$job"
    source_plist="$LAUNCH_AGENTS/$label.plist"
    if [ -f "$source_plist" ] && [ ! -L "$source_plist" ]; then
      previous_plist="$previous_dir/$label.plist"
      cp "$source_plist" "$previous_plist" || return 1
      if ! "$PLUTIL" -lint "$previous_plist" >/dev/null; then
        rm -f "$previous_plist"
        echo "warning: invalid previous plist will not be restored: $source_plist" >&2
        continue
      fi
      chmod 600 "$previous_plist" || return 1
    fi
  done
}

restore_previous_jobs() {
  bootout_jobs
  for job in $JOBS; do
    label="com.user.opentrainer.$job"
    destination_plist="$LAUNCH_AGENTS/$label.plist"
    previous_plist="$BUILD_DIR/previous-jobs/$label.plist"
    if [ -f "$previous_plist" ]; then
      restored_plist="$BUILD_DIR/restored-$label.plist"
      cp "$previous_plist" "$restored_plist" || return 1
      chmod 600 "$restored_plist" || return 1
      mv "$restored_plist" "$destination_plist" || return 1
      "$LAUNCHCTL" bootstrap "$DOMAIN" "$destination_plist" || return 1
      "$LAUNCHCTL" print "$DOMAIN/$label" >/dev/null || return 1
    else
      rm -f "$destination_plist"
    fi
  done
}

verify_dashboard_services() {
  build_id="$1"
  runtime_python="$CURRENT_LINK/bin/python"
  "$runtime_python" "$INSTALL_HELPER" verify-service \
    --url "http://127.0.0.1:8000/api/v1/meta" \
    --expected-build-id "$build_id"
}

verify_background_permissions() {
  allow_missing="${1:-0}"
  if [ "$allow_missing" -eq 1 ]; then
    "$SWIFT" "$BACKGROUND_CHECKER" \
      --allow-missing \
      "$LAUNCH_AGENTS/com.user.opentrainer.daily.plist" \
      "$LAUNCH_AGENTS/com.user.opentrainer.backup.plist" \
      "$LAUNCH_AGENTS/com.user.opentrainer.dashboard.plist"
  else
    "$SWIFT" "$BACKGROUND_CHECKER" \
      "$LAUNCH_AGENTS/com.user.opentrainer.daily.plist" \
      "$LAUNCH_AGENTS/com.user.opentrainer.backup.plist" \
      "$LAUNCH_AGENTS/com.user.opentrainer.dashboard.plist"
  fi
}

verify_selected_runtime() {
  build_id="$1"
  version="${2:-}"
  runtime_python="$CURRENT_LINK/bin/python"
  if [ ! -x "$runtime_python" ]; then
    echo "error: selected runtime has no executable Python: $runtime_python" >&2
    return 1
  fi
  if [ -n "$version" ]; then
    "$runtime_python" "$INSTALL_HELPER" verify-runtime \
      --expected-build-id "$build_id" \
      --expected-version "$version" \
      --config "$CONFIG_PATH"
  else
    "$runtime_python" "$INSTALL_HELPER" verify-runtime \
      --expected-build-id "$build_id" \
      --config "$CONFIG_PATH"
  fi
  verify_packaged_spa "$runtime_python"
  verify_release_cli "$CURRENT_LINK/bin/opentrainer" "$build_id" "$version"
}

verify_packaged_spa() {
  runtime_python="$1"
  "$runtime_python" -c \
    'from importlib import resources; assert resources.files("opentrainer").joinpath("web_dist/index.html").is_file()'
}

verify_release_cli() {
  runtime_cli="$1"
  build_id="$2"
  version="${3:-}"
  if [ ! -x "$runtime_cli" ]; then
    echo "error: release has no executable CLI: $runtime_cli" >&2
    return 1
  fi
  actual="$("$runtime_cli" --version)"
  if [ -n "$version" ]; then
    expected="opentrainer $version build=$build_id"
    if [ "$actual" != "$expected" ]; then
      echo "error: release CLI version differs from the verified artifact: $actual" >&2
      return 1
    fi
  else
    case "$actual" in
      "opentrainer "*" build=$build_id")
        ;;
      *)
        echo "error: release CLI build differs from the selected runtime: $actual" >&2
        return 1
        ;;
    esac
  fi
}

cleanup() {
  status=$?
  set +e
  if [ "$status" -ne 0 ] && [ "$SWITCHED" -eq 1 ]; then
    echo "Installer failed after runtime cutover; restoring previous current release." >&2
    restore_previous_current
    if [ -n "$OLD_CURRENT_BUILD_ID" ]; then
      if reload_jobs >/dev/null 2>&1; then
        verify_dashboard_services "$OLD_CURRENT_BUILD_ID" >/dev/null 2>&1 \
          || echo "warning: previous dashboard services need --repair-jobs" >&2
      else
        echo "warning: previous launchd jobs need --repair-jobs" >&2
      fi
    else
      restore_previous_jobs >/dev/null 2>&1 \
        || echo "warning: previous flat-runtime jobs require manual repair" >&2
    fi
  fi
  if [ -n "$STAGING_RELEASE" ] && [ -d "$STAGING_RELEASE" ]; then
    rm -rf "$STAGING_RELEASE"
  fi
  if [ "$status" -ne 0 ] && [ -n "$CREATED_RELEASE" ] && [ -d "$CREATED_RELEASE" ]; then
    rm -rf "$CREATED_RELEASE"
  fi
  if [ "$LOCK_HELD" -eq 1 ]; then
    rmdir "$INSTALL_LOCK" >/dev/null 2>&1 || true
  fi
  rm -rf "$BUILD_DIR"
  exit "$status"
}
trap cleanup EXIT

if ! mkdir "$INSTALL_LOCK" 2>/dev/null; then
  echo "error: another installer/rollback/repair operation is active" >&2
  exit 1
fi
LOCK_HELD=1

if [ -e "$CURRENT_LINK" ] && [ ! -L "$CURRENT_LINK" ]; then
  echo "error: runtime/current exists but is not a symlink" >&2
  exit 1
fi
if [ -L "$CURRENT_LINK" ]; then
  OLD_CURRENT_BUILD_ID="$("$INSTALL_PYTHON" "$INSTALL_HELPER" current-build-id \
    --runtime-dir "$RUNTIME_DIR")"
elif [ -x "$RUNTIME_DIR/bin/opentrainer" ]; then
  LEGACY_FLAT_RUNTIME=1
fi
if [ "$LEGACY_FLAT_RUNTIME" -eq 1 ]; then
  capture_previous_jobs
fi

if [ "$MODE" = "repair-jobs" ]; then
  if [ ! -f "$CONFIG_PATH" ]; then
    echo "error: config not found; jobs cannot be repaired: $CONFIG_PATH" >&2
    exit 1
  fi
  CURRENT_BUILD_ID="$("$INSTALL_PYTHON" "$INSTALL_HELPER" current-build-id \
    --runtime-dir "$RUNTIME_DIR")"
  verify_selected_runtime "$CURRENT_BUILD_ID"
  if ! verify_background_permissions 1; then
    echo "error: launchd repair stopped before changing jobs because macOS " \
      "background permission is not durable" >&2
    exit 1
  fi
  if ! reload_jobs; then
    bootout_jobs
    echo "error: launchd repair failed; all jobs were booted out" >&2
    exit 1
  fi
  if ! verify_background_permissions \
    || ! verify_selected_runtime "$CURRENT_BUILD_ID" \
    || ! verify_dashboard_services "$CURRENT_BUILD_ID"; then
    echo "error: repaired jobs are loaded for this session but failed durable " \
      "permission, runtime, or service verification" >&2
    exit 1
  fi
  echo "ok launchd jobs repaired for build: $CURRENT_BUILD_ID"
  exit 0
fi

if [ "$MODE" = "rollback" ]; then
  if [ ! -f "$CONFIG_PATH" ]; then
    echo "error: config not found; rollback smoke cannot run: $CONFIG_PATH" >&2
    exit 1
  fi
  TARGET_RELEASE="$("$INSTALL_PYTHON" "$INSTALL_HELPER" release-path \
    --runtime-dir "$RUNTIME_DIR" \
    --build-id "$ROLLBACK_BUILD_ID")"
  "$TARGET_RELEASE/bin/python" "$INSTALL_HELPER" verify-runtime \
    --expected-build-id "$ROLLBACK_BUILD_ID" \
    --config "$CONFIG_PATH"
  verify_packaged_spa "$TARGET_RELEASE/bin/python"
  verify_release_cli "$TARGET_RELEASE/bin/opentrainer" "$ROLLBACK_BUILD_ID"
  verify_background_permissions 1
  atomic_select_release "$ROLLBACK_BUILD_ID"
  SWITCHED=1
  reload_jobs
  verify_background_permissions
  verify_selected_runtime "$ROLLBACK_BUILD_ID"
  verify_dashboard_services "$ROLLBACK_BUILD_ID"
  SWITCHED=0
  "$INSTALL_PYTHON" "$INSTALL_HELPER" prune-releases \
    --runtime-dir "$RUNTIME_DIR" \
    --keep-previous 2
  echo "ok rolled back current runtime to build: $ROLLBACK_BUILD_ID"
  exit 0
fi

if [ -n "$ARTIFACT_DIR" ]; then
  if [ ! -d "$ARTIFACT_DIR" ]; then
    echo "error: artifact directory not found: $ARTIFACT_DIR" >&2
    exit 1
  fi
  echo "Verifying the supplied release artifact: $ARTIFACT_DIR"
  ARTIFACT_SOURCE="$ARTIFACT_DIR"
else
  echo "Building and verifying the committed release artifact: $RELEASE_REF"
  uv run --no-project --python 3.12 python "$RELEASE_BUILDER" \
    --ref "$RELEASE_REF" \
    --out-dir "$BUILD_DIR/artifacts" \
    --work-root "$BUILD_DIR/work" \
    --reproducibility-check
  ARTIFACT_SOURCE="$BUILD_DIR/artifacts"
fi
"$INSTALL_PYTHON" "$INSTALL_HELPER" verify-artifact \
  --artifact-dir "$ARTIFACT_SOURCE" \
  --output-dir "$BUILD_DIR/verified"
IFS= read -r BUILD_ID < "$BUILD_DIR/verified/build-id"
IFS= read -r PACKAGE_VERSION < "$BUILD_DIR/verified/package-version"
IFS= read -r WHEEL < "$BUILD_DIR/verified/wheel-path"
IFS= read -r RELEASE_MANIFEST < "$BUILD_DIR/verified/manifest-path"

TARGET_RELEASE="$RELEASES_DIR/$BUILD_ID"
if [ -e "$TARGET_RELEASE" ] || [ -L "$TARGET_RELEASE" ]; then
  if [ -L "$TARGET_RELEASE" ] || [ ! -d "$TARGET_RELEASE" ]; then
    echo "error: installed release path is not a regular directory: $TARGET_RELEASE" >&2
    exit 1
  fi
  "$TARGET_RELEASE/bin/python" "$INSTALL_HELPER" verify-runtime \
    --expected-build-id "$BUILD_ID" \
    --expected-version "$PACKAGE_VERSION"
  verify_packaged_spa "$TARGET_RELEASE/bin/python"
  verify_release_cli "$TARGET_RELEASE/bin/opentrainer" "$BUILD_ID" "$PACKAGE_VERSION"
  echo "Reusing verified installed release: $BUILD_ID"
else
  STAGING_RELEASE="$RELEASES_DIR/.staging-$BUILD_ID-$$"
  uv venv --python 3.12 --clear --relocatable "$STAGING_RELEASE"
  uv pip install --python "$STAGING_RELEASE/bin/python" --reinstall "${WHEEL}"
  if [ ! -x "$STAGING_RELEASE/bin/opentrainer" ]; then
    echo "error: candidate runtime did not install opentrainer" >&2
    exit 1
  fi
  "$STAGING_RELEASE/bin/python" "$INSTALL_HELPER" verify-runtime \
    --expected-build-id "$BUILD_ID" \
    --expected-version "$PACKAGE_VERSION"
  verify_packaged_spa "$STAGING_RELEASE/bin/python"
  cp "$RELEASE_MANIFEST" "$STAGING_RELEASE/release-manifest.json"
  chmod 600 "$STAGING_RELEASE/release-manifest.json"
  mv "$STAGING_RELEASE" "$TARGET_RELEASE"
  STAGING_RELEASE=""
  CREATED_RELEASE="$TARGET_RELEASE"
  chmod 700 "$TARGET_RELEASE"
  verify_release_cli "$TARGET_RELEASE/bin/opentrainer" "$BUILD_ID" "$PACKAGE_VERSION"
fi

if [ ! -f "$CONFIG_PATH" ]; then
  atomic_select_release "$BUILD_ID"
  SWITCHED=1
  temporary_config="$BUILD_DIR/config.toml"
  sed \
    -e "s|__DATA_DIR__|$DATA_DIR|g" \
    -e "s|__DB_PATH__|$DATA_DIR/tracker.db|g" \
    -e "s|__RAW_DIR__|$RAW_DIR|g" \
    -e "s|__LOG_DIR__|$LOG_DIR|g" \
    -e "s|__BACKUP_DIR__|$BACKUP_DIR|g" \
    "$PROJECT_DIR/scripts/config.launchd.toml.example" > "$temporary_config"
  chmod 600 "$temporary_config"
  mv "$temporary_config" "$CONFIG_PATH"
  SWITCHED=0
  echo "Created private config: $CONFIG_PATH"
  echo "Edit the Garmin email/athlete settings, then run:"
  echo "  '$RUNTIME_BIN' --config '$CONFIG_PATH' init"
  echo "Re-run this installer only after init succeeds; no launchd jobs were loaded."
  exit 0
fi
chmod 600 "$CONFIG_PATH"

"$TARGET_RELEASE/bin/python" "$INSTALL_HELPER" verify-runtime \
  --expected-build-id "$BUILD_ID" \
  --expected-version "$PACKAGE_VERSION" \
  --config "$CONFIG_PATH"
verify_packaged_spa "$TARGET_RELEASE/bin/python"
verify_release_cli "$TARGET_RELEASE/bin/opentrainer" "$BUILD_ID" "$PACKAGE_VERSION"

atomic_select_release "$BUILD_ID"
SWITCHED=1
reload_jobs
verify_background_permissions
verify_selected_runtime "$BUILD_ID" "$PACKAGE_VERSION"
verify_dashboard_services "$BUILD_ID"
SWITCHED=0

"$INSTALL_PYTHON" "$INSTALL_HELPER" prune-releases \
  --runtime-dir "$RUNTIME_DIR" \
  --keep-previous 2

echo "ok current runtime: $RUNTIME_BIN"
echo "ok build ID: $BUILD_ID"
echo "ok config/data: $APP_SUPPORT"
echo "ok logs: $LOG_DIR"
echo "ok backups: $BACKUP_DIR"
echo "ok launchd jobs loaded (dashboard 127.0.0.1:8000;"
echo "   daily 05:30; weekly backup Sunday 06:30)."
if [ "$LEGACY_FLAT_RUNTIME" -eq 1 ]; then
  echo "warning: the pre-releases flat runtime was retained but has no build ID;"
  echo "         later --rollback requires an installed releases/<build-id> target."
fi
echo "Verify with: '$RUNTIME_BIN' --config '$CONFIG_PATH' doctor --launchd"
