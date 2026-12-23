# WayTouch productization roadmap

This document defines the release gates for moving WayTouch from a capable engineering project to a product that can be installed, operated, upgraded, and supported reliably.

A green CI run means the code builds and the automated checks pass. It does not by itself certify game compatibility, input latency on a user's hardware, Android-version coverage, or production release readiness.

## Product scope

WayTouch currently consists of four tightly coupled parts:

- Rust Linux host: evdev capture, keyboard mapping, mouse-look processing, touch/mouse transport and recovery.
- Android system-side service: authenticated localhost endpoints and injected touch/mouse events.
- Android editor: overlay controls, cursor overlay, layout editing and session status.
- Qt desktop application: device selection, profile editing, service lifecycle, diagnostics and recovery.

The supported deployment target remains Linux x86_64 + Waydroid. Compatibility with arbitrary Android devices, Windows, macOS, or every game is not implied.

## Implemented foundation

- [x] Reproducible, pinned CI toolchain and a complete build check.
- [x] Per-session 256-bit IPC token, permission-restricted token files and authenticated local channels.
- [x] Separate touch, layout, cursor and mouse endpoints.
- [x] Revision-guarded layout synchronization and atomic profile writes.
- [x] Android editor/dashboard redesign with Persian and English dashboard strings.
- [x] Desktop F2 camera-Aim lock state, ordered incremental log parsing, and visible session guidance independent from F1 capture.
- [x] Makefile build entry-point executable modes guarded by CI regression checks.
- [x] Android diagnostic report that omits the session token and profile contents.
- [x] Notification settings gate before enabling persistent editor controls.
- [x] Cached Android input-device discovery on the high-frequency injection path.
- [x] Clearing recycled scroll axes on non-scroll mouse events.
- [x] Mouse-stream heartbeat and bounded wire-axis values.
- [x] Regression checks for the new onboarding and transport contracts.
- [x] MIT license, dependency notices (NOTICE.md), security policy (SECURITY.md) and structured issue templates.
- [x] Full Persian localization of the desktop app (566-message catalog, automatic locale detection, right-to-left layout mirroring) and a fully resource-based Android editor with enforced en/fa key parity.
- [x] Schema v2 control model (tap, repeated tap, D-Pad, aim, swipe, zoom, macro) with automatic schema 1 migration and unchanged WTCH/WTM3/layout wire formats.
- [x] BlueStacks-style desktop workspace (8 sections) and full-screen Controls Editor (drag & drop, grid/snap, guides, resize, multi-select, undo/redo, zoom/pan, binding capture, live preview).
- [x] Profile manager: create, rename, duplicate, delete, import, export, backup, restore, reset and multiple control schemes per profile.

## Release gates — not yet complete

### 1. Runtime reliability

- [ ] Run long-duration Waydroid sessions with keyboard, mouse, scroll, multi-touch and repeated service restarts.
- [ ] Verify recovery after adb disconnect/reconnect, Android service death, host process termination, display rotation and device hot-plug.
- [ ] Verify that every failure path releases evdev grabs and all active Android pointers.
- [ ] Measure p50/p95/p99 end-to-end input latency and report dropped/coalesced motion under load.
- [ ] Test the emergency stop path under worker stall, socket stall and UI shutdown.

**Exit criterion:** no stuck input capture or active touch state across the defined fault-injection suite; latency and loss budgets are documented on named reference hardware.

### 2. Device and game compatibility

- [ ] Publish a tested Waydroid image / Android API matrix.
- [ ] Test representative games and apps with different input policies, display sizes, refresh rates and rotations.
- [ ] Validate pointer modes, secondary-button-first gestures, scroll, multi-touch and cursor visibility.
- [ ] Record known incompatibilities per game rather than claiming universal compatibility.

**Exit criterion:** a public compatibility matrix distinguishes verified, partially verified and untested combinations.

### 3. Installation and updates

