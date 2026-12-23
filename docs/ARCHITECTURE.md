# WayTouch architecture (v2.4)

This document describes the system as of version 2.4.0, after the Game Controls
redesign (profile schema v2, generic control model, Controls Editor, profile
manager and the BlueStacks-style desktop workspace).

## 1. Components

```text
┌──────────────────────────── Linux host ────────────────────────────┐
│                                                                    │
│  Desktop UI (Qt Quick / QML)          Python backend (PySide6)     │
│  gui/main.qml, gui/pages/*,            gui/waytouch.py            │
│  gui/components/*                      gui/waytouch_model.py       │
│        │ properties/slots  ▲               │ QProcess / TCP        │
│        ▼                   │               ▼                       │
│  Rust host  rust-host/  ◄──────────  profile JSON files            │
│  evdev capture → control engine → WTCH v2 touch frames             │
│  mouse look engine → WTM3 mouse frames / uinput virtual mouse      │
│                                                                    │
└───────────────┬───────────────────────────────┬────────────────────┘
                │ ADB forward 27183..27186      │ IPC token (0600)
                ▼
┌──────────────────────────── Android (Waydroid) ────────────────────┐
│  android-server (Kotlin system service)                            │
│   27183 touch stream (WTCH v2)   27184 revisioned layout channel   │
│   27185 cursor overlay           27186 mouse bridge (WTM3)         │
│  android-editor (APK)                                              │
│   notification controls, full-screen layout editor, cursor overlay │
└────────────────────────────────────────────────────────────────────┘
```

The desktop UI never processes input directly. The QML layer renders
properties and calls slots on `WayTouchBackend`; the Python backend owns
profile files, validation calls to the Rust host, process supervision and IPC
probing. The Rust host owns all realtime input work (evdev → touches/mouse).

## 2. Profile schema v2

A profile is one JSON file per game. Schema 2 keeps every schema 1 field and
adds a typed control list:

| Field | Role |
|---|---|
| `schema_version` | `2`. Missing/1 loads and migrates transparently. |
| `profile_name`, `game` | Display metadata used by the profile manager. |
| `display` | Calibration resolution and rotation (`width`, `height`, `rotation`). |
| `devices` | Stable `/dev/input/by-id|by-path` links for keyboard, mouse, suppress. |
| `game_controls` | Master switches: `enabled`, `show_overlay`, `overlay_opacity`. |
| `mouse` | Pointer forwarding, custom cursor and the authoritative camera engine (`mouse.look`). |
| `controls` | Authoritative typed control definitions (schema 2). |
| `movement`, `buttons` | Legacy projections derived from `dpad` and `tap` controls. Kept for the Android layout channel and WTCH v2. |
| `schemes`, `active_scheme` | One profile can hold several control schemes; `controls` mirrors the active scheme. |

### 2.1 Control definition

```json
{
  "id": "crouch",
  "type": "tap",
  "label": "Crouch",
  "position": [0.85, 0.92],
  "size": [0.07, 0.07],
  "binding": { "source": "key", "code": 46 },
  "activation": "hold",
  "visible": true,
  "enabled": true,
  "opacity": 0.6,
  "config": { "touch_duration_ms": 60 }
}
```

* `id` — unique, trimmed, ≤ 40 characters. For `tap` controls the id is also
  the Android layout button name.
* `position` — normalised `[0..1, 0..1]` centre of the control. Resolution and
  rotation independent: the engine maps it onto the live Android display.
* `size` — normalised `[width, height]` (D-Pad diameter is stored in
  `config.radius`, which is relative to `min(display width, display height)`).
* `binding.source` — `key` (Linux evdev code ≤ 767) or `mouse` (272..287).
  `F1`, `F2`, `Ctrl`, `Alt`, `Esc` are reserved for global shortcuts.
* `activation` — `hold` (down on press / up on release), `toggle` (each press
  flips), `pulse` (fixed duration on press, release edge ignored).

### 2.2 Implemented control types

