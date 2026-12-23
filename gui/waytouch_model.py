"""Pure profile / control model helpers for the WayTouch desktop backend.

Keeping the schema-v2 control model in a Qt-free module makes it directly
unit-testable and keeps ``waytouch.py`` focused on process and IPC handling.
The Rust host owns the authoritative validation; the rules mirrored here
exist to give the editor immediate, precise feedback while dragging controls.
"""

from __future__ import annotations

import copy
import math
import re
from typing import Any

SCHEMA_VERSION = 2
MAX_CONTROLS = 64
MAX_ID_LENGTH = 40
MAX_MACRO_STEPS = 16

RESERVED_KEY_CODES = frozenset({1, 29, 56, 59, 60, 97, 100})  # Esc, Ctrl, Alt, F1, F2
KEY_CODE_RANGE = (0, 767)
MOUSE_CODE_RANGE = (272, 287)

# Control types executed by the Rust input engine.
IMPLEMENTED_TYPES = (
    "tap",
    "repeat_tap",
    "dpad",
    "aim",
    "swipe",
    "zoom",
    "macro",
    "multi_action",
)
# Types present in the schema but intentionally not implemented yet.
RESERVED_TYPES = ("free_look", "moba_dpad", "moba_skill", "tilt", "gamepad_button")

CONTROL_TYPE_LABELS = {
    "tap": "Tap Spot",
    "repeat_tap": "Repeated Tap",
    "dpad": "D-Pad",
    "aim": "Aim / Camera",
    "swipe": "Swipe",
    "zoom": "Zoom",
    "macro": "Macro",
    "multi_action": "Multi-action",
}

# Toolbox order used by the Controls Editor.
TOOLBOX_TYPES = (
    "tap",
    "repeat_tap",
    "dpad",
    "aim",
    "swipe",
    "zoom",
    "macro",
)

PREFERRED_KEYS = (
    33, 18, 16, 19, 34, 57, 42, 15, 46, 47, 45, 44, 2, 3, 4, 5,
)
PREFERRED_MOUSE_BUTTONS = tuple(range(272, 288))


class ModelError(ValueError):
    """Raised when a control or profile edit violates the schema."""


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def valid_normalized(point: Any) -> bool:
    return (
        isinstance(point, (list, tuple))
        and len(point) == 2
        and all(is_number(value) and 0.0 <= float(value) <= 1.0 for value in point)
    )


def valid_trigger(source: Any, code: Any) -> bool:
    if not isinstance(code, int) or isinstance(code, bool):
        return False
    if source == "key":
        return KEY_CODE_RANGE[0] <= code <= KEY_CODE_RANGE[1] and code not in RESERVED_KEY_CODES
    if source == "mouse":
        return MOUSE_CODE_RANGE[0] <= code <= MOUSE_CODE_RANGE[1]
    return False


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "profile"


def unique_id(base: str, taken: set[str]) -> str:
    base = base.strip()[:MAX_ID_LENGTH]
    if base and base not in taken:
        return base
    stem = base[: MAX_ID_LENGTH - 4] if base else "control"
    suffix = 2
    while f"{stem}_{suffix}" in taken:
        suffix += 1
    return f"{stem}_{suffix}"


def default_control_size(kind: str) -> list[float]:
    if kind == "dpad":
        return [0.24, 0.24]
    if kind in ("swipe", "macro", "multi_action"):
        return [0.12, 0.12]
    if kind == "zoom":
        return [0.2, 0.12]
    return [0.07, 0.07]


def control_triggers(control: dict[str, Any]) -> list[tuple[str, int]]:
    """Physical triggers a control listens to (aim is driven by mouse.look)."""
    kind = control.get("type")
    if kind == "aim":
        return []
    if kind == "dpad":
        keys = (control.get("config") or {}).get("keys")
        if isinstance(keys, dict):
            out: list[tuple[str, int]] = []
            for direction in ("up", "left", "down", "right"):
                code = keys.get(direction)
                if isinstance(code, int) and not isinstance(code, bool):
                    out.append(("key", code))
            return out
        return []
    binding = control.get("binding") or {}
    source, code = binding.get("source"), binding.get("code")
    if source in ("key", "mouse") and isinstance(code, int) and not isinstance(code, bool):
        return [(source, code)]
    return []


def all_triggers(controls: list[dict[str, Any]], exclude_id: str | None = None) -> set[tuple[str, int]]:
    triggers: set[tuple[str, int]] = set()
    for control in controls:
        if not isinstance(control, dict) or control.get("id") == exclude_id:
            continue
        triggers.update(control_triggers(control))
    return triggers


