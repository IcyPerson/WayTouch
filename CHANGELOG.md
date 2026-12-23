# Changelog

All notable user-facing and reliability changes will be recorded here.

## Unreleased — Unified release manager, AppImage bootstrapper & automatic GitHub releases

### Release blockers fixed
- `scripts/release.sh` now bumps `__version__` in `gui/release_manager.py` together with the other version files, so `patch`/`minor`/`major` pass the version-sync check.
- A re-published release with the same version now replaces the cached components unless the cached manifest is byte-identical.
- The editor APK is reported up to date only when the installed `base.apk` has the same SHA-256; otherwise `adb install -r` runs and Android enforces the signing key.

### AppImage as a smart bootstrapper
- `WayTouch-x86_64.AppImage` is now a lightweight GUI/bootstrapper. The Rust Host, Android Server DEX and Android Editor APK are no longer embedded; the Qt runtime and Python runtime remain packaged inside the AppImage. `scripts/build-appimage.sh` no longer copies runtime payloads into `AppDir`.
- New stdlib-only `gui/release_manager.py` (used by the GUI off-thread, and exposed as `waytouch.bin --release-manager …` for bundled scripts): queries the official `IcyPerson/WayTouch` GitHub Releases API, accepts only published stable `vX.Y.Z` releases (rejects drafts/prereleases), validates repository/tag/asset URLs and sizes, downloads `release-manifest.json` + `SHA256SUMS`, verifies every component against the manifest and checksum file, resumes `.part` downloads, and verifies size, SHA-256, DEX magic, APK ZIP/DEX structure, ELF `x86_64` and `waytouch-host --version` before anything is executed.
- Runtime layout is `$XDG_DATA_HOME/waytouch/releases/<version>/` with atomic `current` and `previous` symlinks. Staging is private; a failed/checksum-mismatched/version-mismatched update never touches the active release. Offline startup uses the last verified cache; manual `Check for updates now`, automatic-check toggle (`ui.json`/`update.json`), `WAYTOUCH_NO_UPDATE=1`, `update --offline`, `rollback`, `status` and `verify-runtime` CLI commands are available. Profiles, UI settings and IPC state are preserved across upgrades.
- `gui/waytouch.py` no longer hardcodes `rust-host/target/release/waytouch-host`: a centralized runtime resolver prefers the active release Host, falls back to the local development build for source checkouts, validates host version/architecture, and updates the executed Host after activation. General Settings gained an **Application updates** card with runtime version, active host, status, automatic-check toggle and manual retry.

### Android synchronization and editor installation
- `scripts/start-server.sh` resolves the DEX through `scripts/waytouch-python resolve-dex --ensure`; it keeps per-session 256-bit IPC tokens (`0600`), ADB forwarding 27183–27186, WTCH v2 authentication and readiness checks, and reports `WTCH_RUNTIME version=…`. Layout envelope/probes/migration moved into the bundled release-manager CLI so no system Python is needed.
- `scripts/install-android-editor.sh` delegates to the release manager: checks `com.waytouch.editor` version via `dumpsys package`, runs `adb install -r` only when needed, verifies the installed version, preserves post-install permissions/launch actions, defers safely when ADB is unavailable, and treats `INSTALL_FAILED_UPDATE_INCOMPATIBLE` as a signature conflict without ever uninstalling user data. Debug-signed APKs are explicitly labelled testing builds (`testing_build: true`), never production.

