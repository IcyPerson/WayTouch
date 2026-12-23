#!/usr/bin/env bash
# WayTouch 2.4.0 real-device validation workflow (CachyOS + GNOME Wayland +
# Waydroid + Free Fire). Runs on the target machine, never in CI.
#
# It verifies the merged control+cursor overlay window: flags, window-level
# alpha <= Android's untrusted-touch limit, absence of "Untrusted touch due to
# occlusion" while synthetic taps/swipes cross the overlay, and that the game
# stays in the foreground. Manual gameplay checks remain manual by nature;
# they are listed with explicit PASS/FAIL/NOT TESTED lines in the summary.
set -uo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
GAME="com.dts.freefireth"
WAIT_SECONDS=45
OUT="$ROOT/validation-2.4.0-$(date +%Y%m%d-%H%M%S)"
LAUNCH_GAME=1
RUN_PIPELINE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --game) GAME="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --wait) WAIT_SECONDS="$2"; shift 2 ;;
    --no-launch) LAUNCH_GAME=0; shift ;;
    --run-pipeline) RUN_PIPELINE=1; shift ;;
    -h|--help) echo "usage: $0 [--game PKG] [--out DIR] [--wait SEC] [--no-launch] [--run-pipeline]"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 64 ;;
  esac
done

mkdir -p "$OUT"
SUMMARY="$OUT/summary.txt"
: > "$SUMMARY"
FAILURES=0
record() { printf '%s\n' "$1" | tee -a "$SUMMARY" >/dev/null; }
pass() { record "PASS: $1"; printf '  [PASS] %s\n' "$1"; }
fail() { FAILURES=$((FAILURES + 1)); record "FAIL: $1"; printf '  [FAIL] %s\n' "$1"; }
manual() { record "MANUAL: $1"; printf '  [MANUAL] %s\n' "$1"; }
skip() { record "NOT TESTED: $1"; printf '  [NOT TESTED] %s\n' "$1"; }
header() { printf '\n== %s ==\n' "$1"; record "-- $1 --"; }

header "Environment"
{
  date -Is
  uname -a
  command -v waydroid && waydroid status 2>&1 || true
  command -v adb && adb devices -l 2>&1 || true
} | tee "$OUT/environment.txt" >/dev/null
cat "$OUT/environment.txt"

if ! command -v adb >/dev/null 2>&1; then
  skip "ADB is not installed; no device validation possible"
  exit 2
fi
STATE="$(adb get-state 2>/dev/null || true)"
if [[ "$STATE" != "device" ]]; then
  skip "No Waydroid ADB device (adb get-state='${STATE}')"
  echo "Start Waydroid and run: waydroid adb connect"
  exit 2
fi
ANDROID_RELEASE="$(adb shell getprop ro.build.version.release 2>/dev/null | tr -d '\r')"
ANDROID_SDK="$(adb shell getprop ro.build.version.sdk 2>/dev/null | tr -d '\r')"
record "INFO: Android release=${ANDROID_RELEASE:-unknown} sdk=${ANDROID_SDK:-unknown}"
pass "Waydroid ADB device connected"

header "Android service and token bootstrap"
if bash "$ROOT/scripts/start-server.sh" > "$OUT/server-start.log" 2>&1; then
  pass "scripts/start-server.sh completed"
else
  fail "scripts/start-server.sh failed (see $OUT/server-start.log)"
fi
if adb shell cat /data/local/tmp/waytouch.log 2>/dev/null | grep -q 'WTCH_READY version=2'; then
  pass "WTCH v2 service reports READY"
else
  fail "WTCH_READY marker missing from Android log"
fi
if adb shell pm path com.waytouch.editor >/dev/null 2>&1; then
  pass "Android editor package installed"
else
  fail "com.waytouch.editor is not installed (run scripts/install-android-editor.sh)"
fi

header "Overlay permission (SYSTEM_ALERT_WINDOW)"
APPOP="$(adb shell appops get com.waytouch.editor SYSTEM_ALERT_WINDOW 2>/dev/null | tr -d '\r' || true)"
record "INFO: appops SYSTEM_ALERT_WINDOW -> ${APPOP:-none}"
if grep -qiE 'allow' <<<"$APPOP"; then
  pass "Overlay permission granted"
else
  fail "Overlay permission missing. Grant it manually (e.g. via the editor launcher flow or: adb shell appops set com.waytouch.editor SYSTEM_ALERT_WINDOW allow) — do NOT disable global touch security."
fi

header "Foreground game"
if [[ "$LAUNCH_GAME" == 1 ]]; then
  adb shell monkey -p "$GAME" -c android.intent.category.LAUNCHER 1 > "$OUT/game-launch.log" 2>&1 || true
  sleep 4
fi
FOREGROUND="$(adb shell dumpsys activity activities 2>/dev/null | tr -d '\r' | grep -E 'mResumedActivity|topResumedActivity' | head -2)"
record "INFO: foreground activity -> ${FOREGROUND//$'\n'/ | }"
if grep -q "$GAME" <<<"$FOREGROUND"; then
  pass "Game $GAME is in the foreground"
else
  manual "Start $GAME manually; foreground is not $GAME"
fi

header "Overlay window (waiting up to ${WAIT_SECONDS}s for 'WayTouch Controls Overlay')"
echo "  Start the controller in WayTouch and enable Game Controls -> Show on-screen controls."
WINDOW_FILE="$OUT/windows.txt"
OVERLAY_FOUND=0
for ((i = 0; i < WAIT_SECONDS; i += 3)); do
  adb shell dumpsys window windows > "$WINDOW_FILE" 2>/dev/null || true
  if grep -q 'WayTouch Controls Overlay' "$WINDOW_FILE"; then
    OVERLAY_FOUND=1
    break
  fi
  sleep 3
