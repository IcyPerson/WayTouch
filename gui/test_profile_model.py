#!/usr/bin/env python3
"""End-to-end checks for the schema v2 control model and profile manager.

Uses a temporary profile directory and the real Rust host validator, so every
saved file is checked by the same code the controller loads.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gui"))

import waytouch  # noqa: E402
import waytouch_model as wtm  # noqa: E402
from waytouch import WayTouchBackend  # noqa: E402


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"FAIL: {message}")


def saved_profile(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def rust_check(path: Path) -> None:
    result = waytouch._run_capture([str(waytouch.HOST), "profile-check", str(path)], timeout=5.0)
    check(result.returncode == 0, f"Rust rejected {path.name}: {result.stdout}")


QCoreApplication([])

with tempfile.TemporaryDirectory(prefix="waytouch-model-test-") as temp_dir:
    temp = Path(temp_dir)
    profiles = temp / "profiles"
    profiles.mkdir()
    waytouch.PROFILE_DIR = profiles
    os.environ["XDG_CONFIG_HOME"] = str(temp / "config")

    # --- 1. Legacy schema v1 profile migrates on load -------------------------
    legacy = {
        "schema_version": 1,
        "display": {"width": 1920, "height": 1080, "rotation": 0},
        "devices": {"keyboard": ["/dev/input/event2"], "mouse": ["/dev/input/event13"], "suppress": []},
        "movement": {
            "center": [0.2, 0.7], "radius": 0.12,
            "keys": {"up": 17, "left": 30, "down": 31, "right": 32},
        },
        "mouse": {"enabled": True, "look": {"enabled": True, "hold_button": 273}},
        "buttons": [
            {"name": "jump", "source": "key", "code": 57, "position": [0.9, 0.7]},
            {"name": "fire", "source": "mouse", "code": 272, "position": [0.85, 0.65]},
        ],
    }
    legacy_path = profiles / "legacy.json"
    legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
    backend = WayTouchBackend(auto_probe=False)
    check(backend.loadProfile(str(legacy_path)), backend.statusMessage)
    profile = backend.profile
    check(profile["schema_version"] == 2, "legacy profile must migrate to schema 2")
    kinds = [control["type"] for control in profile["controls"]]
    check(kinds.count("dpad") == 1 and kinds.count("tap") == 2 and kinds.count("aim") == 1, f"migration kinds: {kinds}")
    check([b["name"] for b in profile["buttons"]] == ["jump", "fire"], "legacy buttons projected from taps")
    check(profile["movement"]["center"] == [0.2, 0.7], "movement projected from dpad")
    check(len(profile["schemes"]) == 1 and profile["active_scheme"] == "default", "migration creates a scheme")
    dpad = next(c for c in profile["controls"] if c["type"] == "dpad")
    check(dpad["config"]["keys"]["up"] == 17 and dpad["config"]["radius"] == 0.12, "dpad carries legacy keys")

    # --- 2. Every implemented control type can be added and validates ----------
    check(backend.addControl("tap", 0.4, 0.4) == "tap", "tap control id")
    check(backend.addControl("repeat_tap", 0.5, 0.4) == "repeat", "repeat control id")
    check(backend.addControl("swipe", 0.5, 0.5) == "swipe", "swipe control id")
    check(backend.addControl("zoom", 0.5, 0.5) == "zoom", "zoom control id")
    check(backend.addControl("macro", 0.6, 0.6) == "macro", "macro control id")
    check(backend.addControl("aim", 0.5, 0.5) == "", "second aim control must be refused")
    check(backend.addControl("moba_dpad", 0.5, 0.5) == "", "reserved control type must be refused")
    controls = {c["id"]: c for c in backend.profile["controls"]}
    triggers = [tuple(t) for c in backend.profile["controls"] for t in wtm.control_triggers(c)]
    check(len(triggers) == len(set(triggers)), "auto-assigned triggers must be unique")
    check("tap" in controls and controls["tap"]["binding"]["code"] not in wtm.RESERVED_KEY_CODES, "tap bound away from hotkeys")
    check(backend.saveProfile(), backend.statusMessage)
    rust_check(legacy_path)
    saved = saved_profile(legacy_path)
    check(saved["schema_version"] == 2 and len(saved["controls"]) == 9, f"saved controls: {len(saved['controls'])}")
    check(any(c["type"] == "zoom" for c in saved["controls"]), "zoom persisted")

    # --- 3. Editing rules ------------------------------------------------------
    tap_id = "tap"
    check(backend.updateControl(tap_id, {"position": [0.31, 0.42], "label": "Interact", "opacity": 0.35}), backend.statusMessage)
    check(backend.updateControl(tap_id, {"position": [1.4, 0.0]}) is False, "out-of-range position must fail")
    check(backend.updateControl(tap_id, {"binding": {"source": "key", "code": 59}}) is False, "F1 is reserved")
    check(backend.updateControl(tap_id, {"binding": {"source": "key", "code": 17}}) is False, "D-Pad key is reserved")
    other = next(c for c in backend.profile["controls"] if c["type"] == "repeat_tap")
    check(
        backend.updateControl(tap_id, {"binding": {"source": other["binding"]["source"], "code": other["binding"]["code"]}}) is False,
        "duplicate trigger must fail",
    )
    check(backend.updateControl(tap_id, {"id": "jump"}) is False, "duplicate id must fail")
    check(backend.updateControl(tap_id, {"activation": "pulse", "config": {"touch_duration_ms": 90}}), backend.statusMessage)
    check(backend.updateControl(tap_id, {"config": {"touch_duration_ms": 99999}}) is False, "bad tap duration must fail")
    check(backend.updateControl("repeat", {"config": {"interval_ms": 10, "max_rate_hz": 50.0}}) is False, "repeat interval below 20 ms must fail")
    check(backend.updateControl("repeat", {"activation": "toggle", "config": {"interval_ms": 80, "max_rate_hz": 20.0, "pulse_ms": 30}}), backend.statusMessage)
    check(backend.updateControl("repeat", {"config": {"pulse_ms": 200}}) is False, "pulse longer than interval must fail")
    check(backend.updateControl("dpad", {"config": {"keys": {"up": 30, "left": 30, "down": 31, "right": 32}}}) is False, "duplicate dpad keys must fail")
    check(backend.updateControl("zoom", {"config": {"half_gap": 0.3, "spread": 0.3}}) is False, "zoom spread beyond 0.5 must fail")
    check(backend.updateControl("zoom", {"config": {"direction": "out", "axis": "vertical", "duration_ms": 250, "wheel": True}}), backend.statusMessage)
    check(backend.updateControl("swipe", {"config": {"start": [0.2, 0.5], "end": [0.8, 0.5], "duration_ms": 180, "continuous": True}}), backend.statusMessage)

    # --- 4. Aim control mirrors mouse.look -------------------------------------
    aim = next(c for c in backend.profile["controls"] if c["type"] == "aim")
    look_before = dict(backend.profile["mouse"]["look"])
    check(backend.updateControl(aim["id"], {"position": [0.6, 0.5], "size": [0.3, 0.4]}), backend.statusMessage)
    look = backend.profile["mouse"]["look"]
    check(all(abs(a - b) < 1e-6 for a, b in zip(look["touch_bounds"], [0.45, 0.3, 0.75, 0.7])), f"aim geometry bounds: {look['touch_bounds']}")
    check(look_before["touch_anchor"] != look["touch_anchor"], "aim drag moves the touch anchor with the region")
    check(backend.updateControl(aim["id"], {"binding": {"source": "key", "code": 33}}) is False, "aim needs a mouse button")
    check(backend.updateControl(aim["id"], {"binding": {"source": "mouse", "code": 274}}), backend.statusMessage)
    check(backend.profile["mouse"]["look"]["hold_button"] == 274, "aim binding mirrors look.hold_button")
    check(backend.updateControl(aim["id"], {"activation": "toggle"}), backend.statusMessage)
    check(backend.profile["mouse"]["look"]["activation_mode"] == "toggle", "aim activation mirrors look.activation_mode")

    # --- 5. Undo / redo with drag transactions ---------------------------------
    position_before = list(next(c for c in backend.profile["controls"] if c["id"] == tap_id)["position"])
    backend.beginEdit()
    check(backend.updateControl(tap_id, {"position": [0.21, 0.31]}), backend.statusMessage)
    check(backend.updateControl(tap_id, {"position": [0.25, 0.35]}), backend.statusMessage)
    backend.commitEdit()
    check(backend.undo(), "undo after transaction")
    check(next(c for c in backend.profile["controls"] if c["id"] == tap_id)["position"] == position_before, "transaction collapses to one undo step")
    check(backend.redo(), "redo after transaction")
    check(next(c for c in backend.profile["controls"] if c["id"] == tap_id)["position"] == [0.25, 0.35], "redo restores dragged position")

    # --- 6. Duplicate / delete ------------------------------------------------
    dup_id = backend.duplicateControl(tap_id)
    check(bool(dup_id) and dup_id != tap_id, "duplicate gets a fresh id")
    dup = next(c for c in backend.profile["controls"] if c["id"] == dup_id)
    others = [c for c in backend.profile["controls"] if c["id"] != dup_id]
    check(tuple(wtm.control_triggers(dup)[0]) not in wtm.all_triggers(others), "duplicate gets a fresh trigger")
    check(backend.deleteControl(dup_id), backend.statusMessage)
    check(all(c["id"] != dup_id for c in backend.profile["controls"]), "deleted control is gone")
    check(backend.deleteControl(aim["id"]), backend.statusMessage)
    check(backend.profile["mouse"]["look"]["enabled"] is False, "removing aim disables camera look")
    backend.setValue("mouse.look.enabled", True)
    check(any(c["type"] == "aim" for c in backend.profile["controls"]), "re-enabling look restores the aim control")

    # --- 7. Control schemes ------------------------------------------------------
    initial_controls = len(backend.profile["controls"])
    scheme_id = backend.addScheme("Stealth")
    check(bool(scheme_id) and backend.activeScheme == scheme_id, "new scheme becomes active")
    check(len(backend.profile["controls"]) == initial_controls, "scheme starts as a copy")
    check(backend.deleteControl(tap_id), backend.statusMessage)
    check(backend.setActiveScheme("default"), backend.statusMessage)
    check(any(c["id"] == tap_id for c in backend.profile["controls"]), "original scheme keeps its controls")
    check(backend.setActiveScheme(scheme_id), backend.statusMessage)
    check(all(c["id"] != tap_id for c in backend.profile["controls"]), "second scheme keeps its own edits")
    check(backend.deleteScheme(scheme_id) is False, "cannot delete the active scheme")
    check(backend.setActiveScheme("default") and backend.renameScheme("default", "Battle Royale"), backend.statusMessage)
    check(backend.deleteScheme(scheme_id), backend.statusMessage)
    check(backend.deleteScheme("default") is False, "last scheme cannot be deleted")

    # --- 8. Profile manager ----------------------------------------------------
    check(backend.saveProfile(), backend.statusMessage)
    check(backend.createProfile("Test Blank", "blank"), backend.statusMessage)
    check(backend.profileName == "test-blank.json", backend.profileName)
    check(any(c["type"] == "aim" for c in backend.profile["controls"]), "blank profile has a camera control")
    check(backend.createProfile("Free Fire Test", "free_fire"), backend.statusMessage)
    fire_controls = {c["id"]: c for c in backend.profile["controls"]}
    expected_fire = {
        "jump": ("key", 57), "reload": ("key", 19), "crouch": ("key", 46),
        "sprint": ("key", 42), "interact": ("key", 33), "weapon_1": ("key", 2),
        "weapon_2": ("key", 3), "fire": ("mouse", 272),
    }
    for name, (source, code) in expected_fire.items():
        check(name in fire_controls, f"Free Fire control {name} missing")
        check(fire_controls[name]["binding"] == {"source": source, "code": code}, f"Free Fire binding for {name}")
    fire_dpad = fire_controls["movement"]
    check(fire_dpad["config"]["keys"] == {"up": 17, "left": 30, "down": 31, "right": 32}, "Free Fire WASD D-Pad")
    camera = fire_controls["camera"]
    check(camera["binding"] == {"source": "mouse", "code": 273}, "Free Fire RMB aim binding")
    check(backend.profile["mouse"]["look"]["mode"] == "touch_drag", "Free Fire camera mode")
    free_fire_path = backend.profilePath
    rust_check(Path(free_fire_path))

    # duplicate / rename / export / import
    check(backend.duplicateProfile(free_fire_path, "Free Fire Alt"), backend.statusMessage)
    alt_path = profiles / "free-fire-alt.json"
    check(alt_path.is_file(), "duplicate file exists")
    check(backend.renameProfile(str(alt_path), "Free Fire Copy"), backend.statusMessage)
    renamed_path = profiles / "free-fire-copy.json"
    check(renamed_path.is_file() and not alt_path.exists(), "rename moves the profile file")
    export_path = temp / "exported" / "my-fire.json"
    check(backend.exportProfile(str(renamed_path), str(export_path)), backend.statusMessage)
    check(export_path.is_file() and saved_profile(export_path)["profile_name"] == "Free Fire Copy", "export writes the profile")
    profiles_before = {p.name for p in profiles.glob("*.json")}
    check(backend.importProfile(str(export_path)), backend.statusMessage)
    imported = [p for p in profiles.glob("*.json") if p.name not in profiles_before]
    check(len(imported) == 1, "import adds one profile file")
    rust_check(imported[0])

    # backup / restore / reset / delete
    backup_dir = backend.backupProfiles()
    check(bool(backup_dir) and Path(backup_dir).is_dir(), "backup directory created")
    check(len(list(Path(backup_dir).glob("*.json"))) >= 4, "backup contains profiles and manifest")
    exported_text = saved_profile(export_path)
    exported_text["profile_name"] = "Tampered"
    exported_text["controls"][0]["position"] = [0.99, 0.99]
    export_path.write_text(json.dumps(exported_text), encoding="utf-8")
    check(backend.importProfile(str(export_path)), "re-import same name creates a suffixed file")
    check(backend.restoreBackup(backup_dir), backend.statusMessage)
    check(any(saved_profile(p).get("profile_name") == "Free Fire Copy" for p in profiles.glob("*.json")), "restore brings back profiles")

    check(backend.loadProfile(free_fire_path), backend.statusMessage)
    check(backend.resetProfile(""), backend.statusMessage)
    reset = saved_profile(Path(free_fire_path))
    check(reset["profile_name"] == "Free Fire Test", "reset keeps the display name")
    template = json.loads((ROOT / "profiles" / "default.json").read_text(encoding="utf-8"))
    check([c["id"] for c in reset["controls"]] == [c["id"] for c in template["controls"]], "reset returns to the template layout")
    check(all(c["id"] != "weapon_1" for c in reset["controls"]), "reset drops Free Fire specific controls")
    check(backend.deleteProfile(free_fire_path) is False, "cannot delete active profile")
    check(backend.saveProfile(), backend.statusMessage)
    target = profiles / "free-fire-copy.json"
    check(backend.deleteProfile(str(target)), backend.statusMessage)
    check(not target.exists(), "deleted profile file is removed")

    # --- 9. Game controls master switch, overlay settings, UI settings ---------
    backend.setGameControlsEnabled(False)
    check(backend.profile["game_controls"]["enabled"] is False, "game controls switch persists in profile")
    backend.setShowOverlay(False)
    backend.setOverlayOpacity(0.25)
    check(backend.profile["game_controls"] == {"enabled": False, "show_overlay": False, "overlay_opacity": 0.25}, "overlay settings stored")
    check(backend.setUiSetting("editor_snap", True) and backend.uiSetting("editor_snap", False) is True, "UI setting stored")
    settings_file = Path(os.environ["XDG_CONFIG_HOME"]) / "waytouch" / "ui.json"
    check(settings_file.is_file() and json.loads(settings_file.read_text())["editor_snap"] is True, "UI settings persisted")

    # --- 10. Editor lifecycle stops background polling --------------------------
    # Simulate the periodic probe timer that auto_probe=True starts.
    backend._status_timer.start()
    backend.setEditorOpen(True)
    check(backend.editorOpen and not backend._status_timer.isActive(), "status polling pauses in the editor")
    backend.setEditorOpen(False)
    check(backend._status_timer.isActive(), "status polling resumes after the editor closes")
    backend._status_timer.stop()

    # --- 11. Android layout merge updates the control model ---------------------
    check(backend.saveProfile(), backend.statusMessage)
    merge_path = profiles / "merge.json"
    merge_path.write_text(json.dumps(legacy), encoding="utf-8")
    check(backend.loadProfile(str(merge_path)), backend.statusMessage)
    envelope = {
        "revision": 7,
        "layout": {
            "movement": {"center": [0.3, 0.65], "radius": 0.15, "keys": {"up": 103, "left": 105, "down": 108, "right": 106}},
            "buttons": [{"name": "jump", "position": [0.7, 0.8], "source": "key", "code": 18}],
        },
    }
    check(backend._merge_android_layout(envelope, merge_path), "Android layout merge")
    merged = saved_profile(merge_path)
    dpad = next(c for c in merged["controls"] if c["type"] == "dpad")
    taps = [c for c in merged["controls"] if c["type"] == "tap"]
    check(dpad["position"] == [0.3, 0.65] and dpad["config"]["keys"]["up"] == 103, "dpad updated from Android")
    check(len(taps) == 1 and taps[0]["id"] == "jump" and taps[0]["binding"]["code"] == 18, "tap controls follow Android")
    check(merged["layout_revision"] == 7, "layout revision updated")
    check(taps[0]["label"] == "Jump", "tap metadata survives the Android layout merge")
    rust_check(merge_path)

    # --- 12. Qt key translation and editor helpers -----------------------------
    check(backend.evdevCodeForQtKey(0x57, "w") == 17, "Qt W -> KEY_W")
    check(backend.evdevCodeForQtKey(0x41, "a") == 30, "Qt A -> KEY_A")
    check(backend.evdevCodeForQtKey(0x20, " ") == 57, "Qt Space -> KEY_SPACE")
    check(backend.evdevCodeForQtKey(0x01000013, "") == 103, "Qt Up -> KEY_UP")
    check(backend.evdevCodeForQtKey(0x01000030, "") == 59, "Qt F1 -> KEY_F1")
    check(backend.evdevCodeForQtKey(0x31, "1") == 2, "Qt 1 -> KEY_1")
    check(backend.evdevCodeForQtKey(0x30, "0") == 11, "Qt 0 -> KEY_0")
    check(backend.evdevCodeForQtKey(0x999999, "") == -1, "unknown Qt key returns -1")
    check(backend.keyNameForEvdev(57, "key") == "Space", "evdev display name")
    check(backend.keyNameForEvdev(272, "mouse") == "Left Click", "mouse display name")

    # discardChanges reverts unsaved edits (editor Cancel).
    check(backend.updateControl("jump", {"position": [0.11, 0.12]}), backend.statusMessage)
    check(backend.dirty is True, "edit marks profile dirty")
    check(backend.discardChanges(), backend.statusMessage)
    jump = next(c for c in backend.profile["controls"] if c["id"] == "jump")
    check(jump["position"] == [0.7, 0.8], "discard restores the saved position")
    check(backend.dirty is False and backend.canUndo is False, "discard clears dirty state and history")

print("PROFILE_MODEL_CHECKS_OK migration=true controls=true aim=true undo=true schemes=true profiles=true layout_merge=true keys=true")
