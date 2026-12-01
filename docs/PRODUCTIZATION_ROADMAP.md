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
- [x] Desktop F2 mapping-suspension state, ordered incremental log parsing, and visible session guidance independent from F1 capture.
- [x] Makefile build entry-point executable modes guarded by CI regression checks.
- [x] Android diagnostic report that omits the session token and profile contents.
- [x] Notification settings gate before enabling persistent editor controls.
- [x] Cached Android input-device discovery on the high-frequency injection path.
- [x] Clearing recycled scroll axes on non-scroll mouse events.
- [x] Mouse-stream heartbeat and bounded wire-axis values.
- [x] Regression checks for the new onboarding and transport contracts.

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

- [ ] Provide a supported Linux installation path with dependency checks and rollback.
- [ ] Provide a signed Android APK release with a stable signing identity.
- [ ] Verify upgrade-in-place and downgrade behavior, including profile and token migration.
- [ ] Produce checksums and a release manifest for every artifact.
- [ ] Test installation on a clean CachyOS/Arch environment and at least one other supported Linux distribution.

**Exit criterion:** a new user can install, configure, update and roll back without manually reconstructing build dependencies.

### 4. UX and accessibility

- [ ] Extract the remaining hard-coded Android editor strings into localized resources.
- [ ] Replace the Canvas editor's single accessibility node with actionable semantic elements for each control.
- [ ] Add onboarding that explains evdev capture, F1/F2/F3 and emergency release before the first session.
- [ ] Add profile backup, restore, duplicate, rename and reset workflows.
- [ ] Add a guided calibration flow for screen dimensions, joystick center and camera sensitivity.

**Exit criterion:** a first-time user can safely set up a profile and complete a test session without reading source code or relying on undocumented key combinations.

### 5. Diagnostics, privacy and support

- [ ] Add exportable host + Android diagnostic bundles with explicit user review before sharing.
- [ ] Redact session tokens, device paths, usernames and game-specific profile data by default.
- [ ] Document log locations, troubleshooting steps and recovery commands.
- [ ] Publish a vulnerability-reporting process and a supported-version policy.
- [ ] Add privacy documentation before introducing any network service, crash upload or telemetry.

**Exit criterion:** support can diagnose common failures from a user-approved report without asking for secrets or unrestricted system logs.

### 6. Legal and release management

- [ ] Choose and publish a project license. The repository currently has no LICENSE file; distribution terms must not be guessed.
- [ ] Audit third-party dependencies and include notices where required.
- [ ] Define semantic versioning, changelog policy and release branches.
- [ ] Build a tag-triggered release pipeline that signs artifacts only from protected release workflows.
- [ ] Publish signed artifacts, checksums, release notes and rollback instructions.
- [ ] Define whether the product is open-source, source-available, or distributed under a commercial license.

**Exit criterion:** users can identify the exact terms, version, provenance and integrity of every release.

## Current milestone

The current engineering milestone is Android onboarding, diagnostics and input-transport hardening. These changes are intended to improve startup clarity, supportability and idle connection recovery while keeping the existing wire protocol and profile schema compatible.

The milestone is not a declaration of commercial readiness. Runtime validation on Waydroid hardware, a supported device matrix, release signing, licensing and an installation/update strategy remain explicit release blockers.
