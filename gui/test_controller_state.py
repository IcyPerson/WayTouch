#!/usr/bin/env python3
"""Regression test: F1 owns mouse capture and F2 toggles camera Aim lock."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QProcess

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gui"))
from waytouch import WayTouchBackend  # noqa: E402


class _FakeProcess:
    """Just enough of QProcess for _read_process_output."""

    def __init__(self, text: str) -> None:
        self._data = text.encode("utf-8")

    def readAllStandardOutput(self) -> bytes:
        return self._data


app = QCoreApplication([])
backend = WayTouchBackend(auto_probe=False)


def feed(chunk: str) -> None:
    backend._read_process_output(_FakeProcess(chunk), "controller")


def check(condition: bool, message: str) -> None:
    if not condition:
        print(f"FAIL: {message}")
        print(f"  controllerState={backend.controllerState!r}")
        print(f"  cameraLocked={backend.cameraLocked!r}")
        sys.exit(1)


feed(
    "Connected to Android WTCH v2\n"
    "ANDROID_MOUSE_CONNECTED address=127.0.0.1:27186\n"
)
check(backend.controllerState == "Stopped", "startup must not imply capture")
check(backend.cameraLocked is False, "camera lock starts inactive")

# F1 captures; F2 locks and unlocks Aim without changing capture ownership.
feed("MOUSE_CAPTURE state=active source=F1\n")
check(backend.controllerState == "Capturing", "F1 must surface Capturing")
feed("AIM_LOCK state=locked source=F2\n")
check(backend.controllerState == "Capturing", "F2 must not change capture state")
check(backend.cameraLocked is True, "F2 must surface camera lock")
check("Press F2 again to unlock" in backend.statusMessage, "unlock guidance must be visible")

feed("AIM_LOCK state=unlocked source=F2\n")
check(backend.cameraLocked is False, "second F2 press must unlock Aim")
check(backend.controllerState == "Capturing", "Aim unlock must not release capture")

# Split state lines are buffered until their newline arrives.
feed("AIM_LOCK state=locked")
check(backend.cameraLocked is False, "partial Aim record must not be applied")
feed(" source=F2\n")
check(backend.cameraLocked is True, "split F2 record must be reconstructed")

# Releasing F1 ends camera lock too.
feed(
    "AIM_LOCK state=unlocked source=F1 reason=mouse_capture_released\n"
    "MOUSE_CAPTURE state=inactive source=F1\n"
)
check(backend.controllerState == "Connected", "F1 release must surface Connected")
check(backend.cameraLocked is False, "F1 release must clear camera lock")

feed("MOUSE_CAPTURE state=active source=F1\n")
feed("HOTKEY_F2_IGNORED reason=mouse_capture_inactive\n")
check(backend.controllerState == "Capturing", "recapture must surface Capturing")
check(backend.cameraLocked is False, "ignored F2 must not change camera lock")

feed(
    "AIM_LOCK state=locked source=F2\n"
    "AIM_LOCK state=unlocked source=F2\n"
)
check(backend.cameraLocked is False, "ordered lock/unlock pair must end unlocked")

feed("CONTROL_SESSION_INTERRUPTED reason=touch_transport\n")
check(backend.controllerState == "Reconnecting", "interruption must surface Reconnecting")
feed("Connected to Android WTCH v2\n")
check(backend.controllerState == "Connected", "recovery must surface Connected")

backend._controller_finished(0, QProcess.ExitStatus.NormalExit)
check(backend.controllerState == "Stopped", "exit must surface Stopped")
check(backend.cameraLocked is False, "exit must reset camera lock")

feed("TOUCH_STATS count=42 tcp_dropped=3\nWAYTOUCH version=2\n")
check(backend.controllerState == "Stopped", "noise must not change state")
check(backend.cameraLocked is False, "noise must not change camera lock")

print("controller-state regression checks passed")
