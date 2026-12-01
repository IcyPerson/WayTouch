#!/usr/bin/env python3
"""Regression test: malformed profile shapes must not crash the backend.

A hand-edited profile can store an array, string or null where the backend
expects a JSON object (e.g. ``"mouse": []``). ``_ensure_profile_defaults``
used to raise AttributeError, which escaped the loaders and either crashed
startup (``_load_initial_profile``) or left ``loadProfile`` with a new
profile path paired with stale data (the state was committed before the
defaults pass ran). Both paths must fail cleanly and keep prior state.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QCoreApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gui"))
from waytouch import WayTouchBackend  # noqa: E402

app = QCoreApplication([])
backend = WayTouchBackend(auto_probe=False)

# Startup with a corrupt profile must degrade to an empty profile, not crash.
with tempfile.TemporaryDirectory() as tmp:
    broken = Path(tmp) / "broken.json"
    broken.write_text(json.dumps({"mouse": [], "cursor": None, "look": 5}), encoding="utf-8")
    backend._profile_path = broken
    backend._load_initial_profile()
    assert backend.profile == {}, "corrupt profile must degrade to empty, not crash"
    assert "PROFILE LOAD ERROR" in backend.logText, "the failure must be surfaced in the log"

# loadProfile must reject the same shapes and keep the previous profile.
good = ROOT / "profiles" / "default.json"
assert backend.loadProfile(str(good)), "valid profile must load"
before = backend.profile
before_path = backend.profilePath

with tempfile.TemporaryDirectory() as tmp:
    broken = Path(tmp) / "broken2.json"
    broken.write_text(json.dumps({"mouse": {"look": "not-an-object"}}), encoding="utf-8")
    assert not backend.loadProfile(str(broken)), "malformed profile must be rejected"
    assert backend.profile == before, "rejected load must keep the previous data"
    assert backend.profilePath == before_path, "rejected load must keep the previous path"

# The defaults pass itself must raise ValueError (caught by the loaders).
for shape in ([], "text", None, 5):
    try:
        WayTouchBackend._ensure_profile_defaults({"mouse": shape})
    except ValueError:
        continue
    raise AssertionError(f"mouse={shape!r} must raise ValueError")

print("profile-shape regression checks passed")
