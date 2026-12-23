# WayTouch protocols and profile format

Version 2.4.0 keeps the transport protocols of 2.1 unchanged and adds profile
schema 2 (see `docs/ARCHITECTURE.md` §2). This file documents the wire
formats that all components share.

## 1. IPC authentication (all channels)

Every loopback channel (27183–27186) starts with one line:

```text
AUTH <64 lowercase hex chars>\n   ->   OK AUTH\n  (or ERR AUTH\n)
```

The 256-bit token is generated per Android service start, stored at
`$XDG_STATE_HOME/waytouch/ipc-token` on the host and readable only by the
Android shell user. The Android cursor endpoint in the editor uses the same
handshake (`authenticateCursorClient`).

## 2. WTCH v2 — touch stream (TCP 27183)

Little-endian binary frames. Header (12 bytes):

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | magic `WTCH` |
| 4 | 1 | version `2` |
| 5 | 1 | action: `0=DOWN`, `1=UP`, `2=MOVE`, `3=CANCEL`, `5=POINTER_DOWN`, `6=POINTER_UP` |
| 6 | 1 | pointer count (1..10) |
| 7 | 1 | action index |
| 8 | 4 | sequence (u32) |

Each pointer (20 bytes): `id u8`, `tool_type u8` (1 finger, 2 stylus, 4 eraser),
`reserved u16 = 0`, `x f32`, `y f32` (Android pixels), `pressure f32 [0..1]`,
`size f32 [0..1]`.

Rules enforced on both sides: unique pointer ids 0..31, ordered active set,
`POINTER_DOWN` adds exactly one id at `action_index`, `MOVE` repeats the active
set in order, `POINTER_UP` removes `action_index`, sequences increment
modulo 2^32. Every frame is acknowledged with `WTOK` + u32 sequence.

The host generates frames from the shared `TouchMapper` pointer set. Timed
controls (pulse taps, repeated taps, swipe, zoom pinch, macro) only change the
timing of frames — the wire format is untouched.

## 3. WTM3 — Android mouse bridge (TCP 27186)

Line protocol, UTF-8:

```text
WTM3 <sequence> <action> <buttonState> <actionButton> <dx> <dy> <hScroll> <vScroll>\n
```

* `sequence` — u64, contiguous, acknowledged by the service.
* `action` — Android `MotionEvent` action mask (7 hover move, 8 scroll,
  9 hover enter, 10 hover exit, 11 button press, 12 button release, 13
  position query).
* `dx`/`dy` — relative motion; `hScroll`/`vScroll` — wheel notches.
* Values are clamped and finite-checked at the host boundary.

`PING` → `PONG` is answered for health probes. When an enabled `zoom` control
has `config.wheel = true`, the host does **not** forward wheel notches to WTM3;
they drive pinch gestures over WTCH instead.

## 4. Layout channel (TCP 27184)

Text protocol, authenticated, JSON payloads:

```text
GET                          -> {"revision":N,"layout":{...}} | NONE
SET <expected> <layoutJSON>  -> OK <revision> | CONFLICT <revision>
SYNC <expected> <new> <json> -> OK <new> | CONFLICT <revision>
SEED <layoutJSON>            -> OK 0 | CONFLICT <revision>
DISPLAY                      -> {"width":W,"height":H,"rotation":R}   (used by Sync display from Android)
PING                         -> PONG
```

`layout` is unchanged from schema 1 and strictly normalised by the Android
service:

```json
{
  "movement": {
    "center": [0.17, 0.72],
    "radius": 0.12,
    "keys": { "up": 17, "left": 30, "down": 31, "right": 32 }
  },
  "buttons": [
    { "name": "jump", "position": [0.93, 0.72], "source": "key", "code": 57 }
  ]
}
```

Validation: normalised centre/radius in `(0.001, 0.5]`, unique button names
(≤ 40 characters), unique source/code triggers, key codes ≤ 767 excluding
`Esc/Ctrl/Alt/F1/F2`, mouse codes 272..287. Revisions are monotonic and every
mutation is compare-and-swap; the Android service persists the latest snapshot
atomically. On the host the layout is projected from/into the schema 2 control
model (`dpad` + `tap`), without changing this payload.

### 4.1 Passive controls overlay (2.3.0, same authenticated channel)

The layout channel also carries a presentation-only overlay snapshot so the
Android editor service can draw key labels over the running game. The commands
are additive; clients that never send them keep the 2.2 behaviour.

```text
OVERLAY <revision> <overlayJSON>  -> OK <revision> | CONFLICT <revision> | ERR ...
OVERLAY_GET                       -> {"revision":N,"overlay":{...}} | NONE
```

* `revision` — positive integer, strictly monotonic. A frame at the same
  revision with identical payload is idempotent (`OK`); any older or
  conflicting frame returns `CONFLICT <current>` and is not applied
  (compare-and-swap, no lost update).
* `overlayJSON` — bounded by the same 1 MiB line limit, validated and
  re-serialised by the Android service:

```json
{
  "show": true,
  "opacity": 0.6,
  "enabled": true,
  "controls": [
    {
      "id": "jump", "type": "tap", "label": "Jump",
      "x": 0.93, "y": 0.72, "w": 0.07, "h": 0.07,
      "key": "Space", "activation": "hold",
      "visible": true, "enabled": true
    },
    {
      "id": "movement", "type": "dpad", "label": "Move",
      "x": 0.17, "y": 0.72, "w": 0.23, "h": 0.23,
      "key": "W / A / S / D", "activation": "hold",
      "visible": true, "enabled": true, "radius": 0.115
    }
  ]
}
```