- [x] Provide a supported Linux installation path with dependency checks and rollback. (AppImage bootstrapper downloads verified runtime components into `$XDG_DATA_HOME/waytouch/releases/<version>/` with atomic `current`/`previous` activation and rollback; offline startup uses the last verified cache.)
- [x] Provide a signed Android APK release with a stable signing identity. (Release workflow signs with the persistent `WAYTOUCH_RELEASE_*` keystore when configured; otherwise it publishes a clearly named `waytouch-editor-debug.apk` testing build. Device-side upgrade safety and signature-conflict handling are covered by fixture tests.)
- [x] Verify upgrade-in-place and downgrade behavior, including profile and token migration. (Automated tests cover profile/UI settings/token preservation, APK version comparison, `adb install -r`, signature conflict and rollback; real Waydroid device validation is still pending.)
- [x] Produce checksums and a release manifest for every artifact. (`release-manifest.json` + `SHA256SUMS` generated with real hashes by `scripts/generate-release-manifest.py` and published for every stable tag.)
- [ ] Test installation on a clean CachyOS/Arch environment and at least one other supported Linux distribution.

**Exit criterion:** a new user can install, configure, update and roll back without manually reconstructing build dependencies.

### 4. UX and accessibility

- [ ] Replace the Canvas editor's single accessibility node with actionable semantic elements for each control.
- [ ] Add onboarding that explains evdev capture, F1/F2 and emergency release before the first session (the Dashboard now shows an input guide card, but there is no first-run wizard yet).
- [x] Add profile backup, restore, duplicate, rename and reset workflows.
- [ ] Add a guided calibration flow for screen dimensions, joystick center and camera sensitivity.

**Exit criterion:** a first-time user can safely set up a profile and complete a test session without reading source code or relying on undocumented key combinations.

### 5. Diagnostics, privacy and support

- [ ] Add exportable host + Android diagnostic bundles with explicit user review before sharing.
- [ ] Redact session tokens, device paths, usernames and game-specific profile data by default.
- [ ] Document log locations, troubleshooting steps and recovery commands.
- [ ] Add privacy documentation before introducing any network service, crash upload or telemetry.

**Exit criterion:** support can diagnose common failures from a user-approved report without asking for secrets or unrestricted system logs.

### 6. Legal and release management

- [x] Define semantic versioning, changelog policy and release branches. (`scripts/release.sh` supports `patch`, `minor`, `major`, `--version X.Y.Z`; `scripts/check-version-sync.py` enforces one version across Cargo, Cargo.lock, AndroidManifest and `release_manager.py`.)
- [x] Build a tag-triggered release pipeline that signs artifacts only from protected release workflows. (Single `.github/workflows/release.yml` on stable `v*` tags / manual existing-tag retry, pinned toolchains, `contents: write`, concurrency guard; signing secrets stay out of pull-request CI.)
- [x] Publish signed artifacts, checksums, release notes and rollback instructions. (AppImage, Host, DEX, APK, manifest, SHA256SUMS, RELEASE-NOTES.md; offline cache + `previous` release rollback.)
- [x] Define whether the product is open-source, source-available, or distributed under a commercial license. (MIT, see LICENSE/NOTICE.md.)

**Exit criterion:** users can identify the exact terms, version, provenance and integrity of every release.

## Current milestone

Version 2.2 adds the Game Controls redesign (schema 2 control engine, BlueStacks-style workspace, Controls Editor, profile manager and the Free Fire sample profile) while keeping every wire format compatible. The previous milestone closed the productization review gaps: portable profiles and device discovery, one-time input-permission setup, unified versioning, full English/Persian localization of the desktop app and Android editor, and the legal and support infrastructure (MIT license, SECURITY.md, NOTICE.md, structured issue templates). Every step keeps the existing wire protocol and profile schema compatible.

The milestone is not a declaration of commercial readiness. Runtime validation on Waydroid hardware, a supported device matrix, a persistent release signing key, and an installation/update strategy remain explicit release blockers; licensing and dependency notices are no longer among them.
