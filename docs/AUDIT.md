# Phase 1 — Repository audit (baseline 2.1.1)

Audit date: 2026-12-23. Repository: `https://github.com/IcyPerson/WayTouch`, `main` at `23b06d1`.

## Structure at baseline

| Area | Files | Notes |
|---|---|---|
| Rust host | `rust-host/src/*.rs` (main, input, mapping, mouse, android_mouse, cursor, uinput, protocol, auth, control_lock) | 19k lines total repo; 114 unit tests, formatting + strict Clippy in CI |
| Android service | `android-server/src/main/kotlin/com/waytouch/*.kt` | WTCH v2 touch stream, WTM3 mouse bridge, revisioned layout channel, cursor, IPC auth |
| Android editor | `android-editor/src/main/kotlin/...` | Notification controls, full-screen layout editor, cursor overlay, resource-based i18n (en/fa) |
| Desktop app | `gui/waytouch.py` + `gui/main.qml` + `gui/i18n/waytouch_fa.ts` | Single 1695-line scrolling QML page with 5 sections; Python backend with process supervision and profile save/validate |
| Profiles | `profiles/default.json` | Schema 1: `movement`, `mouse`, `buttons` (12), no devices |
| Docs / scripts | README(en/fa), CHANGELOG, roadmap, build/release/doctor scripts | Localized UI, AppImage/APK pipeline |

## Working features at baseline

- evdev capture, F1 mouse capture, F2 Aim lock, Ctrl+Alt+Esc emergency stop.
- Tap buttons (key/mouse → touch), WASD virtual joystick, mouse-look engine
  (touch drag and relative mouse with smoothing/deadzone/acceleration/edge
  recenter), custom Android cursor, native Android mouse bridge (WTM3).
- Revision-guarded layout sync between desktop, Rust host and Android editor.
- Desktop: device discovery, profile presets, mouse settings, diagnostics,
  Android service recovery, English/Persian i18n.
- Build verified in this workspace: Rust 1.99.1, Kotlin 2.4.21, JDK 21,
  Android API 37, build-tools 36, PySide6 6.12.0 (APK/DEX/AppImage pipeline).

## Gaps relative to the Game Controls brief

1. **Data model** — fixed `movement` + `buttons` only; no typed control list,
   no per-control id/size/activation/opacity/visibility, no repeat/swipe/zoom/
   macro, no control schemes.
2. **Profiles** — no profile manager (create/rename/duplicate/delete/import/
   export/backup/restore/reset), no Free Fire profile.
3. **Desktop UI** — one long scroll page with 5 sections; no sidebar, no
   dashboard/game controls/profile screens; no Controls Editor at all (layout
   was edited in the Android overlay or through per-button number fields).
4. **Input engine** — no timed tick, no repeated tap, no swipe/zoom/macro, no
   global Game Controls master switch, no mouse-wheel interception.
5. **Editor** — no canvas, drag & drop, resize, multi-select, grid/snap,
   alignment guides, zoom/pan, undo/redo, binding capture or live preview.
6. **Tests** — no coverage for any of the above.

## Constraints kept

- WTCH v2, WTM3, IPC authentication and layout JSON must stay compatible.
- Existing 114 Rust tests, Python regression tests, i18n parity gate and
  AppImage/APK build pipeline must keep passing.
- Low-latency mouse path (MouseLookEngine, uinput, async outbound queue) must
  not be rewritten.
- No Electron/WebView/Chromium; stay native Qt Quick + Rust + Kotlin.
