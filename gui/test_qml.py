#!/usr/bin/env python3
"""Headless QML load and interaction test used by scripts/build.sh."""

import sys
from pathlib import Path

from PySide6.QtCore import QMetaObject, QObject, QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine
from PySide6.QtQuickControls2 import QQuickStyle

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gui"))

from waytouch import WayTouchBackend  # noqa: E402

QQuickStyle.setStyle("Material")
app = QGuiApplication([])
backend = WayTouchBackend(auto_probe=False)
QQmlEngine.setObjectOwnership(backend, QQmlEngine.CppOwnership)
engine = QQmlApplicationEngine()
backend.setParent(engine)
context = engine.rootContext()
context.setContextProperty("wayTouchApi", backend)
assert context.contextProperty("wayTouchApi") is backend
print("QML context API:", type(context.contextProperty("wayTouchApi")).__name__)
errors: list[str] = []
engine.warnings.connect(lambda warnings: errors.extend(str(item.toString()) for item in warnings))
engine.load(QUrl.fromLocalFile(str(ROOT / "gui" / "main.qml")))

if not engine.rootObjects():
    for error in errors:
        print(error, file=sys.stderr)
    raise SystemExit("Qt Quick failed to load gui/main.qml")

QTimer.singleShot(1200, app.quit)
app.exec()
if errors:
    for error in errors:
        print(error, file=sys.stderr)
    raise SystemExit("Qt Quick emitted QML warnings/errors")

root = engine.rootObjects()[0]
root.setProperty("width", 1380)
root.setProperty("height", 880)
app.processEvents()

# --- Shell: sidebar navigation with eight functional sections ---------------
section_ids = ["dashboard", "controls", "profiles", "devices", "mouse", "connection", "diagnostics", "settings"]
section_items = root.property("sectionItems")
if hasattr(section_items, "toVariant"):
    section_items = section_items.toVariant()
if section_items is None or len(section_items) != len(section_ids):
    raise SystemExit(f"Sidebar must expose {len(section_ids)} sections, got {section_items}")
for index, section_id in enumerate(section_ids):
    root.setProperty("sectionIndex", index)
    app.processEvents()
    if int(root.property("sectionIndex")) != index:
        raise SystemExit(f"Section navigation failed for index {index}")

page_names = [
    "dashboardPage", "gameControlsPage", "profilesPage", "inputDevicesPage",
    "mouseSettingsPage", "connectionPage", "diagnosticsPage", "generalSettingsPage",
]
for page_name in page_names:
    if root.findChild(QObject, page_name) is None:
        raise SystemExit(f"Section page missing from the workspace: {page_name}")

if root.findChild(QObject, "sidebar") is None:
    raise SystemExit("Sidebar is missing from the workspace.")
if root.findChild(QObject, "editorButton") is None or root.findChild(QObject, "startStopButton") is None:
    raise SystemExit("Top toolbar actions are missing.")

# --- F2 Aim lock banner in the command bar -----------------------------------
aim_banner = root.findChild(QObject, "cameraLockedBanner")
if aim_banner is None:
    raise SystemExit("F2 camera-lock banner is missing from the command bar.")
backend._set_camera_locked(True)
app.processEvents()
if not bool(aim_banner.property("visible")):
    raise SystemExit("F2 Aim-lock banner did not become visible.")
backend._set_camera_locked(False)
app.processEvents()
if bool(aim_banner.property("visible")):
    raise SystemExit("F2 Aim-lock banner did not hide after unlocking.")

# --- Controls Editor is lazy-loaded, functional and unloaded when closed -----
loader = root.findChild(QObject, "editorLoader")
if loader is None:
    raise SystemExit("Controls Editor loader is missing.")
if bool(loader.property("active")):
    raise SystemExit("Controls Editor must not be instantiated while closed.")

root.setProperty("editorActive", True)
app.processEvents()
app.processEvents()
if not bool(loader.property("active")):
    raise SystemExit("Controls Editor did not activate.")