def next_trigger(
    controls: list[dict[str, Any]],
    *,
    prefer_mouse: bool = False,
    exclude_id: str | None = None,
    movement_codes: set[int] | None = None,
) -> dict[str, Any] | None:
    """Find an unused physical trigger for a new control."""
    used = all_triggers(controls, exclude_id)
    movement = movement_codes or set()
    key_candidates = list(PREFERRED_KEYS) + [
        code
        for code in range(1, 768)
        if code not in PREFERRED_KEYS and code not in PREFERRED_MOUSE_BUTTONS
    ]

    def pick_key() -> dict[str, Any] | None:
        for code in key_candidates:
            if ("key", code) in used:
                continue
            if code in RESERVED_KEY_CODES or code in movement:
                continue
            return {"source": "key", "code": code}
        return None

    def pick_mouse() -> dict[str, Any] | None:
        for code in PREFERRED_MOUSE_BUTTONS:
            if ("mouse", code) not in used:
                return {"source": "mouse", "code": code}
        return None

    if prefer_mouse:
        return pick_mouse() or pick_key()
    return pick_key() or pick_mouse()


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _aim_control_from_mouse(mouse: dict[str, Any], control_id: str) -> dict[str, Any]:
    look = mouse.get("look") if isinstance(mouse.get("look"), dict) else {}
    bounds = look.get("touch_bounds")
    if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and all(is_number(v) for v in bounds)):
        bounds = [0.52, 0.06, 0.98, 0.94]
    left, top, right, bottom = (float(v) for v in bounds)
    activation = "toggle" if look.get("activation_mode") == "toggle" else "hold"
    return {
        "id": control_id,
        "type": "aim",
        "label": "Aim / Camera",
        "position": [_clamp01((left + right) / 2), _clamp01((top + bottom) / 2)],
        "size": [max(0.01, min(1.0, abs(right - left))), max(0.01, min(1.0, abs(bottom - top)))],
        "binding": {"source": "mouse", "code": int(look.get("hold_button", 273))},
        "activation": activation,
        "visible": True,
        "enabled": True,
        "opacity": 0.5,
    }


