# Android overlay correctness (2.4.0)

## Problem found in 2.3.0

* The controls overlay set `view.alpha = min(opacity, 0.8)` while its window
  `LayoutParams.alpha` stayed at **1.0**. Android's untrusted-touch filter
  evaluates the **window** alpha, so the visible cap did nothing for touch
  dispatch: the overlay counted as fully opaque.
* The custom cursor was a **second** `TYPE_APPLICATION_OVERLAY` window of the
  same UID with `LayoutParams.alpha = 0.8`. Android combines overlapping
  overlay windows of one UID as `combined = 1 - Π(1 - windowAlpha)`. With the
  controls window (1.0) and cursor window (0.8) the combined value was 1.0;
  even cursor-only at 0.8 left no budget for any control opacity.
* `showEditor()` called the visibility refresh *before* setting
  `overlayAttached = true`, so the passive overlay was not reliably detached
  underneath the full-screen editor.

## 2.4.0 design: one passive overlay window

`ControlOverlayView` now renders **both** the control badges/D-Pad/Aim region
and the custom cursor. `CursorOverlayView.kt` and its window were removed.
`EditorService` owns exactly one passive overlay window:

* `TYPE_APPLICATION_OVERLAY`, `MATCH_PARENT`, `PixelFormat.TRANSLUCENT`
* flags: `FLAG_NOT_TOUCHABLE | FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCH_MODAL |
  FLAG_LAYOUT_IN_SCREEN | FLAG_LAYOUT_NO_LIMITS | FLAG_FULLSCREEN`
* `layoutInDisplayCutoutMode = SHORT_EDGES` (API 28+), `fitInsetsTypes = 0` (API 30+)

### Window alpha policy

`InputManager.getMaximumObscuringOpacityForTouch()` (API 31+, public) is read
at runtime; before API 31 no occlusion filtering exists and the limit is 1.0.
The fallback on exceptions is 0.8.

```text
maxAlpha     = InputManager.maximumObscuringOpacityForTouch   (clamped 0..1)
controlAlpha = show ? clamp(overlay_opacity, 0, 1) : 0
desired      = max(controlAlpha, cursorActive ? 1.0 : 0.0)
windowAlpha  = clamp(desired, 0.01, maxAlpha)
controlElementAlpha = controlsActive ? min(1, controlAlpha / windowAlpha) : 0
```

Because there is only one overlay window for the UID, the combined obscuring
opacity equals `windowAlpha <= maxAlpha`. The controls are drawn with
`controlElementAlpha` so their *effective* opacity is the requested value
(capped by `maxAlpha` when needed), while the cursor keeps full weight through
the window alpha. `gui/waytouch_model.overlay_window_alpha` is the reference
model; `scripts/test-overlay-contracts.py` checks the matrix.

Opacity changes update the **existing window layout** via
`WindowManager.updateViewLayout(view, params)` after setting `params.alpha`
(never only `view.alpha`). All elements also cap at the platform maximum, so
the desktop slider accepts 0.05–1.0 and Android applies the policy.

### Lifecycle

`refreshPassiveOverlayState()` is the single coordinator:

* attach when `Settings.canDrawOverlays()` and the full-screen editor is not
  open and either controls are shown or the cursor is visible/fading;
* detach when hidden, editor opens (called after `overlayAttached = true` and
  again from `hideEditor`), permission is revoked (re-checked every 1 s on the
  overlay poll tick even when the Android server is offline), service destroyed
  or `onTrimMemory` low-memory callback;
* cursor fade completion re-evaluates the window, so a cursor-only overlay
  detaches cleanly when the fading cursor is gone;
* service restart re-reads the persisted overlay payload from `OVERLAY_GET`
  (server side) and the cursor state from the next `SHOW`; rotation/resolution
  changes resize the full-screen view, and normalised control coordinates plus
  pixel cursor coordinates from Rust's cursor module are re-used automatically.

### Rendering cost

The view uses software canvas drawing with cached paints/gradients. Controls
are redrawn only when the payload, presentation or view size changes. Cursor
movement invalidates only the dirty rectangle around old/new cursor positions;
fade animation runs for ~10 frames with partial invalidation. No allocations
are added to the Rust mouse path.

## Test matrix (status for 2.4.0)

"Contract" = `scripts/test-overlay-contracts.py` (static source invariants +
opacity policy matrix). "Device" = requires Waydroid hardware, executed by
`scripts/validate-waydroid.sh`; **Not Tested in this environment**.

| # | Scenario | Unit/Contract | Device |
|---|---|---|---|
| 1 | Control overlay only | policy matrix (0.05–1.0, cap) | Not Tested |
| 2 | Cursor overlay only | policy matrix (window = maxAlpha) | Not Tested |
| 3 | Control + cursor simultaneously | policy matrix (element compensation) | Not Tested |
| 4 | Overlapping windows same UID | single-window contract (no second overlay) | Not Tested |
| 5 | Minimum opacity (0.05) | policy matrix | Not Tested |
| 6 | Maximum permitted opacity | policy matrix (clamped to platform max) | Not Tested |
| 7 | Resolution change | normalised coords + full-screen view | Not Tested |
| 8 | Rotation | normalised coords; cursor pixels from Rust | Not Tested |
| 9 | Open/close editor | `refreshPassiveOverlayState` hooks + contract test | Not Tested |
| 10 | Hide/show overlay | `refreshPassiveOverlayState` show flag | Not Tested |
| 11 | Start/stop controller | desktop publishes show true/false | Not Tested |
| 12 | Service restart | persisted payload + poll reattach | Not Tested |
| 13 | Overlay permission revoked | 1 s poll re-check + `canDrawOverlays` | Not Tested |
| 14 | Low-memory recovery | `onTrimMemory` detach, next poll reattach | Not Tested |

The device workflow checks `dumpsys window` for the overlay window's flags and
`alpha=` value, absence of a legacy cursor window, absence of
`Untrusted touch due to occlusion` in logcat while synthetic taps/swipes cross
the overlay, and that the foreground game remains focused. A compiled APK is
not treated as proof of touch pass-through.