done

if [[ "$OVERLAY_FOUND" != 1 ]]; then
  skip "Passive overlay window not observed within ${WAIT_SECONDS}s (controller not started or overlay hidden)"
else
  pass "Passive overlay window is attached"
  BLOCK="$(grep -n 'WayTouch Controls Overlay' "$WINDOW_FILE" | head -1 | cut -d: -f1)"
  BLOCK_END=$((BLOCK + 12))
  sed -n "${BLOCK},${BLOCK_END}p" "$WINDOW_FILE" > "$OUT/overlay-window.txt"
  cat "$OUT/overlay-window.txt"

  if sed -n "${BLOCK},${BLOCK_END}p" "$WINDOW_FILE" | grep -qi 'NOT_TOUCHABLE'; then
    pass "Overlay window carries FLAG_NOT_TOUCHABLE"
  else
    fail "FLAG_NOT_TOUCHABLE not found in overlay window dump"
  fi
  if sed -n "${BLOCK},${BLOCK_END}p" "$WINDOW_FILE" | grep -qi 'NOT_FOCUSABLE'; then
    pass "Overlay window carries FLAG_NOT_FOCUSABLE"
  else
    fail "FLAG_NOT_FOCUSABLE not found in overlay window dump"
  fi
  ALPHA_LINE="$(sed -n "${BLOCK},${BLOCK_END}p" "$WINDOW_FILE" | grep -oE 'alpha=[0-9.]+' | head -1 || true)"
  ALPHA_VALUE="${ALPHA_LINE#alpha=}"
  record "INFO: overlay window ${ALPHA_LINE:-alpha=not-reported}"
  if [[ -n "${ALPHA_VALUE}" ]] && awk -v a="$ALPHA_VALUE" 'BEGIN { exit !(a <= 0.8001) }'; then
    pass "Window LayoutParams.alpha=${ALPHA_VALUE} <= 0.80 (platform maximum obscuring opacity)"
  else
    fail "Overlay window alpha missing or above platform limit (${ALPHA_LINE:-none}); touches may be blocked"
  fi

  SIDE_WINDOWS="$(grep -c 'WayTouch Cursor' "$WINDOW_FILE" || true)"
  if [[ "$SIDE_WINDOWS" -eq 0 ]]; then
    pass "No second cursor overlay window (merged rendering surface)"
  else
    fail "Legacy cursor overlay window still present; combined obscuring opacity could exceed the limit"
  fi

  header "Touch pass-through probe (synthetic taps/swipes through the overlay)"
  adb logcat -c
  # Synthetic touches cross the overlay region; Android logs an occlusion warning
  # if the window stack blocks touches as untrusted.
  adb shell input tap 960 540 || true
  sleep 0.3
  adb shell input swipe 960 800 960 300 300 || true
  sleep 0.3
  adb shell input tap 400 800 || true
  sleep 1
  LOGCAT="$OUT/logcat-passthrough.txt"
  adb logcat -d > "$LOGCAT" 2>/dev/null || true
  if grep -qi 'Untrusted touch due to occlusion' "$LOGCAT"; then
    fail "Logcat reports 'Untrusted touch due to occlusion' while the overlay is shown"
  else
    pass "No 'Untrusted touch due to occlusion' entry during synthetic taps/swipes"
  fi
  AFTER="$(adb shell dumpsys activity activities 2>/dev/null | tr -d '\r' | grep -E 'mResumedActivity|topResumedActivity' | head -2)"
  if grep -q "$GAME" <<<"$AFTER"; then
    pass "Game remains foreground after touches crossed the overlay"
  else
    fail "Foreground activity changed after touches (overlay may have stolen focus/input)"
  fi
  manual "Physically play 60s with overlay visible: movement, tap, repeated tap, swipe, zoom, macro, F1/F2, emergency stop"
fi

header "Manual/assisted gameplay checklist (record outcome yourself)"
for item in \
  "start_stop_controller" "mouse_capture_F1" "aim_lock_F2" "mouse_look" "dpad" "tap" "repeated_tap" \
  "swipe" "zoom" "macro" "multi_touch" "profile_switching" "emergency_stop" "service_recovery" \
  "long_duration_session" "rotation" "resolution_change" "low_memory_recovery" "permission_revoked"; do
  manual "$item"
done

if [[ "$RUN_PIPELINE" == 1 ]]; then
  header "Input pipeline device test (exclusive input access)"
  python3 "$ROOT/scripts/test-input-pipeline.py" > "$OUT/test-input-pipeline.log" 2>&1 \
    && pass "scripts/test-input-pipeline.py passed" \
    || fail "scripts/test-input-pipeline.py failed (see test-input-pipeline.log)"
fi

header "Latency capture"
echo "  Host emits TOUCH_STATS every 5s with capture/mapping/queue/transport/total stages."
echo "  Save the WayTouch log, then run: python3 scripts/latency-report.py <host.log>"
skip "Physical end-to-end latency scenarios (idle/normal/flood/overlay on/off) require this device run"

record ""
record "RESULT: failures=$FAILURES"
echo
echo "Validation artifacts: $OUT"
echo "Summary: $SUMMARY"
[[ "$FAILURES" -eq 0 ]]
