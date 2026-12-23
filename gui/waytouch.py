#!/usr/bin/env python3
"""WayTouch Qt 6 controller backend.

The UI is QML/Qt Quick with the Material style. Process ownership and profile
validation stay in this Python QObject; no shell command is assembled from
profile values.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QObject, Property, QProcess, QLocale, QTranslator, Qt, QThread, QTimer, Signal, Slot
)

import waytouch_model as wtm
import release_manager as rm

ROOT = Path(os.environ.get("WAYTOUCH_ROOT", Path(__file__).resolve().parents[1])).expanduser().resolve()
RELEASE_MANAGER = rm.ReleaseManager(root=ROOT)
# Central runtime resolver: active verified release first, local `make build` binary in development.
HOST = RELEASE_MANAGER.resolve_host_path(ROOT, allow_dev=True) or (
    ROOT / "rust-host" / "target" / "release" / "waytouch-host"
)
PROFILE_DIR = Path(os.environ.get("WAYTOUCH_PROFILE_DIR", ROOT / "profiles")).expanduser().resolve()
SERVER_SCRIPT = ROOT / "scripts" / "start-server.sh"
BUILD_SCRIPT = ROOT / "scripts" / "build.sh"
I18N_DIR = ROOT / "gui" / "i18n"
REMOTE_LOG = "/data/local/tmp/waytouch.log"
MAX_LOG_LINES = 700

# Set when a right-to-left translation catalog is installed; read by the
# QML workspace through the uiRightToLeft property to mirror the layout.
_UI_LAYOUT_RTL = False



# Linux evdev KEY_* codes -> canonical display names for the editor.
_EVDEV_KEY_NAMES: dict[int, str] = {
    1: "Esc", 2: "1", 3: "2", 4: "3", 5: "4", 6: "5", 7: "6", 8: "7", 9: "8",
    10: "9", 11: "0", 12: "-", 13: "=", 14: "Backspace", 15: "Tab", 16: "Q",
    17: "W", 18: "E", 19: "R", 20: "T", 21: "Y", 22: "U", 23: "I", 24: "O",
    25: "P", 26: "[", 27: "]", 28: "Enter", 29: "LeftCtrl", 30: "A", 31: "S",
    32: "D", 33: "F", 34: "G", 35: "H", 36: "J", 37: "K", 38: "L", 39: ";",
    40: "'", 41: "`", 42: "LeftShift", 43: "\\", 44: "Z", 45: "X", 46: "C",
    47: "V", 48: "B", 49: "N", 50: "M", 51: ",", 52: ".", 53: "/", 54: "RightShift",
    56: "LeftAlt", 57: "Space", 58: "CapsLock", 59: "F1", 60: "F2", 61: "F3",
    62: "F4", 63: "F5", 64: "F6", 65: "F7", 66: "F8", 67: "F9", 68: "F10",
    87: "F11", 88: "F12", 97: "RightCtrl", 100: "RightAlt", 102: "Home",
    103: "Up", 104: "PageUp", 105: "Left", 106: "Right", 107: "End", 108: "Down",
    109: "PageDown", 110: "Insert", 111: "Delete",
}


def key_name_for_code(code: int, source: str = "key") -> str:
    if source == "mouse":
        return {272: "Left Click", 273: "Right Click", 274: "Middle Click",
                275: "Side Click", 276: "Extra Click"}.get(code, f"Mouse {code}")
    return _EVDEV_KEY_NAMES.get(code, f"Key {code}")


def ui_languages() -> list[str]:
    """Preferred UI languages, honoring the WAYTOUCH_UI_LANG override."""
    override = os.environ.get("WAYTOUCH_UI_LANG", "").strip()
    if override:
        return [override]
    return QLocale.system().uiLanguages()


def install_ui_translator(app: QGuiApplication) -> str:
    """Install the best matching WayTouch translation catalog on ``app``.

    Catalogs live in ``gui/i18n`` as ``waytouch_<language>.qm`` files. The
    source language is English, so ``en*`` entries need no catalog. Returns
    the installed language code, or an empty string when none matched.
    """
    global _UI_LAYOUT_RTL
    for lang in ui_languages():
        if not lang or lang.lower().startswith("en"):
            continue
        translator = QTranslator(app)
        if translator.load(f"waytouch_{lang}", str(I18N_DIR)):
            app.installTranslator(translator)
            _UI_LAYOUT_RTL = QLocale(lang).textDirection() == Qt.RightToLeft
            return lang
    return ""


def _ipc_token_file() -> Path:
    if os.environ.get("WAYTOUCH_IPC_TOKEN_FILE"):
        return Path(os.environ["WAYTOUCH_IPC_TOKEN_FILE"])
    state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return state_home / "waytouch" / "ipc-token"


def _authenticate_socket(connection: socket.socket) -> None:
    token_path = _ipc_token_file()
    mode = stat.S_IMODE(token_path.stat().st_mode)
    if mode & 0o077:
        raise PermissionError(f"IPC token permissions must be 0600: {token_path}")
    token = token_path.read_text(encoding="ascii").strip().lower()
    if len(token) != 64 or any(char not in "0123456789abcdef" for char in token):
        raise ValueError(f"IPC token is missing or malformed: {token_path}")
    connection.sendall(f"AUTH {token}\n".encode("ascii"))
    response = bytearray()
    while len(response) <= 64:
        byte = connection.recv(1)
        if not byte:
            break
        if byte == b"\n":
            break
        if byte != b"\r":
            response.extend(byte)
    if bytes(response) != b"OK AUTH":
        raise PermissionError("Android rejected WayTouch IPC authentication")


def _run_capture(args: list[str], timeout: float = 2.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        check=False,
    )


def _set_nested(node: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    current: Any = node
    for part in parts[:-1]:
        key: Any = int(part) if isinstance(current, list) and part.isdigit() else part
        current = current[key]
    final: Any = int(parts[-1]) if isinstance(current, list) and parts[-1].isdigit() else parts[-1]
    current[final] = value


def _get_nested(node: dict[str, Any], path: str, default: Any = None) -> Any:
    current: Any = node
    for part in path.split("."):
        key: Any = int(part) if isinstance(current, list) and part.isdigit() else part
        try:
            current = current[key]
        except (KeyError, IndexError, TypeError):
            return default
    return current


class _PreflightWorker(QThread):
    resultReady = Signal(bool, str)

    def __init__(self, backend: "WayTouchBackend", profile: dict[str, Any]) -> None:
        super().__init__()
        self._backend = backend
        self._profile = profile

    def run(self) -> None:
        try:
            okay, details = self._backend._preflight(self._profile)
        except Exception as exc:  # Keep worker failures visible to the UI.
            okay, details = False, self.tr("Preflight failed unexpectedly: {}").format(exc)
        self.resultReady.emit(okay, details)


class _StatusProbeWorker(QThread):
    resultReady = Signal(str, bool, str)

    def __init__(
        self,
        backend: "WayTouchBackend",
        mouse_enabled: bool,
        cursor_enabled: bool,
    ) -> None:
        super().__init__()
        self._backend = backend
        self._mouse_enabled = mouse_enabled
        self._cursor_enabled = cursor_enabled

    def run(self) -> None:
        try:
            # The main touch socket is a single-controller stream. Probing it
            # while the Rust controller owns it creates noisy rejected clients;
            # server readiness is checked from its process log instead.

            if self._mouse_enabled:
                with socket.create_connection(("127.0.0.1", 27186), timeout=0.75) as connection:
                    connection.settimeout(0.75)
                    _authenticate_socket(connection)
                    connection.sendall(b"PING\n")
                    with connection.makefile("r", encoding="ascii") as reader:
                        if reader.readline().strip() != "PONG":
                            raise ConnectionError("Android mouse health probe did not receive PONG")

            if self._cursor_enabled:
                with socket.create_connection(("127.0.0.1", 27185), timeout=0.75) as connection:
                    connection.settimeout(0.75)
                    _authenticate_socket(connection)
                    connection.sendall(b"PING\n")
                    with connection.makefile("r", encoding="ascii") as reader:
                        if reader.readline().strip() != "PONG":
                            raise ConnectionError("Android cursor channel did not answer PONG")
        except OSError as exc:
            self.resultReady.emit(
                "TCP CHANNEL OFFLINE", False,
                self.tr("Android IPC authentication/forward check failed: {}").format(exc),
            )
            return

        layout_state = self._backend._read_android_layout_envelope()
        if layout_state is None:
            self.resultReady.emit(
                "LAYOUT CHANNEL OFFLINE", False,
                self.tr("WTCH v2 is ready, but revisioned layout channel 27184 is unavailable."),
            )
            return
        self.resultReady.emit(
            "ANDROID READY", True,
            self.tr("ADB + WTCH v2 + layout sync are ready (revision {}).").format(layout_state["revision"]),
        )


class _ReleaseUpdateWorker(QThread):
    """Runs GitHub release discovery/downloads off the GUI thread."""

    resultReady = Signal(object)
    progressChanged = Signal(str, int, int)

    def __init__(
        self,
        manager: rm.ReleaseManager,
        *,
        version: str | None = None,
        install_android: bool = True,
        launch_android: bool = True,
        force: bool = False,
    ) -> None:
        super().__init__()
        self._manager = manager
        self._version = version
        self._install_android = install_android
        self._launch_android = launch_android
        self._force = force

    def run(self) -> None:
        try:
            state = self._manager.ensure_latest(
                auto_check=True if self._force else self._manager.auto_check_enabled(),
                version=self._version,
                install_android=self._install_android,
                launch_editor=self._launch_android,
                progress_by_asset=lambda name, done, total: self.progressChanged.emit(name, done, total),
            )
        except Exception as exc:  # Keep worker failures visible to the UI.
            state = rm.RuntimeState(ok=False, message=str(exc), errors=[str(exc)])
        self.resultReady.emit(state)


class WayTouchBackend(QObject):
    profileChanged = Signal()
    profileFilesChanged = Signal()
    dirtyChanged = Signal()
    controllerStateChanged = Signal()
    cameraLockedChanged = Signal()
    serverStateChanged = Signal()
    deviceSummaryChanged = Signal()
    logChanged = Signal()
    statusMessageChanged = Signal()
    latencyStatsChanged = Signal()
    undoStateChanged = Signal()
    uiSettingsChanged = Signal()
    schemesChanged = Signal()
    profilesChanged = Signal()
    screenCaptureChanged = Signal()
    releaseChanged = Signal()
    quitRequested = Signal()

    def __init__(self, auto_probe: bool = True) -> None:
        super().__init__()
        self._profile_path = PROFILE_DIR / "default.json"
        self._profile: dict[str, Any] = {}
        self._profile_files: list[dict[str, str]] = []
        self._dirty = False
        self._layout_dirty = False
        self._controller: QProcess | None = None
        self._preflight_thread: _PreflightWorker | None = None
        self._preflight_running = False
        self._preflight_cancelled = False
        self._server_process: QProcess | None = None
        self._server_stage = ""
        self._next_adb_recovery_at = 0.0
        self._next_server_recovery_at = 0.0
        self._build_process: QProcess | None = None
        self._probe_process: QProcess | None = None
        self._status_probe_thread: _StatusProbeWorker | None = None
        self._controller_state = "Stopped"
        self._camera_locked = False
        self._controller_line_buffer = ""
        self._server_state = "Checking"
        self._server_ready = False
        self._device_summary = self.tr("Input devices have not been scanned.")
        self._log_text = ""
        self._status_message = self.tr("Ready.")
        self._latency_summary = self.tr("Latency: waiting for controller statistics.")
        self._quit_after_stop = False
        self._scan_process: QProcess | None = None
        self._discovery_process: QProcess | None = None
        self._test_process: QProcess | None = None
        self._undo_stack: list[dict[str, Any]] = []
        self._redo_stack: list[dict[str, Any]] = []
        self._edit_transaction_depth = 0
        self._edit_transaction_pushed = False
        self._editor_open = False
        self._screen_capture_path = ""
        self._screen_capture_stamp = 0
        self._ui_settings: dict[str, Any] = self._load_ui_settings()
        self._runtime_host: Path = HOST
        self._runtime_version = ""
        self._runtime_source = ""
        self._runtime_status = "checking"
        self._runtime_message = ""
        self._runtime_directory = ""
        self._runtime_apk_mode = ""
        self._runtime_download: dict[str, tuple[int, int]] = {}
        self._release_thread: _ReleaseUpdateWorker | None = None
        self._release_started = False
        self._status_polling_was_active = False
        self._overlay_revision = 0
        self._overlay_last_result = ""
        self._overlay_lock = threading.Lock()
        self._screen_preview_timer: QTimer | None = None
        self._screen_preview_process: QProcess | None = None
        self._screen_preview_enabled = False
        self._screen_preview_failures = 0
        self._screen_preview_base_interval_ms = 1200
        self._detection_process: QProcess | None = None
        self._detection_timer = QTimer(self)
        self._detection_timer.setInterval(4000)
        self._detection_timer.timeout.connect(self._poll_foreground_package)
        self._last_detected_package = ""
        self._pending_profile_switch: Path | None = None
        self._resume_after_profile_switch = False
        if bool(self._ui_settings.get("auto_profile_detection", False)):
            self._detection_timer.start()

        self._load_initial_profile()
        self._refresh_profile_files()
        self._load_cached_runtime()

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(5000)
        self._status_timer.timeout.connect(self.refreshServerStatus)
        if auto_probe:
            self._status_timer.start()
            QTimer.singleShot(0, self.refreshServerStatus)
            if self._auto_update_enabled() and os.environ.get("WAYTOUCH_SMOKE_TEST") != "1" and os.environ.get("WAYTOUCH_NO_UPDATE") != "1":
                QTimer.singleShot(0, self._start_startup_update_check)

    @Property("QVariantMap", notify=profileChanged)
    def profile(self) -> dict[str, Any]:
        return self._profile

    @Property("QVariantList", notify=profileFilesChanged)
    def profileFiles(self) -> list[dict[str, str]]:
        return self._profile_files

    @Property(bool, notify=dirtyChanged)
    def dirty(self) -> bool:
        return self._dirty

    @Property(str, notify=controllerStateChanged)
    def controllerState(self) -> str:
        return self._controller_state

    @Property(bool, notify=cameraLockedChanged)
    def cameraLocked(self) -> bool:
        return self._camera_locked

    @Property(bool, notify=controllerStateChanged)
    def controllerRunning(self) -> bool:
        return self._preflight_running or (
            self._controller is not None and self._controller.state() != QProcess.NotRunning
        )

    @Property(str, notify=serverStateChanged)
    def serverState(self) -> str:
        return self._server_state

    @Property(bool, notify=serverStateChanged)
    def serverReady(self) -> bool:
        return self._server_ready

    @Property(str, notify=deviceSummaryChanged)
    def deviceSummary(self) -> str:
        return self._device_summary

    @Property(str, notify=logChanged)
    def logText(self) -> str:
        return self._log_text

    @Property(str, notify=statusMessageChanged)
    def statusMessage(self) -> str:
        return self._status_message

    @Property(str, notify=latencyStatsChanged)
    def latencySummary(self) -> str:
        return self._latency_summary

    @Property(str, notify=profileChanged)
    def profileName(self) -> str:
        return self._profile_path.name

    @Property(str, notify=profileChanged)
    def profilePath(self) -> str:
        return str(self._profile_path)

    @Property(bool, constant=True)
    def uiRightToLeft(self) -> bool:
        """True when the active UI language is right-to-left (for example Persian)."""
        return _UI_LAYOUT_RTL

    @Property("QVariantList", notify=profilesChanged)
    def profiles(self) -> list[dict[str, Any]]:
        """Profile catalogue for the profile manager (name, path, game, scheme, controls)."""
        return self._profile_catalogue()

    @Property(str, notify=profileChanged)
    def profileGamePackage(self) -> str:
        if not isinstance(self._profile, dict):
            return ""
        return str(self._profile.get("game_package", "") or "")

    @Property(bool, notify=uiSettingsChanged)
    def autoProfileDetection(self) -> bool:
        return bool(self._ui_settings.get("auto_profile_detection", False))

    @Property("QVariantMap", notify=profileChanged)
    def gameControls(self) -> dict[str, Any]:
        return dict(self._profile.get("game_controls", {})) if isinstance(self._profile, dict) else {}

    @Property("QVariantList", notify=schemesChanged)
    def schemes(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        active = self._profile.get("active_scheme") if isinstance(self._profile, dict) else None
        for scheme in self._profile.get("schemes", []) if isinstance(self._profile, dict) else []:
            if not isinstance(scheme, dict):
                continue
            controls = scheme.get("controls", [])
            result.append({
                "id": str(scheme.get("id", "")),
                "name": str(scheme.get("name", scheme.get("id", ""))),
                "controlCount": len(controls) if isinstance(controls, list) else 0,
                "active": scheme.get("id") == active,
            })
        return result

    @Property(str, notify=schemesChanged)
    def activeScheme(self) -> str:
        if not isinstance(self._profile, dict):
            return ""
        return str(self._profile.get("active_scheme", ""))

    @Property(bool, notify=undoStateChanged)
    def canUndo(self) -> bool:
        return bool(self._undo_stack)

    @Property(bool, notify=undoStateChanged)
    def canRedo(self) -> bool:
        return bool(self._redo_stack)

    @Property(int, notify=undoStateChanged)
    def undoDepth(self) -> int:
        return len(self._undo_stack)

    @Property(int, notify=undoStateChanged)
    def redoDepth(self) -> int:
        return len(self._redo_stack)

    @Property("QVariantMap", notify=uiSettingsChanged)
    def uiSettings(self) -> dict[str, Any]:
        return dict(self._ui_settings)

    @Property(bool, notify=uiSettingsChanged)
    def editorOpen(self) -> bool:
        return self._editor_open

    @Property(str, notify=screenCaptureChanged)
    def screenCapturePath(self) -> str:
        return self._screen_capture_path

    @Property(int, notify=screenCaptureChanged)
    def screenCaptureStamp(self) -> int:
        return self._screen_capture_stamp

    @Property(bool, notify=screenCaptureChanged)
    def screenPreviewEnabled(self) -> bool:
        return self._screen_preview_enabled

    @Property(str, notify=releaseChanged)
    def runtimeVersion(self) -> str:
        return self._runtime_version

    @Property(str, notify=releaseChanged)
    def runtimeSource(self) -> str:
        return self._runtime_source

    @Property(str, notify=releaseChanged)
    def runtimeStatus(self) -> str:
        return self._runtime_status

    @Property(str, notify=releaseChanged)
    def runtimeMessage(self) -> str:
        return self._runtime_message

    @Property(str, notify=releaseChanged)
    def runtimeHostPath(self) -> str:
        return str(self._runtime_host)

    @Property(str, notify=releaseChanged)
    def runtimeDirectory(self) -> str:
        return self._runtime_directory

    @Property(str, notify=releaseChanged)
    def runtimeApkSigningMode(self) -> str:
        return self._runtime_apk_mode

    @Property(bool, notify=uiSettingsChanged)
    def autoUpdateCheck(self) -> bool:
        return bool(self._ui_settings.get("auto_update_check", True))

    @Property(bool, notify=releaseChanged)
    def updateInProgress(self) -> bool:
        return self._release_thread is not None and self._release_thread.isRunning()

    def _auto_update_enabled(self) -> bool:
        return bool(self._ui_settings.get("auto_update_check", True))

    @Slot(bool, result=bool)
    def setAutoUpdateCheck(self, value: bool) -> bool:
        value = bool(value)
        if not self.setUiSetting("auto_update_check", value):
            return False
        try:
            RELEASE_MANAGER.set_auto_check(value)
        except OSError as exc:
            self._append_log(f"UPDATE SETTINGS SAVE ERROR: {exc}")
        self._set_status(
            self.tr("Automatic update checks enabled.") if value
            else self.tr("Automatic update checks disabled; use Check for updates to check manually.")
        )
        self.releaseChanged.emit()
        return True

    @Slot()
    def checkForUpdates(self) -> None:
        """Manual retry: check GitHub and activate a verified release off the GUI thread."""
        self._start_release_check(force=True)

    def _start_startup_update_check(self) -> None:
        self._start_release_check(force=False)

    def _start_release_check(self, *, force: bool) -> None:
        if self._release_thread is not None and self._release_thread.isRunning():
            self._set_status(self.tr("An update check is already running."))
            return
        if not self._auto_update_enabled() and not force:
            self._set_status(self.tr("Automatic update checks are disabled."))
            return
        self._runtime_status = "checking"
        self._runtime_message = self.tr("Checking GitHub Releases for the latest stable WayTouch release…")
        self._runtime_download = {}
        self.releaseChanged.emit()
        worker = _ReleaseUpdateWorker(
            RELEASE_MANAGER,
            install_android=True,
            launch_android=False,
            force=force,
        )
        worker.progressChanged.connect(self._release_progress)
        worker.resultReady.connect(self._release_finished)
        worker.finished.connect(self._release_worker_finished)
        self._release_thread = worker
        worker.start()

    @Slot(str, int, int)
    def _release_progress(self, asset: str, done: int, total: int) -> None:
        self._runtime_download[asset] = (done, total)
        if total > 0:
            percent = min(100, int(done * 100 / total))
            self._runtime_message = self.tr("Downloading {}: {}%").format(asset, percent)
        else:
            self._runtime_message = self.tr("Downloading {}…").format(asset)
        self.releaseChanged.emit()

    @Slot(object)
    def _release_finished(self, state: object) -> None:
        if isinstance(state, rm.RuntimeState):
            self._apply_release_state(state, announce=True)

    @Slot()
    def _release_worker_finished(self) -> None:
        worker = self.sender()
        if self._release_thread is worker:
            self._release_thread = None
        if worker is not None:
            worker.deleteLater()
        self.releaseChanged.emit()

    def _load_cached_runtime(self) -> None:
        state = RELEASE_MANAGER.load_cached_state()
        if state.ok:
            self._apply_release_state(state, announce=False)
            return
        resolved = RELEASE_MANAGER.resolve_host_path(ROOT, allow_dev=True)
        if resolved is not None:
            self._runtime_host = resolved
            self._runtime_version = RELEASE_MANAGER.dev_project_version() or "development"
            self._runtime_source = "development"
            self._runtime_status = "development"
            self._runtime_message = self.tr("Using the local development build.")
        else:
            self._runtime_status = "missing"
            self._runtime_message = (
                "No verified WayTouch runtime is installed yet. Check for updates or run make build."
            )
        self.releaseChanged.emit()

    def _apply_release_state(self, state: rm.RuntimeState, *, announce: bool) -> None:
        global HOST
        if state.ok:
            if state.host is not None and state.host.is_file():
                self._runtime_host = state.host
                HOST = state.host
            self._runtime_version = state.version
            self._runtime_source = state.source
            self._runtime_status = "offline" if state.offline else "ready"
            self._runtime_directory = str(state.directory or "")
            self._runtime_apk_mode = state.signing_mode
            self._runtime_message = state.message
            if state.android:
                android_status = state.android.get("status")
                if android_status == "signature_conflict":
                    self._append_log("ANDROID EDITOR: " + str(state.android.get("message", "")))
                elif android_status in {"installed", "up-to-date", "deferred", "failed"}:
                    self._append_log("ANDROID EDITOR: " + str(state.android.get("message", "")))
        else:
            resolved = RELEASE_MANAGER.resolve_host_path(ROOT, allow_dev=True)
            if resolved is not None:
                self._runtime_host = resolved
                HOST = resolved
                self._runtime_version = self._runtime_version or (RELEASE_MANAGER.dev_project_version() or "development")
                self._runtime_source = self._runtime_source or "development"
            self._runtime_status = "error"
            self._runtime_message = state.message or "No usable WayTouch release is available."
        if announce:
            self._append_log("RELEASE: " + self._runtime_message)
            self._set_status(self._runtime_message)
        self.releaseChanged.emit()
        self.serverStateChanged.emit()

    def _host_path(self) -> Path:
        if self._runtime_host.is_file():
            return self._runtime_host
        resolved = RELEASE_MANAGER.resolve_host_path(ROOT, allow_dev=True)
        if resolved is not None:
            self._runtime_host = resolved
            return resolved
        return self._runtime_host

    @Property(str, notify=serverStateChanged)
    def diagnosticsSummary(self) -> str:
        lines = [
            f"WayTouch desktop: controller={self._controller_state} server={self._server_state} ready={self._server_ready}",
            f"Runtime: version={self._runtime_version or 'none'} source={self._runtime_source or 'none'} status={self._runtime_status}",
            f"Runtime host: {self._runtime_host}",
            f"Runtime directory: {self._runtime_directory or 'none'}",
            f"Update: {self._runtime_message}",
            f"Profile: {self._profile_path.name} ({self._profile_path})",
            f"Profile revision: {self._profile.get('layout_revision', 0)} schema={self._profile.get('schema_version', '?')}",
            f"Controls: {len(self._profile.get('controls', []))} Schemes: {len(self._profile.get('schemes', []))}",
            f"Display: {self._profile.get('display', {}).get('width', '?')}x{self._profile.get('display', {}).get('height', '?')} rotation={self._profile.get('display', {}).get('rotation', 0)}",
            f"Latency: {self._latency_summary}",
            f"Last status: {self._status_message}",
            "Log tail:",
        ]
        lines.extend(self._log_text.splitlines()[-12:])
        return "\n".join(lines)

    def _set_status(self, message: str) -> None:
        if message != self._status_message:
            self._status_message = message
            self.statusMessageChanged.emit()

    def _set_dirty(self, value: bool) -> None:
        if value != self._dirty:
            self._dirty = value
            self.dirtyChanged.emit()

    def _append_log(self, message: str) -> None:
        message = message.replace("\r\n", "\n").replace("\r", "\n")
        if not message:
            return
        stats_pattern = re.compile(
            r"TOUCH_STATS count=(\d+) input_coalesced=(\d+) input_dropped=(\d+) "
            r"tcp_coalesced=(\d+) tcp_dropped=(\d+) "
            r"evdev_ack_p50_ms=([0-9.]+) evdev_ack_p95_ms=([0-9.]+) evdev_ack_p99_ms=([0-9.]+)"
        )
        stage_pattern = re.compile(
            r"stage_capture_p50_ms=([0-9.]+) stage_capture_p95_ms=([0-9.]+) "
            r"stage_capture_p99_ms=([0-9.]+) stage_capture_max_ms=([0-9.]+) "
            r"stage_mapping_p50_ms=([0-9.]+) stage_mapping_p95_ms=([0-9.]+) "
            r"stage_mapping_p99_ms=([0-9.]+) stage_mapping_max_ms=([0-9.]+) "
            r"stage_queue_p50_ms=([0-9.]+) stage_queue_p95_ms=([0-9.]+) "
            r"stage_queue_p99_ms=([0-9.]+) stage_queue_max_ms=([0-9.]+) "
            r"stage_transport_p50_ms=([0-9.]+) stage_transport_p95_ms=([0-9.]+) "
            r"stage_transport_p99_ms=([0-9.]+) stage_transport_max_ms=([0-9.]+) "
            r"stage_total_p50_ms=([0-9.]+) stage_total_p95_ms=([0-9.]+) "
            r"stage_total_p99_ms=([0-9.]+) stage_total_max_ms=([0-9.]+)"
        )
        for match in stats_pattern.finditer(message):
            count, input_coalesced, input_dropped, tcp_coalesced, tcp_dropped = (
                int(match.group(i)) for i in range(1, 6)
            )
            p50, p95, p99 = (float(match.group(i)) for i in range(6, 9))
            summary = (
                f"evdev→ACK p50 {p50:.2f} ms · p95 {p95:.2f} ms · p99 {p99:.2f} ms"
                f"   |   frames {count} · input drop {input_dropped} · TCP drop {tcp_dropped}"
                f" · coalesced input/TCP {input_coalesced}/{tcp_coalesced}"
            )
            stage_match = stage_pattern.search(message)
            if stage_match:
                values = [float(group) for group in stage_match.groups()]
                names = ("capture", "mapping", "queue", "transport", "total")
                parts = []
                for index, name in enumerate(names):
                    s50, s95, s99, smax = values[index * 4:index * 4 + 4]
                    parts.append(f"{name} {s50:.2f}/{s95:.2f}/{s99:.2f}/{smax:.2f}")
                summary += "\nStages p50/p95/p99/max ms: " + " · ".join(parts)
            self._latency_summary = summary
            self.latencyStatsChanged.emit()
        self._log_text += message
        if not self._log_text.endswith("\n"):
            self._log_text += "\n"
        lines = self._log_text.splitlines()
        if len(lines) > MAX_LOG_LINES:
            self._log_text = "\n".join(lines[-MAX_LOG_LINES:]) + "\n"
        try:
            self.logChanged.emit()
        except RuntimeError:
            # A late QProcess signal after the backend was released must not
            # raise during application shutdown.
            pass

    @staticmethod
    def _ensure_profile_defaults(data: dict[str, Any]) -> None:
        """Validate shapes and bring a profile to schema v2 (controls + schemes)."""
        # A hand-edited profile may store an array, string or null where an
        # object is expected; setdefault would then raise AttributeError far
        # away from the loader. Reject such shapes here with a clear message.
        def as_object(parent: dict[str, Any], key: str) -> dict[str, Any]:
            value = parent.setdefault(key, {})
            if not isinstance(value, dict):
                raise ValueError(
                    f"Profile field '{key}' must be a JSON object, got "
                    f"{type(value).__name__}."
                )
            return value

        for required in ("display", "devices", "movement", "buttons"):
            if required in data and data[required] is None:
                raise ValueError(f"Profile field '{required}' must not be null.")
        if not isinstance(data.get("display", {}), dict):
            raise ValueError("Profile field 'display' must be a JSON object.")
        if not isinstance(data.get("devices", {}), dict):
            raise ValueError("Profile field 'devices' must be a JSON object.")
        if not isinstance(data.get("movement", {}), dict):
            raise ValueError("Profile field 'movement' must be a JSON object.")
        if "buttons" in data and not isinstance(data.get("buttons"), list):
            raise ValueError("Profile field 'buttons' must be a JSON array.")
        if "controls" in data and data.get("controls") is not None and not isinstance(data.get("controls"), list):
            raise ValueError("Profile field 'controls' must be a JSON array.")
        if "schemes" in data and data.get("schemes") is not None and not isinstance(data.get("schemes"), list):
            raise ValueError("Profile field 'schemes' must be a JSON array.")

        schema = data.get("schema_version", wtm.SCHEMA_VERSION)
        try:
            schema = int(schema)
        except (TypeError, ValueError) as exc:
            raise ValueError("Profile field 'schema_version' must be an integer.") from exc
        if schema > wtm.SCHEMA_VERSION:
            raise ValueError(
                f"profile schema version {schema} is newer than this WayTouch app supports "
                f"({wtm.SCHEMA_VERSION}); update WayTouch to load this profile"
            )
        data["schema_version"] = max(schema, wtm.SCHEMA_VERSION)

        mouse = as_object(data, "mouse")
        cursor = as_object(mouse, "cursor")
        for key, value in {
            "enabled": True,
            "style": "crosshair",
            "size": 28.0,
            "color": "#ff3158",
            "hide_while_aiming": True,
        }.items():
            cursor.setdefault(key, value)

        look = as_object(mouse, "look")
        for key, value in {
            "enabled": True,
            "mode": "touch_drag",
            "sensitivity_x": 1.0,
            "sensitivity_y": 1.0,
            "invert_y": False,
            "smoothing": 0.0,
            "deadzone": 0.0,
            "rate_cap_hz": 240,
            "touch_anchor": [0.76, 0.55],
            "touch_bounds": [0.52, 0.06, 0.98, 0.94],
            "touch_scale": 1.0,
            "edge_recenter": True,
        }.items():
            look.setdefault(key, value)
        acceleration = as_object(look, "acceleration")
        for key, value in {
            "enabled": False,
            "threshold": 1.2,
            "max_gain": 2.5,
            "exponent": 1.35,
        }.items():
            acceleration.setdefault(key, value)

        game_controls = as_object(data, "game_controls")
        for key, value in {
            "enabled": True,
            "show_overlay": True,
            "overlay_opacity": 0.6,
        }.items():
            game_controls.setdefault(key, value)

        # Schema v1 -> v2 migration: derive the typed control list once.
        controls = data.get("controls")
        if not isinstance(controls, list) or not controls:
            controls = data["controls"] = wtm.migrate_legacy_controls(data)

        schemes = data.get("schemes")
        if not isinstance(schemes, list) or not schemes:
            data["schemes"] = [{
                "id": "default",
                "name": "Default",
                "controls": copy.deepcopy(controls),
            }]
            data["active_scheme"] = "default"
        else:
            valid_schemes = [
                scheme for scheme in schemes
                if isinstance(scheme, dict) and isinstance(scheme.get("controls"), list)
            ]
            if not valid_schemes:
                valid_schemes = [{"id": "default", "name": "Default", "controls": copy.deepcopy(controls)}]
            data["schemes"] = valid_schemes
            active_id = data.get("active_scheme")
            active = next((s for s in valid_schemes if s.get("id") == active_id), None)
            if active is None:
                active = valid_schemes[0]
            data["active_scheme"] = str(active.get("id", "default"))
            data["controls"] = copy.deepcopy(active["controls"])

        data.setdefault("profile_name", "")
        data.setdefault("game", "")
        if not wtm.valid_package_name(str(data.get("game_package", ""))):
            data["game_package"] = ""
        data.setdefault("game_package", "")
        wtm.sync_profile(data)

    def _load_initial_profile(self) -> None:
        try:
            data = json.loads(self._profile_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Profile root must be a JSON object.")
            self._ensure_profile_defaults(data)
            self._profile = data
            self._profile.setdefault("layout_revision", 0)
            self._reset_history()
            self._append_log(f"Profile loaded: {self._profile_path}")
        except (OSError, json.JSONDecodeError, ValueError, AttributeError, TypeError, KeyError) as exc:
            self._profile = {}
            self._append_log(f"PROFILE LOAD ERROR: {exc}")

    def _reset_history(self) -> None:
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._edit_transaction_depth = 0
        self._edit_transaction_pushed = False
        self.undoStateChanged.emit()

    def _refresh_profile_files(self) -> None:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        profiles = [path for path in PROFILE_DIR.glob("*.json") if path.is_file()]
        if self._profile_path.is_file() and self._profile_path not in profiles:
            profiles.append(self._profile_path)
        profiles.sort(key=lambda path: path.name.lower())
        self._profile_files = [{"name": p.name, "path": str(p)} for p in profiles]
        self.profileFilesChanged.emit()
        self.profilesChanged.emit()

    def _resolve_profile_path(self, value: str) -> Path:
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = (ROOT / path).resolve()
        return path

    @Slot(str, result=bool)
    def loadProfile(self, value: str) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop controller before switching profiles."))
            return False
        if self._dirty:
            self._set_status(self.tr("Save current changes before switching profiles."))
            return False
        try:
            path = self._resolve_profile_path(value)
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Profile root must be a JSON object.")
            self._ensure_profile_defaults(data)
            data.setdefault("layout_revision", 0)
        except (OSError, json.JSONDecodeError, ValueError, AttributeError, TypeError, KeyError) as exc:
            self._set_status(self.tr("Profile load failed: {}").format(exc))
            self._append_log(f"PROFILE LOAD ERROR: {exc}")
            return False

        # Commit the new state only after the whole load has succeeded, so a
        # rejected profile cannot leave a new path/name paired with stale data.
        self._profile_path = path
        self._profile = data
        self._set_dirty(False)
        self._layout_dirty = False
        self._reset_history()
        self.profileChanged.emit()
        self.schemesChanged.emit()
        self._refresh_profile_files()
        self._queue_overlay_publish(False)
        self._set_status(self.tr("Loaded {}. Validate before starting control.").format(path.name))
        self._append_log(f"Loaded profile: {path}")
        return True

    # ------------------------------------------------------------------
    # Editing helpers: undo history, transactions, Qt-free model sync
    # ------------------------------------------------------------------

    def _push_undo(self) -> None:
        if not self._profile:
            return
        if self._edit_transaction_depth > 0:
            if self._edit_transaction_pushed:
                return
            self._edit_transaction_pushed = True
        self._undo_stack.append(copy.deepcopy(self._profile))
        if len(self._undo_stack) > 100:
            del self._undo_stack[0]
        self._redo_stack.clear()
        self.undoStateChanged.emit()

    def _editing_blocked(self) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before editing the profile."))
            return True
        return False

    def _after_control_edit(self, *, layout: bool = False) -> None:
        wtm.sync_profile(self._profile)
        if layout:
            self._layout_dirty = True
        self._set_dirty(True)
        self.profileChanged.emit()
        self.schemesChanged.emit()

    @Slot()
    def beginEdit(self) -> None:
        """Group a continuous interaction (for example a drag) into one undo step."""
        self._edit_transaction_depth += 1

    @Slot()
    def commitEdit(self) -> None:
        if self._edit_transaction_depth > 0:
            self._edit_transaction_depth -= 1
        if self._edit_transaction_depth == 0:
            self._edit_transaction_pushed = False

    @Slot(result=bool)
    def undo(self) -> bool:
        if self._editing_blocked() or not self._undo_stack:
            return False
        self._redo_stack.append(copy.deepcopy(self._profile))
        self._profile = self._undo_stack.pop()
        self._layout_dirty = True
        self._set_dirty(True)
        self.profileChanged.emit()
        self.schemesChanged.emit()
        self.undoStateChanged.emit()
        self._set_status(self.tr("Undo applied."))
        return True

    @Slot(result=bool)
    def redo(self) -> bool:
        if self._editing_blocked() or not self._redo_stack:
            return False
        self._undo_stack.append(copy.deepcopy(self._profile))
        self._profile = self._redo_stack.pop()
        self._layout_dirty = True
        self._set_dirty(True)
        self.profileChanged.emit()
        self.schemesChanged.emit()
        self.undoStateChanged.emit()
        self._set_status(self.tr("Redo applied."))
        return True

    def _tap_controls(self) -> list[dict[str, Any]]:
        controls = self._profile.get("controls", [])
        return [control for control in controls if isinstance(control, dict) and control.get("type") == "tap"]

    @Slot(str, result="QVariant")
    def value(self, path: str) -> Any:
        return _get_nested(self._profile, path)

    @Slot(str, "QVariant")
    def setValue(self, path: str, value: Any) -> None:
        if self._editing_blocked():
            return
        try:
            self._push_undo()
            _set_nested(self._profile, path, value)
            if path.startswith(("mouse.", "game_controls.", "controls.", "schemes.")):
                wtm.sync_profile(self._profile)
            if path.startswith("movement."):
                self._layout_dirty = True
            self._set_dirty(True)
            if path.startswith(("mouse.", "game_controls.")):
                self.schemesChanged.emit()
            self.profileChanged.emit()
            if path.startswith("game_controls.") or path in (
                "mouse.look.enabled", "mouse.look.hold_button", "mouse.look.activation_mode"
            ):
                self._queue_overlay_publish()
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            self._set_status(self.tr("Setting update failed ({}): {}").format(path, exc))

    @Slot(int, str, "QVariant")
    def updateAction(self, index: int, key: str, value: Any) -> None:
        """Legacy action API kept for scripts/tests; edits the tap control model."""
        if self._editing_blocked():
            return
        taps = self._tap_controls()
        if not (0 <= index < len(taps)):
            return
        control = taps[index]
        control_id = str(control.get("id", ""))
        if key == "position":
            if not self.updateControl(control_id, {"position": value}):
                self.profileChanged.emit()
            return
        if key == "name":
            self.updateControl(control_id, {"id": value})
            return
        if key == "code":
            try:
                code = int(value)
            except (TypeError, ValueError, OverflowError):
                self._set_status(self.tr("Input code must be an integer."))
                return
            binding = control.get("binding") if isinstance(control.get("binding"), dict) else {}
            self.updateControl(control_id, {"binding": {"source": binding.get("source", "key"), "code": code}})
            return
        if key == "source":
            if value not in {"key", "mouse"}:
                self._set_status(self.tr("Input source must be key or mouse."))
                return
            probe = wtm.next_trigger(
                self._profile.get("controls", []),
                prefer_mouse=(value == "mouse"),
                exclude_id=control_id,
            )
            if probe is None or probe.get("source") != value:
                self._set_status(self.tr("No unused {} trigger is available.").format(self.tr(value)))
                return
            self.updateControl(control_id, {"binding": probe})
            return

    @Slot()
    def addAction(self) -> None:
        """Legacy API: append a tap control (mouse button first, then keyboard)."""
        if self._editing_blocked():
            return
        controls = self._profile.setdefault("controls", [])
        taken = {str(control.get("id")) for control in controls if isinstance(control, dict)}
        control_id = wtm.unique_id("action", taken)
        new_control = wtm.make_control("tap", control_id, [0.5, 0.5], self._profile)
        trigger = wtm.next_trigger(controls, prefer_mouse=True)
        if trigger:
            new_control["binding"] = trigger
        self._push_undo()
        controls.append(new_control)
        self._after_control_edit(layout=True)

    @Slot(int, result=bool)
    def setMovementPreset(self, preset_index: int) -> bool:
        if self._editing_blocked():
            return False
        presets = (
            {"up": 17, "left": 30, "down": 31, "right": 32},
            {"up": 103, "left": 105, "down": 108, "right": 106},
            {"up": 72, "left": 75, "down": 80, "right": 77},
        )
        if preset_index not in range(len(presets)):
            return False
        selected = presets[preset_index]
        selected_codes = set(selected.values())
        controls = self._profile.get("controls", [])
        dpad = next((c for c in controls if isinstance(c, dict) and c.get("type") == "dpad"), None)
        others = {
            code for source, code in wtm.all_triggers(controls, exclude_id=(dpad or {}).get("id"))
            if source == "key"
        }
        if selected_codes & others:
            self._set_status(self.tr("Movement preset conflicts with an action key. Rebind that action first."))
            return False
        self._push_undo()
        if dpad is not None:
            dpad.setdefault("config", {})["keys"] = dict(selected)
        self._profile.setdefault("movement", {})["keys"] = dict(selected)
        wtm.sync_profile(self._profile)
        self._layout_dirty = True
        self._set_dirty(True)
        self.profileChanged.emit()
        self._set_status(self.tr("{} movement preset selected.").format(self.tr(("WASD", "Arrow keys", "Numpad")[preset_index])))
        return True

    @Slot(str, result=bool)
    def setLookPreset(self, preset: str) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before changing camera response presets."))
            return False
        presets = {
            "fps": {
                "sensitivity_x": 1.5, "sensitivity_y": 1.5,
                "smoothing": 0.5, "deadzone": 1.0, "rate_cap_hz": 240,
            },
            "rpg": {
                "sensitivity_x": 1.0, "sensitivity_y": 1.0,
                "smoothing": 0.70, "deadzone": 0.5, "rate_cap_hz": 120,
            },
            "moba": {
                "sensitivity_x": 1.2, "sensitivity_y": 1.2,
                "smoothing": 0.60, "deadzone": 0.5, "rate_cap_hz": 180,
            },
        }
        selected = presets.get(preset.lower())
        if selected is None:
            self._set_status(self.tr("Unknown camera response preset."))
            return False
        self._push_undo()
        self._profile.setdefault("mouse", {}).setdefault("look", {}).update(selected)
        wtm.sync_profile(self._profile)
        self._set_dirty(True)
        self.profileChanged.emit()
        self._set_status(
            self.tr("{} camera response selected (rate cap {} Hz). Save the profile to keep it.")
            .format(preset.upper(), selected["rate_cap_hz"])
        )
        return True

    @Slot(str, result=bool)
    def setMousePreset(self, preset: str) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before changing mouse presets."))
            return False
        self._push_undo()
        mouse = self._profile.setdefault("mouse", {})
        look = mouse.setdefault("look", {})
        if preset == "mobile_shooter":
            mouse["enabled"] = True
            mouse.setdefault("cursor", {})["enabled"] = True
            mouse["cursor"]["hide_while_aiming"] = True
            look.update({
                "enabled": True,
                "mode": "touch_drag",
                "smoothing": 0.0,
                "deadzone": 0.0,
                "edge_recenter": True,
            })
            look.setdefault("acceleration", {})["enabled"] = False
            self._set_status(self.tr("F1 captures or releases the mouse; F2 locks or unlocks camera Aim while captured. Mouse-button mappings stay enabled; F3 has no controller action."))
        elif preset == "native_relative":
            mouse["enabled"] = True
            mouse.setdefault("cursor", {})["enabled"] = True
            mouse["cursor"]["hide_while_aiming"] = True
            look.update({
                "enabled": True,
                "mode": "relative_mouse",
            })
            self._set_status(self.tr("Native relative preset selected. Use only with games that capture relative mouse input."))
        else:
            self._set_status(self.tr("Unknown mouse preset."))
            return False
        wtm.sync_profile(self._profile)
        self._set_dirty(True)
        self.profileChanged.emit()
        return True

    @Slot(int)
    def removeAction(self, index: int) -> None:
        if self._editing_blocked():
            return
        taps = self._tap_controls()
        if 0 <= index < len(taps):
            self.deleteControl(str(taps[index].get("id", "")))

    @Slot(str, str)
    def setDeviceList(self, role: str, text: str) -> None:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before changing captured devices."))
            return
        if role not in {"keyboard", "mouse", "suppress"}:
            return
        paths = [part.strip() for part in text.replace(";", "\n").splitlines() if part.strip()]
        self._profile.setdefault("devices", {})[role] = paths
        self._set_dirty(True)
        self.profileChanged.emit()

    def _validate_profile_data(self, data: dict[str, Any]) -> tuple[bool, str, Path | None]:
        host = self._host_path()
        if not host.is_file():
            return False, "Rust host binary is missing. Run Build / verify or Check for updates.", None
        temp_path: Path | None = None
        try:
            PROFILE_DIR.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=PROFILE_DIR,
                prefix=".waytouch-check-",
                suffix=".json",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            result = _run_capture([str(host), "profile-check", str(temp_path)], timeout=5.0)
            return result.returncode == 0, result.stdout.strip(), temp_path
        except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            return False, str(exc), None

    def _read_android_layout_envelope(self) -> dict[str, Any] | None:
        try:
            with socket.create_connection(("127.0.0.1", 27184), timeout=0.5) as connection:
                connection.settimeout(0.5)
                _authenticate_socket(connection)
                connection.sendall(b"GET\n")
                with connection.makefile("r", encoding="utf-8") as reader:
                    line = reader.readline()
            if not line or line.strip() in {"NONE"} or line.startswith("ERR"):
                return None
            envelope = json.loads(line)
            revision = envelope.get("revision")
            layout = envelope.get("layout")
            if not isinstance(revision, int) or revision < 0 or not isinstance(layout, dict):
                return None
            if not isinstance(layout.get("movement"), dict) or not isinstance(layout.get("buttons"), list):
                return None
            return envelope
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def _android_layout_payload(self) -> dict[str, Any]:
        movement = self._profile["movement"]
        return {
            "movement": {
                "center": list(movement["center"]),
                "radius": movement["radius"],
                "keys": {
                    "up": int(movement["keys"]["up"]),
                    "left": int(movement["keys"]["left"]),
                    "down": int(movement["keys"]["down"]),
                    "right": int(movement["keys"]["right"]),
                },
            },
            "buttons": [
                {
                    "name": button["name"],
                    "position": list(button["position"]),
                    "source": button["source"],
                    "code": int(button["code"]),
                }
                for button in self._profile.get("buttons", [])
            ],
        }

    def _publish_android_layout(self, expected_revision: int, revision: int) -> str:
        payload = json.dumps(
            self._android_layout_payload(),
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        command = f"SYNC {expected_revision} {revision} {payload}\n"
        try:
            with socket.create_connection(("127.0.0.1", 27184), timeout=0.7) as connection:
                connection.settimeout(0.7)
                _authenticate_socket(connection)
                connection.sendall(command.encode("utf-8"))
                with connection.makefile("r", encoding="utf-8") as reader:
                    return reader.readline().strip()
        except OSError as exc:
            return f"ERR {exc}"

    def _write_profile_snapshot(self, target: Path) -> None:
        temporary: Path | None = None
        try:
            old_mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o600
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=target.parent,
                prefix=f".{target.stem}.sync-", suffix=".tmp", delete=False,
            ) as handle:
                temporary = Path(handle.name)
                json.dump(self._profile, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            temporary.chmod(old_mode)
            os.replace(temporary, target)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _merge_android_layout(self, envelope: dict[str, Any], target: Path) -> bool:
        try:
            layout = envelope["layout"]
            wtm.apply_android_layout(self._profile, layout)
            self._profile["layout_revision"] = int(envelope["revision"])
            self._write_profile_snapshot(target)
            self._layout_dirty = False
            self._set_dirty(False)
            self.profileChanged.emit()
            self.schemesChanged.emit()
            self._queue_overlay_publish()
            return True
        except (KeyError, TypeError, ValueError, OSError, wtm.ModelError):
            return False

    def _save_to(self, target: Path) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop controller before editing or saving a profile."))
            return False
        target = target.expanduser().resolve()
        if not target.parent.is_dir():
            self._set_status(self.tr("Profile directory does not exist: {}").format(target.parent))
            return False

        try:
            wtm.sync_profile(self._profile)
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            self._set_status(self.tr("Save blocked: {}").format(exc))
            return False
        layout_was_dirty = self._layout_dirty
        android_envelope = self._read_android_layout_envelope() if layout_was_dirty else None
        android_revision = int(android_envelope["revision"]) if android_envelope is not None else None
        layout_revision = int(self._profile.get("layout_revision", 0))
        if layout_was_dirty:
            self._profile["layout_revision"] = max(
                layout_revision,
                android_revision or 0,
                time.time_ns() // 1_000_000,
            ) + 1

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f".{target.stem}.",
                suffix=".json.tmp",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                json.dump(self._profile, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())

            check = _run_capture([str(self._host_path()), "profile-check", str(temp_path)], timeout=5.0)
            if check.returncode != 0:
                self._append_log("PROFILE SAVE REJECTED:\n" + check.stdout)
                self._set_status(self.tr("Save blocked: Rust validation rejected this profile."))
                return False

            old_mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o600
            temp_path.chmod(old_mode)
            backup = target.with_suffix(target.suffix + ".bak")
            if target.exists() and not backup.exists():
                shutil.copy2(target, backup)
            os.replace(temp_path, target)
            temp_path = None
            self._profile_path = target
            self._set_dirty(False)
            self.profileChanged.emit()
            self._refresh_profile_files()
            layout_conflict_path: Path | None = None
            if layout_was_dirty:
                revision = int(self._profile["layout_revision"])
                if android_revision is None:
                    self._append_log(
                        f"LAYOUT_SYNC_PENDING revision={revision}: Android layout channel is offline; "
                        "Rust will publish this layout when the controller reconnects."
                    )
                else:
                    reply = self._publish_android_layout(android_revision, revision)
                    if reply.startswith("OK "):
                        self._append_log(f"LAYOUT_SYNC_OK source=linux revision={revision}")
                    elif reply.startswith("CONFLICT"):
                        latest = self._read_android_layout_envelope()
                        if latest is not None:
                            conflict_dir = target.parent / "conflicts"
                            conflict_dir.mkdir(parents=True, exist_ok=True)
                            layout_conflict_path = conflict_dir / (
                                f"{target.stem}.android-layout-r{latest['revision']}-"
                                f"{time.time_ns()}.json"
                            )
                            with layout_conflict_path.open("x", encoding="utf-8") as handle:
                                json.dump(latest, handle, ensure_ascii=False, indent=2, allow_nan=False)
                                handle.write("\n")
                                handle.flush()
                                os.fsync(handle.fileno())
                            layout_conflict_path.chmod(0o600)
                            self._set_dirty(True)
                            self._append_log(
                                "LAYOUT_SYNC_CONFLICT: local layout was preserved; the newer Android "
                                f"snapshot was saved to {layout_conflict_path}. Press Save again to retry "
                                "against the latest Android revision."
                            )
                        else:
                            self._set_dirty(True)
                            self._append_log(
                                f"LAYOUT_SYNC_CONFLICT: {reply}; local layout was preserved and sync is pending."
                            )
                    else:
                        self._append_log(
                            f"LAYOUT_SYNC_PENDING revision={revision}: {reply}; "
                            "Rust will retry synchronization when the controller starts."
                        )
                self._layout_dirty = layout_was_dirty and (
                    layout_conflict_path is not None or self._dirty
                )
            if layout_conflict_path is not None:
                self._set_status(
                    self.tr("Saved {}; Android conflict backed up. Local layout kept. Press Save again to retry synchronization.")
                    .format(target.name)
                )
            else:
                self._set_status(self.tr("Saved {}.").format(target.name))
            self._queue_overlay_publish()
            return True
        except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
            self._append_log(f"PROFILE SAVE ERROR: {exc}")
            self._set_status(self.tr("Save failed: {}").format(exc))
            return False
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    @Slot(result=bool)
    def saveProfile(self) -> bool:
        return self._save_to(self._profile_path)

    @Slot(str, result=bool)
    def saveProfileAs(self, value: str) -> bool:
        path = self._resolve_profile_path(value)
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")
        return self._save_to(path)

    @Slot(result=bool)
    def validateProfile(self) -> bool:
        okay, details, temp_path = self._validate_profile_data(self._profile)
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        self._append_log(details if details else "No validator output.")
        self._set_status(self.tr("Profile validation passed.") if okay else self.tr("Profile invalid: {}").format(details))
        return okay

    def _preflight(self, profile: dict[str, Any] | None = None) -> tuple[bool, str]:
        candidate = profile if profile is not None else self._profile
        if not self._host_path().is_file():
            return False, self.tr("Host binary is missing. Run Build / verify.")
        okay, details, temp_path = self._validate_profile_data(candidate)
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        if not okay:
            return False, self.tr("Profile validation failed:\n{}").format(details)

        devices = candidate.get("devices", {})
        if not devices.get("keyboard") or not devices.get("mouse"):
            return False, self.tr("No stable keyboard/mouse assignment. Open Input devices and run Discover & configure.")
        paths = (
            list(devices.get("keyboard", []))
            + list(devices.get("mouse", []))
            + list(devices.get("suppress", []))
        )
        missing = [path for path in paths if not Path(path).exists()]
        if missing:
            return False, self.tr("Configured input devices are missing:\n{}").format("\n".join(missing))
        unreadable = [path for path in paths if not os.access(path, os.R_OK)]
        if unreadable:
            return False, self.tr("No read permission for input devices:\n{}").format("\n".join(unreadable))

        mouse_config = candidate.get("mouse", {})
        cursor_config = mouse_config.get("cursor", {})
        look_config = mouse_config.get("look", {})
        try:
            state = _run_capture(["adb", "get-state"], timeout=1.5)
            if state.returncode != 0 or state.stdout.strip() != "device":
                return False, self.tr("Waydroid ADB is offline. Connect Android first.")
            log = _run_capture(["adb", "shell", "cat", REMOTE_LOG], timeout=1.5)
            if log.returncode != 0 or "WTCH_READY version=2" not in log.stdout:
                return False, self.tr("Android WTCH v2 is not ready. Start/restart the Android server.")
            if mouse_config.get("enabled", True) and "WTCH_MOUSE_READY port=27186" not in log.stdout:
                return False, self.tr("Android SOURCE_MOUSE channel 27186 is not ready. Run scripts/start-server.sh again.")
            with socket.create_connection(("127.0.0.1", 27183), timeout=0.5) as connection:
                _authenticate_socket(connection)
            if mouse_config.get("enabled", True):
                with socket.create_connection(("127.0.0.1", 27186), timeout=0.75) as connection:
                    connection.settimeout(0.75)
                    _authenticate_socket(connection)
                    connection.sendall(b"PING\n")
                    with connection.makefile("r", encoding="ascii") as reader:
                        if reader.readline().strip() != "PONG":
                            raise ConnectionError("Android SOURCE_MOUSE did not answer PING")
            if cursor_config.get("enabled", True):
                with socket.create_connection(("127.0.0.1", 27185), timeout=0.75) as connection:
                    connection.settimeout(0.75)
                    _authenticate_socket(connection)
                    connection.sendall(b"PING\n")
                    with connection.makefile("r", encoding="ascii") as reader:
                        if reader.readline().strip() != "PONG":
                            raise ConnectionError("Android cursor control channel did not answer PING")
            if self._read_android_layout_envelope() is None:
                return False, self.tr("Android layout sync channel 27184 is not ready or returned an invalid revisioned profile.")
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, self.tr("Android connection preflight failed: {}").format(exc)
        return True, self.tr("Preflight checks passed.")

    def _configure_process(self, process: QProcess, label: str, stream_output: bool = True) -> None:
        process.setWorkingDirectory(str(ROOT))
        process.setProcessChannelMode(QProcess.MergedChannels)
        if stream_output:
            process.readyReadStandardOutput.connect(
                lambda p=process, name=label: self._read_process_output(p, name)
            )
        process.errorOccurred.connect(
            lambda error, p=process, name=label: self._process_error(p, name, error)
        )

    def _read_process_output(self, process: QProcess, label: str) -> None:
        data = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if not data:
            return
        self._append_log(data)
        if label == "controller":
            self._consume_controller_output(data)

    def _consume_controller_output(self, data: str, flush: bool = False) -> None:
        """Parse controller state events in order, even when QProcess splits lines."""
        combined = self._controller_line_buffer + data
        records = combined.splitlines(keepends=True)
        self._controller_line_buffer = ""
        if records and not records[-1].endswith(("\n", "\r")) and not flush:
            self._controller_line_buffer = records.pop()

        for record in records:
            self._handle_controller_line(record.strip())

        if flush and self._controller_line_buffer:
            self._handle_controller_line(self._controller_line_buffer.strip())
            self._controller_line_buffer = ""

    def _handle_controller_line(self, line: str) -> None:
        if not line:
            return
        if "CONTROL_SESSION_INTERRUPTED" in line:
            self._set_controller_state("Reconnecting")
            self._set_status(
                self.tr("Android/input link interrupted; WayTouch is reconnecting automatically…")
            )
        elif "Connected to Android WTCH v2" in line:
            if self._controller_state == "Reconnecting":
                self._set_controller_state("Connected")
                self._set_status(self.tr("Android connection restored; press F1 to capture the mouse."))

        if "MOUSE_CAPTURE state=active" in line or "exclusive input capture active" in line.lower():
            self._set_controller_state("Capturing")
            self._set_status(self.tr("Mouse captured by Android."))
        elif "MOUSE_CAPTURE state=inactive" in line:
            self._set_controller_state("Connected")
            self._set_camera_locked(False)
            self._set_status(self.tr("Mouse released to the host; Android link remains connected."))

        if "AIM_LOCK state=locked" in line:
            self._set_camera_locked(True)
            self._set_status(self.tr("Camera Aim is locked (F2). Press F2 again to unlock."))
        elif "AIM_LOCK state=unlocked" in line:
            self._set_camera_locked(False)
            self._set_status(self.tr("Camera Aim is unlocked."))

    def _set_camera_locked(self, value: bool) -> None:
        value = bool(value)
        if self._camera_locked != value:
            self._camera_locked = value
            self.cameraLockedChanged.emit()

    def _process_error(self, process: QProcess, label: str, error: QProcess.ProcessError) -> None:
        try:
            detail = process.errorString()
        except RuntimeError:
            # The QProcess wrapper can already be released when a queued
            # errorOccurred signal is delivered after deleteLater().
            detail = "process already released"
        self._append_log(f"{label.upper()} PROCESS ERROR ({error.name}): {detail}")

    def _set_controller_state(self, value: str) -> None:
        if self._controller_state != value:
            self._controller_state = value
            self.controllerStateChanged.emit()

    @Slot()
    def startControl(self) -> None:
        if self._controller is not None or self._preflight_running:
            return
        if self._dirty and not self.saveProfile():
            return

        # Run profile validation, ADB probes and all four IPC checks off
        # the GUI event loop. The immutable snapshot prevents concurrent edits.
        self._preflight_running = True
        self._preflight_cancelled = False
        self._set_controller_state("Checking")
        self._set_status(self.tr("Checking profile, input devices and Android channels…"))
        self._append_log("Preflight started in a background worker.")
        worker = _PreflightWorker(self, copy.deepcopy(self._profile))
        self._preflight_thread = worker
        worker.resultReady.connect(self._preflight_finished)
        worker.finished.connect(self._preflight_worker_finished)
        worker.start()

    @Slot(bool, str)
    def _preflight_finished(self, okay: bool, details: str) -> None:
        if not self._preflight_running:
            return
        self._preflight_running = False
        if self._preflight_cancelled:
            self._set_controller_state("Stopped")
            self._set_status(self.tr("Controller start cancelled."))
            self._append_log("Preflight completed after cancellation; controller was not started.")
            if self._quit_after_stop:
                self._quit_after_stop = False
                self.quitRequested.emit()
            return
        if not okay:
            self._set_controller_state("Stopped")
            self._set_status(details)
            self._append_log("START BLOCKED: " + details)
            if self._quit_after_stop:
                self._quit_after_stop = False
                self.quitRequested.emit()
            return
        self._launch_control_process(details)

    @Slot()
    def _preflight_worker_finished(self) -> None:
        worker = self.sender()
        if self._preflight_thread is worker:
            self._preflight_thread = None
        if worker is not None:
            worker.deleteLater()

    def _launch_control_process(self, details: str) -> None:
        host = self._host_path()
        process = QProcess(self)
        self._configure_process(process, "controller")
        process.setProgram(str(host))
        process.setArguments(["control", str(self._profile_path)])
        self._append_log("PREFLIGHT: " + details)
        self._controller_line_buffer = ""
        self._set_camera_locked(False)
        process.started.connect(lambda: self._set_controller_state("Starting"))
        process.finished.connect(self._controller_finished)
        self._controller = process
        self._set_controller_state("Starting")
        self._append_log(f"$ {host} control {self._profile_path}")
        process.start()
        self._queue_overlay_publish()
        if not process.waitForStarted(1500):
            self._append_log("Controller failed to start: " + process.errorString())
            self._controller = None
            self._set_controller_state("Stopped")
            self._set_status(self.tr("Controller could not start."))
            process.deleteLater()

    def _controller_finished(self, code: int, status: QProcess.ExitStatus) -> None:
        process = self._controller
        if process is not None:
            self._read_process_output(process, "controller")
            self._consume_controller_output("", flush=True)
            self._append_log(f"Controller exited: code={code}, status={status.name}. Input handles released.")
            process.deleteLater()
        self._controller = None
        self._queue_overlay_publish(False)
        if not self._dirty:
            try:
                latest = json.loads(self._profile_path.read_text(encoding="utf-8"))
                if isinstance(latest, dict) and latest != self._profile:
                    latest.setdefault("layout_revision", 0)
                    self._ensure_profile_defaults(latest)
                    self._profile = latest
                    self._layout_dirty = False
                    self.profileChanged.emit()
                    self.schemesChanged.emit()
                    self._append_log(
                        f"Reloaded synchronized layout revision {latest.get('layout_revision', 0)} from disk."
                    )
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                self._append_log(f"PROFILE RELOAD WARNING: {exc}")
        self._set_camera_locked(False)
        self._controller_line_buffer = ""
        self._set_controller_state("Stopped")
        self._set_status(self.tr("Controller stopped; physical input devices released."))
        if self._pending_profile_switch is not None and not self._quit_after_stop:
            self._finish_pending_profile_switch()
            return
        if self._quit_after_stop:
            self._quit_after_stop = False
            self.quitRequested.emit()

    @Slot(bool)
    def stopControl(self, quit_after: bool = False) -> None:
        self._quit_after_stop = self._quit_after_stop or quit_after
        if self._preflight_running:
            self._preflight_cancelled = True
            self._set_controller_state("Stopping")
            self._set_status(self.tr("Cancelling controller start after current checks finish."))
            return
        process = self._controller
        if process is None or process.state() == QProcess.NotRunning:
            if self._quit_after_stop:
                self._quit_after_stop = False
                self.quitRequested.emit()
            return
        if process.state() != QProcess.NotRunning:
            self._set_controller_state("Stopping")
            self._append_log("Stop requested; sending SIGTERM to controller.")
            process.terminate()
            QTimer.singleShot(2500, lambda p=process: self._kill_controller_if_needed(p))

    def _kill_controller_if_needed(self, process: QProcess) -> None:
        # _controller_finished schedules deleteLater(); only touch the wrapper
        # while it is still the currently-owned controller process.
        if self._controller is process and process.state() != QProcess.NotRunning:
            process.kill()

    def _set_server_state(self, value: str, ready: bool) -> None:
        changed = self._server_state != value or self._server_ready != ready
        self._server_state = value
        self._server_ready = ready
        if changed:
            self.serverStateChanged.emit()

    @Slot()
    def refreshServerStatus(self) -> None:
        if self._probe_process is not None and self._probe_process.state() != QProcess.NotRunning:
            return
        if self._status_probe_thread is not None and self._status_probe_thread.isRunning():
            return
        process = QProcess(self)
        self._configure_process(process, "adb probe", stream_output=False)
        process.setProgram("adb")
        process.setArguments(["get-state"])
        process.finished.connect(lambda code, _status, p=process: self._probe_adb_finished(p, code))
        self._probe_process = process
        process.start()

    def _probe_adb_finished(self, process: QProcess, code: int) -> None:
        output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
        process.deleteLater()
        if self._probe_process is process:
            self._probe_process = None
        if code != 0 or output != "device":
            self._set_server_state("ADB OFFLINE", False)
            self._set_status(self.tr("Waydroid ADB is offline; attempting automatic reconnection…"))
            self._schedule_adb_recovery()
            return

        log_proc = QProcess(self)
        self._configure_process(log_proc, "android status", stream_output=False)
        log_proc.setProgram("adb")
        log_proc.setArguments(["shell", "cat", REMOTE_LOG])
        log_proc.finished.connect(
            lambda result, _status, p=log_proc: self._probe_log_finished(p, result)
        )
        self._probe_process = log_proc
        log_proc.start()

    def _probe_log_finished(self, process: QProcess, code: int) -> None:
        output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        process.deleteLater()
        if self._probe_process is process:
            self._probe_process = None
        if code != 0 or "WTCH_READY version=2" not in output:
            self._set_server_state("ANDROID SERVER NOT READY", False)
            self._set_status(self.tr("ADB is connected, but WTCH v2 has not reported READY; restarting Android IPC."))
            self._schedule_server_recovery()
            return

        mouse_config = self._profile.get("mouse", {})
        cursor_config = mouse_config.get("cursor", {})
        mouse_enabled = bool(mouse_config.get("enabled", True))
        if mouse_enabled and "WTCH_MOUSE_READY port=27186" not in output:
            self._set_server_state("MOUSE CHANNEL OFFLINE", False)
            self._set_status(self.tr("Android SOURCE_MOUSE has not reported READY; restarting Android IPC."))
            self._schedule_server_recovery()
            return

        worker = _StatusProbeWorker(
            self,
            mouse_enabled,
            bool(cursor_config.get("enabled", True)),
        )
        self._status_probe_thread = worker
        worker.resultReady.connect(self._status_probe_finished)
        worker.finished.connect(self._status_probe_worker_finished)
        worker.start()

    @Slot(str, bool, str)
    def _status_probe_finished(self, state: str, ready: bool, message: str) -> None:
        self._set_server_state(state, ready)
        self._set_status(message)
        if not ready:
            self._schedule_server_recovery()

    @Slot()
    def _status_probe_worker_finished(self) -> None:
        worker = self.sender()
        if self._status_probe_thread is worker:
            self._status_probe_thread = None
        if worker is not None:
            worker.deleteLater()

    def _schedule_server_recovery(self) -> None:
        # ADB may be online while one TCP forward or Android server process has
        # disappeared. Re-run the authoritative bootstrap to rebuild all channels.
        if self._server_process is not None and self._server_process.state() != QProcess.NotRunning:
            return
        now = time.monotonic()
        if now < self._next_server_recovery_at:
            return
        self._next_server_recovery_at = now + 15.0
        self._append_log("ANDROID_IPC_RECOVERY: channel probe failed; restarting scripts/start-server.sh")
        self._launch_server_script()

    def _schedule_adb_recovery(self) -> None:
        # The status timer fires every five seconds. Keep recovery single-flight
        # and rate-limited so a stopped container cannot spawn an adb process storm.
        if self._server_process is not None and self._server_process.state() != QProcess.NotRunning:
            return
        now = time.monotonic()
        if now < self._next_adb_recovery_at:
            return
        self._next_adb_recovery_at = now + 15.0

        process = QProcess(self)
        self._configure_process(process, "waydroid adb auto-reconnect")
        process.setProgram("waydroid")
        process.setArguments(["adb", "connect"])
        process.finished.connect(self._adb_connect_finished)
        self._server_process = process
        self._server_stage = "auto-connect"
        self._append_log("$ waydroid adb connect (automatic recovery)")
        process.start()

    def _launch_server_script(self) -> None:
        process = QProcess(self)
        self._configure_process(process, "android server")
        process.setProgram("/usr/bin/bash")
        process.setArguments([str(SERVER_SCRIPT)])
        process.finished.connect(self._server_script_finished)
        self._server_process = process
        self._server_stage = "server"
        self._append_log("$ scripts/start-server.sh")
        process.start()

    @Slot()
    def startAndroidServer(self) -> None:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop input capture before restarting Android server."))
            return
        if self._server_process is not None and self._server_process.state() != QProcess.NotRunning:
            return

        try:
            result = _run_capture(["adb", "get-state"], timeout=1.0)
            connected = result.returncode == 0 and result.stdout.strip() == "device"
        except (OSError, subprocess.TimeoutExpired):
            connected = False

        if connected:
            self._launch_server_script()
            return

        process = QProcess(self)
        self._configure_process(process, "waydroid adb connect")
        process.setProgram("waydroid")
        process.setArguments(["adb", "connect"])
        process.finished.connect(self._adb_connect_finished)
        self._server_process = process
        self._server_stage = "connect"
        self._append_log("$ waydroid adb connect")
        process.start()

    def _adb_connect_finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        process = self._server_process
        if process is not None:
            self._read_process_output(process, "waydroid adb connect")
            process.deleteLater()
        self._server_process = None
        if code != 0:
            self._set_server_state("ADB CONNECT FAILED", False)
            self._set_status(self.tr("waydroid adb connect failed; automatic retry is rate-limited."))
            return
        self._launch_server_script()

    def _server_script_finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        process = self._server_process
        if process is not None:
            self._read_process_output(process, "android server")
            process.deleteLater()
        self._server_process = None
        if code != 0:
            self._set_server_state("SERVER START FAILED", False)
            self._set_status(self.tr("Android server launch failed; inspect the activity log."))
        else:
            self._set_status(self.tr("Android server launch script completed; checking readiness…"))
            QTimer.singleShot(350, self.refreshServerStatus)

    @Slot()
    def buildProject(self) -> None:
        if self._build_process is not None and self._build_process.state() != QProcess.NotRunning:
            self._set_status(self.tr("Build is already running."))
            return
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop input capture before rebuilding."))
            return
        process = QProcess(self)
        self._configure_process(process, "build")
        process.setProgram("/usr/bin/bash")
        process.setArguments([str(BUILD_SCRIPT)])
        process.finished.connect(self._build_finished)
        self._build_process = process
        self._append_log("$ scripts/build.sh")
        process.start()

    def _build_finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        process = self._build_process
        if process is not None:
            self._read_process_output(process, "build")
            process.deleteLater()
        self._build_process = None
        if code == 0:
            self._set_status(self.tr("Build and all configured checks passed."))
        else:
            self._set_status(self.tr("Build failed with exit code {}; inspect the log.").format(code))

    @Slot()
    def scanInputDevices(self) -> None:
        host = self._host_path()
        if not host.is_file():
            self._set_status(self.tr("Build the Rust host before scanning input devices."))
            return
        if self._scan_process is not None and self._scan_process.state() != QProcess.NotRunning:
            return
        process = QProcess(self)
        self._configure_process(process, "device scan")
        process.setProgram(str(host))
        process.setArguments(["devices"])
        process.finished.connect(self._scan_finished)
        self._scan_process = process
        process.start()

    def _scan_finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        process = self._scan_process
        output = ""
        if process is not None:
            output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
            process.deleteLater()
        self._scan_process = None
        self._device_summary = output.strip() or self.tr("No input-device output.")
        self.deviceSummaryChanged.emit()
        self._set_status(self.tr("Input device scan completed.") if code == 0 else self.tr("Device scan failed."))

    @Slot()
    def discoverAndApplyInputDevices(self) -> None:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before discovering or changing input devices."))
            return
        if self._dirty:
            self._set_status(self.tr("Save or discard profile edits before applying device discovery."))
            return
        host = self._host_path()
        if not host.is_file():
            self._set_status(self.tr("Build the Rust host before discovering input devices."))
            return
        if self._discovery_process is not None and self._discovery_process.state() != QProcess.NotRunning:
            return

        process = QProcess(self)
        self._configure_process(process, "device discovery", stream_output=False)
        process.setProgram(str(host))
        process.setArguments(["discover", "--apply", str(self._profile_path)])
        process.finished.connect(self._discovery_finished)
        self._discovery_process = process
        self._set_status(self.tr("Discovering stable keyboard, mouse and touchpad links…"))
        self._append_log(f"$ waytouch-host discover --apply {self._profile_path}")
        process.start()

    def _discovery_finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        process = self._discovery_process
        output = ""
        if process is not None:
            output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
            process.deleteLater()
        self._discovery_process = None
        self._device_summary = output.strip() or self.tr("Device discovery returned no output.")
        self.deviceSummaryChanged.emit()
        if output.strip():
            self._append_log(output)

        if code != 0:
            self._set_status(self.tr("Device discovery failed. Connect a keyboard and relative mouse with stable udev links; inspect the log."))
            return
        try:
            data = json.loads(self._profile_path.read_text(encoding="utf-8"))
            devices = data["devices"]
            keyboard = devices.get("keyboard", [])
            mouse = devices.get("mouse", [])
            if not keyboard or not mouse:
                raise ValueError("discovery did not configure both keyboard and mouse roles")
            self._profile["devices"] = devices
            self.profileChanged.emit()
            self._set_dirty(False)
            self._set_status(
                self.tr(
                    "Discovery applied: {} keyboard, {} mouse and {} suppress-only link(s). "
                    "Validate the profile before starting."
                ).format(len(keyboard), len(mouse), len(devices.get("suppress", [])))
            )
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            self._set_status(self.tr("Discovery completed, but profile reload failed: {}").format(exc))
            self._append_log(f"DEVICE DISCOVERY RELOAD ERROR: {exc}")

    @Slot()
    def testVirtualMouse(self) -> None:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop controller before the standalone virtual mouse test."))
            return
        if self._test_process is not None and self._test_process.state() != QProcess.NotRunning:
            return
        host = self._host_path()
        if not host.is_file():
            self._set_status(self.tr("Build the Rust host first."))
            return
        process = QProcess(self)
        self._configure_process(process, "uinput test")
        process.setProgram(str(host))
        process.setArguments(["uinput-test"])
        process.finished.connect(self._test_finished)
        self._test_process = process
        self._append_log("$ waytouch-host uinput-test")
        process.start()

    def _test_finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        process = self._test_process
        if process is not None:
            self._read_process_output(process, "uinput test")
            process.deleteLater()
        self._test_process = None
        self._set_status(self.tr("Virtual mouse test completed.") if code == 0 else self.tr("Virtual mouse test failed; inspect log."))

    @Slot()
    def clearLog(self) -> None:
        self._log_text = ""
        self.logChanged.emit()

    @Slot()
    def openProjectFolder(self) -> None:
        QProcess.startDetached("xdg-open", [str(ROOT)])

    @Slot()
    def shutdown(self) -> None:
        """Stop background helpers and release child processes on application exit."""
        self._status_timer.stop()
        self._detection_timer.stop()
        if self._screen_preview_timer is not None:
            self._screen_preview_timer.stop()
        self._screen_preview_enabled = False
        for process in (self._screen_preview_process, self._detection_process):
            if process is not None:
                try:
                    if process.state() != QProcess.NotRunning:
                        process.kill()
                        process.waitForFinished(500)
                except RuntimeError:
                    pass
        self._screen_preview_process = None
        self._detection_process = None

    @Slot()
    def stopForQuit(self) -> None:
        if self._controller is not None or self._preflight_running:
            self.stopControl(True)
        else:
            self.shutdown()
            self.quitRequested.emit()


    # ------------------------------------------------------------------
    # Game detection and automatic profile selection
    # ------------------------------------------------------------------

    @Slot(str, result=bool)
    def setProfilePackage(self, package: str) -> bool:
        """Associate the active profile with an Android package name."""
        if self._editing_blocked():
            return False
        package = str(package).strip()
        if not wtm.valid_package_name(package):
            self._set_status(self.tr("Package names look like com.example.game."))
            return False
        if self._profile.get("game_package") == package:
            return True
        self._push_undo()
        self._profile["game_package"] = package
        self._set_dirty(True)
        self.profileChanged.emit()
        return True

    def _run_dumpsys(self, timeout: float = 1.8) -> str:
        for args in (
            ["adb", "shell", "dumpsys", "activity", "activities"],
            ["adb", "shell", "dumpsys", "window", "windows"],
        ):
            try:
                result = _run_capture(args, timeout=timeout)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout
        return ""

    @Slot(result=str)
    def detectForegroundPackage(self) -> str:
        """Query ADB for the real foreground Android package and report it."""
        package = wtm.parse_foreground_package(self._run_dumpsys())
        self._set_status(
            self.tr("Foreground Android package: {}").format(package)
            if package else self.tr("No foreground Android game package was detected.")
        )
        self._append_log(f"GAME_DETECT package={package or 'none'}")
        return package

    @Slot(bool, result=bool)
    def setAutoProfileDetection(self, value: bool) -> bool:
        value = bool(value)
        if not self.setUiSetting("auto_profile_detection", value):
            return False
        if value:
            self._detection_timer.start()
            QTimer.singleShot(0, self._poll_foreground_package)
            self._set_status(self.tr("Auto profile selection by game package enabled."))
        else:
            self._detection_timer.stop()
            self._set_status(self.tr("Auto profile selection disabled."))
        return True

    def _poll_foreground_package(self) -> None:
        if not bool(self._ui_settings.get("auto_profile_detection", False)):
            return
        if self._editor_open:
            return
        if self._detection_process is not None and self._detection_process.state() != QProcess.NotRunning:
            return
        process = QProcess(self)
        self._configure_process(process, "game detection", stream_output=False)
        process.setProgram("adb")
        process.setArguments(["shell", "dumpsys", "activity", "activities"])
        process.finished.connect(self._detection_finished)
        process.errorOccurred.connect(lambda _error, p=process: self._detection_error(p))
        self._detection_process = process
        process.start()
        QTimer.singleShot(2500, lambda p=process: self._detection_watchdog(p))

    def _detection_watchdog(self, process: QProcess) -> None:
        if self._detection_process is process and process.state() != QProcess.NotRunning:
            process.kill()

    def _detection_error(self, process: QProcess) -> None:
        if self._detection_process is process:
            self._detection_process = None
        self._release_process(process)

    def _detection_finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        process = self._detection_process
        output = ""
        if process is not None:
            output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
            process.deleteLater()
        self._detection_process = None
        if code != 0:
            return
        package = wtm.parse_foreground_package(output)
        if package:
            self._handle_detected_package(package)

    def _profile_path_for_package(self, package: str) -> Path | None:
        if not package or not PROFILE_DIR.is_dir():
            return None
        for path in sorted(PROFILE_DIR.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, ValueError):
                continue
            if isinstance(data, dict) and str(data.get("game_package", "") or "") == package:
                return path
        return None

    def _handle_detected_package(self, package: str) -> bool:
        """Switch profiles for a detected package only after inputs are safe.

        Failure-safe: an unknown package, an unsaved edit or a failed load
        keeps the current profile and never interrupts the running controller
        without first releasing its captured input.
        """
        if not package:
            return False
        if package == self._last_detected_package:
            return False
        self._last_detected_package = package
        if isinstance(self._profile, dict) and self._profile.get("game_package") == package:
            return False
        target = self._profile_path_for_package(package)
        self._append_log(
            f"GAME_DETECTED package={package} profile={target.name if target else 'none'}"
        )
        if target is None:
            return False
        if target.resolve() == self._profile_path.resolve():
            return False
        if self._dirty:
            self._set_status(
                self.tr("Game {} detected, but unsaved profile edits exist. Save or discard them to switch.").format(package)
            )
            return False
        running = self._preflight_running or (
            self._controller is not None and self._controller.state() != QProcess.NotRunning
        )
        if running:
            # Release every captured input first; the switch happens in
            # _controller_finished once the controller has fully exited.
            self._pending_profile_switch = target
            self._resume_after_profile_switch = self._controller is not None
            self._set_status(
                self.tr("Game changed to {}; releasing input before switching profile…").format(package)
            )
            self.stopControl(False)
            return True
        if self.loadProfile(str(target)):
            self._set_status(self.tr("Profile switched to {} for {}.").format(target.name, package))
            return True
        return False

    def _finish_pending_profile_switch(self) -> None:
        target = self._pending_profile_switch
        resume = self._resume_after_profile_switch
        self._pending_profile_switch = None
        self._resume_after_profile_switch = False
        if target is None:
            return
        if self.loadProfile(str(target)):
            self._append_log(f"PROFILE_AUTO_SWITCH path={target} resume={resume}")
            if resume:
                self._set_status(
                    self.tr("Profile switched after input release; restarting controller…")
                )
                QTimer.singleShot(0, self.startControl)
        else:
            self._append_log(f"PROFILE_AUTO_SWITCH_FAILED path={target}; previous profile kept")

    # ------------------------------------------------------------------
    # Control model API (schema v2)
    # ------------------------------------------------------------------

    def _movement_codes(self) -> set[int]:
        controls = self._profile.get("controls", []) if isinstance(self._profile, dict) else []
        dpad = next((c for c in controls if isinstance(c, dict) and c.get("type") == "dpad"), None)
        if dpad is None:
            return set()
        keys = (dpad.get("config") or {}).get("keys") or {}
        return {int(v) for v in keys.values() if isinstance(v, int)} if isinstance(keys, dict) else set()

    @Slot(str, float, float, result=str)
    def addControl(self, kind: str, x: float, y: float) -> str:
        if self._editing_blocked():
            return ""
        kind = str(kind)
        if kind not in wtm.IMPLEMENTED_TYPES:
            self._set_status(self.tr("Control type '{}' is not available in this release.").format(kind))
            return ""
        controls = self._profile.setdefault("controls", [])
        if len(controls) >= wtm.MAX_CONTROLS:
            self._set_status(self.tr("A profile can define at most {} controls.").format(wtm.MAX_CONTROLS))
            return ""
        if kind == "aim" and any(isinstance(c, dict) and c.get("type") == "aim" for c in controls):
            self._set_status(self.tr("A profile can define at most one Aim / Camera control."))
            return ""
        taken = {str(c.get("id")) for c in controls if isinstance(c, dict)}
        base = {
            "tap": "tap", "repeat_tap": "repeat", "dpad": "dpad", "aim": "camera",
            "swipe": "swipe", "zoom": "zoom", "macro": "macro", "multi_action": "macro",
        }.get(kind, kind)
        control_id = wtm.unique_id(base, taken)
        try:
            control = wtm.make_control(kind, control_id, [float(x), float(y)], self._profile)
            if kind not in ("dpad", "aim", "zoom") and not control.get("binding"):
                trigger = wtm.next_trigger(controls, movement_codes=self._movement_codes())
                if trigger is None:
                    raise wtm.ModelError(self.tr("No unused keyboard or mouse trigger is available."))
                control["binding"] = trigger
            wtm.validate_control(control, controls)
        except wtm.ModelError as exc:
            self._set_status(str(exc))
            return ""
        self._push_undo()
        controls.append(control)
        self._after_control_edit(layout=kind in ("tap", "dpad"))
        return control_id

    def _apply_aim_patch(self, old: dict[str, Any], new: dict[str, Any], patch: dict[str, Any]) -> None:
        look = self._profile.setdefault("mouse", {}).setdefault("look", {})
        if "binding" in patch:
            binding = patch["binding"] if isinstance(patch["binding"], dict) else {}
            source, code = binding.get("source"), binding.get("code")
            if source != "mouse" or not wtm.valid_trigger("mouse", code):
                raise wtm.ModelError(self.tr("The Aim control must use a mouse button binding."))
            look["hold_button"] = int(code)
        if "activation" in patch and new.get("activation") not in ("hold", "toggle"):
            raise wtm.ModelError(self.tr("Aim activation must be hold or toggle."))
        if "activation" in patch:
            look["activation_mode"] = new["activation"]
        if "position" in patch or "size" in patch:
            bounds = look.get("touch_bounds")
            if not (isinstance(bounds, (list, tuple)) and len(bounds) == 4 and all(wtm.is_number(v) for v in bounds)):
                bounds = [0.52, 0.06, 0.98, 0.94]
            left, top, right, bottom = (float(v) for v in bounds)
            span_x = max(1e-6, right - left)
            span_y = max(1e-6, bottom - top)
            anchor = look.get("touch_anchor")
            if not wtm.valid_normalized(anchor):
                anchor = [(left + right) / 2, (top + bottom) / 2]
            rel_x = (float(anchor[0]) - left) / span_x
            rel_y = (float(anchor[1]) - top) / span_y
            width = max(0.02, min(1.0, float(new["size"][0])))
            height = max(0.02, min(1.0, float(new["size"][1])))
            cx = float(new["position"][0])
            cy = float(new["position"][1])
            left2, right2 = cx - width / 2, cx + width / 2
            top2, bottom2 = cy - height / 2, cy + height / 2
            if left2 < 0:
                right2 -= left2
                left2 = 0.0
            if right2 > 1:
                left2 -= right2 - 1.0
                right2 = 1.0
            if top2 < 0:
                bottom2 -= top2
                top2 = 0.0
            if bottom2 > 1:
                top2 -= bottom2 - 1.0
                bottom2 = 1.0
            left2, top2 = max(0.0, left2), max(0.0, top2)
            right2, bottom2 = min(1.0, right2), min(1.0, bottom2)
            look["touch_bounds"] = [left2, top2, right2, bottom2]
            look["touch_anchor"] = [
                max(0.0, min(1.0, left2 + rel_x * (right2 - left2))),
                max(0.0, min(1.0, top2 + rel_y * (bottom2 - top2))),
            ]
        _ = old

    @Slot(str, "QVariant", result=bool)
    def updateControl(self, control_id: str, patch: Any) -> bool:
        if self._editing_blocked():
            return False
        if not isinstance(patch, dict):
            return False
        controls = self._profile.get("controls", [])
        index = next(
            (i for i, control in enumerate(controls)
             if isinstance(control, dict) and control.get("id") == control_id),
            None,
        )
        if index is None:
            self._set_status(self.tr("The selected control no longer exists."))
            return False
        old = controls[index]
        kind = old.get("type")
        candidate = copy.deepcopy(old)
        others = [c for i, c in enumerate(controls) if i != index and isinstance(c, dict)]
        try:
            for key, value in patch.items():
                if key == "id":
                    new_id = str(value).strip()
                    if not new_id or len(new_id) > wtm.MAX_ID_LENGTH:
                        raise wtm.ModelError(self.tr("Action names must be non-empty, unique and at most 40 characters."))
                    if any(c.get("id") == new_id for c in others):
                        raise wtm.ModelError(self.tr("Action names must be non-empty, unique and at most 40 characters."))
                    candidate["id"] = new_id
                elif key == "label":
                    candidate["label"] = str(value).strip()[:60]
                elif key == "position":
                    if not wtm.valid_normalized(value):
                        raise wtm.ModelError(self.tr("Action positions must be two finite normalized coordinates."))
                    candidate["position"] = [float(value[0]), float(value[1])]
                elif key == "size":
                    if not (
                        isinstance(value, (list, tuple)) and len(value) == 2
                        and all(wtm.is_number(part) and 0.0 < float(part) <= 1.0 for part in value)
                    ):
                        raise wtm.ModelError(self.tr("Control size must be two values in (0, 1]."))
                    candidate["size"] = [float(value[0]), float(value[1])]
                elif key == "opacity":
                    if not wtm.is_number(value) or not 0.0 <= float(value) <= 1.0:
                        raise wtm.ModelError(self.tr("Opacity must be between 0 and 1."))
                    candidate["opacity"] = float(value)
                elif key in ("visible", "enabled"):
                    candidate[key] = bool(value)
                elif key == "activation":
                    if value not in ("hold", "toggle", "pulse"):
                        raise wtm.ModelError(self.tr("Activation must be hold, toggle or pulse."))
                    candidate["activation"] = value
                elif key == "binding":
                    if kind == "aim":
                        continue
                    binding = value if isinstance(value, dict) else {}
                    source, code = binding.get("source"), binding.get("code")
                    if source in (None, "", "none") and code in (None, ""):
                        if kind in ("tap", "repeat_tap", "swipe", "macro", "multi_action"):
                            raise wtm.ModelError(self.tr("This control type needs a keyboard or mouse binding."))
                        candidate["binding"] = {}
                    else:
                        if not wtm.valid_trigger(source, code):
                            raise wtm.ModelError(self.tr("This input code is invalid or reserved."))
                        for existing_source, existing_code in wtm.all_triggers(others):
                            if (existing_source, existing_code) == (source, code):
                                raise wtm.ModelError(self.tr("This input code is invalid or already assigned."))
                        if source == "key" and code in self._movement_codes() and kind != "dpad":
                            raise wtm.ModelError(self.tr("This key is assigned to the D-Pad."))
                        candidate["binding"] = {"source": source, "code": int(code)}
                elif key == "config":
                    if not isinstance(value, dict):
                        raise wtm.ModelError(self.tr("Control configuration must be an object."))
                    config = candidate.get("config")
                    if not isinstance(config, dict):
                        config = {}
                        candidate["config"] = config
                    for config_key, config_value in value.items():
                        if config_value is None:
                            config.pop(config_key, None)
                        else:
                            config[config_key] = copy.deepcopy(config_value)
                elif key == "type":
                    continue
                else:
                    raise wtm.ModelError(self.tr("Unknown control field: {}").format(key))
            if kind == "aim":
                self._apply_aim_patch(old, candidate, patch)
                wtm.sync_aim_control(self._profile)
                # Re-read the aim control after mirroring mouse.look back to it.
                candidate["position"] = list(candidate["position"])
            else:
                wtm.validate_control(candidate, others)
        except wtm.ModelError as exc:
            self._set_status(str(exc))
            self.profileChanged.emit()
            return False
        self._push_undo()
        controls[index] = candidate
        layout = kind in ("tap", "dpad") or (kind == "aim" and bool({"position", "size", "binding", "activation"} & patch.keys()))
        self._after_control_edit(layout=layout)
        return True

    @Slot(str, result=bool)
    def deleteControl(self, control_id: str) -> bool:
        if self._editing_blocked():
            return False
        controls = self._profile.get("controls", [])
        index = next(
            (i for i, control in enumerate(controls)
             if isinstance(control, dict) and control.get("id") == control_id),
            None,
        )
        if index is None:
            return False
        kind = controls[index].get("type")
        self._push_undo()
        if kind == "aim":
            # Removing the camera control disables mouse look; the control
            # returns as soon as look is re-enabled in Mouse Settings.
            self._profile.setdefault("mouse", {}).setdefault("look", {})["enabled"] = False
        controls.pop(index)
        self._after_control_edit(layout=True)
        self._set_status(self.tr("Control '{}' removed.").format(control_id))
        return True

    @Slot(str, result=str)
    def duplicateControl(self, control_id: str) -> str:
        if self._editing_blocked():
            return ""
        controls = self._profile.get("controls", [])
        index = next(
            (i for i, control in enumerate(controls)
             if isinstance(control, dict) and control.get("id") == control_id),
            None,
        )
        if index is None:
            return ""
        source = controls[index]
        kind = source.get("type")
        if kind == "aim":
            self._set_status(self.tr("A profile can define at most one Aim / Camera control."))
            return ""
        taken = {str(c.get("id")) for c in controls if isinstance(c, dict)}
        new_id = wtm.unique_id(f"{control_id}_copy", taken)
        clone = copy.deepcopy(source)
        clone["id"] = new_id
        if str(clone.get("label", "")).strip():
            clone["label"] = (str(clone["label"]) + " copy")[:60]
        position = clone.get("position", [0.5, 0.5])
        clone["position"] = [min(1.0, float(position[0]) + 0.03), min(1.0, float(position[1]) + 0.03)]
        if kind != "dpad":
            trigger = wtm.next_trigger(controls, movement_codes=self._movement_codes())
            if trigger is None:
                self._set_status(self.tr("No unused keyboard or mouse trigger is available."))
                return ""
            clone["binding"] = trigger
        try:
            wtm.validate_control(clone, controls)
        except wtm.ModelError as exc:
            self._set_status(str(exc))
            return ""
        self._push_undo()
        controls.append(clone)
        self._after_control_edit(layout=True)
        self._set_status(self.tr("Duplicated '{}' as '{}'.").format(control_id, new_id))
        return new_id

    # ------------------------------------------------------------------
    # Control schemes (multiple layouts per game profile)
    # ------------------------------------------------------------------

    def _scheme(self, scheme_id: str) -> dict[str, Any] | None:
        schemes = self._profile.get("schemes", []) if isinstance(self._profile, dict) else []
        return next((s for s in schemes if isinstance(s, dict) and s.get("id") == scheme_id), None)

    @Slot(str, result=bool)
    def setActiveScheme(self, scheme_id: str) -> bool:
        if self._editing_blocked():
            return False
        target = self._scheme(scheme_id)
        if target is None:
            return False
        if self._profile.get("active_scheme") == scheme_id:
            return True
        self._push_undo()
        self._profile["active_scheme"] = scheme_id
        self._profile["controls"] = copy.deepcopy(target.get("controls", []))
        self._after_control_edit(layout=True)
        self._set_status(self.tr("Control scheme '{}' selected.").format(target.get("name", scheme_id)))
        return True

    @Slot(str, result=str)
    def addScheme(self, name: str) -> str:
        if self._editing_blocked():
            return ""
        name = str(name).strip()[:60] or self.tr("Scheme")
        schemes = self._profile.setdefault("schemes", [])
        taken = {str(s.get("id")) for s in schemes if isinstance(s, dict)}
        base = wtm.slugify(name)
        scheme_id, suffix = base, 2
        while scheme_id in taken:
            scheme_id = f"{base}-{suffix}"
            suffix += 1
        self._push_undo()
        schemes.append({
            "id": scheme_id,
            "name": name,
            "controls": copy.deepcopy(self._profile.get("controls", [])),
        })
        self._profile["active_scheme"] = scheme_id
        self._after_control_edit(layout=False)
        return scheme_id

    @Slot(str, str, result=bool)
    def renameScheme(self, scheme_id: str, name: str) -> bool:
        if self._editing_blocked():
            return False
        target = self._scheme(scheme_id)
        name = str(name).strip()[:60]
        if target is None or not name:
            return False
        self._push_undo()
        target["name"] = name
        self._after_control_edit(layout=False)
        return True

    @Slot(str, result=bool)
    def deleteScheme(self, scheme_id: str) -> bool:
        if self._editing_blocked():
            return False
        schemes = self._profile.get("schemes", [])
        if len(schemes) <= 1:
            self._set_status(self.tr("A profile must keep at least one control scheme."))
            return False
        if self._profile.get("active_scheme") == scheme_id:
            self._set_status(self.tr("Switch to another scheme before deleting the active one."))
            return False
        index = next((i for i, s in enumerate(schemes) if isinstance(s, dict) and s.get("id") == scheme_id), None)
        if index is None:
            return False
        self._push_undo()
        schemes.pop(index)
        self._after_control_edit(layout=False)
        return True

    # ------------------------------------------------------------------
    # Profile manager: create, rename, duplicate, delete, import/export, backup
    # ------------------------------------------------------------------

    def _profile_catalogue(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        if not PROFILE_DIR.is_dir():
            return result
        active_resolved = self._profile_path.resolve()
        for path in sorted(PROFILE_DIR.glob("*.json"), key=lambda item: item.name.lower()):
            if not path.is_file():
                continue
            entry: dict[str, Any] = {
                "file": path.name,
                "path": str(path),
                "name": path.stem,
                "game": "",
                "scheme": "",
                "controls": 0,
                "valid": False,
                "active": path.resolve() == active_resolved,
            }
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    controls = data.get("controls") if isinstance(data.get("controls"), list) else []
                    active_id = data.get("active_scheme")
                    for scheme in data.get("schemes", []) if isinstance(data.get("schemes"), list) else []:
                        if isinstance(scheme, dict) and scheme.get("id") == active_id:
                            entry["scheme"] = str(scheme.get("name", active_id))
                            break
                    entry["name"] = str(data.get("profile_name") or path.stem)
                    entry["game"] = str(data.get("game") or "")
                    entry["controls"] = len(controls)
                    entry["valid"] = True
            except (OSError, json.JSONDecodeError, ValueError):
                pass
            result.append(entry)
        return result

    def _write_profile_file(self, path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.stem}.", suffix=".json.tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _free_profile_path(self, name: str) -> Path:
        slug = wtm.slugify(name)
        candidate = PROFILE_DIR / f"{slug}.json"
        suffix = 2
        while candidate.exists():
            candidate = PROFILE_DIR / f"{slug}-{suffix}.json"
            suffix += 1
        return candidate

    def _rust_validate(self, data: dict[str, Any]) -> tuple[bool, str]:
        okay, details, temp_path = self._validate_profile_data(data)
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        return okay, details

    @Slot(str, str, result=bool)
    def createProfile(self, name: str, template: str = "blank") -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop controller before editing or saving a profile."))
            return False
        if self._dirty:
            self._set_status(self.tr("Save current changes before switching profiles."))
            return False
        display_name = str(name).strip()
        if not display_name:
            self._set_status(self.tr("Profile name must not be empty."))
            return False
        template = str(template or "blank")
        try:
            if template == "default":
                data = json.loads((ROOT / "profiles" / "default.json").read_text(encoding="utf-8"))
                data["profile_name"] = display_name
            elif template in ("free_fire", "free-fire"):
                data = json.loads((ROOT / "profiles" / "free-fire.json").read_text(encoding="utf-8"))
                data["profile_name"] = display_name
            elif template == "blank":
                data = wtm.blank_profile(display_name)
            else:
                raise ValueError(f"unknown template '{template}'")
            if not isinstance(data, dict):
                raise ValueError("profile template is not a JSON object")
            self._ensure_profile_defaults(data)
            data["profile_name"] = display_name
            data.setdefault("game", display_name)
            data["layout_revision"] = 0
        except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
            self._set_status(self.tr("Profile creation failed: {}").format(exc))
            return False
        okay, details = self._rust_validate(data)
        if not okay:
            self._append_log("PROFILE CREATE REJECTED:\n" + details)
            self._set_status(self.tr("Profile creation blocked by validation."))
            return False
        path = self._free_profile_path(display_name)
        try:
            self._write_profile_file(path, data)
        except OSError as exc:
            self._set_status(self.tr("Profile creation failed: {}").format(exc))
            return False
        self._refresh_profile_files()
        self._set_status(self.tr("Created profile {}.").format(path.name))
        return self.loadProfile(str(path))

    @Slot(str, str, result=bool)
    def renameProfile(self, path_value: str, new_name: str) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before editing profiles."))
            return False
        display_name = str(new_name).strip()
        if not display_name:
            self._set_status(self.tr("Profile name must not be empty."))
            return False
        path = self._resolve_profile_path(path_value)
        if not path.is_file():
            return False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Profile root must be a JSON object.")
            self._ensure_profile_defaults(data)
        except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
            self._set_status(self.tr("Rename failed: {}").format(exc))
            return False
        data["profile_name"] = display_name
        target = self._free_profile_path(display_name)
        try:
            self._write_profile_file(target, data)
            if target.resolve() != path.resolve():
                path.unlink()
        except OSError as exc:
            self._set_status(self.tr("Rename failed: {}").format(exc))
            return False
        if self._profile_path.resolve() == path.resolve():
            self._profile_path = target
            self._profile["profile_name"] = display_name
            self.profileChanged.emit()
        self._refresh_profile_files()
        self._set_status(self.tr("Renamed profile to {}.").format(target.name))
        return True

    @Slot(str, str, result=bool)
    def duplicateProfile(self, path_value: str, new_name: str) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before editing profiles."))
            return False
        display_name = str(new_name).strip()
        if not display_name:
            self._set_status(self.tr("Profile name must not be empty."))
            return False
        path = self._resolve_profile_path(path_value)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Profile root must be a JSON object.")
            self._ensure_profile_defaults(data)
        except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
            self._set_status(self.tr("Duplicate failed: {}").format(exc))
            return False
        data["profile_name"] = display_name
        target = self._free_profile_path(display_name)
        try:
            self._write_profile_file(target, data)
        except OSError as exc:
            self._set_status(self.tr("Duplicate failed: {}").format(exc))
            return False
        self._refresh_profile_files()
        self._set_status(self.tr("Duplicated profile as {}.").format(target.name))
        return True

    @Slot(str, result=bool)
    def deleteProfile(self, path_value: str) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before deleting profiles."))
            return False
        path = self._resolve_profile_path(path_value)
        if not path.is_file():
            return False
        if path.name == "default.json":
            self._set_status(self.tr("The default template profile cannot be deleted."))
            return False
        if path.resolve() == self._profile_path.resolve():
            self._set_status(self.tr("Switch to another profile before deleting the active one."))
            return False
        try:
            path.unlink()
        except OSError as exc:
            self._set_status(self.tr("Delete failed: {}").format(exc))
            return False
        self._refresh_profile_files()
        self._set_status(self.tr("Deleted profile {}.").format(path.name))
        return True

    @Slot(str, result=bool)
    def importProfile(self, source_value: str) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before importing profiles."))
            return False
        source = Path(source_value).expanduser()
        if not source.is_file():
            self._set_status(self.tr("Import file does not exist: {}").format(source))
            return False
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Profile root must be a JSON object.")
            self._ensure_profile_defaults(data)
        except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
            self._set_status(self.tr("Import failed: {}").format(exc))
            return False
        okay, details = self._rust_validate(data)
        if not okay:
            self._append_log("PROFILE IMPORT REJECTED:\n" + details)
            self._set_status(self.tr("Import blocked: Rust validation rejected this profile."))
            return False
        display_name = str(data.get("profile_name") or source.stem)
        target = self._free_profile_path(display_name)
        try:
            self._write_profile_file(target, data)
        except OSError as exc:
            self._set_status(self.tr("Import failed: {}").format(exc))
            return False
        self._refresh_profile_files()
        self._set_status(self.tr("Imported {} as {}.").format(source.name, target.name))
        if not self._dirty:
            return self.loadProfile(str(target))
        return True

    @Slot(str, str, result=bool)
    def exportProfile(self, path_value: str, destination_value: str) -> bool:
        source = self._resolve_profile_path(path_value)
        if not source.is_file():
            self._set_status(self.tr("Profile does not exist: {}").format(source))
            return False
        destination = Path(destination_value).expanduser()
        if destination.is_dir():
            destination = destination / source.name
        if destination.suffix.lower() != ".json":
            destination = destination.with_suffix(".json")
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Profile root must be a JSON object.")
            self._ensure_profile_defaults(data)
            self._write_profile_file(destination, data)
        except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
            self._set_status(self.tr("Export failed: {}").format(exc))
            return False
        self._set_status(self.tr("Exported profile to {}.").format(destination))
        return True

    def _backup_root(self) -> Path:
        return PROFILE_DIR / "backups"

    @Slot(result=str)
    def backupProfiles(self) -> str:
        try:
            backup_dir = self._backup_root() / f"backup-{time.strftime('%Y%m%d-%H%M%S')}"
            suffix = 2
            while backup_dir.exists():
                backup_dir = self._backup_root() / f"backup-{time.strftime('%Y%m%d-%H%M%S')}-{suffix}"
                suffix += 1
            backup_dir.mkdir(parents=True, exist_ok=False)
            copied: list[str] = []
            for path in sorted(PROFILE_DIR.glob("*.json")):
                if path.is_file():
                    shutil.copy2(path, backup_dir / path.name)
                    copied.append(path.name)
            self._write_profile_file(backup_dir / "manifest.json", {
                "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "profiles": copied,
            })
            self._set_status(self.tr("Backed up {} profile(s) to {}.").format(len(copied), backup_dir.name))
            return str(backup_dir)
        except OSError as exc:
            self._set_status(self.tr("Backup failed: {}").format(exc))
            return ""

    @Slot(result="QVariantList")
    def backups(self) -> list[dict[str, str]]:
        root = self._backup_root()
        if not root.is_dir():
            return []
        result: list[dict[str, str]] = []
        for path in sorted(root.iterdir(), reverse=True):
            if path.is_dir():
                count = len([item for item in path.glob("*.json") if item.name != "manifest.json"])
                result.append({"name": path.name, "path": str(path), "count": str(count)})
        return result

    @Slot(str, result=bool)
    def restoreBackup(self, backup_value: str) -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before restoring a backup."))
            return False
        backup_dir = Path(backup_value).expanduser()
        if not backup_dir.is_dir():
            self._set_status(self.tr("Backup folder does not exist."))
            return False
        restored = 0
        for source in sorted(backup_dir.glob("*.json")):
            if source.name == "manifest.json":
                continue
            try:
                data = json.loads(source.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    continue
                self._ensure_profile_defaults(data)
            except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError):
                continue
            target = PROFILE_DIR / source.name
            if target.exists():
                shutil.copy2(target, target.with_suffix(target.suffix + ".bak"))
            try:
                self._write_profile_file(target, data)
                restored += 1
            except OSError:
                continue
        self._refresh_profile_files()
        if restored:
            self._set_status(self.tr("Restored {} profile(s) from backup.").format(restored))
            if not self._dirty and self._profile_path.name != "default.json":
                self.loadProfile(str(self._profile_path))
        else:
            self._set_status(self.tr("No restorable profiles were found in this backup."))
        return restored > 0

    @Slot(str, result=bool)
    def resetProfile(self, path_value: str = "") -> bool:
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before resetting profiles."))
            return False
        target = self._resolve_profile_path(path_value) if path_value else self._profile_path
        try:
            template = json.loads((ROOT / "profiles" / "default.json").read_text(encoding="utf-8"))
            if not isinstance(template, dict):
                raise ValueError("default template is not a JSON object")
            self._ensure_profile_defaults(template)
            devices = None
            display_name = target.stem
            if target.is_file():
                try:
                    previous = json.loads(target.read_text(encoding="utf-8"))
                    if isinstance(previous, dict):
                        if isinstance(previous.get("devices"), dict):
                            devices = previous["devices"]
                        display_name = str(previous.get("profile_name") or display_name)
                except (OSError, json.JSONDecodeError):
                    pass
            if devices is not None:
                template["devices"] = devices
            template["profile_name"] = display_name
            template["layout_revision"] = int(time.time_ns() // 1_000_000)
            template["active_scheme"] = "default"
            template["schemes"] = [{
                "id": "default", "name": "Default",
                "controls": copy.deepcopy(template.get("controls", [])),
            }]
            wtm.sync_profile(template)
            self._write_profile_file(target, template)
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            self._set_status(self.tr("Reset failed: {}").format(exc))
            return False
        self._refresh_profile_files()
        if target.resolve() == self._profile_path.resolve():
            self._profile = template
            self._layout_dirty = True
            self._set_dirty(True)
            self._reset_history()
            self.profileChanged.emit()
            self.schemesChanged.emit()
        self._set_status(self.tr("Profile {} reset to the default layout.").format(target.name))
        return True

    # ------------------------------------------------------------------
    # Game Controls panel shortcuts and editor lifecycle
    # ------------------------------------------------------------------

    def _set_game_control(self, key: str, value: Any) -> None:
        if self._editing_blocked():
            return
        game_controls = self._profile.setdefault("game_controls", {})
        if not isinstance(game_controls, dict):
            game_controls = {}
            self._profile["game_controls"] = game_controls
        if game_controls.get(key) == value:
            return
        self._push_undo()
        game_controls[key] = value
        self._set_dirty(True)
        self.profileChanged.emit()
        self._queue_overlay_publish()

    @Slot(bool)
    def setGameControlsEnabled(self, value: bool) -> None:
        self._set_game_control("enabled", bool(value))

    @Slot(bool)
    def setShowOverlay(self, value: bool) -> None:
        self._set_game_control("show_overlay", bool(value))

    @Slot(float)
    def setOverlayOpacity(self, value: float) -> None:
        try:
            opacity = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            return
        self._set_game_control("overlay_opacity", opacity)

    @Slot(bool)
    def setEditorOpen(self, value: bool) -> None:
        """Pause background status probes while the full-screen editor is open."""
        value = bool(value)
        if self._editor_open == value:
            return
        self._editor_open = value
        if value:
            self._status_polling_was_active = self._status_timer.isActive()
            self._status_timer.stop()
        else:
            if self._status_polling_was_active:
                self._status_timer.start()
                QTimer.singleShot(0, self.refreshServerStatus)
            self._status_polling_was_active = False
            if self._screen_preview_enabled:
                self.setScreenPreviewEnabled(False)
        self.uiSettingsChanged.emit()

    # ------------------------------------------------------------------
    # Persistent UI settings (~/.config/waytouch/ui.json)
    # ------------------------------------------------------------------

    @staticmethod
    def _ui_settings_path() -> Path:
        config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        return config_home / "waytouch" / "ui.json"

    def _load_ui_settings(self) -> dict[str, Any]:
        try:
            data = json.loads(self._ui_settings_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError, ValueError):
            return {}

    @Slot(str, "QVariant", result="QVariant")
    def uiSetting(self, key: str, default: Any = None) -> Any:
        return self._ui_settings.get(key, default)

    @Slot(str, "QVariant", result=bool)
    def setUiSetting(self, key: str, value: Any) -> bool:
        if self._ui_settings.get(key) == value:
            return True
        self._ui_settings[key] = value
        try:
            path = self._ui_settings_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".ui.", suffix=".tmp")
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    json.dump(self._ui_settings, handle, ensure_ascii=False, indent=2, allow_nan=False)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temporary, 0o600)
                os.replace(temporary, path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        except OSError as exc:
            self._append_log(f"UI SETTINGS SAVE ERROR: {exc}")
            return False
        self.uiSettingsChanged.emit()
        return True

    # ------------------------------------------------------------------
    # Passive Android controls overlay (protocol OVERLAY on port 27184)
    # ------------------------------------------------------------------

    def _overlay_should_show(self) -> bool:
        game_controls = self._profile.get("game_controls") if isinstance(self._profile, dict) else {}
        if not isinstance(game_controls, dict) or not bool(game_controls.get("show_overlay", True)):
            return False
        running = self._preflight_running or (
            self._controller is not None and self._controller.state() != QProcess.NotRunning
        )
        return running

    def _build_overlay_payload(self, show: bool | None = None) -> dict[str, Any]:
        visible = self._overlay_should_show() if show is None else bool(show)
        return wtm.overlay_payload(
            self._profile,
            visible,
            lambda code, source: key_name_for_code(int(code), str(source)),
        )

    def _queue_overlay_publish(self, show: bool | None = None) -> None:
        """Send the current overlay snapshot to Android without blocking the UI."""
        if not isinstance(self._profile, dict) or not self._profile:
            return
        try:
            payload = self._build_overlay_payload(show)
        except (TypeError, ValueError, KeyError):
            return
        with self._overlay_lock:
            self._overlay_revision = max(self._overlay_revision + 1, time.time_ns() // 1_000_000)
            revision = self._overlay_revision
        threading.Thread(
            target=self._send_overlay_payload,
            args=(revision, payload),
            name="waytouch-overlay-publish",
            daemon=True,
        ).start()

    def _send_overlay_payload(self, revision: int, payload: dict[str, Any]) -> str:
        """Publish one OVERLAY frame; returns the Android reply or OFFLINE ..."""
        try:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            command = f"OVERLAY {revision} {body}\n"
            with socket.create_connection(("127.0.0.1", 27184), timeout=0.45) as connection:
                connection.settimeout(0.45)
                _authenticate_socket(connection)
                connection.sendall(command.encode("utf-8"))
                with connection.makefile("r", encoding="utf-8") as reader:
                    reply = reader.readline().strip()
        except (OSError, ValueError, TypeError) as exc:
            reply = f"OFFLINE {exc}"
        self._overlay_last_result = reply
        return reply

    # ------------------------------------------------------------------
    # Editor helpers: discard, screen capture, key capture, diagnostics
    # ------------------------------------------------------------------

    @Slot(result=bool)
    def discardChanges(self) -> bool:
        """Revert the in-memory profile to the last saved file (editor Cancel)."""
        if self._controller is not None or self._preflight_running:
            self._set_status(self.tr("Stop the controller before editing the profile."))
            return False
        try:
            data = json.loads(self._profile_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Profile root must be a JSON object.")
            self._ensure_profile_defaults(data)
            data.setdefault("layout_revision", 0)
        except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
            self._set_status(self.tr("Profile load failed: {}").format(exc))
            return False
        self._profile = data
        self._layout_dirty = False
        self._set_dirty(False)
        self._reset_history()
        self.profileChanged.emit()
        self.schemesChanged.emit()
        self._set_status(self.tr("Reverted to the last saved profile."))
        return True

    def _store_screen_png(self, data: bytes) -> str:
        state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
        directory = state_home / "waytouch"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / "screen-capture.png"
            descriptor, temporary = tempfile.mkstemp(dir=directory, prefix=".screen.", suffix=".tmp")
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temporary, 0o600)
                os.replace(temporary, target)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        except OSError as exc:
            self._set_status(self.tr("Screen capture could not be saved: {}").format(exc))
            return ""
        self._screen_capture_path = str(target)
        self._screen_capture_stamp += 1
        self.screenCaptureChanged.emit()
        return str(target)

    @Slot(result=str)
    def captureAndroidScreen(self) -> str:
        """Grab the live Waydroid screen once via ADB for the Controls Editor canvas."""
        try:
            result = subprocess.run(
                ["adb", "exec-out", "screencap", "-p"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=2.5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._set_status(self.tr("Screen capture unavailable: {}").format(exc))
            return ""
        if result.returncode != 0 or not result.stdout.startswith(b"\x89PNG"):
            self._set_status(
                self.tr("Screen capture failed. Start Waydroid, connect ADB and open the game first.")
            )
            return ""
        stored = self._store_screen_png(result.stdout)
        if stored:
            self._set_status(self.tr("Captured the live Android screen."))
        return stored

    @Slot(bool, result=bool)
    def setScreenPreviewEnabled(self, value: bool) -> bool:
        """Non-blocking periodic screen capture while the Controls Editor is open.

        Frames are fetched by an asynchronous QProcess every 1.2 s; the Rust
        input engine is a separate process and is never paused or blocked.
        """
        value = bool(value)
        if value and not self._editor_open:
            self._set_status(self.tr("Open the Controls Editor to preview the live screen."))
            value = False
        if self._screen_preview_timer is None:
            timer = QTimer(self)
            try:
                configured = int(self._ui_settings.get("editor_live_screen_interval_ms", 1200))
            except (TypeError, ValueError):
                configured = 1200
            self._screen_preview_base_interval_ms = max(800, min(3000, configured))
            timer.setInterval(self._screen_preview_base_interval_ms)
            timer.timeout.connect(self._request_screen_preview_frame)
            self._screen_preview_timer = timer
        if value and not self._screen_preview_timer.isActive():
            self._screen_preview_failures = 0
            self._screen_preview_timer.setInterval(self._screen_preview_base_interval_ms)
        if self._screen_preview_enabled == value:
            if value:
                self._request_screen_preview_frame()
            return value
        self._screen_preview_enabled = value
        if value:
            self._screen_preview_timer.start()
            self._request_screen_preview_frame()
            self._set_status(self.tr("Live screen preview enabled (1.2 s refresh)."))
        else:
            self._screen_preview_timer.stop()
            if self._screen_preview_process is not None and self._screen_preview_process.state() != QProcess.NotRunning:
                self._screen_preview_process.kill()
            self._set_status(self.tr("Live screen preview stopped."))
        self.screenCaptureChanged.emit()
        return value

    def _request_screen_preview_frame(self) -> None:
        if not self._screen_preview_enabled or self._editor_open is False:
            return
        process = self._screen_preview_process
        if process is not None and process.state() != QProcess.NotRunning:
            return  # previous frame still in flight; drop this tick
        process = QProcess(self)
        process.setProgram("adb")
        process.setArguments(["exec-out", "screencap", "-p"])
        process.setProcessChannelMode(QProcess.SeparateChannels)
        process.finished.connect(lambda code, _status, p=process: self._screen_preview_finished(p, code))
        process.errorOccurred.connect(lambda _error, p=process: self._screen_preview_error(p))
        self._screen_preview_process = process
        process.start()
        QTimer.singleShot(2500, lambda p=process: self._screen_preview_watchdog(p))

    def _screen_preview_watchdog(self, process: QProcess) -> None:
        if self._screen_preview_process is process and process.state() != QProcess.NotRunning:
            # Never let a stalled adb call hold the preview pipeline forever.
            process.kill()
            self._screen_preview_note_failure()

    def _screen_preview_note_success(self) -> None:
        self._screen_preview_failures = 0
        if self._screen_preview_timer is not None:
            self._screen_preview_timer.setInterval(self._screen_preview_base_interval_ms)

    def _screen_preview_note_failure(self) -> None:
        """Back off capture frequency when ADB/screencap is unavailable."""
        self._screen_preview_failures = min(10, self._screen_preview_failures + 1)
        if self._screen_preview_timer is None:
            return
        # 1.5x backoff capped at 5 s so a disconnected device is not polled hard.
        interval = int(self._screen_preview_base_interval_ms * (1.5 ** min(4, self._screen_preview_failures)))
        self._screen_preview_timer.setInterval(min(5000, max(self._screen_preview_base_interval_ms, interval)))

    def _screen_preview_finished(self, process: QProcess, code: int) -> None:
        data = bytes(process.readAllStandardOutput())
        process.deleteLater()
        if self._screen_preview_process is process:
            self._screen_preview_process = None
        if code == 0 and data.startswith(b"\x89PNG"):
            if self._store_screen_png(data):
                self._screen_preview_note_success()
                return
        self._screen_preview_note_failure()

    def _screen_preview_error(self, process: QProcess) -> None:
        if self._screen_preview_process is process:
            self._screen_preview_process = None
        self._release_process(process)
        self._screen_preview_note_failure()

    @staticmethod
    def _release_process(process: QProcess) -> None:
        try:
            if process.state() != QProcess.NotRunning:
                process.kill()
                process.waitForFinished(200)
        except RuntimeError:
            pass
        process.deleteLater()

    @Slot(int, str, result=str)
    def keyNameForEvdev(self, code: int, source: str = "key") -> str:
        return key_name_for_code(int(code), str(source))

    def _query_android_display(self) -> dict[str, Any] | None:
        try:
            with socket.create_connection(("127.0.0.1", 27184), timeout=0.6) as connection:
                connection.settimeout(0.6)
                _authenticate_socket(connection)
                connection.sendall(b"DISPLAY\n")
                with connection.makefile("r", encoding="utf-8") as reader:
                    line = reader.readline().strip()
            if not line or line.startswith("ERR"):
                return None
            data = json.loads(line)
            width, height = int(data["width"]), int(data["height"])
            rotation = int(data.get("rotation", 0)) % 4
            if width < 2 or height < 2:
                return None
            return {"width": width, "height": height, "rotation": rotation}
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            return None

    @Slot(result=bool)
    def syncDisplayFromAndroid(self) -> bool:
        """Calibration helper: adopt the live Android display size and rotation."""
        if self._editing_blocked():
            return False
        display = self._query_android_display()
        if display is None:
            self._set_status(
                self.tr("Android display is unavailable. Start Waydroid and the Android service first.")
            )
            return False
        current = self._profile.setdefault("display", {})
        if current.get("width") == display["width"] and current.get("height") == display["height"] \
                and int(current.get("rotation", 0)) == display["rotation"]:
            self._set_status(
                self.tr("Display already matches Android: %1 × %2 (rotation %3).")
                .replace("%1", str(display["width"]))
                .replace("%2", str(display["height"]))
                .replace("%3", str(display["rotation"]))
            )
            return True
        self._push_undo()
        current["width"] = display["width"]
        current["height"] = display["height"]
        current["rotation"] = display["rotation"]
        self._set_dirty(True)
        self.profileChanged.emit()
        self._set_status(
            self.tr("Display synced from Android: %1 × %2 (rotation %3).")
            .replace("%1", str(display["width"]))
            .replace("%2", str(display["height"]))
            .replace("%3", str(display["rotation"]))
        )
        return True

    @Slot(int, str, result=int)
    def evdevCodeForQtKey(self, qt_key: int, text: str = "") -> int:
        """Translate a Qt key event into a Linux evdev KEY_* code (-1 if unknown)."""
        special = {
            0x20: 57, 0x01000004: 28, 0x01000005: 28, 0x01000001: 15, 0x01000003: 14,
            0x01000020: 42, 0x01000012: 105, 0x01000013: 103, 0x01000014: 106,
            0x01000015: 108, 0x01000016: 104, 0x01000017: 109, 0x01000010: 102,
            0x01000011: 107, 0x01000006: 110, 0x01000007: 111,
            0x2d: 12, 0x3d: 13, 0x5b: 26, 0x5d: 27, 0x5c: 43, 0x3b: 39,
            0x27: 40, 0x60: 41, 0x2c: 51, 0x2e: 52, 0x2f: 53,
        }
        if qt_key in special:
            return special[qt_key]
        if 0x41 <= qt_key <= 0x5A:  # A-Z
            letters = [
                30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50,
                49, 24, 25, 16, 19, 31, 20, 22, 47, 17, 45, 21, 44,
            ]
            return letters[qt_key - 0x41]
        if 0x30 <= qt_key <= 0x39:  # 1..9 then 0
            digit = qt_key - 0x30
            return 11 if digit == 0 else digit + 1
        if 0x01000030 <= qt_key <= 0x0100003B:  # F1..F12
            index = qt_key - 0x01000030
            return (59 + index) if index < 10 else (87 + (index - 10))
        if text and len(text) == 1:
            lowered = text.lower()
            if "a" <= lowered <= "z":
                return self.evdevCodeForQtKey(ord(lowered.upper()), "")
        return -1

def main() -> int:
    # The Nuitka-bundled AppImage binary doubles as the runtime CLI so scripts
    # can use the bundled release manager without a system Python installation.
    if len(sys.argv) >= 2 and sys.argv[1] == "--release-manager":
        return rm.main(sys.argv[2:])
    if len(sys.argv) >= 2 and sys.argv[1] == "--version":
        print(f"WayTouch {rm.__version__}")
        return 0
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle

    QQuickStyle.setStyle("Material")
    app = QGuiApplication([])
    app.setApplicationName("WayTouch")
    app.setOrganizationName("WayTouch")
    app.setOrganizationDomain("waytouch.local")
    install_ui_translator(app)
    backend = WayTouchBackend()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("wayTouchApi", backend)
    engine.load(str(ROOT / "gui" / "main.qml"))
    if not engine.rootObjects():
        return 2
    backend.quitRequested.connect(app.quit)
    app.aboutToQuit.connect(backend.shutdown)
    if os.environ.get("WAYTOUCH_SMOKE_TEST") == "1":
        QTimer.singleShot(500, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