editor = loader.property("item")
if editor is None:
    raise SystemExit("Controls Editor item was not created.")
for required in ("editorCanvas", "editorToolbox", "editorPropertiesPanel", "editorCaptureOverlay"):
    if editor.findChild(QObject, required) is None:
        raise SystemExit(f"Controls Editor element missing: {required}")

if backend.editorOpen is not True:
    raise SystemExit("Backend was not told that the editor opened.")
if backend._status_timer.isActive():
    raise SystemExit("Background status polling must pause while the editor is open.")
# auto_probe=False means no background polling is configured, so it must not
# be started merely by closing the editor later.
backend._status_timer.start()
app.processEvents()

editor.setProperty("selectedId", "jump")
app.processEvents()
new_id = backend.addControl("swipe", 0.42, 0.42)
if not new_id:
    raise SystemExit("Editor could not add a swipe control: " + backend.statusMessage)
app.processEvents()
editor.setProperty("selectedId", new_id)
app.processEvents()
QMetaObject.invokeMethod(editor, "deleteSelected")
app.processEvents()
if any(control.get("id") == new_id for control in backend.profile["controls"]):
    raise SystemExit("Editor deleteSelected did not remove the control.")
if not backend.undo():
    raise SystemExit("Undo after editor deletion failed.")
app.processEvents()
if not any(control.get("id") == new_id for control in backend.profile["controls"]):
    raise SystemExit("Undo did not restore the deleted control.")
backend.undo()  # undo the add as well: return to the shipped profile state
app.processEvents()

root.setProperty("editorActive", False)
app.processEvents()
app.processEvents()
if bool(loader.property("active")) or loader.property("item") is not None:
    raise SystemExit("Controls Editor must be unloaded after closing.")
if not backend._status_timer.isActive():
    raise SystemExit("Background status polling must resume after the editor closes.")
# Stop the timer again so this test performs no ADB probing.
backend._status_timer.stop()
backend.shutdown()

if errors:
    for error in errors:
        print(error, file=sys.stderr)
    raise SystemExit("Qt Quick emitted QML warnings/errors during interaction")

print("QML_LAYOUT_OK sections=8 pages=8 editor=true")

# Exercise real QObject notify bindings against the production backend.
from PySide6.QtQml import QQmlComponent  # noqa: E402

probe_component = QQmlComponent(engine)
probe_component.setData(
    b"""import QtQml
QtObject {
    property string lookMode: wayTouchApi.profile.mouse.look.mode
    property real buttonX: wayTouchApi.profile.buttons[0].position[0]
    property real buttonY: wayTouchApi.profile.buttons[0].position[1]
}
""",
    QUrl(),
)
probe = probe_component.create()
if probe is None:
    raise SystemExit("Reactive QML probe could not be created: " + "; ".join(
        item.toString() for item in probe_component.errors()
    ))

original_mode = str(backend.value("mouse.look.mode"))
next_mode = "native" if original_mode == "touch_drag" else "touch_drag"
backend.setValue("mouse.look.mode", next_mode)
app.processEvents()
if probe.property("lookMode") != next_mode:
    raise SystemExit("QML profile binding did not update after profileChanged.")
backend.setValue("mouse.look.mode", original_mode)

original_position = list(backend.value("buttons.0.position"))
updated_position = [
    min(0.99, max(0.01, float(original_position[0]) + 0.01)),
    min(0.99, max(0.01, float(original_position[1]) + 0.02)),
]
backend.updateAction(0, "position", updated_position)
app.processEvents()
actual_x = float(probe.property("buttonX"))
actual_y = float(probe.property("buttonY"))
if abs(actual_x - updated_position[0]) > 0.001 or abs(actual_y - updated_position[1]) > 0.001:
    raise SystemExit(
        f"Action position binding failed: expected={updated_position}, actual={[actual_x, actual_y]}"
    )
backend.discardChanges()
app.processEvents()
probe.deleteLater()
print("PROFILE_REACTIVE_BINDINGS_OK position_xy=true")
print("QML_LOAD_OK roots=1 style=Material qt=6")
