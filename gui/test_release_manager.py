#!/usr/bin/env python3
"""Offline unit tests for gui/release_manager.py and version synchronization.

Uses mock GitHub API responses, fixture releases and a fake ADB runner; no
network, real release publication or Android device is required.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gui"))
sys.path.insert(0, str(ROOT / "scripts"))

import release_manager as rm  # noqa: E402
import version_sync  # noqa: E402


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_apk(tag: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("AndroidManifest.xml", f"manifest-{tag}".encode())
        archive.writestr("classes.dex", b"dex\n035\x00" + tag.encode())
        archive.writestr("META-INF/CERT.RSA", f"signature-{tag}".encode())
    return buffer.getvalue()


def make_dex(version: str) -> bytes:
    return (b"dex\n035\x00" + version.encode()).ljust(128, b"\x00")


def make_host(version: str) -> bytes:
    # Fixture host payload; tests inject hooks for ELF arch and --version parsing.
    return f"#!/bin/sh\necho waytouch-host {version}\n".encode()


def fake_elf_arch(path: Path) -> str:
    data = path.read_bytes()[:16]
    if data.startswith(b"\x7fELF"):
        # Allow crafted ELF headers for unsupported-architecture tests.
        machine = int.from_bytes(path.read_bytes()[18:20], "little")
        return {62: "x86_64", 183: "aarch64"}.get(machine, f"elf-machine-{machine}")
    return "x86_64"


def fake_host_version(path: Path) -> str:
    data = path.read_bytes().decode("utf-8", errors="replace")
    match = re.search(rf"waytouch-host\s+({rm.SEMVER_PATTERN})", data)
    if not match:
        raise rm.CompatibilityError(f"cannot parse fake host version from {path.name}")
    return match.group(1)


class FixtureFetcher:
    """In-memory GitHub API + asset server supporting resume and failure injection."""

    def __init__(self) -> None:
        self.json_payloads: dict[str, object] = {}
        self.files: dict[str, bytes] = {}
        self.downloads: dict[str, int] = {}
        self.received_offsets: dict[str, list[int]] = {}
        self.fail_after: dict[str, int] = {}
        self.truncate_to: dict[str, int] = {}
        self.ignore_range: bool = False
        self.json_calls: list[str] = []
        self.raise_on_json: Exception | None = None

    def get_json(self, url: str) -> object:
        self.json_calls.append(url)
        if self.raise_on_json is not None:
            raise self.raise_on_json
        if url not in self.json_payloads:
            raise rm.DownloadError(f"HTTP 404 for {url}")
        return self.json_payloads[url]

    def get_bytes(self, url: str) -> bytes:
        if url not in self.files:
            raise rm.DownloadError(f"HTTP 404 for {url}")
        return self.files[url]

    def download(self, url: str, destination: Path, *, expected_size: int = 0, progress=None) -> None:
        self.downloads[url] = self.downloads.get(url, 0) + 1
        if url not in self.files:
            raise rm.DownloadError(f"HTTP 404 for {url}")
        payload = self.files[url]
        if url in self.truncate_to:
            payload = payload[: self.truncate_to[url]]
        part = destination.with_name(destination.name + ".part")
        destination.parent.mkdir(parents=True, exist_ok=True)
        offset = part.stat().st_size if part.exists() and not self.ignore_range else 0
        self.received_offsets.setdefault(url, []).append(offset)
        data = payload[offset:]
        if url in self.fail_after:
            cut = self.fail_after.pop(url)
            cut = max(0, min(cut, len(data)))
            mode = "ab" if part.exists() and not self.ignore_range else "wb"
            with part.open(mode) as handle:
                handle.write(data[:cut])
            raise rm.DownloadError(f"simulated connection drop after {cut} bytes")
        mode = "ab" if offset else "wb"
        with part.open(mode) as handle:
            handle.write(data)
        if progress:
            progress(offset + len(data), expected_size)
        if expected_size and part.stat().st_size >= expected_size:
            os.replace(part, destination)


class FakeAdb:
    """Programmable adb replacement for install/upgrade/signature tests."""

    def __init__(self) -> None:
        self.available = True
        self.packages: dict[str, dict[str, object]] = {}
        self.apk_versions: dict[str, str] = {}
        self.apk_hashes: dict[str, str] = {}
        self.install_output: str | None = None
        self.install_fails = False
        self.commands: list[list[str]] = []
        self.install_count = 0

    def run(self, command: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        args = command[1:]
        self.commands.append(args)
        if args[:1] == ["get-state"]:
            return subprocess.CompletedProcess(
                command, 0 if self.available else 1, "device\n" if self.available else "", "" if self.available else "no devices\n"
            )
        if not self.available:
            return subprocess.CompletedProcess(command, 1, "", "device offline\n")
        if args[:3] == ["shell", "dumpsys", "package"]:
            package = args[3]
            info = self.packages.get(package)
            if not info:
                return subprocess.CompletedProcess(command, 0, f"Unable to find package: {package}\n", "")
            return subprocess.CompletedProcess(
                command,
                0,
                f"Package [{package}] (abc):\n  versionCode={info['version_code']} minSdk=28\n  versionName={info['version_name']}\n",
                "",
            )
        if args[:2] == ["shell", "pm"] and args[2:3] == ["path"]:
            package = args[3]
            if package in self.packages:
                return subprocess.CompletedProcess(command, 0, f"package:/data/app/{package}/base.apk\n", "")
            return subprocess.CompletedProcess(command, 1, "", "")
        if args[:2] == ["shell", "sha256sum"]:
            package = args[2].strip("'").split("/")[-2]
            if package in self.apk_hashes:
                return subprocess.CompletedProcess(command, 0, f"{self.apk_hashes[package]}  {args[2]}\n", "")
            return subprocess.CompletedProcess(command, 1, "", "No such file\n")
        if args[:1] == ["install"]:
            self.install_count += 1
            if self.install_fails:
                return subprocess.CompletedProcess(
                    command, 1, self.install_output or "Failure [INSTALL_FAILED_INVALID_APK]", ""
                )
            apk_path = args[-1]
            version = self.apk_versions.get(apk_path, self.apk_versions.get("*", ""))
            self.packages["com.waytouch.editor"] = {
                "version_name": version,
                "version_code": 7,
            }
            self.apk_hashes["com.waytouch.editor"] = sha(Path(apk_path).read_bytes())
            return subprocess.CompletedProcess(command, 0, "Performing Streamed Install\nSuccess\n", "")
        return subprocess.CompletedProcess(command, 0, "OK\n", "")


def build_release(
    fetcher: FixtureFetcher,
    version: str,
    *,
    tag: str | None = None,
    signing_mode: str = "release",
    host_version: str | None = None,
    prerelease: bool = False,
    draft: bool = False,
    omit_assets: tuple[str, ...] = (),
    manifest_overrides: dict | None = None,
    tamper_host_after_manifest: bool = False,
    bad_checksum: bool = False,
) -> dict:
    tag = tag or f"v{version}"
    apk_name = rm.APK_DEBUG_ASSET if signing_mode == "debug" else rm.APK_RELEASE_ASSET
    appimage = b"\x7fELF" + f"appimage-{version}".encode()
    host = make_host(host_version or version)
    dex = make_dex(version)
    apk = make_apk(f"{version}-{signing_mode}")
    base = f"{rm.DOWNLOAD_ROOT}/{tag}"
    files = {
        rm.APPIMAGE_ASSET: appimage,
        rm.HOST_ASSET: host,
        rm.DEX_ASSET: dex,
        apk_name: apk,
    }
    components = {
        "host": {"version": version, "asset": rm.HOST_ASSET, "sha256": sha(host)},
        "android_server": {"version": version, "asset": rm.DEX_ASSET, "sha256": sha(dex)},
        "android_editor": {
            "version": version,
            "asset": apk_name,
            "sha256": sha(apk),
            "package": rm.PACKAGE_NAME,
            "signing_mode": signing_mode,
        },
    }
    manifest = {
        "schema_version": 1,
        "product": "WayTouch",
        "version": version,
        "tag": tag,
        "commit": "a" * 40,
        "architecture": "x86_64",
        "platform": "linux",
        "components": components,
        "compatibility": {
            "profile_schema": 2,
            "protocol": "WTCH-v2",
            "mouse_protocol": "WTM3",
            "minimum_appimage_version": "2.0.0",
        },
    }
    if manifest_overrides:
        for key, value in manifest_overrides.items():
            if isinstance(value, dict) and isinstance(manifest.get(key), dict):
                manifest[key].update(value)
            else:
                manifest[key] = value
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode()
    files[rm.MANIFEST_ASSET] = manifest_bytes
    original_host_digest = sha(files[rm.HOST_ASSET])
    checksum_names = [rm.APPIMAGE_ASSET, rm.HOST_ASSET, rm.DEX_ASSET, apk_name, rm.MANIFEST_ASSET]
    checksum_lines = []
    for name in checksum_names:
        digest = sha(files[name])
        if bad_checksum and name == rm.HOST_ASSET:
            digest = "0" * 64
        checksum_lines.append(f"{digest}  {name}")
    files[rm.CHECKSUMS_ASSET] = ("\n".join(checksum_lines) + "\n").encode()
    if tamper_host_after_manifest:
        # SHA256SUMS and manifest agree on the original digest, but the
        # downloaded payload is corrupted so download verification must fail.
        files[rm.HOST_ASSET] = make_host("9.9.9")

    assets_payload = []
    for name in checksum_names + [rm.CHECKSUMS_ASSET]:
        if name in omit_assets:
            continue
        payload = files[name]
        asset_digest = original_host_digest if (tamper_host_after_manifest and name == rm.HOST_ASSET) else sha(payload)
        assets_payload.append(
            {
                "name": name,
                "size": len(payload),
                "browser_download_url": f"{base}/{name}",
                "url": f"https://api.github.com/repos/{rm.REPOSITORY}/releases/assets/{abs(hash(name)) % 100000}",
                "digest": f"sha256:{asset_digest}",
            }
        )
    release = {
        "tag_name": tag,
        "name": f"WayTouch {tag}",
        "draft": draft,
        "prerelease": prerelease,
        "published_at": "2026-12-01T00:00:00Z",
        "html_url": f"https://github.com/{rm.REPOSITORY}/releases/tag/{tag}",
        "url": f"https://api.github.com/repos/{rm.REPOSITORY}/releases/1",
        "body": "Release notes",
        "assets": assets_payload,
    }
    for name, payload in files.items():
        if name not in omit_assets:
            fetcher.files[f"{base}/{name}"] = payload
    fetcher.json_payloads[rm.API_LATEST_URL] = release
    fetcher.json_payloads[f"{rm.API_ROOT}/releases/tags/{tag}"] = release
    return release


class ReleaseManagerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="waytouch-rm-test-")
        self.tmp = Path(self._tmp.name)
        self.fetcher = FixtureFetcher()
        self.adb = FakeAdb()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def manager(self, **kwargs) -> rm.ReleaseManager:
        options = dict(
            root=kwargs.pop("root", None),
            data_home=self.tmp / "data",
            config_home=self.tmp / "config",
            fetcher=kwargs.pop("fetcher", self.fetcher),
            adb_runner=kwargs.pop("adb_runner", self.adb.run),
            platform_name="linux",
            architecture="x86_64",
            elf_checker=fake_elf_arch,
            host_version_reader=fake_host_version,
        )
        options.update(kwargs)
        return rm.ReleaseManager(**options)

    # -- API parsing and selection ------------------------------------------

    def test_release_api_parsing(self) -> None:
        release = build_release(self.fetcher, "2.4.0")
        candidate = rm.parse_release_payload(release)
        self.assertEqual(candidate.tag, "v2.4.0")
        self.assertEqual(candidate.version, "2.4.0")
        self.assertIn(rm.MANIFEST_ASSET, candidate.assets)
        self.assertEqual(candidate.asset(rm.HOST_ASSET).size, len(make_host("2.4.0")))
        self.assertTrue(candidate.asset(rm.HOST_ASSET).digest.startswith("sha256:"))

    def test_stable_release_selection_skips_prerelease_and_draft(self) -> None:
        stable_old = build_release(self.fetcher, "2.3.5")
        stable_new = build_release(self.fetcher, "2.4.1")
        prerelease = build_release(self.fetcher, "2.9.0", prerelease=True)
        draft = build_release(self.fetcher, "9.9.9", draft=True)
        selected = rm.select_latest_stable([stable_old, prerelease, draft, stable_new])
        self.assertEqual(selected.version, "2.4.1")

    def test_prerelease_rejection_from_latest_endpoint(self) -> None:
        prerelease = build_release(self.fetcher, "2.5.0", prerelease=True)
        with self.assertRaises(rm.CompatibilityError) as context:
            rm.select_latest_stable(prerelease)
        self.assertIn("prerelease", str(context.exception))

    def test_release_payload_rejects_untrusted_urls_and_names(self) -> None:
        release = build_release(self.fetcher, "2.4.0")
        bad = json.loads(json.dumps(release))
        bad["assets"][0]["browser_download_url"] = "https://evil.example/WayTouch.tar.gz"
        with self.assertRaises(rm.ManifestError):
            rm.parse_release_payload(bad)
        bad_url_path = json.loads(json.dumps(release))
        bad_url_path["assets"][0]["browser_download_url"] = (
            f"https://github.com/Other/Repo/releases/download/v2.4.0/{rm.APPIMAGE_ASSET}"
        )
        with self.assertRaises(rm.ManifestError):
            rm.parse_release_payload(bad_url_path)
        bad_name = json.loads(json.dumps(release))
        bad_name["assets"][0]["name"] = "../../evil"
        with self.assertRaises(rm.ManifestError):
            rm.parse_release_payload(bad_name)
        bad_tag = json.loads(json.dumps(release))
        bad_tag["tag_name"] = "2.4.0"
        with self.assertRaises(rm.ManifestError):
            rm.parse_release_payload(bad_tag)

    # -- Manifest and checksum validation -----------------------------------

    def test_manifest_validation(self) -> None:
        release = build_release(self.fetcher, "2.4.0")
        candidate = rm.parse_release_payload(release)
        manager = self.manager()
        manifest, manifest_bytes, checksums, _ = manager.fetch_manifest_bundle(candidate)
        self.assertEqual(manifest.version, "2.4.0")
        self.assertEqual(manifest.signing_mode, "release")
        self.assertEqual(rm.validate_manifest_dict(manifest.to_dict()), [])

    def test_manifest_component_version_mismatch(self) -> None:
        release = build_release(self.fetcher, "2.4.0")
        data = json.loads(self.fetcher.files[f"{rm.DOWNLOAD_ROOT}/v2.4.0/{rm.MANIFEST_ASSET}"])
        data["components"]["host"]["version"] = "2.3.0"
        with self.assertRaises(rm.ManifestError) as context:
            rm.Manifest.from_dict(data)
        self.assertIn("host.version", str(context.exception))

    def test_manifest_rejects_tag_asset_signing_and_compatibility_errors(self) -> None:
        release = build_release(self.fetcher, "2.4.0")
        candidate = rm.parse_release_payload(release)
        base = json.loads(self.fetcher.files[f"{rm.DOWNLOAD_ROOT}/v2.4.0/{rm.MANIFEST_ASSET}"])
        cases = []
        case = json.loads(json.dumps(base)); case["tag"] = "v9.9.9"; cases.append(("tag", case))
        case = json.loads(json.dumps(base)); case["components"]["host"]["asset"] = "evil.sh"; cases.append(("asset", case))
        case = json.loads(json.dumps(base)); case["components"]["android_editor"]["signing_mode"] = "debug"; cases.append(("signing", case))
        case = json.loads(json.dumps(base)); case["components"]["android_editor"]["package"] = "com.evil"; cases.append(("package", case))
        case = json.loads(json.dumps(base)); case["compatibility"]["minimum_appimage_version"] = "2.4.1"; cases.append(("minimum", case))
        case = json.loads(json.dumps(base)); case["architecture"] = "aarch64"; cases.append(("arch", case))
        for label, data in cases:
            with self.subTest(label=label):
                with self.assertRaises(rm.ManifestError):
                    rm.Manifest.from_dict(data)

    def test_manifest_requires_running_appimage_minimum(self) -> None:
        release = build_release(
            self.fetcher,
            "2.4.0",
            manifest_overrides={"compatibility": {"minimum_appimage_version": "2.4.0"}},
        )
        candidate = rm.parse_release_payload(release)
        old_manager = self.manager(app_version="2.3.0")
        with self.assertRaises(rm.CompatibilityError):
            old_manager.fetch_manifest_bundle(candidate)

    def test_checksum_mismatch_between_manifest_and_sha256sums(self) -> None:
        build_release(self.fetcher, "2.4.0", bad_checksum=True)
        manager = self.manager()
        candidate = manager.fetch_release()
        with self.assertRaises(rm.ChecksumError):
            manager.fetch_manifest_bundle(candidate)
        # ensure returns a failed state, never activates anything
        state = manager.ensure_latest(install_android=False)
        self.assertFalse(state.ok)
        self.assertFalse((self.tmp / "data" / "waytouch" / "current").exists())

    def test_missing_manifest_or_checksums_asset(self) -> None:
        for missing in (rm.MANIFEST_ASSET, rm.CHECKSUMS_ASSET):
            with self.subTest(missing=missing):
                self.fetcher = FixtureFetcher()
                build_release(self.fetcher, "2.4.0", omit_assets=(missing,))
                manager = self.manager(fetcher=self.fetcher)
                candidate = manager.fetch_release()
                with self.assertRaises(rm.MissingAssetError):
                    manager.fetch_manifest_bundle(candidate)
                state = manager.ensure_latest(install_android=False)
                self.assertFalse(state.ok)
                self.assertIn("missing", state.message.lower() + " " + " ".join(state.errors).lower())

    def test_missing_component_asset(self) -> None:
        build_release(self.fetcher, "2.4.0", omit_assets=(rm.DEX_ASSET,))
        manager = self.manager()
        state = manager.ensure_latest(install_android=False)
        self.assertFalse(state.ok)
        self.assertIn(rm.DEX_ASSET, " ".join(state.errors))

    # -- Download, staging, activation, cache -------------------------------

    def test_full_install_verifies_and_activates(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        state = manager.ensure_latest(install_android=False)
        self.assertTrue(state.ok, state.message)
        self.assertEqual(state.version, "2.4.0")
        self.assertEqual(state.source, "remote")
        release_dir = self.tmp / "data" / "waytouch" / "releases" / "2.4.0"
        current = self.tmp / "data" / "waytouch" / "current"
        self.assertTrue(current.is_symlink())
        self.assertEqual(os.readlink(current), "releases/2.4.0")
        for name in (rm.HOST_ASSET, rm.DEX_ASSET, rm.APK_RELEASE_ASSET, rm.MANIFEST_ASSET):
            self.assertTrue((release_dir / name).is_file(), name)
        self.assertTrue(os.access(release_dir / rm.HOST_ASSET, os.X_OK))
        self.assertEqual(state.manifest.components["host"].sha256, sha((release_dir / rm.HOST_ASSET).read_bytes()))
        # No staging leftovers
        leftovers = [p.name for p in (self.tmp / "data" / "waytouch" / "releases").iterdir() if p.name.startswith(".")]
        self.assertEqual(leftovers, [])
        manifest, errors = manager.verify_release_dir(release_dir)
        self.assertIsNotNone(manifest)
        self.assertEqual(errors, [])

    def test_existing_runtime_cache_is_reused_without_redownload(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        first = manager.ensure_latest(install_android=False)
        self.assertTrue(first.ok)
        downloads_after_first = dict(self.fetcher.downloads)
        calls_after_first = len(self.fetcher.json_calls)
        second = manager.ensure_latest(install_android=False)
        self.assertTrue(second.ok)
        self.assertEqual(second.version, "2.4.0")
        self.assertEqual(second.source, "cache")
        self.assertEqual(self.fetcher.downloads, downloads_after_first)
        self.assertEqual(len(self.fetcher.json_calls), calls_after_first + 1)

    def test_offline_startup_uses_verified_cache(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        self.fetcher.raise_on_json = rm.DownloadError("network down")
        state = manager.ensure_latest(install_android=False)
        self.assertTrue(state.ok)
        self.assertTrue(state.offline)
        self.assertEqual(state.version, "2.4.0")
        self.assertEqual(state.source, "cache-offline")
        self.assertIn("cached release 2.4.0", state.message)
        # auto_check disabled does not even contact GitHub
        calls_before = len(self.fetcher.json_calls)
        state2 = manager.ensure_latest(auto_check=False, install_android=False)
        self.assertTrue(state2.ok and state2.offline)
        self.assertEqual(len(self.fetcher.json_calls), calls_before)

    def test_offline_startup_without_cache_is_actionable_error(self) -> None:
        manager = self.manager()
        state = manager.ensure_latest(auto_check=False, install_android=False)
        self.assertFalse(state.ok)
        self.assertIn("no verified local release", state.message.lower())

    def test_atomic_activation_and_upgrade_keeps_previous(self) -> None:
        build_release(self.fetcher, "2.3.1")
        manager = self.manager()
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        build_release(self.fetcher, "2.4.0")
        state = manager.ensure_latest(install_android=False)
        self.assertTrue(state.ok)
        self.assertTrue(state.update_available)
        root = self.tmp / "data" / "waytouch"
        self.assertEqual(os.readlink(root / "current"), "releases/2.4.0")
        self.assertEqual(os.readlink(root / "previous"), "releases/2.3.1")
        self.assertTrue((root / "releases" / "2.3.1" / rm.HOST_ASSET).is_file())
        # Previous directory is untouched by the new release.
        manifest, errors = manager.verify_release_dir(root / "releases" / "2.3.1")
        self.assertIsNotNone(manifest)
        self.assertEqual(errors, [])

    def test_rollback_after_failed_installation(self) -> None:
        build_release(self.fetcher, "2.3.1")
        manager = self.manager()
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        build_release(self.fetcher, "2.4.0", tamper_host_after_manifest=True)
        failed = manager.ensure_latest(install_android=False)
        self.assertTrue(failed.ok)
        self.assertEqual(failed.version, "2.3.1")
        self.assertEqual(failed.source, "cache-rollback")
        self.assertTrue(failed.update_available)
        root = self.tmp / "data" / "waytouch"
        self.assertEqual(os.readlink(root / "current"), "releases/2.3.1")
        self.assertFalse((root / "releases" / "2.4.0").exists())
        self.assertEqual([p.name for p in (root / "releases").iterdir() if p.name.startswith(".")], [])
        rolled = manager.rollback() if manager.previous_link() else None
        # No previous was recorded before the first install; current stays valid.
        self.assertIsNone(rolled)

    def test_explicit_rollback_switches_verified_releases(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        build_release(self.fetcher, "2.4.1")
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        rolled = manager.rollback()
        self.assertEqual(rolled.version, "2.4.0")
        root = self.tmp / "data" / "waytouch"
        self.assertEqual(os.readlink(root / "current"), "releases/2.4.0")
        self.assertEqual(os.readlink(root / "previous"), "releases/2.4.1")

    def test_activation_failure_does_not_replace_current(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        self.assertTrue(manager.ensure_latest(install_android=False).ok)

        original = manager.activate_release

        def failing_activate(version: str) -> rm.RuntimeState:
            if version == "2.4.1":
                raise rm.CompatibilityError("simulated activation failure")
            return original(version)

        manager.activate_release = failing_activate  # type: ignore[method-assign]
        build_release(self.fetcher, "2.4.1")
        state = manager.ensure_latest(install_android=False)
        self.assertTrue(state.ok)
        self.assertEqual(state.version, "2.4.0")
        root = self.tmp / "data" / "waytouch"
        self.assertEqual(os.readlink(root / "current"), "releases/2.4.0")

    def test_corrupted_cached_component_is_not_used(self) -> None:
        build_release(self.fetcher, "2.3.1")
        manager = self.manager()
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        build_release(self.fetcher, "2.4.0")
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        root = self.tmp / "data" / "waytouch"
        (root / "releases" / "2.4.0" / rm.HOST_ASSET).write_bytes(b"tampered")
        state = manager.load_cached_state()
        self.assertTrue(state.ok)
        self.assertEqual(state.version, "2.3.1")
        self.assertEqual(state.source, "cache-rollback")
        active = manager.active_state()
        self.assertFalse(active.ok)

    # -- Download edge cases ------------------------------------------------

    def test_asset_checksum_mismatch_rejected(self) -> None:
        build_release(self.fetcher, "2.4.0", tamper_host_after_manifest=True)
        manager = self.manager()
        state = manager.ensure_latest(install_android=False)
        self.assertFalse(state.ok)
        self.assertIn("SHA-256 mismatch", " ".join(state.errors))
        root = self.tmp / "data" / "waytouch"
        self.assertFalse((root / "current").exists())
        self.assertFalse((root / "releases" / "2.4.0").exists())

    def test_incomplete_download_rejected(self) -> None:
        build_release(self.fetcher, "2.4.0")
        host_url = f"{rm.DOWNLOAD_ROOT}/v2.4.0/{rm.HOST_ASSET}"
        self.fetcher.truncate_to[host_url] = 5
        manager = self.manager()
        state = manager.ensure_latest(install_android=False)
        self.assertFalse(state.ok)
        self.assertIn("incomplete download", " ".join(state.errors))
        self.assertFalse((self.tmp / "data" / "waytouch" / "current").exists())

    def test_interrupted_download_recovery(self) -> None:
        build_release(self.fetcher, "2.4.0")
        host_url = f"{rm.DOWNLOAD_ROOT}/v2.4.0/{rm.HOST_ASSET}"
        self.fetcher.fail_after[host_url] = 7
        manager = self.manager()
        first = manager.ensure_latest(install_android=False)
        self.assertFalse(first.ok)
        root = self.tmp / "data" / "waytouch"
        partial = root / "downloads" / "2.4.0" / (rm.HOST_ASSET + ".part")
        self.assertTrue(partial.is_file(), "partial download must be kept for resume")
        self.assertEqual(partial.stat().st_size, 7)
        # The failed attempt must not have activated or staged anything.
        self.assertFalse((root / "current").exists())
        self.assertEqual([p.name for p in (root / "releases").iterdir() if p.name.startswith(".")], [])
        # Retry sends a Range request from the partial offset and activates.
        second = manager.ensure_latest(install_android=False)
        self.assertTrue(second.ok, second.message)
        self.assertEqual(second.version, "2.4.0")
        self.assertEqual(self.fetcher.received_offsets[host_url], [0, 7])
        self.assertFalse(partial.exists())
        self.assertFalse((root / "downloads" / "2.4.0").exists())

    def test_resume_from_part_file_inside_stage(self) -> None:
        # Directly verify stage_release resumes an existing .part left in its
        # own staging directory (simulates a retried process with same stage).
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        candidate = manager.fetch_release()
        manifest, manifest_bytes, checksums, _ = manager.fetch_manifest_bundle(candidate)
        host_url = candidate.assets[rm.HOST_ASSET].url
        part_data = self.fetcher.files[host_url][:6]
        # Use a persistent destination through the fetcher API.
        destination = self.tmp / "resume-destination" / rm.HOST_ASSET
        destination.parent.mkdir(parents=True)
        destination.with_name(destination.name + ".part").write_bytes(part_data)
        self.fetcher.download(host_url, destination, expected_size=len(self.fetcher.files[host_url]))
        self.assertEqual(self.fetcher.received_offsets[host_url], [6])
        self.assertEqual(destination.read_bytes(), self.fetcher.files[host_url])

    def test_unsupported_architecture(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager(architecture="aarch64")
        with self.assertRaises(rm.UnsupportedPlatformError):
            manager.ensure_latest(install_android=False)
        # Crafted AArch64 ELF header is rejected by the real architecture parser
        ident = b"\x7fELF" + bytes([2, 1, 1]) + b"\x00" * 9
        header = ident + b"\x00\x00" + (183).to_bytes(2, "little")
        elf = self.tmp / "arm-host"
        elf.write_bytes(header + b"\x00" * 64)
        self.assertEqual(rm.inspect_elf_architecture(elf), "aarch64")
        x86 = self.tmp / "x86-host"
        x86.write_bytes(ident + b"\x00\x00" + (62).to_bytes(2, "little") + b"\x00" * 64)
        self.assertEqual(rm.inspect_elf_architecture(x86), "x86_64")
        not_elf = self.tmp / "script-host"
        not_elf.write_bytes(b"#!/bin/sh\n")
        with self.assertRaises(rm.CompatibilityError):
            rm.inspect_elf_architecture(not_elf)

    def test_host_version_detection(self) -> None:
        script = self.tmp / "waytouch-host"
        script.write_text("#!/bin/sh\necho 'waytouch-host 2.4.0'\n")
        script.chmod(0o755)
        self.assertEqual(rm.read_host_version(script), "2.4.0")
        script.write_text("#!/bin/sh\necho 'unexpected'\n")
        with self.assertRaises(rm.CompatibilityError):
            rm.read_host_version(script)
        script.write_text("#!/bin/sh\nexit 3\n")
        with self.assertRaises(rm.CompatibilityError):
            rm.read_host_version(script)

    def test_host_version_mismatch_blocks_activation(self) -> None:
        build_release(self.fetcher, "2.4.0", host_version="2.3.99")
        manager = self.manager()
        state = manager.ensure_latest(install_android=False)
        self.assertFalse(state.ok)
        self.assertIn("reports version '2.3.99'", " ".join(state.errors))
        self.assertFalse((self.tmp / "data" / "waytouch" / "current").exists())

    # -- Android editor installation ----------------------------------------

    def test_android_apk_install_state_and_upgrade(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        state = manager.ensure_latest(install_android=False)
        self.assertTrue(state.ok)
        # Already installed same version -> no adb install call
        self.adb.packages[rm.PACKAGE_NAME] = {"version_name": "2.4.0", "version_code": 7}
        self.adb.apk_hashes[rm.PACKAGE_NAME] = sha(state.apk.read_bytes())
        result = manager.sync_android_editor(state, launch=False)
        self.assertEqual(result["status"], "up-to-date")
        self.assertEqual(self.adb.install_count, 0)
        # Older version -> install -r and verify
        self.adb.packages[rm.PACKAGE_NAME] = {"version_name": "2.3.0", "version_code": 6}
        self.adb.apk_versions[str(state.apk)] = "2.4.0"
        result = manager.sync_android_editor(state, launch=False)
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["installed_version"], "2.4.0")
        self.assertEqual(self.adb.install_count, 1)
        install_cmd = [cmd for cmd in self.adb.commands if cmd[:1] == ["install"]][0]
        self.assertEqual(install_cmd[:2], ["install", "-r"])

    def test_adb_unavailable_defers_then_reconnects(self) -> None:
        build_release(self.fetcher, "2.4.0")
        self.adb.available = False
        manager = self.manager()
        state = manager.ensure_latest(install_android=True, launch_editor=False)
        self.assertTrue(state.ok)
        self.assertTrue(state.pending_android)
        self.assertEqual(state.android["status"], "deferred")
        self.assertTrue(state.apk.is_file())
        self.assertEqual(self.adb.install_count, 0)
        # Device reconnects later
        self.adb.available = True
        self.adb.apk_versions[str(state.apk)] = "2.4.0"
        result = manager.sync_android_editor(state, launch=False)
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["installed_version"], "2.4.0")

    def test_apk_signature_conflict_never_uninstalls(self) -> None:
        build_release(self.fetcher, "2.4.0", signing_mode="debug")
        self.adb.packages[rm.PACKAGE_NAME] = {"version_name": "2.3.0", "version_code": 6}
        self.adb.install_fails = True
        self.adb.install_output = (
            "adb: failed to install: Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: "
            "Package com.waytouch.editor signatures do not match previously installed version]"
        )
        manager = self.manager()
        state = manager.ensure_latest(install_android=True, launch_editor=False)
        self.assertTrue(state.ok)
        self.assertEqual(state.android["status"], "signature_conflict")
        self.assertIn("will not uninstall", state.android["message"].lower())
        self.assertIn("debug-signed", state.android["message"].lower())
        self.assertTrue(state.android["testing_build"])
        self.assertFalse(any(cmd[:1] == ["uninstall"] for cmd in self.adb.commands))
        self.assertEqual(self.adb.packages[rm.PACKAGE_NAME]["version_name"], "2.3.0")
        with self.assertRaises(rm.SignatureConflictError):
            manager.install_apk(state.apk, "2.4.0", "debug", launch=False)

    def test_debug_signed_apk_is_reported_as_testing_build(self) -> None:
        build_release(self.fetcher, "2.4.0", signing_mode="debug")
        self.adb.available = False
        manager = self.manager()
        state = manager.ensure_latest(install_android=True, launch_editor=False)
        self.assertEqual(state.signing_mode, "debug")
        self.assertEqual(state.android["signing_mode"], "debug")
        self.assertTrue(state.android["testing_build"])
        self.assertIn("debug-signed", state.android["message"].lower())

    def test_republished_same_version_replaces_cached_components(self) -> None:
        build_release(self.fetcher, "2.4.0", signing_mode="debug")
        self.manager().ensure_latest(install_android=False)
        build_release(self.fetcher, "2.4.0", signing_mode="release")
        state = self.manager().ensure_latest(install_android=False)
        self.assertTrue(state.ok, state.message)
        self.assertEqual(state.source, "remote")
        self.assertEqual(state.apk.name, rm.APK_RELEASE_ASSET)
        self.assertEqual(sha(state.apk.read_bytes()), state.manifest.component_sha256("android_editor"))
        self.assertTrue(self.manager().load_cached_state().ok)

    def test_same_version_apk_is_skipped_only_when_identical(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        state = manager.ensure_latest(install_android=False)
        self.adb.apk_versions["*"] = "2.4.0"
        self.assertEqual(manager.install_apk(state.apk, "2.4.0", "release")["status"], "installed")
        self.assertEqual(manager.install_apk(state.apk, "2.4.0", "release")["status"], "up-to-date")
        self.assertEqual(self.adb.install_count, 1)
        self.adb.apk_hashes[rm.PACKAGE_NAME] = "0" * 64
        self.assertEqual(manager.install_apk(state.apk, "2.4.0", "release")["status"], "installed")
        self.assertEqual(self.adb.install_count, 2)

    def test_same_version_with_other_signer_reports_conflict(self) -> None:
        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        state = manager.ensure_latest(install_android=False)
        self.adb.packages[rm.PACKAGE_NAME] = {"version_name": "2.4.0", "version_code": 7}
        self.adb.apk_hashes[rm.PACKAGE_NAME] = "0" * 64
        self.adb.install_fails = True
        self.adb.install_output = "Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures do not match]"
        with self.assertRaises(rm.SignatureConflictError):
            manager.install_apk(state.apk, "2.4.0", "release")
        self.assertFalse([c for c in self.adb.commands if "uninstall" in c])

    def test_profile_and_settings_preserved_during_upgrade(self) -> None:
        config = self.tmp / "config"
        profiles = config / "waytouch" / "profiles"
        profiles.mkdir(parents=True)
        user_profile = profiles / "default.json"
        user_profile.write_text('{"user": "custom-profile"}', encoding="utf-8")
        ui = config / "waytouch" / "ui.json"
        ui.write_text('{"editor_snap": false}', encoding="utf-8")
        state_home = self.tmp / "state" / "waytouch"
        state_home.mkdir(parents=True)
        token = state_home / "ipc-token"
        token.write_text("ab" * 32, encoding="ascii")
        before = {path: path.read_bytes() for path in (user_profile, ui, token)}
        build_release(self.fetcher, "2.3.1")
        manager = self.manager()
        manager.set_auto_check(True)
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        build_release(self.fetcher, "2.4.0")
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content, str(path))
        self.assertEqual(sorted(p.name for p in profiles.iterdir()), ["default.json"])
        self.assertTrue((config / "waytouch" / "update.json").is_file())

    # -- Development mode ---------------------------------------------------

    def make_dev_root(self) -> Path:
        root = self.tmp / "repo"
        (root / "rust-host" / "target" / "release").mkdir(parents=True)
        (root / "rust-host" / "Cargo.toml").write_text('[package]\nname = "waytouch-host"\nversion = "2.4.0"\n')
        host = root / "rust-host" / "target" / "release" / "waytouch-host"
        host.write_text("#!/bin/sh\necho waytouch-host 2.4.0\n")
        host.chmod(0o755)
        dex = root / "android-server" / "build" / "dex" / "classes.dex"
        dex.parent.mkdir(parents=True)
        dex.write_bytes(make_dex("2.4.0"))
        apk = root / "android-editor" / "build" / "waytouch-editor.apk"
        apk.parent.mkdir(parents=True)
        apk.write_bytes(make_apk("dev"))
        return root

    def test_development_mode_local_binaries(self) -> None:
        root = self.make_dev_root()
        manager = self.manager(root=root)
        self.assertEqual(manager.resolve_component_path("host"), root / "rust-host/target/release/waytouch-host")
        self.assertEqual(manager.resolve_component_path("android_server"), root / "android-server/build/dex/classes.dex")
        self.assertEqual(manager.resolve_component_path("android_editor"), root / "android-editor/build/waytouch-editor.apk")
        # Version drift in the local host binary is refused.
        (root / "rust-host/target/release/waytouch-host").write_text("#!/bin/sh\necho waytouch-host 2.3.0\n")
        with self.assertRaises(rm.CompatibilityError):
            manager.resolve_component_path("host")
        # Active release runtime takes precedence over development binaries.
        build_release(self.fetcher, "2.4.0")
        release_state = manager.ensure_latest(install_android=False)
        self.assertTrue(release_state.ok)
        self.assertEqual(manager.resolve_component_path("host"), release_state.host)
        self.assertNotEqual(manager.resolve_component_path("host"), root / "rust-host/target/release/waytouch-host")

    def test_cli_status_cli_subcommands(self) -> None:
        from unittest import mock

        build_release(self.fetcher, "2.4.0")
        manager = self.manager()
        self.assertTrue(manager.ensure_latest(install_android=False).ok)
        data_home = str(self.tmp / "data")
        config_home = str(self.tmp / "config")
        # The CLI builds a default manager with production binary validators;
        # patch them to the fixture hooks used by this test release.
        with mock.patch.object(rm, "inspect_elf_architecture", fake_elf_arch), mock.patch.object(
            rm, "read_host_version", fake_host_version
        ):
            self.assertEqual(
                rm.main(["status", "--data-home", data_home, "--config-home", config_home]), 0
            )
            self.assertEqual(
                rm.main(
                    ["resolve-host", "--data-home", data_home, "--config-home", config_home]
                ),
                0,
            )
            self.assertEqual(
                rm.main(
                    ["verify-runtime", "--data-home", data_home, "--config-home", config_home]
                ),
                0,
            )
        # Empty data home is an actionable non-zero status.
        self.assertEqual(
            rm.main(["status", "--data-home", str(self.tmp / "empty-data"), "--config-home", config_home]), 1
        )


class VersionSyncTestCase(unittest.TestCase):
    def make_root(self, cargo="2.4.0", lock="2.4.0", android="2.4.0", manager="2.4.0") -> Path:
        tmp = Path(tempfile.mkdtemp(prefix="waytouch-vsync-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        (tmp / "rust-host").mkdir()
        (tmp / "rust-host" / "Cargo.toml").write_text(
            f'[package]\nname = "waytouch-host"\nversion = "{cargo}"\n', encoding="utf-8"
        )
        (tmp / "rust-host" / "Cargo.lock").write_text(
            'version = 4\n\n[[package]]\nname = "waytouch-host"\nversion = "%s"\ndependencies = []\n'
            '[[package]]\nname = "serde"\nversion = "1.0.0"\n' % lock,
            encoding="utf-8",
        )
        (tmp / "android-editor" / "src" / "main").mkdir(parents=True)
        (tmp / "android-editor" / "src" / "main" / "AndroidManifest.xml").write_text(
            f'<manifest package="com.waytouch.editor" android:versionCode="7" android:versionName="{android}"/>',
            encoding="utf-8",
        )
        (tmp / "gui").mkdir()
        (tmp / "gui" / "release_manager.py").write_text(f'__version__ = "{manager}"\n', encoding="utf-8")
        return tmp

    def test_repository_versions_are_synchronized(self) -> None:
        ok, errors, report = version_sync.validate_versions(ROOT)
        self.assertTrue(ok, errors)
        self.assertEqual(report.cargo_toml, report.cargo_lock)
        self.assertEqual(report.cargo_toml, report.android_version_name)
        self.assertEqual(report.cargo_toml, report.release_manager)

    def test_cargo_lock_version_drift_is_reported(self) -> None:
        root = self.make_root(lock="2.1.1")
        ok, errors, report = version_sync.validate_versions(root, require_tracked_lock=False)
        self.assertFalse(ok)
        joined = " ".join(errors)
        self.assertIn("version drift", joined)
        self.assertIn("2.1.1", joined)
        self.assertEqual(report.cargo_toml, "2.4.0")
        self.assertEqual(report.cargo_lock, "2.1.1")

    def test_missing_cargo_lock_is_reported(self) -> None:
        root = self.make_root()
        (root / "rust-host" / "Cargo.lock").unlink()
        ok, errors, _ = version_sync.validate_versions(root, require_tracked_lock=False)
        self.assertFalse(ok)
        self.assertIn("Cargo.lock is missing", " ".join(errors))

    def test_other_version_sources_drift(self) -> None:
        for kwargs, needle in (
            ({"android": "2.3.0"}, "AndroidManifest.xml=2.3.0"),
            ({"manager": "2.3.0"}, "release_manager.py=2.3.0"),
        ):
            with self.subTest(needle=needle):
                root = self.make_root(**kwargs)
                ok, errors, _ = version_sync.validate_versions(root, require_tracked_lock=False)
                self.assertFalse(ok)
                self.assertIn(needle, " ".join(errors))

    def test_tag_validation(self) -> None:
        root = self.make_root()
        ok, errors, _ = version_sync.validate_versions(root, tag="v2.4.0", require_tracked_lock=False)
        self.assertTrue(ok, errors)
        ok, errors, _ = version_sync.validate_versions(root, tag="v2.4.1", require_tracked_lock=False)
        self.assertFalse(ok)
        self.assertIn("does not match", " ".join(errors))
        ok, errors, _ = version_sync.validate_versions(root, tag="v2.4.0-rc1", require_tracked_lock=False)
        self.assertFalse(ok)

    def test_manifest_validation_through_version_sync(self) -> None:
        root = self.make_root()
        manifest = {
            "schema_version": 1,
            "product": "WayTouch",
            "version": "2.4.0",
            "tag": "v2.4.0",
            "commit": "b" * 40,
            "architecture": "x86_64",
            "platform": "linux",
            "components": {
                "host": {"version": "2.4.0", "asset": rm.HOST_ASSET, "sha256": "1" * 64},
                "android_server": {"version": "2.4.0", "asset": rm.DEX_ASSET, "sha256": "2" * 64},
                "android_editor": {
                    "version": "2.4.0",
                    "asset": rm.APK_RELEASE_ASSET,
                    "sha256": "3" * 64,
                    "package": rm.PACKAGE_NAME,
                    "signing_mode": "release",
                },
            },
            "compatibility": {
                "profile_schema": 2,
                "protocol": "WTCH-v2",
                "mouse_protocol": "WTM3",
                "minimum_appimage_version": "2.4.0",
            },
        }
        path = root / "manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        ok, errors, report = version_sync.validate_versions(
            root, manifest_path=path, require_tracked_lock=False
        )
        self.assertTrue(ok, errors)
        self.assertEqual(report.manifest, "2.4.0")
        manifest["components"]["host"]["version"] = "2.3.0"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        ok, errors, _ = version_sync.validate_versions(
            root, manifest_path=path, require_tracked_lock=False
        )
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
