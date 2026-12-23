#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
APP_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
INSTALL_DIR="$APP_HOME/waytouch"
INSTALL_PARENT="$(dirname -- "$INSTALL_DIR")"
STAGE=""
BACKUP=""
ROLLBACK=1
NEW_INSTALL_ACTIVE=0
INSTALL_ANDROID=1

usage() {
  cat <<'EOF'
Usage: scripts/install-release.sh [--no-android]

Install the packaged WayTouch release for the current Linux x86_64 user.
The Android editor is installed automatically when an ADB device is already
connected. Use --no-android to skip that optional step.
EOF
}

for arg in "$@"; do
  case "$arg" in
    --no-android) INSTALL_ANDROID=0 ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

[[ "$(uname -s)" == "Linux" ]] || {
  echo "WayTouch host releases currently support Linux only." >&2
  exit 1
}
[[ "$(uname -m)" == "x86_64" ]] || {
  echo "This release bundle targets Linux x86_64; detected: $(uname -m)." >&2
  exit 1
}
# Runtime components are versioned separately and fetched by the release
# manager from GitHub Releases; the source checkout installer only needs the
# desktop application itself. Local development builds are still used when
# present because gui/release_manager.py resolves the development fallback.
for component in \
  "rust-host/target/release/waytouch-host" \
  "android-server/build/dex/classes.dex" \
  "android-editor/build/waytouch-editor.apk"; do
  if [[ ! -e "$ROOT/$component" ]]; then
    echo "Note: $component is not bundled; it will be resolved from the active release runtime or built with 'make build'."
  fi
done
command -v python3 >/dev/null 2>&1 || {
  echo "Python 3 is required. Install Python 3.10 or newer and retry." >&2
  exit 1
}

mkdir -p "$INSTALL_PARENT"
STAGE="$(mktemp -d "$INSTALL_PARENT/.waytouch-stage.XXXXXX")"
BACKUP="$INSTALL_PARENT/.waytouch-backup.$$"

cleanup() {
  local status=$?
  if [[ "$ROLLBACK" -eq 1 ]]; then
    # Never remove the existing installation unless the staged replacement
    # was successfully moved into place. A copy/staging failure must be safe.
    if [[ "$NEW_INSTALL_ACTIVE" -eq 1 && -e "$INSTALL_DIR" ]]; then
      rm -rf -- "$INSTALL_DIR"
    fi
    if [[ -e "$BACKUP" ]]; then
      mv -- "$BACKUP" "$INSTALL_DIR"
    fi
  elif [[ -e "$BACKUP" ]]; then
    rm -rf -- "$BACKUP"
  fi
  [[ -z "$STAGE" || ! -e "$STAGE" ]] || rm -rf -- "$STAGE"
  return "$status"
}
trap cleanup EXIT

echo "[1/4] Staging WayTouch under $INSTALL_DIR"
cp -a "$ROOT/." "$STAGE/"

# Profiles may contain user-edited controls and device paths. Preserve them
# across upgrades instead of silently replacing them with repository defaults.
if [[ -d "$INSTALL_DIR/profiles" ]]; then
  rm -rf -- "$STAGE/profiles"
  cp -a "$INSTALL_DIR/profiles" "$STAGE/profiles"
fi

if [[ -e "$INSTALL_DIR" ]]; then
  mv -- "$INSTALL_DIR" "$BACKUP"
fi
mv -- "$STAGE" "$INSTALL_DIR"
STAGE=""
NEW_INSTALL_ACTIVE=1

echo "[2/4] Creating an isolated GUI Python environment"
python3 -m venv "$INSTALL_DIR/.venv"
"$INSTALL_DIR/.venv/bin/python" -m pip install --disable-pip-version-check --no-cache-dir \
  -r "$INSTALL_DIR/requirements-dev.txt"

echo "[3/4] Installing the desktop application entry"
APPLICATIONS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
mkdir -p "$APPLICATIONS" "$ICONS"
install -m 0644 "$INSTALL_DIR/assets/waytouch.svg" "$ICONS/waytouch.svg"
cat > "$APPLICATIONS/waytouch.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=WayTouch
GenericName=Waydroid Input Controller
Comment=Configure keyboard, touch and mouse look for Waydroid
Exec=$INSTALL_DIR/scripts/waytouch-gui
Icon=waytouch
Terminal=false
StartupNotify=true
Categories=Utility;
Keywords=Waydroid;Mouse;Controller;Input;Touch;
EOF
chmod 0644 "$APPLICATIONS/waytouch.desktop"
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPLICATIONS" || true
fi

echo "[4/4] Checking the Android editor installation"
if [[ "$INSTALL_ANDROID" -eq 1 ]] && command -v adb >/dev/null 2>&1 && adb get-state >/dev/null 2>&1; then
  if "$INSTALL_DIR/scripts/install-android-editor.sh"; then
    echo "Android editor installed on the connected device."
  else
    echo "WARNING: Linux installation succeeded, but Android editor installation failed." >&2
    echo "After connecting Waydroid, run: $INSTALL_DIR/scripts/install-android-editor.sh" >&2
  fi
else
  echo "Android editor APK is included. Connect Waydroid and run:"
  echo "  $INSTALL_DIR/scripts/install-android-editor.sh"
fi

ROLLBACK=0
echo
echo "WayTouch installed successfully."
echo "Launch it from the desktop application menu or run:"
echo "  $INSTALL_DIR/scripts/waytouch-gui"
echo
echo "Start Waydroid, then start the Android service with:"
echo "  $INSTALL_DIR/scripts/start-server.sh"
