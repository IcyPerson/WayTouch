#!/usr/bin/env python3
"""Localization regression checks for the WayTouch desktop interface.

Run with WAYTOUCH_UI_LANG=fa to verify the Persian catalog:

1. The compiled catalog installs and actually translates UI strings.
2. Right-to-left languages set the uiRightToLeft layout-mirroring flag.
3. gui/i18n/waytouch_fa.ts carries no unfinished/obsolete entries.
4. The committed catalogs are in sync with the qsTr()/tr() sources
   (lupdate re-extraction finds no new or changed source texts).
"""

import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gui"))

from PySide6.QtCore import QObject, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

import waytouch  # noqa: E402
from waytouch import WayTouchBackend, install_ui_translator  # noqa: E402

LANGUAGE = os.environ.get("WAYTOUCH_UI_LANG", "fa")
if LANGUAGE != "fa":
    raise SystemExit(f"This check currently verifies the fa catalog (got {LANGUAGE!r}).")
# Self-contained: force the fa catalog even when the caller did not set it.
os.environ["WAYTOUCH_UI_LANG"] = "fa"

# --- 1. Catalog files are complete -----------------------------------------

fa_ts = ROOT / "gui" / "i18n" / "waytouch_fa.ts"
tree = ET.parse(fa_ts)
unfinished = [
    (msg.find("source").text or "")
    for msg in tree.getroot().iter("message")
    if msg.find("translation").get("type") in ("unfinished", "vanished", "obsolete")
]
if unfinished:
    raise SystemExit(f"waytouch_fa.ts has unfinished/obsolete entries: {unfinished[:5]}")

# --- 2. Catalogs are in sync with the sources -------------------------------

lupdate = Path(sys.executable).parent / "pyside6-lupdate"
if not lupdate.is_file():
    found = subprocess.run(["which", "pyside6-lupdate"], capture_output=True, text=True).stdout.strip()
    lupdate = Path(found) if found else None
if lupdate is not None and lupdate.is_file():
    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp) / "drift.ts"
        qml_sources = sorted(str(path) for path in (ROOT / "gui").rglob("*.qml"))
        subprocess.run(
            [str(lupdate), *qml_sources, str(ROOT / "gui" / "waytouch.py"), "-ts", str(probe)],
            check=True, capture_output=True,
        )
        probe_tree = ET.parse(probe)
        extracted = {
            (ctx.find("name").text, msg.find("source").text)
            for ctx in probe_tree.getroot().findall("context")
            for msg in ctx.findall("message")
        }
        committed = {
            (ctx.find("name").text, msg.find("source").text)
            for ctx in tree.getroot().findall("context")
            for msg in ctx.findall("message")
        }
        added = extracted - committed
        if added:
            raise SystemExit(
                "Translation catalogs are out of date: run "
                "`pyside6-lupdate gui/main.qml gui/pages/*.qml gui/components/*.qml gui/waytouch.py -ts gui/i18n/waytouch_fa.ts` "
                f"and translate the new entries: {sorted(added)[:5]}"
            )
        print(f"I18N_CATALOG_SYNC_OK extracted={len(extracted)} committed={len(committed)}")
else:
    print("I18N_CATALOG_SYNC_SKIPPED (pyside6-lupdate not found)")

# --- 3. The fa catalog installs and translates at runtime -------------------

QQuickStyle.setStyle("Material")
app = QGuiApplication([])
installed = install_ui_translator(app)
if installed != "fa":
    raise SystemExit(f"Expected the fa catalog to install, got {installed!r}.")

hero = app.translate("main", "Ready when you are")
if hero == "Ready when you are" or not hero.strip():
    raise SystemExit(f"fa catalog did not translate the hero title: {hero!r}")

backend_status = app.translate("WayTouchBackend", "Ready.")
if backend_status == "Ready." or not backend_status.strip():
    raise SystemExit(f"fa catalog did not translate backend strings: {backend_status!r}")
print(f"I18N_TRANSLATION_OK hero={hero!r} status={backend_status!r}")

# --- 4. QML loads with the catalog and reports RTL --------------------------

backend = WayTouchBackend(auto_probe=False)
QQmlEngine.setObjectOwnership(backend, QQmlEngine.CppOwnership)
engine = QQmlApplicationEngine()
backend.setParent(engine)
context = engine.rootContext()
context.setContextProperty("wayTouchApi", backend)
errors: list[str] = []
engine.warnings.connect(lambda warnings: errors.extend(str(item.toString()) for item in warnings))
engine.load(QUrl.fromLocalFile(str(ROOT / "gui" / "main.qml")))
if not engine.rootObjects():
    for error in errors:
        print(error, file=sys.stderr)
    raise SystemExit("Qt Quick failed to load gui/main.qml with the fa catalog installed.")

root = engine.rootObjects()[0]
if not bool(backend.uiRightToLeft):
    raise SystemExit("uiRightToLeft must be True while the fa catalog is active.")

hero_label = root.findChild(QObject, "heroTitleLabel")
if hero_label is None:
    raise SystemExit("heroTitleLabel is missing from the command bar.")
if hero_label.property("text") != hero:
    raise SystemExit(
        f"Hero label was not translated in QML: {hero_label.property('text')!r} != {hero!r}"
    )

translated_status = backend.statusMessage
if translated_status == "Ready." or not translated_status.strip():
    raise SystemExit(f"Backend initial status was not translated: {translated_status!r}")

print(f"I18N_QML_RTL_OK hero_label={hero_label.property('text')!r} rtl=true status={translated_status!r}")
print("i18n regression checks passed")