| Type | Engine behaviour | Options (`config`) |
|---|---|---|
| `tap` | One virtual finger at the control position. | `touch_duration_ms` (10–2000, pulse only) |
| `repeat_tap` | Timed pulses without overlapping pointers; hold or toggle; stops and releases on key-up/device-loss. | `interval_ms`, `max_rate_hz` (hard cap), `pulse_ms` |
| `dpad` | Eight-direction virtual joystick sharing one pointer; diagonal normalisation. | `keys{up,left,down,right}`, `radius`, `diagonal_normalize` |
| `aim` | Mirror/editor view of the existing camera engine (`mouse.look`): touch drag, relative mouse, F2 aim lock, smoothing, acceleration, edge recenter. | Edited through `mouse.look` |
| `swipe` | Animated pointer from `start` to `end`; one-shot or continuous loop; hold/toggle/pulse. | `start`, `end`, `duration_ms`, `continuous` |
| `zoom` | Two-finger pinch around `center`; key binding and/or physical wheel notches. | `center`, `axis`, `direction`, `half_gap`, `spread`, `duration_ms`, `wheel` |
| `macro`, `multi_action` | Sequential timed touch steps with delays (max 16 steps / 60 s). | `steps[{position,duration_ms,delay_ms}]` |

Reserved types (`free_look`, `moba_dpad`, `moba_skill`, `tilt`,
`gamepad_button`) parse correctly but fail validation with a clear message so
a future profile cannot be silently mis-executed.

### 2.3 Migration

`Profile::load` (Rust) and `_ensure_profile_defaults` (Python) perform the same
migration in memory:

1. Missing/empty `controls` → derive a `dpad` from `movement`, a `tap` per
   button and an `aim` control from `mouse.look`.
2. `mouse.look` is mirrored into the `aim` control (region centre/size from
   `touch_bounds`, binding from `hold_button`, activation from
   `activation_mode`). Disabling look removes the aim control.
3. `controls` are projected back onto `movement` and `buttons` so unchanged
   Android code and older tooling keep working.
4. Python also creates a single `Default` scheme when `schemes` is absent.

Saved files are written as schema 2; the previous file is copied to `.bak` on
the first save by the desktop backend.

### 2.4 Android layout synchronisation

The layout channel (port 27184) still exchanges the schema 1 shape
`{ "movement": {...}, "buttons": [...] }` — **the wire format is unchanged**.
Rust `TouchMapper::apply_layout` translates an Android edit into the control
model (D-Pad keys/position/radius, tap controls added/removed/rebound) and
re-validates the complete control list before committing atomically. When the
Android editor adds a button whose name collides with the camera control id,
the camera control is renamed (`<id>_camera`) because tap ids are wire names.
Android editor changes are therefore visible in the desktop Controls Editor and
vice versa for `tap` and `dpad`. Control types that exist only in schema 2
(`repeat_tap`, `swipe`, `zoom`, `macro`) are edited on the desktop and are not
shown by the Android editor.

## 3. Rust input engine

`TouchMapper` (rust-host/src/mapping.rs) keeps one ordered Android pointer set
(max 10) shared by every source: D-Pad, tap/repeat/swipe/zoom/macro controls
and the camera finger. Every transition goes through `Frame::next_active`
before transmission, so an invalid multi-touch order can never be sent.

* **Tick clock (2.3 deadline scheduler)** — `input::run_selected` owns a
  monotonic `TickScheduler` (`interval = INPUT_TICK = 16 ms`). The blocking
  timeout is `min(next device scan, next tick deadline)` and the scheduler is
  also polled after *every* dequeued message, so a continuous keyboard/mouse
  flood can no longer starve timed controls (the 2.2 `recv_timeout`-only tick
  did). The delay is computed as `deadline - now`, never `now - deadline`, and
  after a tick the next deadline starts from `now`, collapsing missed ticks
  instead of replaying a burst. `waytouch-host bench` reports deadline misses
  and p50/p95/p99 timing error for flood scenarios.
* **Interval stability** — repeated taps advance their schedule from the
  planned grid and only resync to `now + interval` if the loop stalled by
  more than one pulse; tick jitter (±16 ms) never accumulates into drift.
* **Repeat safety** — each repeat control owns at most one pointer. A pulse is
  released before the next is started, `next_pulse` is computed from the
  current tick (no burst catch-up after a stall) and the effective interval is
  `max(interval_ms, ceil(1000 / max_rate_hz))`.
* **Device loss** — `release_device` releases every control activated from the
  removed device (including toggled taps and in-flight pinches) and the D-Pad
  keys, so no pointer can stay stuck.
