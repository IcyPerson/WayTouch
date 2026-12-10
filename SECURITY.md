# Security policy

WayTouch maps physical Linux input devices into a Waydroid Android container
and runs an authenticated IPC bridge between the host and the container.
Security reports are welcome and will be taken seriously.

## Supported versions

Only the latest tagged release receives security fixes.

| Version | Supported |
| --- | --- |
| latest release (see [releases](https://github.com/IcyPerson/WayTouch/releases)) | yes |
| `main` branch between releases | fixes land here first |
| anything older | upgrade first |

## How to report

**Do not open a public GitHub issue for security problems.**

1. Use GitHub's [private vulnerability reporting](https://github.com/IcyPerson/WayTouch/security/advisories/new)
   for the project (preferred — it keeps the discussion and fix coordination in one private place).
2. If private reporting is unavailable to you, email the address listed on the
   repository owner's GitHub profile with `[WayTouch security]` in the subject.

Include where possible:

- The WayTouch version (`waytouch-host --version`) and how you run it (AppImage, release bundle, local build).
- The affected component: Rust host, Android service, Android editor, desktop app, or release/packaging pipeline.
- Steps to reproduce, and whether the Waydroid container or another local
  unprivileged user is in the attacker position.
- Impact assessment.

## What counts as a security issue

- Anything that lets a process **without the IPC token** reach the Android
  service endpoints (TCP 27183–27186 inside the container), or that leaks the
  token from its `$XDG_STATE_HOME/waytouch/` storage.
- Privilege escalation through the udev rule, the pkexec/sudo path in
  `scripts/setup-input-permissions.sh`, or the release/AppImage packaging.
- Command or path injection from profile JSON into the Rust host, the Android
  service, or the shell scripts.
- Anything in the GitHub Actions workflows that could leak signing secrets or
  run untrusted code (`pull_request_target` style issues).

## What does not

- Game anti-cheat detection: WayTouch injects input into Waydroid the same way
  a physical device would; helping evade detection is out of scope.
- Input capture while the controller is running: grabbing selected evdev
  devices is the documented, intended behavior and always ends with
  `Ctrl` + `Alt` + `Esc`.
- Bugs in Waydroid, Android, or your desktop environment. Report those upstream.

## Handling

- Acknowledgement within 7 days, hopefully much sooner.
- Fixes are prepared in a private branch, released as a patch version, and
  credited in the release notes (unless you prefer to stay anonymous).
- Please give us a reasonable window (90 days is customary) before public disclosure.
