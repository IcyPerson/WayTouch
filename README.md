# WayTouch

**Map a Linux keyboard and mouse to touch controls and mouse input in Waydroid.**

[فارسی](README.fa.md) · [Architecture](docs/ARCHITECTURE.md) · [Protocols](docs/PROTOCOL.md) · [Contributing](CONTRIBUTING.md) · [Product readiness](docs/PRODUCTIZATION_ROADMAP.md) · [Changelog](CHANGELOG.md)

WayTouch lets you control Android apps in Waydroid with the keyboard and mouse connected to your Linux computer. The Rust host reads Linux input events and sends mapped actions to an Android service. A Qt desktop app provides a BlueStacks-style Game Controls workspace — dashboard, control scheme selector, full-screen Controls Editor, profile manager and mouse tuning — while the Android editor arranges the on-screen controls inside Waydroid.

WayTouch targets Linux x86_64 and Waydroid. Input support varies between Android apps and games, so mappings and screen positions may need to be adjusted for each game.

## What it does

- Maps keyboard keys and mouse buttons to Android touch controls through a generic, extensible control model.
- Control types: **Tap Spot** (hold / toggle / timed pulse), **Repeated Tap** (interval, maximum rate, toggle / hold), **D-Pad** (8-direction joystick, diagonal normalisation), **Aim / Camera** (touch drag and relative mouse with F2 Aim lock), **Swipe** (animated one-shot or continuous drag), **Zoom** (two-finger pinch with optional mouse-wheel interception) and **Macro / Multi-action** (timed touch sequences).
- Ships a **Free Fire** sample profile (WASD, Space, R, C, Shift, F, 1/2, left/right mouse) and a portable default template.
- Provides a full-screen **Controls Editor** with drag & drop toolbox, grid snap, alignment guides, resize, multi-select, undo/redo, zoom/pan, keyboard/mouse binding capture, live preview and an optional live Waydroid screen capture.
- Manages profiles: create, rename, duplicate, delete, import, export, backup, restore, reset, plus multiple control schemes per game.
- Sends mouse movement, buttons, and scroll as native Android mouse input.
- Supports **Relative Mouse** and **Touch Drag** camera control.
- Lets you adjust sensitivity, inversion, smoothing, deadzone, cursor speed, and other mouse settings.
- Supports up to 10 simultaneous touch pointers.
- Includes an Android layout editor for moving controls and changing their bindings.
- **In-game controls overlay** on Android: key labels, D-Pad ring, Aim region and activation state, plus the custom cursor, drawn in **one** non-touchable, non-focusable overlay window while the controller runs. Window alpha is kept within `InputManager.getMaximumObscuringOpacityForTouch()` (read at runtime) so touches pass through on Android 12+; opacity/show are controlled from Game Controls.
- **Deadline input scheduler**: timed controls keep running under continuous keyboard/mouse load (see `waytouch-host bench`).
- **Game detection**: optional auto profile selection by real Android package (`dumpsys activity`), with safe input release before switching.
- **Live screen preview** in the Controls Editor (non-blocking 1.2 s refresh via ADB with backoff on failure).
- **Calibration workflow**: the editor's **Calibrate** dialog can sync the display size/rotation from Android (`DISPLAY`), capture the live screen and guide Free Fire placement.
- **Per-stage latency telemetry** (`capture` / `mapping` / `queue` / `transport` / `total`) with a methodology in `docs/LATENCY.md` and `scripts/latency-report.py`.

## How it works

```text
Keyboard / mouse
       |
       v
Rust host (Linux evdev)
       |
       | ADB-forwarded connection
       v
WayTouch Android service
       |
       v
Android app or game
```

The host handles physical input and mapping. The Android service injects touch and mouse events. The desktop app and Android editor are used to configure the profile and control layout.

## Project components

| Path | Purpose |
|---|---|
| `rust-host/` | Linux input handling, mapping, mouse control, device discovery, and CLI |
| `android-server/` | Kotlin service that runs in the Waydroid Android environment |
| `android-editor/` | Android app, notification controls, and on-screen layout editor |
| `gui/` | PySide6 backend (`waytouch.py`), Qt-free schema model (`waytouch_model.py`), stdlib release manager/bootstrapper (`release_manager.py`), Qt Quick workspace (`main.qml`, `pages/`, `components/`) |
| `profiles/` | Input bindings, device paths, and control layout settings |
| `scripts/` | Build, setup, installation, startup, and device-test scripts |
| `docs/` | Architecture (`ARCHITECTURE.md`), wire protocols and profile format (`PROTOCOL.md`) |
| `assets/` | Application artwork and icons |
| `.github/` | GitHub Actions workflow and pull request template |

