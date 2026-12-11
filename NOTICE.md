# Third-party notices

WayTouch is MIT-licensed (see [LICENSE](LICENSE)). This file lists the
third-party components it depends on and distributes, with their licenses as
published by the respective projects. It is maintained as part of the release
checklist; update it whenever a runtime dependency is added or changed.

## Rust host (`rust-host/`)

Built from the crate set pinned in `rust-host/Cargo.lock`.

| Crate | License |
| --- | --- |
| `evdev` | MIT |
| `nix` | MIT |
| `serde` | Apache-2.0 OR MIT |
| `serde_json` | Apache-2.0 OR MIT |
| `bitflags` | MIT OR Apache-2.0 |
| `bitvec`, `funty`, `radium`, `tap`, `wyz` | MIT |
| `cfg-if`, `cfg_aliases` | MIT OR Apache-2.0 |
| `itoa` | MIT OR Apache-2.0 OR Zlib |
| `libc` | MIT OR Apache-2.0 |
| `memchr` | MIT OR UNLICENSE OR MPL-2.0 |
| `proc-macro2`, `quote`, `syn`, `unicode-ident`, `serde_core`, `serde_derive` | MIT OR Apache-2.0 |
| `zmij` | MIT OR Apache-2.0 |

The Rust host links against the system C library and evdev kernel interface;
no additional notices are required for those.

## Desktop application (`gui/`)

| Component | License |
| --- | --- |
| PySide6 6.12 (including shiboken6) | LGPL-3.0-only (also available under GPL-3.0-only and commercial terms) |
| Qt 6 runtime libraries distributed inside the AppImage | LGPL-3.0 (some modules GPL-3.0; see the Qt licensing FAQ) |
| Python 3 standard library | PSF License Agreement (Python Software Foundation License) |

The AppImage bundles these runtimes; the LGPL terms are satisfied by making
the corresponding source available from the Qt Project and by the unmodified
nature of the bundled binaries. The Nuitka-compiled application code itself is
part of WayTouch and MIT-licensed.

## Android components (`android-server/`, `android-editor/`)

| Component | License |
| --- | --- |
| Kotlin standard library (compiler 2.4.21) | Apache-2.0 |
| Android SDK (`android.jar`, build-tools) | Android Software Development Kit License |
| org.json (bundled in the Android runtime) | JSON License |

## Build and packaging tooling

These tools are used to produce releases but are not distributed inside the
artifacts: Rust toolchain (MIT OR Apache-2.0), Gradle is not used, D8/R8
(Apache-2.0), Nuitka (Apache-2.0), PyInstaller is not used, appimagetool and
the type-2 AppImage runtime (MIT), Linuxdeploy is not used.

## Trademarks

"Android", "Waydroid" and Linux distribution names are trademarks of their
respective owners; use here is descriptive only.
