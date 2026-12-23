#!/usr/bin/env python3
"""Static contracts + opacity policy tests for the 2.4.0 Android overlay.

The overlay window code is Kotlin and needs a real Android device to exercise
WindowManager; these checks pin the structural invariants that make touch
pass-through possible (one overlay window, window-level LayoutParams.alpha,
platform obscuring-opacity query, FLAG_NOT_TOUCHABLE/FOCUSABLE) so a future
edit cannot silently re-introduce the 2.3.0 two-window occlusion problem.
Device-level validation is a separate workflow (scripts/validate-waydroid.sh).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gui"))
import waytouch_model as wtm  # noqa: E402

EDITOR = ROOT / "android-editor" / "src" / "main" / "kotlin" / "com" / "waytouch" / "editor"
service = (EDITOR / "EditorService.kt").read_text(encoding="utf-8")
overlay_view = (EDITOR / "ControlOverlayView.kt").read_text(encoding="utf-8")
server = (ROOT / "android-server" / "src" / "main" / "kotlin" / "com" / "waytouch" / "LayoutConfigServer.kt").read_text(encoding="utf-8")


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"FAIL: {message}")


# --- Structural invariants for touch pass-through ---------------------------
check("maximumObscuringOpacityForTouch" in service, "platform obscuring-opacity limit must be queried from InputManager")
check("InputManager::class.java" in service, "InputManager lookup present")
check("params.alpha = windowAlpha" in service, "window LayoutParams.alpha must be updated")
check("updateViewLayout(view, params)" in service, "opacity changes must update the existing window layout")
check("FLAG_NOT_TOUCHABLE" in service and "FLAG_NOT_FOCUSABLE" in service, "overlay stays non-touchable and non-focusable")
check("FLAG_NOT_TOUCH_MODAL" in service, "overlay must not block touches to other windows")
check("view.alpha =" not in service.replace("// view.alpha", ""), "View.alpha must not replace window alpha")
check("MAX_OVERLAY_ALPHA" not in service, "hard-coded 0.8 overlay cap removed in favour of InputManager policy")
check("cursorWindowParams" not in service and "CursorOverlayView" not in service, "cursor must not own a second overlay window")
check(not (EDITOR / "CursorOverlayView.kt").exists(), "legacy CursorOverlayView window removed (merged into ControlOverlayView)")
check("TYPE_APPLICATION_OVERLAY" in service, "overlay window type present")
check(service.count("WindowManager.LayoutParams(") >= 2, "editor window + one passive overlay params only")
check("Settings.canDrawOverlays(this)" in service, "overlay permission is checked")
check("refreshPassiveOverlayState" in service, "single overlay lifecycle coordinator present")
check("overlayPollRunnable" in service and "refreshPassiveOverlayState()" in service, "permission/state re-checked on poll ticks")
check("updatePassiveOverlayAlpha" in service, "window alpha coordinator present")
check("WindowManager" not in overlay_view, "ControlOverlayView must not manage windows itself")
check("setPresentation" in overlay_view, "view receives presentation opacity separately")
check("setCursorTarget" in overlay_view and "drawCursorShape" in overlay_view, "cursor is rendered by the merged overlay view")
check("ControlOverlayView" in service, "service uses the merged overlay view")
check("OVERLAY_GET" in server and "normalizeOverlay" in server, "overlay channel protocol preserved")
check("isCursorVisible" not in service, "no stale cursor-window API")

# --- Opacity policy model ----------------------------------------------------
M = 0.8
w, e = wtm.overlay_window_alpha(0.6, True, False, M)
check(abs(w - 0.6) < 1e-6 and abs(e - 1.0) < 1e-6, f"controls only 0.6: {w}, {e}")
w, e = wtm.overlay_window_alpha(1.0, True, False, M)
check(abs(w - M) < 1e-6 and abs(e - 1.0) < 1e-6, f"controls capped at max: {w}, {e}")
w, e = wtm.overlay_window_alpha(0.6, True, True, M)
check(abs(w - M) < 1e-6 and abs(e - 0.75) < 1e-6, f"controls + cursor: {w}, {e}")
check(abs(w * e - 0.6) < 1e-6, "effective control opacity stays 0.6 when sharing the window")
w, e = wtm.overlay_window_alpha(1.0, True, True, M)
check(abs(w - M) < 1e-6 and abs(e - 1.0) < 1e-6, f"both at max: {w}, {e}")
check(w * e <= M + 1e-6, "combined window opacity never exceeds platform maximum")
w, e = wtm.overlay_window_alpha(0.6, False, True, M)
check(abs(w - M) < 1e-6 and e == 0.0, f"cursor only: {w}, {e}")
w, e = wtm.overlay_window_alpha(0.05, True, False, M)
check(abs(w - 0.05) < 1e-6, f"minimum opacity: {w}, {e}")
w, e = wtm.overlay_window_alpha(0.9, True, True, 0.5)
check(w <= 0.5 + 1e-6 and w * e <= 0.5 + 1e-6, f"platform lower limit respected: {w}, {e}")
for opacity in (0.05, 0.2, 0.6, 0.8, 1.0):
    for controls in (False, True):
        for cursor in (False, True):
            w, e = wtm.overlay_window_alpha(opacity, controls, cursor, M)
            check(0.0 <= w <= M + 1e-6, "window alpha within platform policy")
            check(0.0 <= e <= 1.0 + 1e-6, "element alpha within [0,1]")
            if controls and w > 0:
                check(w * e <= max(opacity, M) + 1e-6, "effective controls never exceed requested or max")

print("OVERLAY_CONTRACT_OK single_window=true window_alpha=true inputmanager=true cursor_merged=true policy_matrix=true")
