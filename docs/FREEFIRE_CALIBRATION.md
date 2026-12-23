# Free Fire calibration workflow (2.4.0)

Package: `com.dts.freefireth` (Free Fire MAX: `com.dts.freefiremax`).
Profile: `profiles/free-fire.json` (schema 2, `game_package` set, one scheme
"Battle Royale (WASD + Mouse)").

| Action | Binding |
|---|---|
| Move Forward / Left / Backward / Right | W / A / S / D (D-Pad) |
| Jump | Space |
| Reload | R |
| Crouch | C |
| Sprint | Left Shift |
| Interact | F |
| Weapon 1 / Weapon 2 | 1 / 2 |
| Fire | Mouse Left |
| Aim | Mouse Right (camera activation, F2 toggles Aim lock) |
| Camera | Mouse Movement (`mouse.look`, touch drag) |

## In-editor calibration workflow

Open **Controls Editor → Calibrate** (CalibrationDialog):

1. Start Waydroid, open Free Fire and run `scripts/start-server.sh`.
2. **Sync display from Android** — the backend queries the layout channel's
   `DISPLAY` command and adopts width/height/rotation for the profile, so the
   canvas aspect ratio matches the real game (no hard-coded resolution).
3. **Capture screen** (one shot) or **Start live screen** (non-blocking 1.2 s
   refresh with backoff) and keep the game image visible.
4. Drag/resize each control onto the real button. The control centre is the
   touch point. Grid snap and alignment guides help; Aim region maps to
   `mouse.look.touch_bounds` and dragging moves `touch_anchor` with it.
5. Bind keys with **Bind…** (keyboard keys are translated to Linux evdev
   codes; mouse buttons 272–276). F1/F2/Ctrl/Alt/Esc are reserved.
6. **Save**, close the editor, **Start** the controller, press **F1** to
   capture the mouse and **F2** to toggle Aim lock. `Ctrl+Alt+Esc` is the
   emergency stop.

## What is validated vs not

* Profile schema, bindings, projection to legacy layout, overlay payload keys
  and display sync protocol are covered by automated tests.
* Camera sensitivity and feel inside the real game, and the actual touch
  positions over the Free Fire HUD, require device testing and are **Not
  Tested** in this environment (no Waydroid/Free Fire available). Use
  `scripts/validate-waydroid.sh --game com.dts.freefireth` on the target
  machine and adjust the profile in the editor as needed.