* **Master switch** — `game_controls.enabled = false` makes all mapped touch
  controls inert; the mouse look engine continues to run.
* **Mouse wheel interception** — when an enabled `zoom` control has
  `config.wheel = true`, physical `REL_WHEEL`/`REL_HWHEEL` events are consumed
  by the zoom control instead of being forwarded to Android as native scroll.
* **Camera engine** — `MouseLookEngine` (rust-host/src/mouse.rs) is unchanged.
  It still owns touch-drag, relative-mouse, smoothing, deadzone, acceleration,
  edge recenter and the F2 Aim lock. The `aim` control only mirrors its
  configuration for editing.

Performance properties kept from the original implementation: one evdev
reader thread per device, priority queue with motion coalescing, an async
outbound worker with a bounded queue, no allocations per mouse motion beyond
the existing frame path, no polling in the mouse path.

### 3.1 In-game controls overlay (Android, 2.4: one merged window)

The desktop backend builds a presentation-only overlay snapshot from the
control model (`waytouch_model.overlay_payload`) and publishes it with the
authenticated `OVERLAY <revision> <json>` command (`docs/PROTOCOL.md` §4.1).
`LayoutConfigServer` validates, compare-and-swaps by monotonic revision and
persists atomically.

In the Android editor service a single `ControlOverlayView` now renders **both**
controls and the custom cursor. The former `CursorOverlayView` window was
removed in 2.4.0. Exactly one passive `TYPE_APPLICATION_OVERLAY` window exists
(`FLAG_NOT_TOUCHABLE | FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCH_MODAL |
FLAG_LAYOUT_IN_SCREEN | FLAG_LAYOUT_NO_LIMITS | FLAG_FULLSCREEN`,
`PixelFormat.TRANSLUCENT`), so Android's combined obscuring opacity for the UID
equals that window's `LayoutParams.alpha`:

* `maximumObscuringOpacity()` queries
  `InputManager.getMaximumObscuringOpacityForTouch()` on API 31+ (fallback 0.8,
  1.0 before API 31).
* `windowAlpha = min(maximum, max(controlOpacity if shown else 0, cursorActive ? 1 : 0))`
  and `controlElementAlpha = controlOpacity / windowAlpha` are applied inside
  the view, giving independent visual opacity without stacking windows.
* Opacity changes call `WindowManager.updateViewLayout(view, params)` after
  setting `params.alpha` — never `view.alpha` (the 2.3.0 bug).
* `refreshPassiveOverlayState()` is the single lifecycle coordinator: attach
  only with `Settings.canDrawOverlays()`, no full-screen editor open and a
  visible control overlay or cursor; detach on hide, editor open, permission
  revocation (re-checked every 1 s poll tick), service destroy, low-memory and
  cursor fade completion. Rotation/resolution changes are handled by
  normalised control coordinates and a full-screen view; cursor positions stay
  in display pixels from the Rust cursor module.
* Cursor movement invalidates only the dirty rectangle; controls redraw only on
  payload/presentation/size changes. The Rust input engine never waits on the
  overlay.

Detailed policy, defect analysis and the 14-case test matrix are in
`docs/OVERLAY_2.4.md`; device validation is `scripts/validate-waydroid.sh`.

### 3.2 Game detection and profile automation (2.3)

`waytouch_model.parse_foreground_package` extracts the real foreground package
from `adb shell dumpsys activity activities` (`mResumedActivity` /
`topResumedActivity`) and ignores launchers, SystemUI and WayTouch itself.
Profiles carry `game_package` (for example Free Fire:
`com.dts.freefireth`). With `auto_profile_detection` enabled the backend polls
every 4 s via an asynchronous `QProcess`. A match switches profiles only when
it is safe: an unknown package, unsaved edits or a failed load keep the
current profile; if the controller is running it is stopped first (releasing
all evdev grabs and pointers) and the switch happens in
`_controller_finished`, optionally resuming the controller afterwards.

## 4. Desktop application

`gui/main.qml` is the shell: persistent sidebar (8 sections), top toolbar
(status pills, F2 Aim banner, Start/Stop, Controls Editor), status bar and a
global toast queue. Pages live in `gui/pages/` and components in
`gui/components/` (`Theme` design tokens + icon glyph set, `Card`,
`SliderRow`, `ToggleRow`, `ChoiceRow`, `FieldRow`, `ActionButton` with
tooltip/focus/disabled states, `StatCard`, `SectionHeader`, `Toast`,
`ConfirmDialog`). Destructive actions (delete/reset) ask for confirmation.
Toolbar actions carry tooltips; hover/focus/disabled states are consistent.

