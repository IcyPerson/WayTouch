#!/usr/bin/env python3
"""Checks for 2.3.0 runtime services: overlay payload/protocol, live screen
preview lifecycle and game-package profile detection."""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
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


app = QCoreApplication([])

# --- 1. Overlay payload builder -------------------------------------------------
profile = json.loads((ROOT / "profiles" / "free-fire.json").read_text(encoding="utf-8"))
label = lambda code, source: waytouch.key_name_for_code(int(code), str(source))
payload = wtm.overlay_payload(profile, True, label)
check(payload["show"] is True and payload["enabled"] is True, "overlay switches")
check(abs(payload["opacity"] - profile["game_controls"]["overlay_opacity"]) < 1e-9, "overlay opacity")
by_id = {item["id"]: item for item in payload["controls"]}
check("movement" in by_id and by_id["movement"]["type"] == "dpad", "dpad in overlay payload")
check(by_id["movement"]["radius"] == 0.115, "dpad radius carried")
check("W / A / S / D" == by_id["movement"]["key"], f"dpad key label: {by_id['movement']['key']}")
check(by_id["jump"]["key"] == "Space", f"jump key label: {by_id['jump']['key']}")
check(by_id["fire"]["key"] == "Left Click", f"fire key label: {by_id['fire']['key']}")
check(by_id["camera"]["type"] == "aim" and by_id["camera"]["key"] == "Right Click", "aim overlay entry")
check(all(0.0 <= item["x"] <= 1.0 and 0.0 <= item["y"] <= 1.0 for item in payload["controls"]), "normalized positions")
check(len(payload["controls"]) == len(profile["controls"]), "all implemented controls forwarded")
hidden = wtm.overlay_payload(profile, False, label)
check(hidden["show"] is False, "hidden overlay keeps payload")
# disabled controls and overlay opacity extremes are clamped
profile_copy = json.loads(json.dumps(profile))
profile_copy["game_controls"]["overlay_opacity"] = 5
check(wtm.overlay_payload(profile_copy, True, label)["opacity"] == 1.0, "opacity clamped")