## Default controls

| Key or input | Action |
|---|---|
| `W`, `A`, `S`, `D` | Move the virtual joystick |
| `F1` | Capture or release the physical mouse |
| `F2` | Lock or unlock camera Aim while mouse capture is active |
| `F3` | No WayTouch hotkey action; available as a normal key binding |
| `Ctrl` + `Alt` + `Esc` | Stop the controller and release captured input |

The profile defines the action buttons and their bindings. You can change them in the desktop app or Android editor.

## Requirements

- Linux x86_64
- Rust toolchain `1.99.1`
- Kotlin compiler `2.4.21`
- JDK `21`
- Android SDK platform `37.0`
- Android Build Tools `36.0.0`
- D8/R8 `9.1.41`
- Python `3.10+` and PySide6 `6.12.0`
- `git`, `make`, `curl`, `unzip`, `zip`, a C build toolchain, and Android SDK command-line tools (`sdkmanager`)

These are build requirements. The published AppImage runs without a system Python, Rust, Kotlin or Android SDK; it needs Linux x86_64, Waydroid/ADB (for the Android side) and `openssl` for the session token. Waydroid and ADB are not needed for the normal local build and device-independent checks.

## Install a published release

The primary Linux download is the **x86_64 AppImage**, a lightweight GUI and release bootstrapper. It packages the Qt desktop interface and the bundled Python runtime; it does **not** embed the independently versioned Rust Host, Android Server DEX or Android Editor APK.

Download the AppImage:

```bash
mkdir -p "$HOME/Applications"
curl -fL https://github.com/IcyPerson/WayTouch/releases/latest/download/WayTouch-x86_64.AppImage \
  -o "$HOME/Applications/WayTouch-x86_64.AppImage"
chmod +x "$HOME/Applications/WayTouch-x86_64.AppImage"
"$HOME/Applications/WayTouch-x86_64.AppImage"
```