Validation: at most 64 controls, unique ids (≤ 40 characters), `type` in the
eight implemented control types, `x/y` normalised, `0 < w/h ≤ 1`, `key` ≤ 24
characters, `activation` in `hold|toggle|pulse`, optional `radius` in
`[0.001, 0.5]`. The service persists the latest envelope atomically to
`/data/local/tmp/waytouch-overlay.json` (0600, same-directory temp + rename)
and serves it to the editor service via `OVERLAY_GET`.

The Android editor service polls `OVERLAY_GET` once per second over the
authenticated loopback socket, updates its **single merged** `ControlOverlayView`
(controls + custom cursor since 2.4.0) only when the revision changes, and
attaches one full-screen `TYPE_APPLICATION_OVERLAY` window with
`FLAG_NOT_TOUCHABLE | FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCH_MODAL |
FLAG_LAYOUT_IN_SCREEN | FLAG_LAYOUT_NO_LIMITS | FLAG_FULLSCREEN` while
`show` is true (or the cursor is visible), the full-screen editor is closed and
overlay permission is granted. The window's `LayoutParams.alpha` is
`min(InputManager.getMaximumObscuringOpacityForTouch(), max(opacity,
cursorActive ? 1 : 0))`; because there is only one overlay window per UID the
combined obscuring opacity equals that value. Control drawing is scaled by
`opacity / windowAlpha` so the requested visual opacity is preserved up to the
platform maximum (fallback 0.8 when the API is unavailable, 1.0 before API 31).
The overlay is display-only: it never consumes input events and the Rust input
engine never waits on it. The desktop slider still accepts 0.05–1.0.

## 5. Profile schema 2 (summary)

```json
{
  "schema_version": 2,
  "profile_name": "Free Fire",
  "game": "Free Fire",
  "layout_revision": 1,
  "display": { "width": 1920, "height": 1080, "rotation": 0 },
  "devices": { "keyboard": [], "mouse": [], "suppress": [] },
  "game_controls": { "enabled": true, "show_overlay": true, "overlay_opacity": 0.6 },
  "mouse": { "enabled": true, "cursor_speed": 2.74, "native_buttons": true,
             "cursor": { "...": "..." },
             "look": { "enabled": true, "mode": "touch_drag", "hold_button": 273,
                       "activation_mode": "toggle", "sensitivity_x": 1.6,
                       "sensitivity_y": 1.6, "invert_y": false, "smoothing": 0.0,
                       "deadzone": 0.0, "rate_cap_hz": 240,
                       "acceleration": { "...": "..." },
                       "touch_anchor": [0.74, 0.5],
                       "touch_bounds": [0.46, 0.05, 0.98, 0.95],
                       "touch_scale": 1.0, "edge_recenter": true } },
  "movement": { "...": "derived from the dpad control" },
  "buttons": [ { "...": "derived from tap controls" } ],
  "controls": [
    {
      "id": "movement", "type": "dpad", "label": "Move",
      "position": [0.17, 0.72], "size": [0.23, 0.23],
      "binding": {}, "activation": "hold",
      "visible": true, "enabled": true, "opacity": 0.55,
      "config": {
        "keys": { "up": 17, "left": 30, "down": 31, "right": 32 },
        "radius": 0.115, "diagonal_normalize": true
      }
    }
  ],
  "active_scheme": "default",
  "schemes": [ { "id": "default", "name": "Default", "controls": [ "...": "..." ] } ]
}
```

Input codes accept both numeric evdev codes and canonical names (`KEY_SPACE`,
`BTN_LEFT`) on read; writes always use numbers. Unknown fields are ignored and
a `schema_version` newer than 2 is rejected with an update instruction.
`schema_version` 1 files are migrated in memory on load; the desktop backend
writes schema 2 and keeps a `.bak` copy of the previous file.

### Control types and `config`

| `type` | Required | Optional `config` (defaults) |
|---|---|---|
| `tap` | `binding` | `touch_duration_ms` (60) |
| `repeat_tap` | `binding` | `interval_ms` (100), `max_rate_hz` (25), `pulse_ms` (min(interval/2, 50)) |
| `dpad` | `config.keys` | `radius` (0.07), `diagonal_normalize` (true) |
| `aim` | — | mirrors `mouse.look`; one per profile |
| `swipe` | `binding`, `config.start`, `config.end` | `duration_ms` (300), `continuous` (false) |
| `zoom` | binding or `config.wheel=true` | `center` ([0.5,0.5]), `axis` (horizontal), `direction` (in), `half_gap` (0.06), `spread` (0.12), `duration_ms` (200), `wheel` (false) |
| `macro`, `multi_action` | `binding`, `config.steps` (1..16) | each step `position`, `duration_ms` (60), `delay_ms` (0); total ≤ 60 s |

Reserved types: `free_look`, `moba_dpad`, `moba_skill`, `tilt`,
`gamepad_button` — parseable, rejected by validation.

## 6. Compatibility guarantees

* WTCH v2, WTM3, IPC authentication and layout JSON are byte-compatible with
  2.1.
* Profiles can move between installations as plain JSON. The desktop profile
  manager imports/exports them; backups are directory copies inside the
  profile folder.
* World-writable Android storage: layout snapshots and tokens are written via
  same-directory temp files with 0600 permissions and atomic rename.
