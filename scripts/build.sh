#!/usr/bin/env bash
set -euo pipefail

# Surface the failing command and line as a GitHub Actions annotation so a
# red check explains itself on the PR page instead of only in the raw log.
trap 'echo "::error::scripts/build.sh failed at line $LINENO running: $BASH_COMMAND" >&2' ERR

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=build-versions.sh
source "$ROOT/scripts/build-versions.sh"

if [[ -x "$ROOT/.tools/kotlin-$WAYTOUCH_KOTLIN_VERSION/bin/kotlinc" ]]; then
  PATH="$ROOT/.tools/kotlin-$WAYTOUCH_KOTLIN_VERSION/bin:$PATH"
  export PATH
elif [[ -n "${KOTLIN_HOME:-}" && -x "$KOTLIN_HOME/bin/kotlinc" ]]; then
  PATH="$KOTLIN_HOME/bin:$PATH"
  export PATH
fi
KOTLINC="${KOTLINC:-kotlinc}"
PYTHON_BIN="${PYTHON:-}"
if [[ -z "$PYTHON_BIN" && -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT/.venv/bin/python"
elif [[ -z "$PYTHON_BIN" ]]; then
  PYTHON_BIN="python3"
fi

ANDROID_HOME="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/android/SDK}}"
export ANDROID_HOME
ANDROID_JAR="$ANDROID_HOME/platforms/android-$WAYTOUCH_ANDROID_PLATFORM/android.jar"
R8_VERSION="$WAYTOUCH_R8_VERSION"
R8_JAR="${XDG_CACHE_HOME:-$HOME/.cache}/waytouch/tools/r8-$R8_VERSION.jar"
RUST_MANIFEST="$ROOT/rust-host/Cargo.toml"
ANDROID_BUILD="$ROOT/android-server/build"

for tool in cargo "$KOTLINC" "$PYTHON_BIN" java curl sha256sum; do
  command -v "$tool" >/dev/null || { echo "Missing tool: $tool" >&2; exit 1; }
done
[[ -f "$ANDROID_JAR" ]] || { echo "Missing Android API jar: $ANDROID_JAR" >&2; exit 1; }
if [[ -s "$R8_JAR" ]] && ! printf '%s  %s\n' "$WAYTOUCH_R8_SHA256" "$R8_JAR" | sha256sum --check --status; then
  echo "Cached D8/R8 jar failed SHA-256 verification; removing it." >&2
  rm -f "$R8_JAR"
fi
if [[ ! -s "$R8_JAR" ]]; then
  echo "Downloading D8/R8 $R8_VERSION (required for Kotlin 2.4 metadata)"
  mkdir -p "$(dirname "$R8_JAR")"
  temporary="$R8_JAR.tmp.$$"
  trap 'rm -f "$temporary"' EXIT
  curl --fail --location --retry 2 \
    "https://storage.googleapis.com/r8-releases/raw/$R8_VERSION/r8lib.jar" \
    --output "$temporary"
  # The jar runs inside every build; verify it against the pinned digest
  # exactly like install-kotlin.sh does for the compiler.
  printf '%s  %s\n' "$WAYTOUCH_R8_SHA256" "$temporary" | sha256sum --check
  mv "$temporary" "$R8_JAR"
  trap - EXIT
fi
D8_VERSION="$(java -cp "$R8_JAR" com.android.tools.r8.D8 --version 2>&1)"
grep -F "$R8_VERSION" <<<"$D8_VERSION" >/dev/null || {
  echo "Unexpected D8 version. Expected $R8_VERSION, got: $D8_VERSION" >&2
  exit 1
}

echo "[1/7] Checking Rust formatting"
cargo fmt --manifest-path "$RUST_MANIFEST" -- --check

echo "[2/7] Running Rust protocol/state-machine tests"
cargo test --locked --manifest-path "$RUST_MANIFEST"
echo "[2/7] Running strict Rust lint checks"
cargo clippy --locked --manifest-path "$RUST_MANIFEST" --all-targets -- -D warnings

echo "[3/7] Building optimized Rust host"
cargo build --locked --release --manifest-path "$RUST_MANIFEST"

echo "[4/7] Compiling Kotlin Android server"
mkdir -p "$ANDROID_BUILD"
"$KOTLINC" "$ROOT"/android-server/src/main/kotlin/com/waytouch/*.kt \
  -classpath "$ANDROID_JAR" -include-runtime \
  -d "$ANDROID_BUILD/waytouch-server.jar"

echo "[5/7] Converting Android server JAR to DEX"
rm -rf "$ANDROID_BUILD/dex"
mkdir -p "$ANDROID_BUILD/dex"
java -cp "$R8_JAR" com.android.tools.r8.D8 --min-api 28 --lib "$ANDROID_JAR" \
  --output "$ANDROID_BUILD/dex" \
  "$ANDROID_BUILD/waytouch-server.jar" \
  >"$ANDROID_BUILD/d8.log" 2>&1

echo "[6/7] Checking Qt 6 / Material interface"
"$PYTHON_BIN" -c 'import PySide6; print(PySide6.__version__)'
compile_files=(
  "$ROOT/gui/waytouch.py"
  "$ROOT/gui/waytouch_model.py"
  "$ROOT/gui/release_manager.py"
  "$ROOT/scripts/version_sync.py"
  "$ROOT/scripts/check-version-sync.py"
  "$ROOT/scripts/generate-release-manifest.py"
  "$ROOT/scripts/latency-report.py"
)
# Optional test suites are kept locally but are not part of the repository;
# compile/run them only when present so a clean checkout still builds.
for optional in "$ROOT"/gui/test_*.py "$ROOT"/scripts/test-*.py; do
  if [[ -f "$optional" ]]; then
    compile_files+=("$optional")
  fi
done
"$PYTHON_BIN" -m py_compile "${compile_files[@]}"
"$PYTHON_BIN" "$ROOT/scripts/check-version-sync.py" --host "$ROOT/rust-host/target/release/waytouch-host"

run_optional_test() {
  local script="$1"
  shift
  if [[ ! -f "$script" ]]; then
    echo "  [skip] ${script#"$ROOT"/} (test suite not in this checkout)"
    return 0
  fi
  "$@"
}

run_optional_test "$ROOT/gui/test_release_manager.py" "$PYTHON_BIN" "$ROOT/gui/test_release_manager.py"
run_optional_test "$ROOT/scripts/test-release-workflow.py" "$PYTHON_BIN" "$ROOT/scripts/test-release-workflow.py"
run_optional_test "$ROOT/scripts/test-android-bootstrap.py" "$PYTHON_BIN" "$ROOT/scripts/test-android-bootstrap.py"
run_optional_test "$ROOT/scripts/test-overlay-contracts.py" "$PYTHON_BIN" "$ROOT/scripts/test-overlay-contracts.py"

# Compile the Persian translation catalog. The .qm is required by the i18n
# regression check below and by scripts/build-appimage.sh, and is a build
# artifact (gitignored) like the Rust and DEX outputs.
LRELEASE="$(dirname "$(command -v "$PYTHON_BIN")")/pyside6-lrelease"
if [[ ! -x "$LRELEASE" ]]; then
  for candidate in "$HOME"/.local/bin/pyside6-lrelease /usr/local/bin/pyside6-lrelease /usr/bin/pyside6-lrelease; do
    if [[ -x "$candidate" ]]; then
      LRELEASE="$candidate"
      break
    fi
  done
fi
[[ -x "$LRELEASE" ]] || { echo "Missing tool: pyside6-lrelease (expected next to $PYTHON_BIN or inside the PySide6 package)" >&2; exit 1; }
"$LRELEASE" "$ROOT/gui/i18n/waytouch_fa.ts" -qm "$ROOT/gui/i18n/waytouch_fa.qm"

run_offscreen_test() {
  local script="$1"
  local language="${2:-}"
  if [[ ! -f "$script" ]]; then
    echo "  [skip] ${script#"$ROOT"/} (test suite not in this checkout)"
    return 0
  fi
  if [[ -n "$language" ]]; then
    QT_QPA_PLATFORM=offscreen WAYTOUCH_UI_LANG="$language" "$PYTHON_BIN" "$script"
  else
    QT_QPA_PLATFORM=offscreen "$PYTHON_BIN" "$script"
  fi
}

run_offscreen_test "$ROOT/gui/test_qml.py"
run_offscreen_test "$ROOT/gui/test_backend_conflict.py"
run_offscreen_test "$ROOT/gui/test_controller_state.py"
run_offscreen_test "$ROOT/gui/test_profile_shapes.py"
run_offscreen_test "$ROOT/gui/test_profile_model.py"
run_offscreen_test "$ROOT/gui/test_runtime_services.py"
run_offscreen_test "$ROOT/gui/test_i18n.py" fa
bash -n "$ROOT/scripts/start-server.sh" "$ROOT/scripts/waytouch-gui" "$ROOT/scripts/waytouch-python" "$ROOT/scripts/install-desktop.sh" "$ROOT/scripts/build-android-editor.sh" "$ROOT/scripts/install-android-editor.sh" "$ROOT/scripts/install-release.sh" "$ROOT/scripts/install-from-release.sh" "$ROOT/scripts/build-appimage.sh" "$ROOT/AppImage/AppRun" "$ROOT/scripts/release.sh" "$ROOT/scripts/install-kotlin.sh" "$ROOT/scripts/setup-dev.sh" "$ROOT/scripts/doctor.sh" "$ROOT/scripts/setup-input-permissions.sh" "$ROOT/scripts/validate-waydroid.sh"

echo "[7/7] Building the Android notification layout editor APK"
bash "$ROOT/scripts/build-android-editor.sh"
"$PYTHON_BIN" "$ROOT/scripts/check-version-sync.py" --host "$ROOT/rust-host/target/release/waytouch-host" --apk "$ROOT/android-editor/build/waytouch-editor.apk"

echo "Build and tests completed:"
ls -lh "$ROOT/rust-host/target/release/waytouch-host" \
  "$ANDROID_BUILD/dex/classes.dex" "$ROOT/android-editor/build/waytouch-editor.apk"