> If this download returns **404**, no release has been published yet. Check the
> [releases page](https://github.com/IcyPerson/WayTouch/releases), or build from
> source as described below. A maintainer publishes the next tagged version with
> `bash scripts/release.sh patch` (or `minor`, `major`, `--version X.Y.Z`).

You do not need to install Python, Rust, Kotlin or the Android SDK to use the AppImage. Waydroid, ADB, `openssl` and the one-time input-permission setup remain system requirements.

### Startup, automatic release discovery and runtime downloads

On every start with automatic updates enabled (the default), `gui/release_manager.py` runs off the GUI thread and:

1. Loads the cached release metadata and verifies the last installed runtime (manifest, file sizes, SHA-256, executable bit, ELF architecture and `waytouch-host --version`).
2. Queries `https://api.github.com/repos/IcyPerson/WayTouch/releases/latest`; only published stable `vMAJOR.MINOR.PATCH` releases are accepted (drafts and prereleases are rejected).
3. Downloads `release-manifest.json` and `SHA256SUMS`, checks that the manifest belongs to that repository/tag and that every component hash agrees with `SHA256SUMS`.
4. Compares installed and available versions and downloads only missing or outdated assets.
5. Streams each asset into a private staging directory, resumes `.part` files when possible, verifies size and SHA-256 **before** executing anything, checks the DEX magic, APK ZIP/DEX structure, host ELF `x86_64` architecture and `waytouch-host --version`.
6. Atomically activates the verified release: `releases/<version>` is renamed into place, then the `current` symlink is replaced; the previous verified release is remembered as `previous`.
7. Points the desktop backend at the activated Rust Host, and reports the runtime version/source/status in **General Settings → Application updates** and Diagnostics.

Runtime components live in a writable versioned user directory; the read-only AppImage mount (`$APPDIR`) is never modified:

```text
~/.local/share/waytouch/                 # or $XDG_DATA_HOME/waytouch
    releases/
        2.3.0/
            waytouch-host-linux-x86_64
            waytouch-server.dex
            waytouch-editor.apk
            release-manifest.json
        2.4.0/
            waytouch-host-linux-x86_64
            waytouch-server.dex
            waytouch-editor.apk   # or waytouch-editor-debug.apk
            release-manifest.json
    current  -> releases/2.4.0/
    previous -> releases/2.3.0/
```

The release assets are `WayTouch-x86_64.AppImage`, `waytouch-host-linux-x86_64`, `waytouch-server.dex`, `waytouch-editor.apk` (or `waytouch-editor-debug.apk`), `release-manifest.json`, `SHA256SUMS` and `RELEASE-NOTES.md`. The manifest is validated against its schema, repository, tag, asset names and paths; remote metadata is never executed as shell commands.

### Offline operation, failed updates and rollback

- If GitHub is unreachable, the last verified local release starts normally (offline mode). A previously verified `2.3.0` stays usable while an update is unavailable.
- A failed download, checksum mismatch, malformed manifest, version mismatch or failed activation leaves the previous installation untouched; the update is rejected with the reason shown in the UI/log.
- At least one older verified release is kept for rollback. The desktop app manages updates from **General Settings → Application updates** with an automatic-check toggle and a **Check for updates now** retry button. `WAYTOUCH_NO_UPDATE=1` disables the startup check; smoke tests run with it set.
- Manual CLI (source checkout: `.venv/bin/python gui/release_manager.py …`; AppImage: bundled `WayTouch-x86_64.AppImage --release-manager …`):

```bash
python3 gui/release_manager.py status
python3 gui/release_manager.py update            # check GitHub and activate latest stable
python3 gui/release_manager.py update --offline  # use verified cache only
python3 gui/release_manager.py rollback          # re-activate the previous verified release
python3 gui/release_manager.py verify-runtime
python3 gui/release_manager.py resolve-host      # active release host or dev build
```

Profiles (`$XDG_CONFIG_HOME/waytouch/profiles`, UI settings `ui.json`) and IPC state (`$XDG_STATE_HOME/waytouch`) are never overwritten by an upgrade. Update preferences are stored in `$XDG_CONFIG_HOME/waytouch/update.json` and `ui.json`.

### Android Server, Android Editor and signing modes

- `scripts/start-server.sh` resolves the DEX from the active verified release through the centralized runtime resolver (development builds fall back to `android-server/build/dex/classes.dex`). It preserves the per-session 256-bit IPC token (`0600`), ADB forwarding on ports 27183–27186, WTCH v2 authentication and `WTCH_READY` checks, and reports the runtime release version.
- When ADB is connected, the release manager checks the installed `com.waytouch.editor` version and runs `adb install -r` only when the installed version differs, then verifies the package. When no device is available, the APK is downloaded and cached and installation is deferred until Waydroid/ADB becomes available.
- `adb install -r` is never replaced by an automatic uninstall. If Android reports a signature mismatch (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`), the user's existing app and data are left untouched and the UI explains the conflict.
- **Release-signed APK (`waytouch-editor.apk`, `signing_mode: release`)**: produced when the four `WAYTOUCH_RELEASE_*` signing secrets are configured; upgrades keep working while the same release key is used.
- **Debug-signed APK (`waytouch-editor-debug.apk`, `signing_mode: debug`)**: published when release secrets are absent. It is clearly labelled as a testing build and cannot upgrade an app signed with the release key; use a fresh install or a matching release-signed build.

Verify a downloaded AppImage or release asset against the published checksums:

```bash
curl -fL https://github.com/IcyPerson/WayTouch/releases/latest/download/SHA256SUMS -o SHA256SUMS
sha256sum --ignore-missing -c SHA256SUMS
```

`SHA256SUMS` includes the manifest, the AppImage and every downloadable component artifact. The legacy source-bundle installer (`scripts/install-release.sh` / `install-from-release.sh`) remains available for developer checkouts but is no longer the primary distribution path.

**Before your first session, complete the one-time [input permissions](#input-permissions-required-once)
setup.** Without it the controller fails with `Permission denied` on `/dev/input`
or `/dev/uinput`.

On systems without FUSE support, run the AppImage in extract-and-run mode:

```bash
APPIMAGE_EXTRACT_AND_RUN=1 "$HOME/Applications/WayTouch-x86_64.AppImage"
```

After starting Waydroid and connecting ADB, open the AppImage and use the **Start / restart Android** control in the dashboard.

## Input permissions (required once)

WayTouch's controller reads your keyboard and mouse through Linux evdev and creates its virtual mouse through `/dev/uinput`. Both require the current user to be in the `input` group, and `/dev/uinput` usually needs a udev rule — most distributions do not grant this by default.

One command from the repository (elevates through pkexec or sudo):

```bash
bash scripts/setup-input-permissions.sh
```

It installs `packaging/udev/99-waytouch-input.rules` to `/etc/udev/rules.d/` (exposes `/dev/uinput` as `root:input 0660`), adds your user to the `input` group and reloads the udev rules. **Log out and back in afterwards** so the group membership applies. The script also works standalone, without a repository checkout, for AppImage users.

Verify that everything is ready:

```bash
bash scripts/doctor.sh --runtime
```

The manual equivalent, for reference:

```bash
sudo modprobe uinput
echo 'KERNEL=="uinput", MODE="0660", GROUP="input", OPTIONS+="static_node=uinput"' \
  | sudo tee /etc/udev/rules.d/99-waytouch-input.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
sudo usermod -aG input "$USER"   # then log out and back in
```

Note for Ubuntu/Fedora users: the `input` group exists by default; after `usermod` you must start a new login session (reboot if unsure). On Arch/CachyOS the same steps apply and most desktop setups already have the group rule for `/dev/input/*`.

## Set up the build environment

On CachyOS or Arch Linux, install the system packages:

```bash
sudo pacman -S --needed base-devel git curl unzip zip make \
  jdk21-openjdk python python-pip
```

Install Rust with [rustup](https://rustup.rs/), install the Android SDK command-line tools, and accept the SDK licences:

```bash
sdkmanager --licenses
```

Set the Android SDK path and install the SDK packages used by the project:

```bash
export ANDROID_HOME="$HOME/android/SDK"
export ANDROID_SDK_ROOT="$ANDROID_HOME"

sdkmanager --install \
  'platforms;android-37.0' \
  'build-tools;36.0.0'
```

From the WayTouch repository, prepare the local development tools and check the environment:

```bash
make setup
make doctor
```

`make setup` creates `.venv/`, installs the Python dependencies, and prepares the pinned Kotlin compiler. Rust uses the version in `rust-toolchain.toml`.

## Build

Build the Linux host, Android service, and Android editor, and run the device-independent checks:

```bash
make build
```

Common Makefile targets:

| Command | Purpose |
|---|---|
| `make setup` | Prepare local Python and Kotlin tools |
| `make doctor` | Check the development environment |
| `make doctor-runtime` | Check input permissions, Waydroid and ADB |
| `make build` | Build the project and run automated checks |
| `make test` | Run the full build checks |
| `make rust-test` | Check Rust formatting, run tests, and run Clippy |
| `make fmt` | Format Rust code |
| `make fmt-check` | Check Rust formatting |
| `make lint` | Run Clippy with warnings treated as errors |
| `make android-editor` | Build the debug APK for the Android editor |
| `make appimage` | Build the lightweight Linux x86_64 AppImage bootstrapper after `make build` |
| `make clean` | Remove generated build outputs |

The main build outputs are:

```text
rust-host/target/release/waytouch-host
android-server/build/waytouch-server.jar
android-server/build/dex/classes.dex
android-editor/build/waytouch-editor.apk
```

The editor APK uses a local debug signing key. It is intended for development and testing, not public release.

## Releasing a new version

Release commands create one version commit (updating `rust-host/Cargo.toml`, `rust-host/Cargo.lock` and `android-editor/src/main/AndroidManifest.xml`), validate that every product version source agrees, run the complete local build, create an annotated `vX.Y.Z` tag and push the commit and tag atomically:

```bash
bash scripts/release.sh patch
bash scripts/release.sh minor
bash scripts/release.sh major
bash scripts/release.sh --version X.Y.Z
```

The tag push triggers the single `.github/workflows/release.yml` workflow (pinned Rust toolchain, JDK 21, pinned Kotlin/R8/Android SDK, `make setup`, `make doctor`, `make build`, `make appimage`). For every stable tag it builds the Rust Host, Android Server DEX, Android Editor APK (release-signed when the `WAYTOUCH_RELEASE_*` secrets exist, otherwise a clearly named debug-signed APK), generates `release-manifest.json` with real SHA-256 hashes, generates `SHA256SUMS`, writes `RELEASE-NOTES.md` and publishes the GitHub Release with all assets only after every check passes. `workflow_dispatch` is supported for retrying an existing stable tag and requires the `tag` input; `gh release upload --clobber` is used only for an existing release of that validated tag. Signing secrets are used only in the release workflow, never in pull-request CI.

Version synchronization is enforced by `scripts/check-version-sync.py` (also run by `make build` and the release workflow): `Cargo.toml`, the tracked `Cargo.lock` `waytouch-host` entry, `AndroidManifest.xml`, `gui/release_manager.py`, the release tag, the manifest, `waytouch-host --version` and the APK `versionName`/`versionCode` must agree. `Cargo.lock` is never deleted or regenerated wholesale for a release; only the `waytouch-host` package version is updated, and all Cargo builds/tests/Clippy run with `--locked`.

## Run with Waydroid

Start Waydroid and connect ADB:

```bash
waydroid status
waydroid adb connect
adb devices -l
```

Build and install the Android editor:

```bash
make build
./scripts/install-android-editor.sh
```

Start the Android service:

```bash
./scripts/start-server.sh
```

Launch the desktop interface:

```bash
./scripts/waytouch-gui
```

In **Input devices**, discover your keyboard and mouse, select the devices WayTouch should use, and review the active profile before starting the controller. The Android editor is available from the WayTouch notification.

To add a desktop application-menu entry, run `./scripts/install-desktop.sh`.

## Game Controls and the Controls Editor

The desktop window has a persistent sidebar with eight sections: **Dashboard**, **Game Controls**, **Control Profiles**, **Input Devices**, **Mouse Settings**, **Android / Waydroid**, **Diagnostics** and **General Settings**. The top toolbar always shows the controller state, Android bridge state, the F2 Aim-lock banner and Start / Stop.

**Game Controls** contains the master *Enable Game Controls* switch (mapped touches become inert while the mouse camera keeps working), *Show on-screen controls*, overlay opacity, the control-scheme selector, the keyboard profile selector, mouse sensitivity X/Y, aim sensitivity and the advanced mouse settings.

**Open Controls Editor** opens a full-screen editor with:

- a canvas proportional to `display.width × display.height`, optionally showing a live Waydroid screenshot (press **Capture screen**; requires ADB);
- a toolbox on the right with the seven implemented control types (drag onto the canvas or click to add);
- a properties panel on the left for the selected control (id, label, enabled, visible, opacity, activation, binding, and all type-specific options);
- toolbar actions: Cancel, Save, Undo, Redo, Reset, zoom, Fit, Grid, Snap, Hints, Capture screen, Live preview and a profile picker;
- drag to move (multi-select with Ctrl/Shift-click), resize handle, duplicate/delete/rename, alignment guides, grid snap, keyboard binding capture (Qt keys are translated to Linux evdev codes) and mouse-button binding.

Changes are written through the backend and validated by the Rust host on Save. Cancel reverts to the last saved profile. Closing the editor unloads it and resumes background status polling.

> Gamepad mapping is reserved for a future release: the schema knows the type, but the engine does not implement it and the UI says so explicitly.

## Profiles and input devices

`profiles/default.json` is a **portable template** (schema 2): it ships with an empty device list, a neutral fallback display size (calibrated from the Android display at every start) and a full example control layout. `profiles/free-fire.json` is a Free Fire starter layout with the bindings listed above. Run **Discover input devices** in the desktop app, or the following command, to fill in your computer's devices on first use:

```bash
./rust-host/target/release/waytouch-host discover --apply profiles/default.json
```

The template and every saved profile carry a `schema_version` field. Version 2 adds the typed `controls` array and multiple `schemes`; version 1 profiles load and migrate transparently on first use. Profiles written by a newer WayTouch still load on an older host (unknown fields are ignored); a newer `schema_version` is rejected with a clear update message instead of a cryptic parse error. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and [`docs/PROTOCOL.md`](docs/PROTOCOL.md) for the full schema.

### Writing key bindings by hand

Input codes may be written either as the raw Linux event code (`57`) or as its canonical evdev name (`KEY_SPACE`, `BTN_LEFT`, `KEY_LEFTSHIFT`); both are accepted for movement keys and action buttons, and names are case-insensitive. The numeric code is kept on the wire and in saved files so the Android service and both editors keep one stable representation.

```json
"movement": {
  "keys": { "up": "KEY_W", "left": "KEY_A", "down": "KEY_S", "right": "KEY_D" }
}
```

To inspect a profile and list its devices:

```bash
./rust-host/target/release/waytouch-host devices
./rust-host/target/release/waytouch-host profile-check profiles/default.json
```

WayTouch uses stable `/dev/input/by-id` or `/dev/input/by-path` links where available; do not copy another computer's device paths unchanged.

## Input capture and safety

When the controller is running, selected keyboard and mouse devices are grabbed exclusively through Linux evdev. Other desktop applications will not receive input from those devices until WayTouch releases them. Use `Ctrl` + `Alt` + `Esc` to stop the controller and release captured input.

The Android connections use ADB forwarding and a per-start IPC token. The host stores the token under `$XDG_STATE_HOME/waytouch/` (or `$HOME/.local/state/waytouch/`). Do not share this token or add it to Git.

## Languages

WayTouch ships in **English and Persian**. The desktop app and the Android editor follow your system locale automatically, and right-to-left languages such as Persian mirror the whole workspace layout. Controller and server states are translated for display only; the protocol is unchanged.

To force a specific language for one session (for example while testing a translation):

```bash
WAYTOUCH_UI_LANG=fa ./scripts/waytouch-gui
```

Translators add or update a language by extracting the catalog with `pyside6-lupdate`, translating the `.ts` file (committed under `gui/i18n/`) and letting `make build` compile it with `pyside6-lrelease`. Android strings live in `values/strings.xml` and `values-fa/strings.xml` and must stay in key parity. See the Translations section in [CONTRIBUTING.md](CONTRIBUTING.md) for the full rules; `gui/test_i18n.py` fails the build on unfinished or drifted catalogs.

## Troubleshooting

**`Permission denied` opening `/dev/input/...` or `/dev/uinput`**

Complete the one-time [input permissions](#input-permissions-required-once) setup and log out and back in. `bash scripts/doctor.sh --runtime` tells you exactly which piece is missing.

**`/dev/uinput does not exist`**

The uinput kernel module is not loaded: `sudo modprobe uinput`. The udev rule installed by the setup script also makes sure the node is created on future boots.

**`No ADB device` when starting the Android service**

Start Waydroid first, then connect ADB:

```bash
waydroid status
waydroid adb connect
adb devices -l
```

The desktop app retries `waydroid adb connect` automatically, rate-limited.

**Input is captured and the keyboard/mouse feels stuck**

Press `Ctrl` + `Alt` + `Esc` — this always stops the controller and releases every captured device. `F1` toggles mouse capture, `F2` toggles the camera Aim lock; both are listed in [Default controls](#default-controls).

**`profile has no discovered keyboard/mouse assignment`**

The portable default profile starts with an empty device list on purpose. Run **Discover input devices** in the desktop app or `waytouch-host discover --apply <profile.json>`.

**AppImage cannot contact GitHub / works offline with an older version**

WayTouch keeps the last verified release under `~/.local/share/waytouch/releases/`. Offline startup uses that cache. When the network is back, open **General Settings → Application updates → Check for updates now**, or run `python3 gui/release_manager.py update`. Set `WAYTOUCH_NO_UPDATE=1` to skip automatic checks at startup.

**`Update candidate was rejected` / `SHA-256 mismatch` / `manifest` error**

The downloaded release did not match `SHA256SUMS` or `release-manifest.json`, its tag/repository identity was wrong, or a component version disagreed. The previous verified release remains active. Retry later; if GitHub was compromised or an asset was replaced, do not bypass the check. Inspect details in the activity log or `python3 gui/release_manager.py verify-runtime`.

**`INSTALL_FAILED_UPDATE_INCOMPATIBLE` / Android editor signature conflict**

The installed `com.waytouch.editor` was signed with a different key. WayTouch never uninstalls your app automatically. Back up layouts, then either install a build signed with the same release keystore or uninstall `com.waytouch.editor` yourself and retry. A debug-signed APK (`waytouch-editor-debug.apk`) is a testing build and cannot upgrade a release-signed app.

**`WayTouch releases require Linux x86_64`**

Runtime releases target Linux `x86_64` only. Other architectures are rejected before anything is downloaded or executed.

**Android editor was not installed yet**

When ADB is disconnected the APK is cached and installation is deferred. Start Waydroid, connect ADB, and click **Start / restart Android** or run `./scripts/install-android-editor.sh`.

**`profile schema version N is newer than this WayTouch host supports`**

The profile was saved by a newer WayTouch release. Update WayTouch (or remove the `schema_version` bump only if you know the profile does not use new fields).

## Tests

`make build` runs the available Rust, Python, Qt/QML, Android compilation, and packaging checks. Device-independent highlights:

- `./rust-host/target/release/waytouch-host bench 10000` — input scheduling benchmark under keyboard/mouse/simultaneous flood (deadline misses, p50/p95/p99 timing error, pointer high-water mark, disconnect recovery).
- `QT_QPA_PLATFORM=offscreen python gui/test_runtime_services.py` — overlay payload + OVERLAY protocol against a fake authenticated endpoint, live screen preview lifecycle, foreground-package parsing and safe profile auto-switching.
- `python3 gui/test_release_manager.py` — offline release API parsing, stable/prerelease selection, manifest and checksum validation, interrupted/incomplete downloads, atomic activation, cache reuse, offline startup, rollback, unsupported architecture, host version detection, Android install/defer/signature conflict, profile preservation and development-mode resolution.
- `python3 scripts/test-release-workflow.py` — release workflow consistency (single workflow, stable tag/manual retry policy, asset list, concurrency, tokens) and end-to-end `release-manifest.json`/`SHA256SUMS` generation from fixture artifacts.
- `python3 scripts/check-version-sync.py` — centralized version resolver regression check for `Cargo.toml`, `Cargo.lock`, `AndroidManifest.xml` and `release_manager.py`.

- `cargo test --locked --manifest-path rust-host/Cargo.toml` — 141 tests covering protocol framing, control migration, tap/repeat/swipe/zoom/macro timing, rate caps, device loss and layout merging; the same locked checks are enforced in CI and the release workflow.
- `QT_QPA_PLATFORM=offscreen python gui/test_profile_model.py` — end-to-end profile manager and control model checks against the real Rust validator.
- `QT_QPA_PLATFORM=offscreen python gui/test_qml.py` — headless QML load, 8-section navigation and lazy Controls Editor interaction.
- `QT_QPA_PLATFORM=offscreen WAYTOUCH_UI_LANG=fa python gui/test_i18n.py` — catalog completeness, locale detection and RTL mirroring.

Tests that need a running Waydroid device are separate:

```bash
python3 scripts/test-input-pipeline.py
python3 gui/test_backend_live.py
python3 scripts/test-touchdrag-stress.py
```

`gui/test_backend_live.py` takes exclusive access to the configured input devices while it runs. Close apps that need your keyboard or mouse before starting it.

Automated build checks do not confirm that every Android game accepts injected touch or mouse events. Check the target Waydroid image and game on the device you use.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup, build commands, device tests, and pull request checklist. Keep changes focused, add tests for behavior changes, and do not commit build outputs, signing keys, or IPC tokens.

## Current limitations

- The Linux input backend depends on evdev; the host controller is not supported on Windows or macOS.
- WayTouch is designed for Waydroid. Other Android environments are not covered by the current setup scripts.
- Game compatibility depends on how each game handles injected touch and mouse events.
- The default profile is a portable template: screen positions and bindings are examples and still need to match the game and display in use.
- The Android editor edits the shared Tap / D-Pad layout; schema 2-only control types (Repeated Tap, Swipe, Zoom, Macro) are edited in the desktop Controls Editor. The layout wire format is unchanged.
- Gamepad mapping (`gamepad_button`) and the reserved types Free Look, MOBA D-Pad, MOBA Skill Pad and Tilt have schema definitions only.
- Live screen capture / live preview in the editor requires a connected ADB device with the game already open.
- The Android in-game overlay is compile- and contract-verified (single window, window-level alpha, platform obscuring-opacity query); touch pass-through on real Waydroid/Android 12+ devices must be validated with `scripts/validate-waydroid.sh` and is listed as **Not Tested** in the 2.4.0 report.
- Android editor editing still covers Tap + D-Pad only; schema 2-only control types are edited on the desktop (the passive overlay displays all implemented types).
- Gamepad mapping and the reserved types (Free Look, MOBA D-Pad, MOBA Skill Pad, Tilt) remain schema-only.
- Captured input devices are unavailable to other desktop applications while the controller is active.
