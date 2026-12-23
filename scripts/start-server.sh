#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HELPER="$ROOT/scripts/waytouch-python"
RUNTIME_VERSION="development"
[[ -x "$HELPER" ]] || { echo "WayTouch runtime helper is missing: $HELPER" >&2; exit 1; }
DEX="$("$HELPER" resolve-dex --ensure)" || {
  echo "Could not resolve a verified Android server DEX from the active release runtime or development build." >&2
  exit 1
}
case "$DEX" in
  */waytouch/releases/*) RUNTIME_VERSION="$(basename "$(dirname "$DEX")")" ;;
esac
REMOTE_DEX="/data/local/tmp/waytouch-server.dex"
REMOTE_LOG="/data/local/tmp/waytouch.log"
REMOTE_LAYOUT="/data/local/tmp/waytouch-layout.json"
REMOTE_TOKEN_DIR="/data/local/tmp/waytouch-private"
REMOTE_TOKEN="$REMOTE_TOKEN_DIR/waytouch-ipc.token"
PROFILE_DIR="${WAYTOUCH_PROFILE_DIR:-$ROOT/profiles}"
PROFILE_FILE="$PROFILE_DIR/default.json"
LOCAL_LAYOUT="${WAYTOUCH_LOCAL_LAYOUT_FILE:-$ROOT/android-server/build/default-layout.json}"
STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
LOCAL_TOKEN="$STATE_HOME/waytouch/ipc-token"

[[ -f "$DEX" ]] || { echo "Android server DEX is missing: $DEX" >&2; exit 1; }
[[ -f "$PROFILE_FILE" ]] || { echo "Default profile is missing: $PROFILE_FILE" >&2; exit 1; }
[[ -x "$HELPER" ]] || { echo "WayTouch runtime helper is missing: $HELPER" >&2; exit 1; }
mkdir -p "$(dirname "$LOCAL_LAYOUT")"
command -v adb >/dev/null || { echo "adb is not installed" >&2; exit 1; }
command -v openssl >/dev/null || { echo "openssl is required to generate a session token" >&2; exit 1; }
echo "WayTouch runtime release: $RUNTIME_VERSION (DEX: $DEX)"
adb get-state >/dev/null 2>&1 || {
  echo "No ADB device. Start Waydroid, then run: waydroid adb connect" >&2
  exit 1
}

echo "[1/6] Creating a private per-start Android IPC token"
mkdir -p "$(dirname "$LOCAL_TOKEN")"
chmod 700 "$(dirname "$LOCAL_TOKEN")"
umask 077
openssl rand -hex 32 > "$LOCAL_TOKEN"
chmod 600 "$LOCAL_TOKEN"
adb shell "mkdir -p $REMOTE_TOKEN_DIR && chmod 700 $REMOTE_TOKEN_DIR"
adb push "$LOCAL_TOKEN" "$REMOTE_TOKEN" >/dev/null
adb shell chmod 600 "$REMOTE_TOKEN"

echo "[2/6] Stopping only an existing WayTouch app_process"
old_pids="$(adb shell 'ps -A -o PID,ARGS | grep "[a]pp_process /system/bin com.waytouch.WayTouchServer" | awk "{print $1}"' | tr -d '\r' || true)"
for pid in $old_pids; do
  if [[ "$pid" =~ ^[0-9]+$ ]]; then
    adb shell kill "$pid" 2>/dev/null || true
  fi
done

echo "[3/6] Installing authenticated Android DEX"
adb push "$DEX" "$REMOTE_DEX" >/dev/null

# Prepare the profile-derived default layout on every startup. If the existing
# Android file is corrupt, the server backs it up and the authenticated SEED
# request below restores this validated default without overwriting healthy edits.
"$HELPER" layout-envelope "$PROFILE_FILE" "$LOCAL_LAYOUT"
if ! adb shell "test -f $REMOTE_LAYOUT" >/dev/null 2>&1; then
  adb push "$LOCAL_LAYOUT" "$REMOTE_LAYOUT" >/dev/null
fi
adb shell "test -f $REMOTE_TOKEN" >/dev/null 2>&1 || {
  echo "Android IPC token was not installed." >&2
  exit 1
}

echo "[4/6] Configuring ADB forwarding"
adb forward tcp:27183 tcp:27183 >/dev/null
adb forward tcp:27184 tcp:27184 >/dev/null
adb forward tcp:27185 tcp:27185 >/dev/null
adb forward tcp:27186 tcp:27186 >/dev/null

echo "[5/6] Starting authenticated WayTouch Android touch server (WTCH v2 + layout channel)"
adb shell "echo -n '' > $REMOTE_LOG"
adb shell "CLASSPATH=$REMOTE_DEX nohup app_process /system/bin com.waytouch.WayTouchServer >$REMOTE_LOG 2>&1 </dev/null &"

# Do not trust a stale log or a fixed one-second sleep: wait for this process
# to publish the READY marker, and fail with its actual log if it does not.
ready=0
server_log=""
for _ in {1..20}; do
  server_log="$(adb shell cat "$REMOTE_LOG" 2>/dev/null || true)"
  if grep -q 'WTCH_READY version=2' <<<"$server_log"; then
    ready=1
    break
  fi
  sleep 0.25
done

printf '%s\n' "$server_log"
if [[ "$ready" -ne 1 ]]; then
  echo "WayTouch v2 did not become ready within 5 seconds." >&2
  echo "Inspect Android server log: adb shell cat $REMOTE_LOG" >&2
  exit 1
fi
if ! grep -q "WTCH_LAYOUT_READY port=27184" <<<"$server_log"; then
  for _ in {1..20}; do
    server_log="$(adb shell cat "$REMOTE_LOG" 2>/dev/null || true)"
    grep -q "WTCH_LAYOUT_READY port=27184" <<<"$server_log" && break
    sleep 0.1
  done
fi
if ! grep -q "WTCH_LAYOUT_READY port=27184" <<<"$server_log"; then
  echo "WayTouch touch server started but the layout editor channel did not become ready." >&2
  exit 1
fi
if ! grep -q "WTCH_MOUSE_READY port=27186" <<<"$server_log"; then
  for _ in {1..20}; do
    server_log="$(adb shell cat "$REMOTE_LOG" 2>/dev/null || true)"
    grep -q "WTCH_MOUSE_READY port=27186" <<<"$server_log" && break
    sleep 0.1
  done
fi
if ! grep -q "WTCH_MOUSE_READY port=27186" <<<"$server_log"; then
  echo "WayTouch touch server started but Android SOURCE_MOUSE channel 27186 did not become ready." >&2
  exit 1
fi

# Install or upgrade the APK belonging to the active release only when the
# installed version differs. Signature conflicts never uninstall user data.
if [[ -x "$ROOT/scripts/install-android-editor.sh" ]]; then
  bash "$ROOT/scripts/install-android-editor.sh" --if-needed || {
    echo "WayTouch Editor APK could not be installed or upgraded safely." >&2
    exit 1
  }
fi
# BootstrapActivity is exported but protected by android.permission.DUMP
# (available to adb shell). It forwards the token to the private EditorService,
# keeping UI and notification actions on the app's own UID.
if ! adb shell pm path com.waytouch.editor >/dev/null 2>&1; then
  echo "WayTouch Editor APK is missing. Install it first: ./scripts/install-android-editor.sh" >&2
  exit 1
fi
if ! adb shell am start -n com.waytouch.editor/.BootstrapActivity \
    --es com.waytouch.editor.IPC_TOKEN "$(<"$LOCAL_TOKEN")" >/dev/null 2>&1; then
  echo "Cannot bootstrap the authenticated WayTouch EditorService. Reinstall the updated editor APK and retry." >&2
  exit 1
fi

cursor_ready=0
for _ in {1..20}; do
  if "$HELPER" probe-channel 127.0.0.1 27185 "$LOCAL_TOKEN" 2>/dev/null
  then
    cursor_ready=1
    break
  fi
  sleep 0.2
done
if [[ "$cursor_ready" -ne 1 ]]; then
  echo "Authenticated cursor service tcp:27185 did not become ready. Check EditorService startup and Android logcat." >&2
  exit 1
fi
echo "WTCH_CURSOR_READY port=27185 authenticated=true"

mouse_ready=0
for _ in {1..20}; do
  if "$HELPER" probe-channel 127.0.0.1 27186 "$LOCAL_TOKEN" 2>/dev/null
  then
    mouse_ready=1
    break
  fi
  sleep 0.2
done
if [[ "$mouse_ready" -ne 1 ]]; then
  echo "Authenticated SOURCE_MOUSE channel tcp:27186 did not acknowledge its health-check frame." >&2
  exit 1
fi
echo "WTCH_MOUSE_HEALTH_OK port=27186 ack=true"

# Upgrade old position-only Android layouts in place. The Android coordinates
# remain authoritative; binding metadata is joined by stable action name from
# the validated Linux profile. Never replace a custom/unmatched action silently.
"$HELPER" migrate-layout "$PROFILE_FILE" "$LOCAL_LAYOUT" "$LOCAL_TOKEN"

printf "%s\n" "$server_log"
echo "[6/6] Android IPC authenticated; local token stored at $LOCAL_TOKEN"
echo "WTCH_RUNTIME version=$RUNTIME_VERSION source=$DEX"
echo "WayTouch ready: authenticated WTCH v2 touch (27183), Layout (27184), Cursor (27185) and Mouse (27186)."