| Section | Page | Wired to |
|---|---|---|
| Dashboard | `DashboardPage.qml` | controller/server state, quick actions, shortcuts, latency, log tail |
| Game Controls | `GameControlsPage.qml` | `game_controls.*`, schemes, profile switch, sensitivity (`mouse.look.*`) |
| Control Profiles | `ProfilesPage.qml` | create/use/rename/duplicate/delete/import/export/backup/restore/reset |
| Input Devices | `InputDevicesPage.qml` | device lists, scan, discover, virtual mouse test |
| Mouse Settings | `MouseSettingsPage.qml` | every `mouse.*` field, presets, camera region |
| Android / Waydroid | `ConnectionPage.qml` | bridge state, start/restart service, channel overview |
| Diagnostics | `DiagnosticsPage.qml` | summary, log, validate/build/test |
| General Settings | `GeneralSettingsPage.qml` | language info, storage paths, editor preferences (`ui.json`) |

### 4.1 Controls Editor

`gui/pages/ControlsEditor.qml` is loaded lazily by a `Loader`
(`active: window.editorActive`) and unloaded when closed; the backend also
stops its 5-second ADB/status polling timer while `editorOpen` is true.

* Canvas: proportional to `profile.display`, optional screen background from
  `adb exec-out screencap -p`: one-shot `captureAndroidScreen` or the
  non-blocking **Live screen** preview (`setScreenPreviewEnabled`) which polls
  with an asynchronous `QProcess` every 1.2 s while the editor is open (stale
  frames are dropped, a 2.5 s watchdog kills a hung `adb`, failures back off
  1.5× up to 5 s and reset on success, the input engine runs in a separate
  process and is never paused). Grid and centre guides.
* **Calibrate** opens `CalibrationDialog`: guided Free Fire workflow, current
  display/screen source, `Sync display from Android` (`DISPLAY` query on the
  layout channel), one-shot capture and live screen toggle.
* Toolbox (right): seven implemented tools; drag & drop via `DropArea`
  (normalised drop position, snapped) or click to add at the centre.
* Selection: click, Ctrl/Shift-click multi-select, rubber-free direct
  selection; primary selection shows a resize handle.
* Drag: moves every selected control; grid snap and alignment guides against
  other controls and the canvas centre; a drag transaction collapses into one
  undo step (`beginEdit`/`commitEdit`).
* Resize: updates `size`; for `dpad` it also updates `config.radius`.
* Keyboard: Delete/Backspace, Ctrl+D, arrow-key nudge, Ctrl+Z/Ctrl+Y, zoom
  keys, Escape.
* Binding capture: overlay captures Qt key events and maps them to Linux evdev
  codes (`evdevCodeForQtKey`); mouse buttons map to 272–276. Reserved keys and
  duplicates are rejected by the backend before any change is committed.
* Properties (left): common fields (id, label, enabled, visible, opacity,
  activation, binding), per-type editors for every `config` field, Aim tuning
  bound to `mouse.look`, duplicate/delete.
* Toolbar: Cancel (reverts via `discardChanges`), Save, Undo, Redo, Reset,
  zoom −/+/Fit, grid/snap/hints toggles, Capture screen, Live preview, profile
  picker.
* Live preview: a 40 ms timer animates preview dots for swipe/repeat gestures.

Undo/redo lives in the backend (snapshot stack, max 100 entries) so it is
covered by Python tests and survives QML re-evaluation.

## 5. Python backend API additions (`WayTouchBackend`)

* Profiles: `profiles`, `createProfile(name, template)`, `renameProfile`,
  `duplicateProfile`, `deleteProfile`, `importProfile`, `exportProfile`,
  `backupProfiles`, `backups`, `restoreBackup`, `resetProfile`,
  `discardChanges`.
* Controls: `addControl(type, x, y)`, `updateControl(id, patch)`,
  `deleteControl(id)`, `duplicateControl(id)`, `beginEdit`, `commitEdit`,
  `undo`, `redo`, `canUndo`, `canRedo`, `undoDepth`, `redoDepth`.
