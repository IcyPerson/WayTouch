#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
BUILD_DIR="${WAYTOUCH_APPIMAGE_BUILD_DIR:-$ROOT/build/appimage}"
APPDIR="$BUILD_DIR/AppDir"
PYSIDE_DIR="$BUILD_DIR/pyside"
SPEC="$BUILD_DIR/pysidedeploy.spec"
OUTPUT_DIR="${WAYTOUCH_OUTPUT_DIR:-$ROOT/dist}"
OUTPUT="$OUTPUT_DIR/WayTouch-x86_64.AppImage"
TOOL_CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/waytouch/appimage-tools"
APPIMAGETOOL="$TOOL_CACHE/appimagetool-1.9.1-x86_64.AppImage"
RUNTIME="$TOOL_CACHE/runtime-20251108-x86_64"

APPIMAGETOOL_SHA256="ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"
RUNTIME_SHA256="2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"
APPIMAGETOOL_URL="https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage"
RUNTIME_URL="https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64"

MANIFEST="$ROOT/android-editor/src/main/AndroidManifest.xml"

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
log() { printf '\n==> %s\n' "$*"; }

[[ "$(uname -s)" == Linux ]] || fail "AppImage packaging requires Linux."
[[ "$(uname -m)" == x86_64 ]] || fail "This AppImage target is Linux x86_64."
[[ -x "$PYTHON" ]] || fail "Python environment not found: $PYTHON (run make setup first)."
PATH="$(dirname -- "$PYTHON"):$PATH"
export PATH

for tool in curl sha256sum file patchelf; do
  command -v "$tool" >/dev/null 2>&1 || fail "Required AppImage build tool is missing: $tool"
done
# The AppImage is a lightweight GUI/bootstrapper. Rust Host, Android Server DEX
# and Android Editor APK are downloaded and verified at runtime by
# gui/release_manager.py from the official GitHub Release; they are not embedded.
for path in "$MANIFEST" "$ROOT/assets/waytouch.svg" "$ROOT/gui/main.qml" "$ROOT/gui/i18n/waytouch_fa.qm" "$ROOT/gui/release_manager.py" "$ROOT/scripts/waytouch-python"; do
  [[ -f "$path" ]] || fail "Required AppImage input is missing: $path (run make build first)."
done

"$PYTHON" -c 'import PySide6; print("PySide6", PySide6.__version__)' >/dev/null
DEPLOY="$("$PYTHON" -c 'import sysconfig, pathlib; print(pathlib.Path(sysconfig.get_path("scripts")) / "pyside6-deploy")')"
[[ -x "$DEPLOY" ]] || fail "pyside6-deploy is not installed in $PYTHON."

log "Validating synchronized product version and release metadata"
"$PYTHON" "$ROOT/scripts/check-version-sync.py" --host "$ROOT/rust-host/target/release/waytouch-host" --apk "$ROOT/android-editor/build/waytouch-editor.apk"

log "Installing pinned Qt for Python deployment tools"
"$PYTHON" -m pip install --disable-pip-version-check --no-cache-dir \
  "Nuitka==4.1.1" \
  "ordered-set==4.1.0" \
  "zstandard==0.25.0" \
  "patchelf==0.17.2.2"

mkdir -p "$TOOL_CACHE" "$BUILD_DIR" "$OUTPUT_DIR"
download_pinned() {
  local url="$1" destination="$2" expected="$3"
  if [[ -s "$destination" ]] && printf '%s  %s\n' "$expected" "$destination" | sha256sum --check --status; then
    return 0
  fi
  rm -f "$destination"
  local temporary="$destination.tmp.$$"
  trap 'rm -f "$temporary"' RETURN
  curl --fail --location --retry 3 --silent --show-error "$url" --output "$temporary"
  printf '%s  %s\n' "$expected" "$temporary" | sha256sum --check
  chmod 0755 "$temporary"
  mv "$temporary" "$destination"
  trap - RETURN
}

log "Fetching checksum-pinned AppImage tooling"
download_pinned "$APPIMAGETOOL_URL" "$APPIMAGETOOL" "$APPIMAGETOOL_SHA256"
download_pinned "$RUNTIME_URL" "$RUNTIME" "$RUNTIME_SHA256"

VERSION="$("$PYTHON" - "$MANIFEST" <<'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding="utf-8")
match = re.search(r'android:versionName="([0-9]+\.[0-9]+\.[0-9]+)"', text)
if not match:
    raise SystemExit("Cannot read Android versionName")
print(match.group(1))
PY
)"

log "Building the PySide6/Qt Quick standalone application"
rm -rf "$PYSIDE_DIR" "$APPDIR"
mkdir -p "$PYSIDE_DIR"
# Every QML file is scanned so page imports (Controls, Layouts, Dialogs) and
# component singletons are all deployed, not only main.qml.
QML_FILES="$(cd "$ROOT" && find gui -name '*.qml' -print | sort | paste -sd, -)"

cat > "$SPEC" <<SPEC
[app]
title = WayTouch
project_dir = $ROOT
input_file = $ROOT/gui/waytouch.py
exec_directory = $PYSIDE_DIR
icon = $ROOT/assets/waytouch.svg