### Version synchronization, locked Cargo.lock and release workflow
- New `scripts/version_sync.py` / `scripts/check-version-sync.py` (also in `make build`) enforce one product version across `Cargo.toml`, the tracked `Cargo.lock` `waytouch-host` entry, `AndroidManifest.xml`, `gui/release_manager.py`, release tags, manifest, `waytouch-host --version` and APK `versionName`/`versionCode`. The previous `Cargo.lock` 2.1.1 vs `Cargo.toml` 2.4.0 drift is fixed; `cargo test --locked`, `cargo clippy --locked` and `cargo build --locked --release` pass.
- `rust-host` now implements `--version` (`waytouch-host X.Y.Z`).
- New `scripts/generate-release-manifest.py` computes real hashes and writes `release-manifest.json` + `SHA256SUMS` (manifest, AppImage, Host, DEX, APK) with schema/repository/asset/version validation; supports release and debug signing modes.
- `.github/workflows/release.yml` (single workflow) runs on stable `v*` tags and `workflow_dispatch` with an explicit existing stable `tag` input; uses `contents: write`, concurrency without cancellation, pinned Rust/JDK 21/Kotlin/R8/Android SDK, `make setup`, `make doctor`, `make build`, signing, `make appimage`, manifest/checksum generation and publishes all seven assets only after every check passes; `gh release upload --clobber` only on an existing validated tag. CI keeps signing secrets out of PR workflows and uses the same locked checks.
- New tests: `gui/test_release_manager.py` (40 offline tests covering API parsing, stable selection, prerelease rejection, manifest/checksum failures, incomplete/interrupted downloads, atomic activation, rollback, cache, offline, missing assets, unsupported architecture, host version, ADB state/defer/signature conflict, profile preservation, dev mode) and `scripts/test-release-workflow.py` (workflow consistency and end-to-end manifest generation). Docs updated in English and Persian.

## 2.4.0 — Overlay reliability, latency instrumentation & calibration

