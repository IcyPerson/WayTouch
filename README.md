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
| `gui/` | PySide6 backend (`waytouch.py`), Qt-free schema model (`waytouch_model.py`), Qt Quick workspace (`main.qml`, `pages/`, `components/`) |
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

Waydroid and ADB are required to install and run WayTouch. They are not needed for the normal local build and device-independent checks.

## Install a published release

The primary Linux download is a **self-contained x86_64 AppImage**. It bundles the Qt desktop interface, Rust host executable, Android service DEX and Android editor APK. Waydroid and ADB remain system requirements; the Android bootstrap script also uses the host's `python3` and `openssl` commands.

Download and run the latest version:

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
> `make release`.

Verify the download against the published checksums:

```bash
curl -fL https://github.com/IcyPerson/WayTouch/releases/latest/download/SHA256SUMS -o SHA256SUMS
sha256sum --ignore-missing -c SHA256SUMS
```

A portable `waytouch-linux-x86_64.tar.gz` installer bundle is published next to
the AppImage. `scripts/install-from-release.sh` downloads it, verifies its
checksum and installs it for the current user; see the bundle's own
`waytouch/scripts/install-release.sh` for the manual equivalent.

**Before your first session, complete the one-time [input permissions](#input-permissions-required-once)
setup.** Without it the controller fails with `Permission denied` on `/dev/input`
or `/dev/uinput`.

On systems without FUSE support, run it in extract-and-run mode:

```bash
APPIMAGE_EXTRACT_AND_RUN=1 "$HOME/Applications/WayTouch-x86_64.AppImage"
```

The AppImage is read-only. Editable profiles are stored under `$XDG_CONFIG_HOME/waytouch/profiles` (normally `~/.config/waytouch/profiles`); Android layout state and the IPC token are stored under `$XDG_STATE_HOME/waytouch` (normally `~/.local/state/waytouch`). Updating or replacing the AppImage does not remove these files.

After starting Waydroid and connecting ADB, open the AppImage and use the **Start / restart Android** control in the dashboard.

The release APK is debug-signed until a persistent Android release keystore is configured in the repository's Actions secrets. Debug-signed APKs are suitable for fresh installs and testing; stable APK upgrades require the same release signing key for every version.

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
| `make appimage` | Build the self-contained Linux x86_64 AppImage after `make build` |
| `make clean` | Remove generated build outputs |

The main build outputs are:

```text
rust-host/target/release/waytouch-host
android-server/build/waytouch-server.jar
android-server/build/dex/classes.dex
android-editor/build/waytouch-editor.apk
```

The editor APK uses a local debug signing key. It is intended for development and testing, not public release.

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

**`profile schema version N is newer than this WayTouch host supports`**

The profile was saved by a newer WayTouch release. Update WayTouch (or remove the `schema_version` bump only if you know the profile does not use new fields).

## Tests

`make build` runs the available Rust, Python, Qt/QML, Android compilation, and packaging checks. Device-independent highlights:

- `./rust-host/target/release/waytouch-host bench 10000` — input scheduling benchmark under keyboard/mouse/simultaneous flood (deadline misses, p50/p95/p99 timing error, pointer high-water mark, disconnect recovery).
- `QT_QPA_PLATFORM=offscreen python gui/test_runtime_services.py` — overlay payload + OVERLAY protocol against a fake authenticated endpoint, live screen preview lifecycle, foreground-package parsing and safe profile auto-switching.

- `cargo test --manifest-path rust-host/Cargo.toml` — 131 tests covering protocol framing, control migration, tap/repeat/swipe/zoom/macro timing, rate caps, device loss and layout merging.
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
