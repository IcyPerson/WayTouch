#!/usr/bin/env python3
"""Single source of truth for WayTouch product-version synchronization.

Checks that the product version agrees across:
  * rust-host/Cargo.toml
  * rust-host/Cargo.lock (waytouch-host package entry, committed to Git)
  * android-editor/src/main/AndroidManifest.xml (versionName/versionCode)
  * gui/release_manager.py (__version__ used by the AppImage bootstrapper)
and optionally a release tag, release-manifest.json, the built Rust Host
``--version`` output and the built APK's aapt badging.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SEMVER = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
SEMVER_RE = re.compile(rf"^{SEMVER}$")
TAG_RE = re.compile(rf"^v({SEMVER})$")
PACKAGE_NAME = "com.waytouch.editor"


@dataclasses.dataclass
class VersionReport:
    cargo_toml: str = ""
    cargo_lock: str = ""
    android_version_name: str = ""
    android_version_code: int = 0
    release_manager: str = ""
    manifest: str = ""
    host: str = ""
    apk_version_name: str = ""
    apk_version_code: int = 0
    apk_package: str = ""
    tag: str = ""

    @property
    def product_version(self) -> str:
        return self.cargo_toml or self.android_version_name or self.release_manager

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def read_cargo_toml_version(root: Path) -> str:
    text = (root / "rust-host" / "Cargo.toml").read_text(encoding="utf-8")
    match = re.search(rf'^version\s*=\s*"({SEMVER})"', text, re.MULTILINE)
    if not match:
        raise ValueError("cannot read a stable X.Y.Z version from rust-host/Cargo.toml")
    return match.group(1)


def read_cargo_lock_version(root: Path) -> str:
    lock = root / "rust-host" / "Cargo.lock"
    if not lock.is_file():
        raise ValueError("rust-host/Cargo.lock is missing; restore it from Git (it must stay tracked)")
    text = lock.read_text(encoding="utf-8")
    entries = re.findall(
        r'\[\[package\]\]\s*\nname\s*=\s*"waytouch-host"\s*\nversion\s*=\s*"([^"]+)"', text
    )
    if len(entries) != 1:
        raise ValueError(f"expected exactly one waytouch-host entry in Cargo.lock, found {len(entries)}")
    return entries[0]


def read_android_manifest(root: Path) -> tuple[str, int, str]:
    manifest = root / "android-editor" / "src" / "main" / "AndroidManifest.xml"
    text = manifest.read_text(encoding="utf-8")
    name = re.search(r'android:versionName="([^"]+)"', text)
    code = re.search(r'android:versionCode="([0-9]+)"', text)
    package = re.search(r'package="([^"]+)"', text)
    if not name or not code:
        raise ValueError("AndroidManifest.xml is missing versionName/versionCode")
    return name.group(1), int(code.group(1)), package.group(1) if package else ""


def read_release_manager_version(root: Path) -> str:
    text = (root / "gui" / "release_manager.py").read_text(encoding="utf-8")
    match = re.search(rf'^__version__\s*=\s*"({SEMVER})"', text, re.MULTILINE)
    if not match:
        raise ValueError("gui/release_manager.py has no stable __version__ constant")
    return match.group(1)


def git_tracks_cargo_lock(root: Path) -> bool | None:
    if not (root / ".git").exists():
        return None
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--error-unmatch", "rust-host/Cargo.lock"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.returncode == 0


def read_host_binary_version(host: Path, timeout: float = 5.0) -> str:
    result = subprocess.run(
        [str(host), "--version"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        raise ValueError(f"{host} --version exited with {result.returncode}: {result.stdout.strip()}")
    match = re.search(rf"waytouch-host\s+({SEMVER})", result.stdout)
    if not match:
        raise ValueError(f"unexpected --version output from {host}: {result.stdout.strip()!r}")
    return match.group(1)


def read_apk_badging(apk: Path, root: Path | None = None) -> tuple[str, str, int]:
    aapt = os.environ.get("AAPT")
    if not aapt:
        aapt = shutil.which("aapt") or ""
    if not aapt and root is not None:
        for base in (
            os.environ.get("ANDROID_HOME"),
            os.environ.get("ANDROID_SDK_ROOT"),
            str(Path.home() / "android" / "SDK"),
        ):
            if not base:
                continue
            build_tools = Path(base) / "build-tools"
            if build_tools.is_dir():
                for candidate in sorted(build_tools.glob("*"), reverse=True):
                    tool = candidate / "aapt"
                    if tool.is_file() and os.access(tool, os.X_OK):
                        aapt = str(tool)
                        break
            if aapt:
                break
    if not aapt:
        raise ValueError("aapt is not available to inspect the APK")
    result = subprocess.run(
        [aapt, "dump", "badging", str(apk)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        check=False,
    )
    if result.returncode != 0:
        raise ValueError(f"aapt dump badging failed: {result.stdout.strip()[:200]}")
    match = re.search(
        r"package: name='([^']+)' versionCode='([0-9]+)' versionName='([^']+)'", result.stdout
    )
    if not match:
        raise ValueError("aapt badging did not contain package name/versionCode/versionName")
    return match.group(1), match.group(3), int(match.group(2))


def validate_versions(
    root: str | Path,
    *,
    tag: str | None = None,
    manifest_path: str | Path | None = None,
    host_path: str | Path | None = None,
    apk_path: str | Path | None = None,
    require_tracked_lock: bool = True,
) -> tuple[bool, list[str], VersionReport]:
    root = Path(root).resolve()
    report = VersionReport()
    errors: list[str] = []

    def capture(label: str, func: Any) -> Any:
        try:
            return func()
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{label}: {exc}")
            return None

    report.cargo_toml = capture("Cargo.toml", lambda: read_cargo_toml_version(root)) or ""
    report.cargo_lock = capture("Cargo.lock", lambda: read_cargo_lock_version(root)) or ""
    android = capture("AndroidManifest.xml", lambda: read_android_manifest(root))
    if android:
        report.android_version_name, report.android_version_code, _ = android
    report.release_manager = capture("release_manager.py", lambda: read_release_manager_version(root)) or ""

    if require_tracked_lock:
        tracked = git_tracks_cargo_lock(root)
        if tracked is False:
            errors.append("rust-host/Cargo.lock is not tracked by Git; it must remain a committed project file")

    versions = {
        "Cargo.toml": report.cargo_toml,
        "Cargo.lock": report.cargo_lock,
        "AndroidManifest.xml": report.android_version_name,
        "release_manager.py": report.release_manager,
    }
    for label, value in versions.items():
        if value and not SEMVER_RE.match(value):
            errors.append(f"{label} version {value!r} is not a stable X.Y.Z version")
    present = {label: value for label, value in versions.items() if value}
    unique = set(present.values())
    if len(unique) > 1:
        detail = ", ".join(f"{label}={value}" for label, value in present.items())
        errors.append(f"version drift between product sources: {detail}")
    product = report.cargo_toml or report.android_version_name

    if tag is not None:
        report.tag = tag
        match = TAG_RE.match(tag)
        if not match:
            errors.append(f"release tag {tag!r} is not a stable vMAJOR.MINOR.PATCH tag")
        elif product and match.group(1) != product:
            errors.append(f"release tag {tag!r} does not match product version {product!r}")

    if manifest_path is not None:
        manifest_file = Path(manifest_path)
        try:
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
            sys.path.insert(0, str(root / "gui"))
            import release_manager as rm  # type: ignore

            manifest = rm.Manifest.from_dict(data, expected_tag=f"v{product}" if product else None)
            report.manifest = manifest.version
            if product and manifest.version != product:
                errors.append(f"release-manifest.json version {manifest.version!r} != product {product!r}")
            for key, component in manifest.components.items():
                if product and component.version != product:
                    errors.append(
                        f"release-manifest.json components.{key}.version {component.version!r} != {product!r}"
                    )
        except Exception as exc:
            errors.append(f"release-manifest.json: {exc}")

    if host_path is not None:
        host = Path(host_path)
        reported = capture("host --version", lambda: read_host_binary_version(host))
        if reported:
            report.host = reported
            if product and reported != product:
                errors.append(f"host --version reports {reported!r}, product version is {product!r}")

    if apk_path is not None:
        apk = Path(apk_path)
        badging = capture("APK badging", lambda: read_apk_badging(apk, root))
        if badging:
            report.apk_package, report.apk_version_name, report.apk_version_code = badging
            if report.apk_package != PACKAGE_NAME:
                errors.append(f"APK package {report.apk_package!r} is not {PACKAGE_NAME!r}")
            if product and report.apk_version_name != product:
                errors.append(f"APK versionName {report.apk_version_name!r} != product {product!r}")
            if report.android_version_code and report.apk_version_code != report.android_version_code:
                errors.append(
                    f"APK versionCode {report.apk_version_code} != AndroidManifest.xml {report.android_version_code}"
                )

    return not errors, errors, report


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--tag", help="Release tag to validate (vX.Y.Z)")
    parser.add_argument("--manifest", help="release-manifest.json to validate")
    parser.add_argument("--host", help="Built Rust host binary to run with --version")
    parser.add_argument("--apk", help="Built APK to inspect with aapt")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    ok, errors, report = validate_versions(
        args.root,
        tag=args.tag,
        manifest_path=args.manifest,
        host_path=args.host,
        apk_path=args.apk,
    )
    if args.json:
        print(json.dumps({"ok": ok, "errors": errors, **report.as_dict()}, indent=2, sort_keys=True))
    else:
        if ok:
            print(
                "Version sync OK: "
                f"Cargo.toml={report.cargo_toml} Cargo.lock={report.cargo_lock} "
                f"AndroidManifest={report.android_version_name} ({report.android_version_code}) "
                f"release_manager={report.release_manager}"
                + (f" tag={report.tag}" if report.tag else "")
                + (f" manifest={report.manifest}" if report.manifest else "")
                + (f" host={report.host}" if report.host else "")
                + (f" apk={report.apk_version_name}" if report.apk_version_name else "")
            )
        else:
            for error in errors:
                print(f"VERSION SYNC ERROR: {error}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