### Overlay correctness (P0)
- Fixed the 2.3.0 touch-pass-through defect: the passive overlay previously capped `view.alpha` while leaving `LayoutParams.alpha` at 1.0, and the custom cursor was a second `TYPE_APPLICATION_OVERLAY` window at alpha 0.8 (combined obscuring opacity 1.0 in Android's untrusted-touch filter).
- Merged the controls overlay and the custom cursor into **one** full-screen passive overlay (`ControlOverlayView`); removed `CursorOverlayView` and its window. Combined obscuring opacity now equals the single window's `LayoutParams.alpha`.
- Window alpha is `min(InputManager.getMaximumObscuringOpacityForTouch(), max(controlOpacity, cursorActive ? 1 : 0))` (API 31+ public API; fallback 0.8, 1.0 below API 31). Controls keep their requested visual opacity through `controlElementAlpha = opacity / windowAlpha`. Opacity changes call `updateViewLayout` with the new `params.alpha` — never `view.alpha`.
- Fixed overlay hiding while the full-screen editor is open (refresh now happens after `overlayAttached = true` and on `hideEditor`). `refreshPassiveOverlayState()` is the single lifecycle coordinator for permission loss (re-checked every 1 s poll), low-memory detach/re-attach, cursor fade completion, service restart and display changes.
- Cursor movement invalidates only its dirty rectangle; controls redraw only on payload/presentation/size changes. No new allocations in the Rust mouse path.
- Added `scripts/validate-waydroid.sh` (device gate: window flags, `alpha=`, no legacy cursor window, logcat `Untrusted touch due to occlusion`, foreground check, manual checklist) and `scripts/test-overlay-contracts.py` (source invariants + opacity policy matrix).

### End-to-end latency instrumentation (P0)
- Host now reports per-stage latency every 5 s in `TOUCH_STATS`: `capture` (evdev timestamp → handler), `mapping` (handler → enqueue), `queue` (enqueue → worker write), `transport` (write → touch ACK), `total` (evdev → ACK), each with p50/p95/p99/max, plus existing drop/coalesce counters.
- Documented clock domains, ACK semantics (dispatch, not GPU present) and the nine required device scenarios in `docs/LATENCY.md`. Desktop parses the stage fields into the latency summary; `scripts/latency-report.py` summarises host logs per scenario (JSON/markdown).
- Note: these are instrumentation + unit/loopback checks; physical end-to-end numbers require the device run and are Not Tested here.

### Calibration, Free Fire workflow & live capture (P1)
- New **Calibrate** dialog in the Controls Editor: guided Free Fire steps, `Sync display from Android` (reads the layout channel's `DISPLAY` command and adopts width/height/rotation), one-shot capture, live screen toggle. Backend `syncDisplayFromAndroid()`.
- Live screen preview: adaptive 1.5× backoff on ADB/screencap failure (capped at 5 s, reset on success), configurable base interval 0.8–3.0 s, stale-frame dropping and watchdog retained.
- Game detection: verified manual override is preserved for the same foreground package; added tests for display sync, stage parsing, backoff and override.

### UI & runtime hygiene
- Clean `WayTouchBackend.shutdown()` (stops timers, kills/waits background adb processes) wired to `aboutToQuit` and `stopForQuit`; editor-closing no longer starts ADB polling when periodic probing is disabled.
- Persian catalog regenerated: 627 finished messages.
- Version 2.4.0 (Cargo, Cargo.lock, Android editor manifest versionCode 7).

### Compatibility
- WTCH v2, WTM3, IPC authentication, layout JSON and profile schema 2 unchanged. 141 Rust tests, all Python/QML/i18n/contract tests and the full build pass.

## 2.3.0 — BlueStacks 5 experience completion & advanced controls

### Input scheduling reliability (P0)
- Replaced the timeout-only tick with a monotonic deadline scheduler (`TickScheduler` in `rust-host/src/input.rs`): the control loop blocks until `min(next device scan, next tick deadline)` and also polls the tick after every dequeued message, so continuous keyboard or mouse traffic can no longer starve Repeated Tap, Swipe, Zoom, Macro or tap pulses.
- Deadlines are computed from `now` forward (no catch-up burst after a stall). Repeated taps advance on the scheduled grid, so ±16 ms tick jitter never drifts the interval.
- Added `waytouch-host bench [ms]`: deterministic 1 ms-clock benchmarks under keyboard, mouse-motion and simultaneous flood with deadline misses, p50/p95/p99 timing error, pointer high-water mark, disconnect recovery time and wall-clock throughput. Reports are also printed as `BENCH_JSON`.
- New tests: `TickScheduler` flood/starvation/burst tests, Repeated Tap under keyboard flood, Swipe+Zoom+Macro under simultaneous flood, device disconnect during timed actions, legacy schema 1 file migration and v2-only control preservation on Android layout edits (139 Rust tests total).

### In-game controls overlay (P0)
- New `OVERLAY <revision> <json>` / `OVERLAY_GET` commands on the authenticated layout channel (versioned, bounded, validated, compare-and-swap by monotonic revision, atomic 0600 persistence). Layout JSON and WTCH/WTM3 are unchanged.
- New Android `ControlOverlayView` draws key badges, labels, D-Pad ring/arrows, Aim region, activation and disabled state at normalised coordinates (resolution/rotation safe) as a full-screen `TYPE_APPLICATION_OVERLAY` window with `FLAG_NOT_TOUCHABLE | FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCH_MODAL | FLAG_LAYOUT_IN_SCREEN | FLAG_LAYOUT_NO_LIMITS | FLAG_FULLSCREEN`.
- Effective overlay opacity is capped at 0.8 on Android to stay below the Android 12+ untrusted-touch blocking threshold; the overlay hides while the full-screen editor is open, when hidden from the desktop, on permission loss or low memory. It is display-only and never touches the Rust input path.
- Desktop backend builds the overlay snapshot from the schema 2 control model and publishes it asynchronously (non-blocking) on profile load/save, Game Controls toggles, controller start/stop and Android layout merges.

### Desktop UI and design system (P1)
- Added design-system pieces: icon glyph set in `Theme`, `Toast` notifications, `ConfirmDialog` for destructive profile actions, `ActionButton` tooltips, focus rings and disabled styling.
- Controls Editor: non-blocking **Live screen** preview (asynchronous `adb screencap` every 1.2 s with stale-frame dropping and watchdog) alongside one-shot capture; tooltips on toolbar actions; LIVE badge.
- Controls Editor and overlay now honour `game_controls.show_overlay` / `overlay_opacity` with a real effect; footer warns when Game Controls are disabled.
- Persian catalog regenerated: 605 finished messages, no unfinished/obsolete entries.

### Game detection & profile automation (P1)
- Profiles can store `game_package` (Free Fire: `com.dts.freefireth`). Foreground detection parses `dumpsys activity activities` (`mResumedActivity` / `topResumedActivity`) and ignores launchers/SystemUI/WayTouch.
- Optional auto-selection (`auto_profile_detection`): polling every 4 s; unknown package, unsaved edits or a failed load keep the current profile; a running controller is stopped first (inputs released) and the switch happens after it exits, optionally resuming.
- Profiles page gained a Game detection card (package field, Detect now, auto-select toggle); Free Fire profile ships with its package.

### Compatibility
- WTCH v2, WTM3, IPC authentication, layout JSON and profile schema 2 are unchanged; 2.2 profiles load without migration steps. Version bumped to 2.3.0 (Cargo, Cargo.lock, Android editor manifest versionCode 6).

### Not implemented in 2.3.0
- Android editor still edits Tap + D-Pad only (schema 2-only types are desktop-edited; they are shown read-only in the passive overlay).
- Free Look, MOBA D-Pad, MOBA Skill Pad, Tilt and Gamepad mapping remain reserved schema types without engine implementations.
- Real-device Waydroid validation was not possible in the build environment; all device-dependent checks are listed as Not Tested in `docs/DEVELOPMENT_REPORT.fa.md`.

## 2.2.0 — Game Controls redesign (schema 2)

### Control model (profile schema v2)
- Added a typed `controls` array to profiles: unique id, type, normalised position/size, keyboard or mouse binding, activation mode (`hold`/`toggle`/`pulse`), visibility, enabled state, opacity and per-type `config`.
- Added an in-memory schema 1 → 2 migration in both the Rust host and the desktop backend; `movement` and `buttons` remain as derived projections so the Android layout channel and WTCH v2 radio stay unchanged.
- Added `game_controls` profile switches: `enabled` (master switch for mapped touches, camera keeps working), `show_overlay`, `overlay_opacity`.
- Added multiple control schemes per profile (`schemes`, `active_scheme`); the active scheme mirrors `controls`.

### Input engine
- New Rust control engine for `tap` (hold/toggle/pulse with configurable touch duration), `repeat_tap` (interval, hard maximum rate, pulse width, toggle/hold, no overlapping pointers), `dpad` (per-control keys/radius/diagonal normalisation), `swipe` (animated one-shot or continuous), `zoom` (two-finger pinch with configurable axis/direction/spread and optional mouse-wheel interception) and `macro`/`multi_action` (timed touch sequences).
- Added a timestamped idle tick (16 ms) so timed controls advance without input; it is a no-op when no timed control is active.
- Device loss, control rebinding, Android layout edits and the master switch release every pointer owned by the affected control.
- The Aim / Camera control mirrors the existing low-latency `mouse.look` engine (touch drag, relative mouse, F2 aim lock) without rewriting its hot path.
- Reserved control types (`free_look`, `moba_dpad`, `moba_skill`, `tilt`, `gamepad_button`) parse but fail validation with an explicit "not implemented" message.

### Desktop interface (BlueStacks-style workspace)
- Replaced the single scrolling page with a persistent sidebar, top toolbar (status pills, F2 Aim banner, Start/Stop, Controls Editor), status bar and eight pages: Dashboard, Game Controls, Control Profiles, Input Devices, Mouse Settings, Android / Waydroid, Diagnostics, General Settings.
- Added the full Controls Editor: proportional game canvas with live `adb screencap` background, toolbox drag & drop, click-to-add, select/multi-select, drag with grid snap and alignment guides, resize handle, duplicate/delete/rename, keyboard and mouse binding capture with evdev translation, grid/snap/hints toggles, zoom and pan, undo/redo (transaction-aware), live gesture preview, profile picker and per-type properties.
- Added a real profile manager: create from blank/default/Free Fire templates, rename, duplicate, delete, import, export, backup, restore and reset; profiles are Rust-validated before writing.
- Added persistent UI settings (`~/.config/waytouch/ui.json`) for editor preferences.
- The Controls Editor is lazy-loaded and unloaded when closed; background ADB status polling pauses while it is open.
- Localization catalog regenerated for the new interface: English source plus 566 finished Persian translations; RTL layout still follows the system locale.

### Profiles
- Added `profiles/free-fire.json` (Free Fire sample profile): WASD D-Pad, Space jump, R reload, C crouch, Shift sprint, F interact, 1/2 weapons, left mouse fire, right mouse camera aim.
- `profiles/default.json` upgraded to schema 2 (same layout, typed controls).

### Tests and build
- Rust: 131 tests (new coverage for migration, v2 projection, tap pulse/toggle, repeat timing and rate cap, swipe, zoom pinch and wheel, macro, disabled controls, device loss, master switch).
- Desktop: new `gui/test_profile_model.py` end-to-end checks against the real Rust validator (migration, control CRUD/validation, aim mirroring, undo/redo, schemes, profile manager, backup/restore, layout merge); `test_qml.py` now verifies the 8-section shell and lazy editor lifecycle; `test_backend_conflict.py` updated for the schema 2 model.
- Version bumped to 2.2.0 (Rust host, Cargo.lock, Android editor manifest versionCode 5).
- WTCH v2, WTM3, IPC authentication and layout JSON wire formats are unchanged.

## Unreleased

### Installation and permissions
- Replaced the hardware-specific default profile with a portable template: no hardcoded device paths, a neutral fallback display size (calibrated from the Android display at every start) and device discovery on first use.
- Added the one-command input permission setup (`scripts/setup-input-permissions.sh`): installs the shipped udev rule (`packaging/udev/99-waytouch-input.rules`), adds the user to the `input` group and reloads udev. Documented the required `input` group and `/dev/uinput` access in both READMEs.
- Added `scripts/doctor.sh --runtime` (`make doctor-runtime`): checks input group membership, `/dev/uinput` presence and writability, event node permissions, Waydroid, ADB connectivity, `python3` and `openssl`.
- Turned bare `Permission denied` / missing `/dev/uinput` errors into actionable messages pointing at the setup script and doctor.
- `/dev/uinput` wait logic no longer assumes one distribution's udev policy; a node without group access now warns instead of aborting startup.
- The release workflow now publishes the `waytouch-linux-x86_64.tar.gz` installer bundle that `scripts/install-from-release.sh` expects, alongside the AppImage, per-artifact binaries, APK, checksums and release notes.
- Fixed a quoting bug in `scripts/release.sh` that mangled the planned-release summary output.
- The Makefile and both READMEs invoke the four scripts touched by this PR (`doctor.sh`, `build.sh`, `release.sh`, `setup-input-permissions.sh`) through `bash`, so a fresh clone works regardless of the scripts' executable bit (files written through the GitHub contents API always land as mode 644).

### Profile format
- Profiles now carry a `schema_version` field. Unknown fields from newer WayTouch versions are tolerated instead of rejecting the whole file, and a newer `schema_version` fails with a clear update instruction.
- Input codes accept canonical evdev names (`KEY_SPACE`, `BTN_LEFT`, `KEY_LEFTSHIFT`) in addition to raw event codes for movement keys, action buttons and Android layout snapshots. Saved files keep the numeric wire representation.

### Versioning
- Unified the product version: `rust-host/Cargo.toml` now matches the Android `versionName` (2.1.1), `scripts/doctor.sh` fails CI on drift, and `scripts/release.sh` bumps the Android manifest, `Cargo.toml` and `Cargo.lock` together.

### Android experience
- Reworked the Android launcher into a dark, responsive dashboard with consistent status surfaces and localized dashboard text.
- Added authenticated health visibility for layout, cursor and mouse endpoints without probing the exclusive touch stream.
- Added explicit notification-settings recovery and disabled service startup when persistent notifications are unavailable.
- Added a user-triggered diagnostic report. It deliberately omits the IPC token and game-control profile contents.
- Removed the hard-coded Android version fallback; the dashboard now reports the installed package version or Unknown.

### Desktop session UX
- F2 now toggles camera Aim lock only while F1 mouse capture is active; F1 still exclusively controls host/Android mouse ownership.
- Mouse-button-to-touch mappings remain enabled during capture; F3 is no longer intercepted as a WayTouch hotkey.
- Add an amber Aim-locked command-bar banner with explicit F2 unlock guidance.
- Parse controller state lines incrementally so split reads and rapid F1/F2 changes preserve event order.

### Input reliability
- Preserve offline mouse-button press/release frames in order across reconnects; only motion and scroll snapshots are discarded while offline.
- Retry a transition whose delivery ACK fails after reconnecting from the last acknowledged button state.
- Bound the offline transition queue; on overflow restore the latest held-button snapshot and emit an explicit diagnostic.
- Verify a cached R8/D8 jar against its pinned SHA-256 on every build, not only when downloading.
- Cache Android input-device ids between bounded refreshes instead of scanning device ids for every injected pointer event.
- Clear reused horizontal and vertical scroll axes on non-scroll mouse events.
- Reuse the mouse ACK magic bytes rather than allocating a new array for every frame.
- Send an acknowledged mouse position-query heartbeat while idle so stale controller sockets can be detected and released.
- Clamp non-finite and out-of-range mouse axes at the host wire-encoding boundary.

### Build and verification
- Restore executable Git modes for the two Makefile entry points and add a regression check to prevent future permission regressions.
- Include the generated Android resource symbol class in the editor DEX set.
- Extend Android regression checks for onboarding, diagnostic redaction, adaptive UI and transport heartbeat contracts.

### Localization
- The desktop app and the Android editor are fully localized in English and Persian. Every user-visible string in `gui/main.qml` (`qsTr`) and `gui/waytouch.py` (`tr`) is translatable, and the fullscreen Android editor resolves all of its strings from resources (`values/strings.xml` + `values-fa/strings.xml` in enforced key parity).
- The desktop app follows the system locale (`WAYTOUCH_UI_LANG` overrides it for testing) and mirrors the whole workspace layout for right-to-left languages such as Persian.
- Controller and server state identifiers stay English on the wire; they are translated at display time only, so the state machine and protocols are untouched.
- Ships a complete Persian catalog (`gui/i18n/waytouch_fa.ts`, 250 messages). `scripts/build.sh` compiles it with `pyside6-lrelease` and gates it on `gui/test_i18n.py`; `scripts/build-appimage.sh` requires the compiled catalog as a release input, and the `.qm` is a gitignored build artifact.
- Toolbar icons are keyed by stable action identifiers instead of localized label text, so icons survive translation.

### Support and legal infrastructure
- Structured bug-report and feature-request issue templates, with Discussions and SECURITY.md contact links and blank issues disabled.
- SECURITY.md: supported-version policy, private reporting path, and what counts as a security issue.
- NOTICE.md: third-party dependency inventory for the Rust host, the Qt/PySide6 desktop app and the Android components.

### Compatibility
- No changes to the WTCH touch-frame, WTM3 mouse-frame, layout JSON or IPC authentication wire formats.
- Profile JSON keeps its numeric wire representation; saved files additionally record `schema_version`, and named input codes (for example `KEY_SPACE`) are accepted alongside numeric ones.
