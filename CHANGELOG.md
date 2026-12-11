# Changelog

All notable user-facing and reliability changes will be recorded here.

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
