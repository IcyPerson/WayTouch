# Stage 1 — Audit of WayTouch 2.3.0 (baseline for 2.4.0)

Date: 2026-12-23. Baseline: the 2.3.0 tree. Baseline checks re-run before any
change: `cargo test --locked` → 139 passed; workspace source tree inspected.

## Verified claims vs actual code

* **TickScheduler** (`input.rs`): deadline is monotonic, polled after every
  message, next deadline = now + interval (no burst). Confirmed in source.
* **Overlay publication** (`LayoutConfigServer.kt`, `gui/waytouch.py`):
  `OVERLAY`/`OVERLAY_GET`, monotonic revision, validation, atomic persistence.
  Confirmed.
* **Overlay WindowManager alpha (defect, P0)**: `applyOverlayEnvelope` set
  `view.alpha = min(opacity, MAX_OVERLAY_ALPHA)` and `attachControlOverlay`
  left `LayoutParams.alpha` at its 1.0 default. Android evaluates the window
  alpha for untrusted-touch occlusion, so the cap was ineffective.
* **Second overlay window (defect, P0)**: `showCursor()` created a separate
  `TYPE_APPLICATION_OVERLAY` window with `alpha = 0.8f` and a cursor-sized
  rectangle. Combined opacity `1 - (1-0.8)(1-1.0) = 1.0` with controls shown;
  even cursor-only at 0.8 left no budget for controls. No use of
  `InputManager.getMaximumObscuringOpacityForTouch()` existed.
* **Editor-open hiding (defect, P1)**: `showEditor()` called
  `updateControlOverlayVisibility()` before `overlayAttached` was set to true,
  so the passive overlay was not detached under the full-screen editor.
* **Game detection** (`parse_foreground_package`, `_handle_detected_package`):
  present with safe stop/switch flow; added tests for manual override and
  latency/calibration paths in 2.4.0.
* **Live capture**: `setScreenPreviewEnabled` used a fixed 1.2 s `QProcess`
  cadence; no backoff on ADB failure existed.
* **End-to-end latency**: host only reported `evdev_ack_p50/p95/p99_ms`
  (total). No per-stage breakdown (capture, mapping, queue, transport) existed.
* **Free Fire**: profile and package association present; no in-editor
  calibration workflow or display sync existed.
* **Android editor parity**: still Tap + D-Pad only; confirmed schema-2-only
  controls survive Android edits (existing Rust test).
* **Reserved types**: Free Look/MOBA/Tilt/Gamepad still schema-only, labelled
  as not implemented.