* Schemes: `schemes`, `activeScheme`, `setActiveScheme`, `addScheme`,
  `renameScheme`, `deleteScheme`.
* Game Controls: `gameControls`, `setGameControlsEnabled`,
  `setShowOverlay`, `setOverlayOpacity`.
* Editor: `setEditorOpen`, `captureAndroidScreen`, `screenCapturePath`,
  `screenCaptureStamp`, `evdevCodeForQtKey`, `keyNameForEvdev`.
* Settings: `uiSetting(key, default)`, `setUiSetting(key, value)` persisted in
  `$XDG_CONFIG_HOME/waytouch/ui.json`.
* Runtime services (2.3): `_build_overlay_payload`, `_queue_overlay_publish`,
  `_send_overlay_payload`, `setScreenPreviewEnabled`, `screenPreviewEnabled`,
  `setProfilePackage`, `profileGamePackage`, `detectForegroundPackage`,
  `setAutoProfileDetection`, `autoProfileDetection`.
* Runtime services (2.4): `syncDisplayFromAndroid` (reads `DISPLAY` from the
  layout channel for calibration), `shutdown()` (releases background
  QProcess/timers on exit), adaptive live-screen backoff (1.5× per failure,
  capped at 5 s, reset on success), and host latency stage telemetry parsed
  into `latencySummary`.

`gui/waytouch_model.py` holds the Qt-free schema helpers (migration, aim
mirroring, legacy projection, Android layout merge, control validation) so
they can be tested without a QML engine.

## 6. Compatibility and limitations

* WTCH v2 touch frames, WTM3 mouse frames, layout JSON and IPC authentication
  are unchanged.
* Schema 1 profiles load and run unchanged; the first save writes schema 2.
* Android editor editing covers `tap` + `dpad`; schema 2-only control types are
  edited on the desktop. The passive in-game overlay (2.3) does display every
  implemented control type with its key label.
* The overlay relies on `TYPE_APPLICATION_OVERLAY` + `SYSTEM_ALERT_WINDOW`
  (already required by the editor). 2.4.0 sets the single window's
  `LayoutParams.alpha` to `<= InputManager.getMaximumObscuringOpacityForTouch()`
  and merges the cursor into the same window; compile/contract-verified only —
  on-device Waydroid passthrough checks (`scripts/validate-waydroid.sh`) are
  Not Tested in this environment.
* End-to-end physical latency (evdev → MotionEvent/game) requires a device
  run; see `docs/LATENCY.md` and the Not Tested scenarios in the 2.4.0 report.
* Gamepad mapping, Free Look, MOBA D-Pad/Skill Pad and Tilt are reserved
  types without an engine implementation; the UI labels them as reserved.
* The Android side was compile-verified (DEX + APK built), not run on a
  physical Waydroid session in this workspace.

## 7. Release manager, AppImage bootstrapper and version synchronization

WayTouch separates the **desktop shell** from independently versioned **runtime
components**:

```text
WayTouch-x86_64.AppImage  (read-only mount: Qt Quick UI + bundled Python runtime)
        |
        | startup / manual check (worker thread)
        v
gui/release_manager.py  (Python standard library only)
        |  HTTPS GitHub Releases API (stable vX.Y.Z only)
        |  release-manifest.json + SHA256SUMS validation
        v
$XDG_DATA_HOME/waytouch/
  releases/<version>/  waytouch-host-linux-x86_64, waytouch-server.dex,
                       waytouch-editor[-debug].apk, release-manifest.json
  current  -> releases/<active>/   previous -> releases/<last verified>/
        |
        +--> GUI/backend executes the resolved Rust Host
        +--> scripts/start-server.sh deploys the resolved DEX via ADB
        +--> ADB install -r of the resolved APK when a device is connected
```

### 7.1 Release manifest contract

Every stable release publishes seven assets: `WayTouch-x86_64.AppImage`,
`waytouch-host-linux-x86_64`, `waytouch-server.dex`,
`waytouch-editor.apk` or `waytouch-editor-debug.apk`,
`release-manifest.json`, `SHA256SUMS` and `RELEASE-NOTES.md`.