def migrate_legacy_controls(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive schema-v2 controls from a version-1 movement/buttons profile."""
    controls: list[dict[str, Any]] = []
    buttons = data.get("buttons") if isinstance(data.get("buttons"), list) else []
    movement = data.get("movement") if isinstance(data.get("movement"), dict) else {}
    taken = {str(button.get("name")) for button in buttons if isinstance(button, dict)}
    dpad_id = unique_id("movement", taken)
    taken.add(dpad_id)
    radius = movement.get("radius") if is_number(movement.get("radius")) else 0.07
    keys = movement.get("keys") if isinstance(movement.get("keys"), dict) else {}
    dpad = {
        "id": dpad_id,
        "type": "dpad",
        "label": "Movement",
        "position": list(movement.get("center", [0.16, 0.78])),
        "size": [max(0.01, min(1.0, float(radius) * 2)), max(0.01, min(1.0, float(radius) * 2))],
        "binding": {},
        "activation": "hold",
        "visible": True,
        "enabled": True,
        "opacity": 0.5,
        "config": {
            "keys": {direction: int(keys.get(direction, fallback)) for direction, fallback in
                     (("up", 17), ("left", 30), ("down", 31), ("right", 32))},
            "radius": float(radius),
            "diagonal_normalize": True,
        },
    }
    controls.append(dpad)
    for button in buttons:
        if not isinstance(button, dict):
            continue
        name = str(button.get("name", "")).strip()
        if not name:
            continue
        position = button.get("position")
        controls.append({
            "id": name,
            "type": "tap",
            "label": name.replace("_", " ").title(),
            "position": list(position) if valid_normalized(position) else [0.5, 0.5],
            "size": [0.07, 0.07],
            "binding": {"source": button.get("source", "key"), "code": int(button.get("code", 57))},
            "activation": "hold",
            "visible": True,
            "enabled": True,
            "opacity": 0.6,
        })
    mouse = data.get("mouse") if isinstance(data.get("mouse"), dict) else {}
    look = mouse.get("look") if isinstance(mouse.get("look"), dict) else {}
    if look.get("enabled", True):
        aim_id = unique_id("camera", taken)
        controls.append(_aim_control_from_mouse(mouse, aim_id))
    return controls


def sync_aim_control(data: dict[str, Any]) -> None:
    """Mirror the authoritative mouse.look camera engine into the aim control."""
    controls = data.get("controls")
    if not isinstance(controls, list):
        return
    mouse = data.get("mouse") if isinstance(data.get("mouse"), dict) else {}
    look = mouse.get("look") if isinstance(mouse.get("look"), dict) else {}
    index = next(
        (i for i, control in enumerate(controls) if isinstance(control, dict) and control.get("type") == "aim"),
        None,
    )
    if not look.get("enabled", True):
        if index is not None:
            controls.pop(index)
        return
    bounds = look.get("touch_bounds")
    if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and all(is_number(v) for v in bounds)):
        bounds = [0.52, 0.06, 0.98, 0.94]
    left, top, right, bottom = (float(v) for v in bounds)
    position = [_clamp01((left + right) / 2), _clamp01((top + bottom) / 2)]
    size = [max(0.01, min(1.0, abs(right - left))), max(0.01, min(1.0, abs(bottom - top)))]
    activation = "toggle" if look.get("activation_mode") == "toggle" else "hold"
    binding = {"source": "mouse", "code": int(look.get("hold_button", 273))}
    if index is not None:
        control = controls[index]
        control["position"] = position
        control["size"] = size
        control["binding"] = binding
        control["activation"] = activation
        if not str(control.get("label", "")).strip():
            control["label"] = "Aim / Camera"
        return
    taken = {str(control.get("id")) for control in controls if isinstance(control, dict)}
    aim_id = unique_id("camera", taken)
    controls.append(_aim_control_from_mouse(mouse, aim_id))


def project_legacy(data: dict[str, Any]) -> None:
    """Project tap/dpad controls onto the legacy buttons/movement fields."""
    controls = data.get("controls")
    if not isinstance(controls, list) or not controls:
        return
    movement = data.get("movement")
    if not isinstance(movement, dict):
        movement = {}
        data["movement"] = movement
    dpad = next((c for c in controls if isinstance(c, dict) and c.get("type") == "dpad"), None)
    if dpad is not None:
        if valid_normalized(dpad.get("position")):
            movement["center"] = [float(v) for v in dpad["position"]]
        config = dpad.get("config") if isinstance(dpad.get("config"), dict) else {}
        if is_number(config.get("radius")):
            movement["radius"] = float(config["radius"])
        keys = config.get("keys")
        if isinstance(keys, dict) and all(isinstance(keys.get(d), int) for d in ("up", "left", "down", "right")):
            movement["keys"] = {d: int(keys[d]) for d in ("up", "left", "down", "right")}
    buttons: list[dict[str, Any]] = []
    for control in controls:
        if not isinstance(control, dict) or control.get("type") != "tap":
            continue
        binding = control.get("binding") if isinstance(control.get("binding"), dict) else {}
        source, code = binding.get("source"), binding.get("code")
        if source in ("key", "mouse") and isinstance(code, int) and not isinstance(code, bool):
            buttons.append({
                "name": str(control.get("id", "")),
                "source": source,
                "code": int(code),
                "position": [float(v) for v in control.get("position", [0.5, 0.5])],
            })
    data["buttons"] = buttons


def sync_scheme_mirror(data: dict[str, Any]) -> None:
    """Keep ``controls`` and the active entry of ``schemes`` identical."""
    controls = data.get("controls")
    schemes = data.get("schemes")
    if not isinstance(controls, list) or not isinstance(schemes, list) or not schemes:
        return
    active_id = data.get("active_scheme")
    for scheme in schemes:
        if isinstance(scheme, dict) and scheme.get("id") == active_id:
            scheme["controls"] = copy.deepcopy(controls)
            return
    first = next((s for s in schemes if isinstance(s, dict)), None)
    if first is not None:
        first["controls"] = copy.deepcopy(controls)
        data["active_scheme"] = str(first.get("id", "default"))


def sync_profile(data: dict[str, Any]) -> None:
    """Re-establish derived fields after any profile mutation."""
    if not isinstance(data.get("controls"), list):
        data["controls"] = []
    sync_aim_control(data)
    project_legacy(data)
    sync_scheme_mirror(data)


def apply_android_layout(data: dict[str, Any], layout: dict[str, Any]) -> None:
    """Apply an Android layout snapshot to the control model in place.

    Mirrors the Rust ``apply_layout`` rules: tap controls and the D-Pad follow
    the Android edit, other control types are preserved.
    """
    movement = layout.get("movement")
    buttons = layout.get("buttons")
    if not isinstance(movement, dict) or not isinstance(buttons, list):
        raise ModelError("Android layout requires movement and buttons")
    center = movement.get("center")
    radius = movement.get("radius")
    if not valid_normalized(center) or not is_number(radius) or not (0.001 <= float(radius) <= 0.5):
        raise ModelError("Android layout has an invalid movement centre or radius")
    controls = data.setdefault("controls", [])
    existing_taps = {c.get("id"): c for c in controls if isinstance(c, dict) and c.get("type") == "tap"}
    next_taps: list[dict[str, Any]] = []
    names: set[str] = set()
    for item in buttons:
        if not isinstance(item, dict):
            raise ModelError("Android layout contains an invalid button")
        name = str(item.get("name", "")).strip()
        position = item.get("position")
        if not name or len(name) > MAX_ID_LENGTH or name in names or not valid_normalized(position):
            raise ModelError("Android layout contains an invalid or duplicate button")
        names.add(name)
        previous = existing_taps.get(name)
        source = item.get("source", (previous or {}).get("binding", {}).get("source"))
        code = item.get("code", (previous or {}).get("binding", {}).get("code"))
        if source not in ("key", "mouse") or not isinstance(code, int) or isinstance(code, bool):
            raise ModelError(f"new Android button '{name}' must define its input source and code")
        if previous is not None:
            control = copy.deepcopy(previous)
        else:
            control = make_control("tap", name, [float(position[0]), float(position[1])], data)
        control["position"] = [float(position[0]), float(position[1])]
        control["binding"] = {"source": source, "code": int(code)}
        next_taps.append(control)

    dpad = next((c for c in controls if isinstance(c, dict) and c.get("type") == "dpad"), None)
    if dpad is None:
        taken = {str(c.get("id")) for c in controls if isinstance(c, dict)} | names
        dpad = make_control("dpad", unique_id("movement", taken), [float(center[0]), float(center[1])], data)
        controls.append(dpad)
    dpad["position"] = [float(center[0]), float(center[1])]
    dpad.setdefault("config", {})["radius"] = float(radius)
    if isinstance(movement.get("keys"), dict):
        keys = movement["keys"]
        if all(isinstance(keys.get(d), int) for d in ("up", "left", "down", "right")):
            dpad["config"]["keys"] = {d: int(keys[d]) for d in ("up", "left", "down", "right")}

    merged: list[dict[str, Any]] = []
    used_taps: set[str] = set()
    for control in controls:
        if not isinstance(control, dict):
            continue
        kind = control.get("type")
        if kind == "dpad":
            if control is dpad:
                merged.append(control)
            continue
        if kind == "tap":
            updated = next((t for t in next_taps if t["id"] == control.get("id")), None)
            if updated is not None:
                merged.append(updated)
                used_taps.add(updated["id"])
            continue
        if kind == "aim" and control.get("id") in names:
            clone = copy.deepcopy(control)
            taken = {str(c.get("id")) for c in controls if isinstance(c, dict)} | names
            clone["id"] = unique_id(f"{control['id']}_camera", taken)
            merged.append(clone)
            continue
        merged.append(control)
    for tap in next_taps:
        if tap["id"] not in used_taps:
            merged.append(tap)
    data["controls"] = merged
    sync_profile(data)


def make_control(kind: str, control_id: str, position: list[float], data: dict[str, Any]) -> dict[str, Any]:
    """Create a new control with sensible, engine-valid defaults."""
    if kind not in IMPLEMENTED_TYPES:
        raise ModelError(f"control type '{kind}' is not available in this release")
    controls = data.get("controls") if isinstance(data.get("controls"), list) else []
    movement = data.get("movement") if isinstance(data.get("movement"), dict) else {}
    movement_keys = movement.get("keys") if isinstance(movement.get("keys"), dict) else {}
    movement_codes = {int(v) for v in movement_keys.values() if isinstance(v, int)}
    x = _clamp01(position[0] if len(position) > 0 and is_number(position[0]) else 0.5)
    y = _clamp01(position[1] if len(position) > 1 and is_number(position[1]) else 0.5)
    base: dict[str, Any] = {
        "id": control_id,
        "type": kind,
        "label": CONTROL_TYPE_LABELS.get(kind, kind.replace("_", " ").title()),
        "position": [x, y],
        "size": default_control_size(kind),
        "binding": {},
        "activation": "hold",
        "visible": True,
        "enabled": True,
        "opacity": 0.6,
    }
    if kind == "dpad":
        base["opacity"] = 0.5
        keys = {
            direction: int(movement_keys.get(direction, fallback))
            for direction, fallback in (("up", 17), ("left", 30), ("down", 31), ("right", 32))
        }
        base["config"] = {"keys": keys, "radius": 0.12, "diagonal_normalize": True}
        base["size"] = [0.24, 0.24]
        return base
    if kind == "aim":
        mouse = data.get("mouse") if isinstance(data.get("mouse"), dict) else {}
        aim = _aim_control_from_mouse(mouse, control_id)
        aim["label"] = base["label"]
        return aim
    if kind == "zoom":
        base["activation"] = "pulse"
        base["config"] = {
            "center": [x, y],
            "axis": "horizontal",
            "direction": "in",
            "half_gap": 0.06,
            "spread": 0.12,
            "duration_ms": 200,
            "wheel": True,
        }
        return base
    if kind == "swipe":
        base["activation"] = "pulse"
        start = [_clamp01(x - 0.14), y]
        end = [_clamp01(x + 0.14), y]
        base["config"] = {
            "start": start,
            "end": end,
            "duration_ms": 300,
            "continuous": False,
        }
        trigger = next_trigger(controls, movement_codes=movement_codes)
        if trigger:
            base["binding"] = trigger
        return base
    if kind == "repeat_tap":
        base["activation"] = "hold"
        base["config"] = {"interval_ms": 100, "max_rate_hz": 25.0, "pulse_ms": 35}
        trigger = next_trigger(controls, movement_codes=movement_codes)
        if trigger:
            base["binding"] = trigger
        return base
    if kind in ("macro", "multi_action"):
        base["activation"] = "hold"
        base["config"] = {
            "steps": [
                {"position": [x, y], "duration_ms": 60, "delay_ms": 0},
                {"position": [_clamp01(x + 0.08), y], "duration_ms": 60, "delay_ms": 0},
            ]
        }
        trigger = next_trigger(controls, movement_codes=movement_codes)
        if trigger:
            base["binding"] = trigger
        return base
    # tap
    trigger = next_trigger(controls, movement_codes=movement_codes)
    if trigger:
        base["binding"] = trigger
    base["config"] = {"touch_duration_ms": 60}
    return base


def blank_profile(profile_name: str) -> dict[str, Any]:
    """A fresh, runnable-once-devices-discovered schema v2 profile."""
    keys = {"up": 17, "left": 30, "down": 31, "right": 32}
    mouse = {
        "enabled": True,
        "cursor_speed": 2.0,
        "native_buttons": True,
        "cursor": {
            "enabled": True, "style": "crosshair", "size": 28.0,
            "color": "#ff3158", "hide_while_aiming": True,
        },
        "look": {
            "enabled": True, "mode": "touch_drag", "hold_button": 273,
            "activation_mode": "toggle", "hold_button_passthrough": True,
            "sensitivity_x": 1.4, "sensitivity_y": 1.4, "invert_y": False,
            "smoothing": 0.0, "deadzone": 0.0, "rate_cap_hz": 240,
            "acceleration": {"enabled": False, "threshold": 1.2, "max_gain": 2.5, "exponent": 1.35},
            "touch_anchor": [0.74, 0.5], "touch_bounds": [0.46, 0.05, 0.98, 0.95],
            "touch_scale": 1.0, "edge_recenter": True,
        },
    }
    data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "profile_name": profile_name,
        "game": profile_name,
        "layout_revision": 0,
        "display": {"width": 1920, "height": 1080, "rotation": 0},
        "devices": {"keyboard": [], "mouse": [], "suppress": []},
        "game_controls": {"enabled": True, "show_overlay": True, "overlay_opacity": 0.6},
        "movement": {"center": [0.17, 0.72], "radius": 0.12, "keys": keys},
        "mouse": mouse,
        "buttons": [],
        "controls": [
            {
                "id": "movement", "type": "dpad", "label": "Movement",
                "position": [0.17, 0.72], "size": [0.24, 0.24], "binding": {},
                "activation": "hold", "visible": True, "enabled": True, "opacity": 0.5,
                "config": {"keys": dict(keys), "radius": 0.12, "diagonal_normalize": True},
            },
        ],
    }
    sync_profile(data)
    return data


def validate_control(control: dict[str, Any], others: list[dict[str, Any]]) -> None:
    """Mirror the Rust host's per-control validation with precise messages."""
    if not isinstance(control, dict):
        raise ModelError("Control must be a JSON object.")
    control_id = str(control.get("id", ""))
    if not control_id or len(control_id) > MAX_ID_LENGTH or control_id != control_id.strip():
        raise ModelError(
            f"Control ids must be non-empty, trimmed and at most {MAX_ID_LENGTH} characters."
        )
    if any(isinstance(other, dict) and other.get("id") == control_id for other in others):
        raise ModelError("Control ids must be unique.")
    kind = control.get("type")
    if kind not in IMPLEMENTED_TYPES:
        raise ModelError(f"Control type '{kind}' is not available in this release.")
    if kind == "aim" and any(isinstance(o, dict) and o.get("type") == "aim" for o in others):
        raise ModelError("A profile can define at most one Aim / Camera control.")
    if not valid_normalized(control.get("position")):
        raise ModelError("Control position must be two normalized coordinates in [0, 1].")
    size = control.get("size")
    if not (
        isinstance(size, (list, tuple)) and len(size) == 2
        and all(is_number(part) and 0.0 < float(part) <= 1.0 for part in size)
    ):
        raise ModelError("Control size must be two values in (0, 1].")
    opacity = control.get("opacity", 0.6)
    if not is_number(opacity) or not 0.0 <= float(opacity) <= 1.0:
        raise ModelError("Opacity must be between 0 and 1.")

    binding = control.get("binding") if isinstance(control.get("binding"), dict) else {}
    source, code = binding.get("source"), binding.get("code")
    if (source is None) != (code is None):
        raise ModelError("Binding source and code must be supplied together.")
    if source is not None and not valid_trigger(source, code):
        raise ModelError("This input code is invalid or reserved.")
    used = all_triggers(others)
    for trigger in control_triggers(control):
        if trigger in used:
            raise ModelError("This input code is invalid or already assigned.")

    config = control.get("config") if isinstance(control.get("config"), dict) else {}

    def opt_number(key: str) -> float | None:
        value = config.get(key)
        if value is None:
            return None
        if not is_number(value):
            raise ModelError(f"config.{key} must be a number.")
        return float(value)

    def opt_int(key: str) -> int | None:
        value = config.get(key)
        if value is None:
            return None
        if not isinstance(value, int) or isinstance(value, bool):
            raise ModelError(f"config.{key} must be an integer.")
        return int(value)

    if kind == "tap":
        if source is None:
            raise ModelError("Tap controls need a keyboard or mouse binding.")
        duration = opt_int("touch_duration_ms")
        if duration is not None and not 1 <= duration <= 2000:
            raise ModelError("config.touch_duration_ms must be in [1, 2000].")
    elif kind == "repeat_tap":
        if source is None:
            raise ModelError("Repeated tap controls need a keyboard or mouse binding.")
        interval = opt_int("interval_ms")
        rate = opt_number("max_rate_hz")
        pulse = opt_int("pulse_ms")
        if interval is not None and not 20 <= interval <= 5000:
            raise ModelError("config.interval_ms must be in [20, 5000].")
        if rate is not None and not 1.0 <= rate <= 50.0:
            raise ModelError("config.max_rate_hz must be in [1, 50].")
        effective = max(interval or 100, math.ceil(1000.0 / (rate or 25.0)))
        if pulse is not None and not 5 <= pulse <= effective:
            raise ModelError("config.pulse_ms must be in [5, effective interval].")
    elif kind == "dpad":
        keys = config.get("keys")
        if not isinstance(keys, dict) or not all(
            isinstance(keys.get(direction), int)
            and not isinstance(keys.get(direction), bool)
            and valid_trigger("key", keys.get(direction))
            for direction in ("up", "left", "down", "right")
        ):
            raise ModelError("D-Pad controls require config.keys with four valid direction keys.")
        if len({keys[d] for d in ("up", "left", "down", "right")}) != 4:
            raise ModelError("D-Pad direction keys must be unique.")
        radius = opt_number("radius")
        if radius is not None and not 0.001 <= radius <= 0.5:
            raise ModelError("config.radius must be in [0.001, 0.5].")
    elif kind == "swipe":
        if source is None:
            raise ModelError("Swipe controls need a keyboard or mouse binding.")
        if not valid_normalized(config.get("start")) or not valid_normalized(config.get("end")):
            raise ModelError("Swipe controls require normalized config.start and config.end.")
        duration = opt_int("duration_ms")
        if duration is not None and not 20 <= duration <= 10_000:
            raise ModelError("config.duration_ms must be in [20, 10000].")
    elif kind == "zoom":
        center = config.get("center", [0.5, 0.5])
        if not valid_normalized(center):
            raise ModelError("Zoom centre must be normalized to [0, 1].")
        half_gap = opt_number("half_gap")
        spread = opt_number("spread")
        if half_gap is not None and not 0.005 <= half_gap <= 0.25:
            raise ModelError("config.half_gap must be in [0.005, 0.25].")
        if spread is not None and not 0.01 <= spread <= 0.5:
            raise ModelError("config.spread must be in [0.01, 0.5].")
        if (half_gap if half_gap is not None else 0.06) + (spread if spread is not None else 0.12) > 0.5:
            raise ModelError("Zoom half_gap + spread must not exceed 0.5.")
        duration = opt_int("duration_ms")
        if duration is not None and not 20 <= duration <= 2000:
            raise ModelError("config.duration_ms must be in [20, 2000].")
        if config.get("axis") not in (None, "horizontal", "vertical"):
            raise ModelError("config.axis must be horizontal or vertical.")
        if config.get("direction") not in (None, "in", "out"):
            raise ModelError("config.direction must be in or out.")
        if not bool(config.get("wheel", False)) and source is None:
            raise ModelError("Zoom controls need a binding or config.wheel = true.")
    elif kind in ("macro", "multi_action"):
        if source is None:
            raise ModelError("Macro controls need a keyboard or mouse binding.")
        steps = config.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_MACRO_STEPS:
            raise ModelError(f"config.steps must contain 1 to {MAX_MACRO_STEPS} steps.")
        total = 0
        for index, step in enumerate(steps):
            if not isinstance(step, dict) or not valid_normalized(step.get("position")):
                raise ModelError(f"Macro step {index} needs a normalized position.")
            duration = step.get("duration_ms", 60)
            delay = step.get("delay_ms", 0)
            if not isinstance(duration, int) or isinstance(duration, bool) or not 10 <= duration <= 5000:
                raise ModelError(f"Macro step {index} duration_ms must be in [10, 5000].")
            if not isinstance(delay, int) or isinstance(delay, bool) or not 0 <= delay <= 5000:
                raise ModelError(f"Macro step {index} delay_ms must be in [0, 5000].")
            total += duration + delay
        if total > 60_000:
            raise ModelError("Macro total runtime must not exceed 60 seconds.")


def overlay_payload(profile: dict[str, Any], show: bool, key_labeler=None) -> dict[str, Any]:
    """Build the passive Android overlay payload (see docs/PROTOCOL.md §4.1).

    Pure presentation data: normalised footprints, key labels and the global
    show/enabled/opacity switches. The Android overlay never feeds input back.
    """
    game_controls = profile.get("game_controls") if isinstance(profile.get("game_controls"), dict) else {}
    controls = profile.get("controls") if isinstance(profile.get("controls"), list) else []
    display = profile.get("display") if isinstance(profile.get("display"), dict) else {}
    width = float(display.get("width", 1920) or 1920)
    height = float(display.get("height", 1080) or 1080)
    min_dim = max(1.0, min(width, height))
    label = key_labeler or (lambda _code, _source: "")
    look = {}
    mouse = profile.get("mouse")
    if isinstance(mouse, dict) and isinstance(mouse.get("look"), dict):
        look = mouse["look"]

    items: list[dict[str, Any]] = []
    for control in controls:
        if not isinstance(control, dict):
            continue
        kind = control.get("type")
        if kind not in IMPLEMENTED_TYPES:
            continue
        control_id = str(control.get("id", "")).strip()
        if not control_id:
            continue
        position = control.get("position")
        if not valid_normalized(position):
            continue
        size = control.get("size")
        if not (
            isinstance(size, (list, tuple)) and len(size) == 2
            and all(is_number(v) and 0.0 < float(v) <= 1.0 for v in size)
        ):
            size = default_control_size(kind)
        w, h = float(size[0]), float(size[1])
        config = control.get("config") if isinstance(control.get("config"), dict) else {}
        binding = control.get("binding") if isinstance(control.get("binding"), dict) else {}
        source, code = binding.get("source"), binding.get("code")
        key = ""

        def binding_label() -> str:
            if source in ("key", "mouse") and isinstance(code, int) and not isinstance(code, bool):
                return str(label(code, source))
            return ""

        if kind in ("tap", "repeat_tap", "macro", "multi_action", "swipe"):
            key = binding_label()
        elif kind == "dpad":
            radius = config.get("radius")
            if not is_number(radius):
                radius = 0.12
            radius = max(0.001, min(0.5, float(radius)))
            w = max(0.01, min(1.0, 2.0 * radius * min_dim / width))
            h = max(0.01, min(1.0, 2.0 * radius * min_dim / height))
            keys = config.get("keys") if isinstance(config.get("keys"), dict) else {}
            names = [
                str(label(keys[direction], "key"))
                for direction in ("up", "left", "down", "right")
                if isinstance(keys.get(direction), int)
            ]
            key = " / ".join(name for name in names if name)
        elif kind == "aim":
            hold_button = look.get("hold_button", 273)
            if isinstance(hold_button, int):
                key = str(label(hold_button, "mouse"))
        elif kind == "zoom":
            if bool(config.get("wheel", False)):
                key = "Wheel"
            else:
                key = binding_label()

        item: dict[str, Any] = {
            "id": control_id[:MAX_ID_LENGTH],
            "type": kind,
            "label": str(control.get("label") or control_id)[:60],
            "x": round(float(position[0]), 5),
            "y": round(float(position[1]), 5),
            "w": round(w, 5),
            "h": round(h, 5),
            "key": key[:24],
            "activation": control.get("activation") if control.get("activation") in ("hold", "toggle", "pulse") else "hold",
            "visible": bool(control.get("visible", True)),
            "enabled": bool(control.get("enabled", True)),
        }
        if kind == "dpad":
            item["radius"] = round(max(0.001, min(0.5, float(config.get("radius", 0.12) if is_number(config.get("radius")) else 0.12))), 5)
        items.append(item)

    opacity = game_controls.get("overlay_opacity", 0.6)
    opacity = max(0.0, min(1.0, float(opacity))) if is_number(opacity) else 0.6
    return {
        "show": bool(show),
        "opacity": opacity,
        "enabled": bool(game_controls.get("enabled", True)),
        "controls": items[:MAX_CONTROLS],
    }


_FOREGROUND_LINE_HINTS = (
    "topResumedActivity",
    "mResumedActivity",
    "ResumedActivity",
    "mCurrentFocus",
    "mFocusedApp",
    "mFocusedWindow",
)
_PACKAGE_COMPONENT = re.compile(r"\b([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+)/[A-Za-z0-9_.$]+")
_IGNORED_PACKAGES = frozenset({
    "com.android.systemui",
    "com.android.launcher3",
    "com.android.launcher",
    "com.google.android.apps.nexuslauncher",
    "com.waytouch.editor",
    "com.waytouch",
})


def parse_foreground_package(dumpsys_output: str) -> str:
    """Extract the foreground app package from Android dumpsys output.

    Recognises the ActivityManager ``mResumedActivity`` / ``topResumedActivity``
    forms and WindowManager ``mCurrentFocus`` / ``mFocusedApp`` forms. System
    UI, launchers and WayTouch's own editor are ignored so a profile is only
    selected for a real game/app package. Returns "" when nothing matches.
    """
    if not isinstance(dumpsys_output, str) or not dumpsys_output:
        return ""
    lines = dumpsys_output.splitlines()
    for hint in _FOREGROUND_LINE_HINTS:
        for line in lines:
            if hint not in line:
                continue
            match = _PACKAGE_COMPONENT.search(line)
            if not match:
                continue
            package = match.group(1)
            if package not in _IGNORED_PACKAGES:
                return package
    return ""


def valid_package_name(package: str) -> bool:
    if package == "":
        return True
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+", package))


def overlay_window_alpha(
    control_opacity: float,
    controls_active: bool,
    cursor_active: bool,
    maximum_obscuring_opacity: float,
) -> tuple[float, float]:
    """Policy model for the single merged Android overlay window (2.4.0).

    Returns ``(window_alpha, control_element_alpha)``.

    Android's untrusted-touch filter combines the opacity of every overlapping
    TYPE_APPLICATION_OVERLAY window of the same UID:
    ``combined = 1 - product(1 - window_alpha_i)`` and blocks touches when the
    combined value exceeds ``InputManager.getMaximumObscuringOpacityForTouch()``.
    With one merged window the combined value is the window's own
    ``LayoutParams.alpha``, so it is kept at or below the platform maximum.
    The cursor needs a transparent-path backstop at full weight while active;
    when both are visible the window uses the maximum and the control drawing
    is scaled by ``control_opacity / window_alpha`` so its effective visual
    opacity still equals the requested value (capped at the platform maximum).

    Kotlin: ``EditorService.computePassiveWindowAlpha`` implements the same
    formula with the live value from InputManager.
    """
    maximum = maximum_obscuring_opacity
    if not isinstance(maximum, (int, float)) or not math.isfinite(float(maximum)) or maximum <= 0:
        maximum = 0.8
    maximum = max(0.0, min(1.0, float(maximum)))
    controls = max(0.0, min(1.0, float(control_opacity))) if controls_active else 0.0
    desired = max(controls, 1.0 if cursor_active else 0.0)
    if desired <= 0.0 or maximum <= 0.0:
        return 0.0, 0.0
    window_alpha = max(min(0.01, maximum), min(maximum, desired))
    element_alpha = min(1.0, controls / window_alpha) if controls_active else 0.0
    return window_alpha, element_alpha