# --- 2. OVERLAY wire protocol against a fake authenticated Android endpoint -----
with tempfile.TemporaryDirectory(prefix="waytouch-overlay-test-") as temp_dir:
    temp = Path(temp_dir)
    token_file = temp / "ipc-token"
    token = "ab" * 32
    token_file.write_text(token, encoding="ascii")
    token_file.chmod(0o600)
    os.environ["WAYTOUCH_IPC_TOKEN_FILE"] = str(token_file)

    received: dict[str, object] = {}
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_socket.bind(("127.0.0.1", 27184))
    server_socket.listen(1)
    server_socket.settimeout(3.0)

    def fake_android() -> None:
        try:
            connection, _ = server_socket.accept()
            with connection:
                reader = connection.makefile("r", encoding="utf-8")
                writer = connection.makefile("w", encoding="utf-8")
                auth = reader.readline().strip()
                received["auth"] = auth
                writer.write("OK AUTH\n")
                writer.flush()
                line = reader.readline().strip()
                received["line"] = line
                if line.startswith("OVERLAY "):
                    parts = line.split(" ", 2)
                    received["revision"] = int(parts[1])
                    received["payload"] = json.loads(parts[2])
                    writer.write(f"OK {parts[1]}\n")
                else:
                    writer.write("ERR unknown command\n")
                writer.flush()
        except OSError:
            pass
        finally:
            server_socket.close()

    server_thread = threading.Thread(target=fake_android, daemon=True)
    server_thread.start()
    backend = WayTouchBackend(auto_probe=False)
    reply = backend._send_overlay_payload(1234, payload)
    server_thread.join(timeout=3.0)
    check(reply == "OK 1234", f"overlay protocol reply: {reply}")
    check(received.get("auth") == f"AUTH {token}", "overlay channel authenticates first")
    check(received.get("revision") == 1234, "overlay revision sent")
    received_payload = received.get("payload")
    check(isinstance(received_payload, dict) and received_payload["show"] is True, "overlay payload sent")
    check(len(received_payload["controls"]) == len(payload["controls"]), "all overlay controls transmitted")
    os.environ.pop("WAYTOUCH_IPC_TOKEN_FILE", None)
    backend.shutdown()

    # --- 3. Live screen preview lifecycle -------------------------------------
    # No adb binary/device exists in this sandbox: stub only the frame spawn,
    # the timer/property/backoff logic stays under test.
    backend._request_screen_preview_frame = lambda: None
    backend.setEditorOpen(True)
    check(backend.setScreenPreviewEnabled(True) is True, "preview can be enabled in the editor")
    check(backend.screenPreviewEnabled is True, "preview property on")
    check(backend._screen_preview_timer.isActive(), "preview timer running")
    backend.setEditorOpen(False)
    check(backend.screenPreviewEnabled is False, "preview stops when editor closes")
    check(not backend._screen_preview_timer.isActive(), "preview timer stopped")
    check(backend.setScreenPreviewEnabled(True) is False, "preview needs the editor open")
    app.processEvents()

    # --- 4. Foreground package parsing ----------------------------------------
    samples = [
        ("  mResumedActivity: ActivityRecord{8f2a1 u0 com.dts.freefireth/.MainActivity t1042}", "com.dts.freefireth"),
        ("topResumedActivity=ActivityRecord{12ab u0 com.dts.freefiremax/com.dts.freefiremax.MainActivity t9}", "com.dts.freefiremax"),
        ("  mCurrentFocus=Window{91f2 u0 com.example.game/com.example.game.Splash}", "com.example.game"),
        ("  mFocusedApp=ActivityRecord{77 u0 com.android.launcher3/.Launcher t1}", ""),
        ("  mResumedActivity: ActivityRecord{5 u0 com.android.systemui/.SystemUIService t2}", ""),
        ("  mCurrentFocus=Window{3 u0 com.waytouch.editor/com.waytouch.editor.MainActivity}", ""),
        ("no activity information here", ""),
        ("", ""),
    ]
    for text, expected in samples:
        actual = wtm.parse_foreground_package(text)
        check(actual == expected, f"parse_foreground_package({text!r}) == {actual!r}, expected {expected!r}")
    check(wtm.valid_package_name("com.dts.freefireth") and wtm.valid_package_name("") and not wtm.valid_package_name("bad package"), "package validation")

    # --- 5. Safe profile auto-switching ---------------------------------------
    profiles = temp / "profiles"
    profiles.mkdir()
    waytouch.PROFILE_DIR = profiles
    os.environ["XDG_CONFIG_HOME"] = str(temp / "config")
    free_fire = json.loads((ROOT / "profiles" / "free-fire.json").read_text(encoding="utf-8"))
    (profiles / "free-fire.json").write_text(json.dumps(free_fire), encoding="utf-8")
    (profiles / "default.json").write_text(json.dumps(json.loads((ROOT / "profiles" / "default.json").read_text(encoding="utf-8"))), encoding="utf-8")
    switcher = WayTouchBackend(auto_probe=False)
    check(switcher.loadProfile(str(profiles / "default.json")), switcher.statusMessage)
    check(switcher.profileGamePackage == "", "default profile has no package")
    check(switcher.setProfilePackage("com.dts.freefireth"), switcher.statusMessage)
    check(switcher.profileGamePackage == "com.dts.freefireth", "package stored")
    check(switcher.setProfilePackage("not a package") is False, "invalid package rejected")
    check(switcher.discardChanges(), "revert package edit")

    # Unknown package keeps the current profile.
    check(switcher._handle_detected_package("com.unknown.game") is False, "unknown package ignored")
    check(switcher.profilePath.endswith("default.json"), "current profile kept for unknown package")

    # Dirty edits block auto switching (profile preserved).
    switcher._last_detected_package = ""
    switcher.updateControl("jump", {"position": [0.5, 0.5]})
    check(switcher.dirty, "edit marks dirty")
    check(switcher._handle_detected_package("com.dts.freefireth") is False, "dirty profile blocks switch")
    check(switcher.profilePath.endswith("default.json"), "dirty profile kept")
    check(switcher.discardChanges(), "discard before next check")
    switcher._last_detected_package = ""

    # While input is captured, the switch is deferred until the release path.
    switcher._preflight_running = True
    check(switcher._handle_detected_package("com.dts.freefireth") is True, "running controller defers switch")
    check(switcher.profilePath.endswith("default.json"), "profile is not switched before input release")
    check(switcher._pending_profile_switch is not None, "pending switch stored")
    switcher._preflight_running = False
    switcher._preflight_cancelled = False
    switcher._finish_pending_profile_switch()
    check(switcher.profilePath.endswith("free-fire.json"), "pending switch loads the mapped profile")
    check(switcher._pending_profile_switch is None, "pending switch cleared")

    # Stopped controller: immediate safe switch back and forth.
    switcher._last_detected_package = ""
    (profiles / "free-fire.json").write_text(json.dumps({**free_fire, "game_package": "com.dts.freefireth"}), encoding="utf-8")
    check(switcher.saveProfile(), switcher.statusMessage)
    check(switcher.loadProfile(str(profiles / "default.json")), switcher.statusMessage)
    switcher._profile["game_package"] = ""
    switcher._last_detected_package = ""
    check(switcher._handle_detected_package("com.dts.freefireth") is True, "immediate switch when stopped")
    check(switcher.profilePath.endswith("free-fire.json"), "matching profile activated")

    # Auto-detection toggle persists in UI settings and runs the polling timer.
    check(switcher.setAutoProfileDetection(True), "enable auto detection")
    check(switcher.autoProfileDetection is True and switcher._detection_timer.isActive(), "detection timer running")
    check(switcher.setAutoProfileDetection(False), "disable auto detection")
    check(switcher.autoProfileDetection is False and not switcher._detection_timer.isActive(), "detection timer stopped")
    app.processEvents()

    # --- 6. Latency stage telemetry parsing (2.4 instrumentation) ------------
    switcher._append_log(
        "TOUCH_STATS count=50 input_coalesced=1 input_dropped=0 tcp_coalesced=2 tcp_dropped=0 "
        "evdev_ack_p50_ms=6.10 evdev_ack_p95_ms=8.20 evdev_ack_p99_ms=9.30 "
        "stage_capture_p50_ms=1.00 stage_capture_p95_ms=1.20 stage_capture_p99_ms=1.30 stage_capture_max_ms=1.50 "
        "stage_mapping_p50_ms=0.20 stage_mapping_p95_ms=0.30 stage_mapping_p99_ms=0.35 stage_mapping_max_ms=0.40 "
        "stage_queue_p50_ms=0.05 stage_queue_p95_ms=0.08 stage_queue_p99_ms=0.09 stage_queue_max_ms=0.10 "
        "stage_transport_p50_ms=4.85 stage_transport_p95_ms=6.62 stage_transport_p99_ms=7.56 stage_transport_max_ms=8.00 "
        "stage_total_p50_ms=6.10 stage_total_p95_ms=8.20 stage_total_p99_ms=9.30 stage_total_max_ms=9.50"
    )
    summary = switcher.latencySummary
    check("evdev→ACK p50 6.10 ms" in summary, f"legacy latency summary kept: {summary}")
    check("Stages p50/p95/p99/max ms" in summary, "stage breakdown shown")
    check("capture 1.00/1.20/1.30/1.50" in summary, f"capture stage values: {summary}")
    check("mapping 0.20/0.30/0.35/0.40" in summary, "mapping stage values")
    check("queue 0.05/0.08/0.09/0.10" in summary, "queue stage values")
    check("transport 4.85/6.62/7.56/8.00" in summary, "transport stage values")
    check("total 6.10/8.20/9.30/9.50" in summary, "total stage values")

    # --- 7. Display sync from Android (calibration) ---------------------------
    os.environ["WAYTOUCH_IPC_TOKEN_FILE"] = str(token_file)
    display_server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    display_server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    display_server.bind(("127.0.0.1", 27184))
    display_server.listen(1)
    display_server.settimeout(3.0)
    display_seen: dict[str, str] = {}

    def fake_display() -> None:
        try:
            # Profile loads queue a background OVERLAY publication; accept a
            # few connections until the DISPLAY query arrives.
            for _ in range(4):
                connection, _ = display_server.accept()
                with connection:
                    reader = connection.makefile("r", encoding="utf-8")
                    display_seen["auth"] = reader.readline().strip()
                    connection.sendall(b"OK AUTH\n")
                    command = reader.readline().strip()
                    if command == "DISPLAY":
                        display_seen["command"] = command
                        reply = json.dumps({"width": 2400, "height": 1080, "rotation": 1}) + "\n"
                    elif command.startswith("OVERLAY "):
                        reply = "OK " + command.split(" ", 2)[1] + "\n"
                    else:
                        display_seen["command"] = command
                        reply = "ERR unknown command\n"
                    connection.sendall(reply.encode("utf-8"))
                    if command == "DISPLAY":
                        break
        except OSError:
            pass
        finally:
            display_server.close()

    display_thread = threading.Thread(target=fake_display, daemon=True)
    display_thread.start()
    switcher.loadProfile(str(profiles / "default.json"))
    before_display = dict(switcher.profile["display"])
    check(before_display != {"width": 2400, "height": 1080, "rotation": 1}, "display starts different")
    check(switcher.syncDisplayFromAndroid() is True, switcher.statusMessage)
    display_thread.join(timeout=3.0)
    check(display_seen.get("auth") == f"AUTH {token}", "display query authenticates")
    check(display_seen.get("command") == "DISPLAY", "display query uses DISPLAY command")
    check(switcher.profile["display"] == {"width": 2400, "height": 1080, "rotation": 1}, "display synced from Android")
    check(switcher.dirty is True, "display sync marks profile dirty")
    check(switcher.discardChanges(), "revert display edit")
    os.environ.pop("WAYTOUCH_IPC_TOKEN_FILE", None)

    # --- 8. Preview backoff and manual profile override ----------------------
    switcher._request_screen_preview_frame = lambda: None
    switcher.setEditorOpen(True)
    switcher.setScreenPreviewEnabled(True)
    base_interval = switcher._screen_preview_base_interval_ms
    check(switcher._screen_preview_timer.interval() == base_interval, "preview starts at base interval")
    switcher._screen_preview_note_failure()
    first_backoff = switcher._screen_preview_timer.interval()
    check(first_backoff > base_interval, f"preview backs off on failure: {first_backoff}")
    switcher._screen_preview_note_failure()
    check(switcher._screen_preview_timer.interval() >= first_backoff, "preview keeps backing off")
    for _ in range(6):
        switcher._screen_preview_note_failure()
    check(switcher._screen_preview_timer.interval() <= 5000, "preview backoff capped at 5 s")
    switcher._screen_preview_note_success()
    check(switcher._screen_preview_timer.interval() == base_interval, "preview interval resets after success")
    switcher.setEditorOpen(False)
    check(switcher.screenPreviewEnabled is False, "preview stops on editor close")

    # Manual override: once the foreground package is known, switching profile
    # by hand is preserved until the foreground package actually changes.
    switcher.loadProfile(str(profiles / "free-fire.json"))
    switcher._last_detected_package = "com.dts.freefireth"
    check(switcher.loadProfile(str(profiles / "default.json")), "manual profile override")
    check(switcher._handle_detected_package("com.dts.freefireth") is False, "manual override preserved for same game")
    check(switcher.profilePath.endswith("default.json"), "manual profile stays active")
    switcher.shutdown()
    app.processEvents()

print("RUNTIME_SERVICES_OK overlay=true protocol=true preview=true detection=true latency=true calibration=true")