[python]
python_path = $PYTHON
packages = Nuitka,ordered-set,zstandard,patchelf

[qt]
qml_files = $QML_FILES

[nuitka]
mode = standalone
extra_args = --quiet --noinclude-qt-translations
SPEC

(
  cd "$ROOT"
  "$DEPLOY" -c "$SPEC" --force --no-install --mode standalone --no-warn
)

mapfile -t DIST_DIRS < <(find "$PYSIDE_DIR" -mindepth 1 -maxdepth 2 -type d -name '*.dist' -print)
[[ "${#DIST_DIRS[@]}" -eq 1 ]] || fail "Expected one Nuitka standalone .dist directory under $PYSIDE_DIR; found ${#DIST_DIRS[@]}."
PYTHON_DIST="${DIST_DIRS[0]}"
mapfile -t BINARIES < <(find "$PYTHON_DIST" -maxdepth 1 -type f -name '*.bin' -perm -u+x -print)
[[ "${#BINARIES[@]}" -eq 1 ]] || fail "Expected one standalone .bin executable in $PYTHON_DIST; found ${#BINARIES[@]}."
MAIN_BINARY="${BINARIES[0]}"
if [[ "$(basename "$MAIN_BINARY")" != "waytouch.bin" ]]; then
  ln -sfn "$(basename "$MAIN_BINARY")" "$PYTHON_DIST/waytouch.bin"
fi

log "Assembling relocatable AppDir"
PROJECT="$APPDIR/usr/share/waytouch"
APP_LIB="$APPDIR/usr/lib/waytouch"
mkdir -p "$PROJECT" "$APP_LIB" \
  "$APPDIR/usr/share/applications" \
  "$APPDIR/usr/share/icons/hicolor/scalable/apps"

cp -a "$PYTHON_DIST" "$APP_LIB/waytouch.dist"
cp -a "$ROOT/gui" "$PROJECT/gui"
cp -a "$ROOT/profiles" "$PROJECT/profiles"
cp -a "$ROOT/scripts" "$PROJECT/scripts"
# Local-only test suites are hidden from the repository and never shipped.
rm -f "$PROJECT"/gui/test_*.py "$PROJECT"/scripts/test-*.py
cp -a "$ROOT/assets" "$PROJECT/assets"
chmod 0755 "$PROJECT/scripts/waytouch-python"
install -m 0644 "$ROOT/assets/waytouch.svg" "$APPDIR/waytouch.svg"
install -m 0644 "$ROOT/assets/waytouch.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/waytouch.svg"


install -m 0755 "$ROOT/AppImage/AppRun" "$APPDIR/AppRun"
install -m 0644 "$ROOT/AppImage/waytouch.desktop" "$APPDIR/waytouch.desktop"
install -m 0644 "$ROOT/AppImage/waytouch.desktop" "$APPDIR/usr/share/applications/waytouch.desktop"

log "Checking standalone Qt Quick startup before packing"
SMOKE_HOME="$BUILD_DIR/smoke-home"
mkdir -p "$SMOKE_HOME/config" "$SMOKE_HOME/state"
XDG_CONFIG_HOME="$SMOKE_HOME/config" \
XDG_STATE_HOME="$SMOKE_HOME/state" \
WAYTOUCH_ROOT="$PROJECT" \
WAYTOUCH_SMOKE_TEST=1 \
WAYTOUCH_NO_UPDATE=1 \
QT_QPA_PLATFORM=offscreen \
  "$APPDIR/AppRun" > "$BUILD_DIR/appimage-smoke.log" 2>&1 || {
    cat "$BUILD_DIR/appimage-smoke.log" >&2
    fail "Standalone Qt Quick application smoke test failed."
  }

log "Packing AppImage"
rm -f "$OUTPUT"
ARCH=x86_64 VERSION="$VERSION" APPIMAGETOOL_RUNTIME_FILE="$RUNTIME" \
  APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGETOOL" "$APPDIR" "$OUTPUT"
chmod 0755 "$OUTPUT"
file "$OUTPUT" | grep -q 'ELF 64-bit' || fail "Generated file is not an x86_64 AppImage."

log "Testing the packed AppImage in extract-and-run mode (offline, without Waydroid)"
SMOKE_HOME="$BUILD_DIR/smoke-runtime-home"
rm -rf "$SMOKE_HOME"
mkdir -p "$SMOKE_HOME/config" "$SMOKE_HOME/state" "$SMOKE_HOME/data"
APPIMAGE_EXTRACT_AND_RUN=1 \
XDG_CONFIG_HOME="$SMOKE_HOME/config" \
XDG_STATE_HOME="$SMOKE_HOME/state" \
XDG_DATA_HOME="$SMOKE_HOME/data" \
WAYTOUCH_SMOKE_TEST=1 \
WAYTOUCH_NO_UPDATE=1 \
QT_QPA_PLATFORM=offscreen \
  "$OUTPUT" > "$BUILD_DIR/appimage-runtime-smoke.log" 2>&1 || {
    cat "$BUILD_DIR/appimage-runtime-smoke.log" >&2
    fail "Packed AppImage smoke test failed."
  }

printf '\nAppImage created successfully:\n'
ls -lh "$OUTPUT"
sha256sum "$OUTPUT"