`release-manifest.json` (schema version 1) records `product`, `version`, `tag`,
`commit`, `architecture: x86_64`, `platform: linux`, one component entry per
runtime artifact (`host`, `android_server`, `android_editor` with `version`,
`asset`, `sha256`, plus `package: com.waytouch.editor` and `signing_mode:
release|debug` for the editor), and `compatibility` (`profile_schema: 2`,
`protocol: WTCH-v2`, `mouse_protocol: WTM3`, `minimum_appimage_version`).
`release_manager.Manifest.from_dict()` validates schema, tag/version equality,
allowed component asset names, lowercase SHA-256 digests, package name,
signing-mode/asset-name consistency, protocol identifiers and the running
AppImage minimum version. `SHA256SUMS` must pin the manifest itself and every
component artifact; both must agree with the manifest hashes. `scripts/
generate-release-manifest.py` computes real digests from built artifacts and
never uses example values.

### 7.2 Runtime resolver and atomic activation

`gui/release_manager.py` implements the single runtime component resolver used
by the GUI, `scripts/start-server.sh`, `scripts/install-android-editor.sh` and
the AppImage's bundled `--release-manager` CLI:

- `resolve_component_path(name)` prefers the active verified release
  (`current`, then `previous`, then the newest verified directory), and only
  falls back to the development build (`rust-host/target/release/waytouch-host`,
  `android-server/build/dex/classes.dex`, `android-editor/build/waytouch-editor.apk`)
  when no release runtime is active and `--root` is a source checkout. A
  development Host with a version different from `Cargo.toml` is refused.
- `ReleaseManager.ensure_latest()` loads the cache, optionally queries GitHub,
  stages downloads in `releases/.staging-*`, verifies size + SHA-256 + binary
  format + host `--version`, then renames the staging directory into
  `releases/<version>`. `activate_release()` updates the `previous` symlink and
  atomically swaps the `current` symlink. Any failure leaves the active release
  untouched; `rollback()` re-activates `previous`.
- `verify_release_dir()` re-checks the manifest, component hashes, host
  executable bit/ELF architecture/`--version`, DEX magic and APK ZIP/DEX
  integrity for cached releases. Offline startup uses the last verified cache.
- Update configuration lives in `$XDG_CONFIG_HOME/waytouch/update.json` and
  `ui.json` (`auto_update_check`, default true). The GUI runs checks in a
  `QThread`, exposes version/source/status/host path and a manual retry in
  **General Settings → Application updates**. `WAYTOUCH_NO_UPDATE=1` and
  `WAYTOUCH_SMOKE_TEST=1` skip startup network checks.

### 7.3 Android server and editor

`scripts/start-server.sh` resolves the DEX through the helper, deploys it with
ADB, generates the per-session 256-bit IPC token (`0600`) and keeps the
existing WTCH v2 / Layout / Cursor / Mouse channels and `WTCH_READY` checks.
Layout envelope, channel probes and schema migration run through the bundled
release-manager CLI, so the AppImage does not require a system `python3`.
`scripts/install-android-editor.sh` delegates to the release manager, which
compares the installed `com.waytouch.editor` `versionName` with the release
manifest, runs `adb install -r` only when different, verifies the installed
version with `dumpsys package`, applies the existing overlay/notification
permissions and launch action, and defers installation when ADB is absent.
Signature conflicts (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`) are reported and the
existing app/data are never uninstalled. Debug-signed APKs are reported as
testing builds.

### 7.4 One centralized version resolver and release workflow

`scripts/version_sync.py` and `scripts/check-version-sync.py` are the single
version resolver: they compare `rust-host/Cargo.toml`, the `waytouch-host`
entry in the tracked `rust-host/Cargo.lock`, `AndroidManifest.xml`
(versionName/versionCode), `gui/release_manager.py`, and optionally the release
tag, generated manifest, `waytouch-host --version` and APK badging. `make
build`, `scripts/release.sh` and the release workflow all run it. The workflow
(`.github/workflows/release.yml`, the only release workflow) triggers on stable
`v*` tags and manual `workflow_dispatch` with an explicit existing stable tag,
builds/tests with pinned toolchains (`make setup`, `make doctor`, `make build`,
`make appimage`), generates the manifest and checksums, writes release notes,
and publishes all assets only after every check succeeds; `gh release upload
--clobber` is reserved for retrying an existing validated release.
