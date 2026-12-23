#!/usr/bin/env python3
"""WayTouch release manager and runtime component resolver.

This module is intentionally limited to the Python standard library so it can
run inside the Nuitka-bundled AppImage runtime without a system Python, and so
its release/security logic can be unit-tested without Qt, ADB or the network.

Layout of the user runtime (``$XDG_DATA_HOME/waytouch``)::

    releases/<version>/
        waytouch-host-linux-x86_64
        waytouch-server.dex
        waytouch-editor.apk | waytouch-editor-debug.apk
        release-manifest.json
    current  -> releases/<version>
    previous -> releases/<older>

Nothing in the AppImage mount is ever written.  New releases are downloaded to
a private staging directory, verified (SHA-256, size, binary format, host
``--version``) and only then renamed into ``releases/<version>``.  The
``current`` symlink is replaced atomically; the old release is never touched.
"""

from __future__ import annotations

import argparse
import dataclasses
import errno
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

# Keep this in lockstep with rust-host/Cargo.toml and AndroidManifest.xml;
# scripts/check-version-sync.py enforces it.
__version__ = "2.4.0"

REPOSITORY = "IcyPerson/WayTouch"
API_ROOT = f"https://api.github.com/repos/{REPOSITORY}"
API_LATEST_URL = f"{API_ROOT}/releases/latest"
DOWNLOAD_ROOT = f"https://github.com/{REPOSITORY}/releases/download"
PRODUCT = "WayTouch"
MANIFEST_SCHEMA_VERSION = 1
# First release that ships the AppImage bootstrapper; newer releases stay
# compatible with it unless a future manifest raises this minimum.
MINIMUM_APPIMAGE_VERSION = "2.4.0"
ARCHITECTURE = "x86_64"
PLATFORM = "linux"

APPIMAGE_ASSET = "WayTouch-x86_64.AppImage"
HOST_ASSET = "waytouch-host-linux-x86_64"
DEX_ASSET = "waytouch-server.dex"
APK_RELEASE_ASSET = "waytouch-editor.apk"
APK_DEBUG_ASSET = "waytouch-editor-debug.apk"
APK_ASSETS = (APK_RELEASE_ASSET, APK_DEBUG_ASSET)
MANIFEST_ASSET = "release-manifest.json"
CHECKSUMS_ASSET = "SHA256SUMS"
NOTES_ASSET = "RELEASE-NOTES.md"

COMPONENT_KEYS = ("host", "android_server", "android_editor")
COMPONENT_ASSETS = {
    "host": HOST_ASSET,
    "android_server": DEX_ASSET,
    "android_editor": APK_ASSETS,
}
KNOWN_ASSETS = {
    APPIMAGE_ASSET,
    HOST_ASSET,
    DEX_ASSET,
    APK_RELEASE_ASSET,
    APK_DEBUG_ASSET,
    MANIFEST_ASSET,
    CHECKSUMS_ASSET,
    NOTES_ASSET,
}

SEMVER_PATTERN = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
SEMVER_RE = re.compile(rf"^{SEMVER_PATTERN}$")
TAG_RE = re.compile(rf"^v({SEMVER_PATTERN})$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,64}$")
PACKAGE_NAME = "com.waytouch.editor"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ReleaseError(RuntimeError):
    """Base class for release-manager failures with a machine-readable code."""

    code = "release_error"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class ManifestError(ReleaseError):
    code = "manifest_invalid"


class ChecksumError(ReleaseError):
    code = "checksum_mismatch"


class DownloadError(ReleaseError):
    code = "download_failed"


class MissingAssetError(ReleaseError):
    code = "missing_asset"


class CompatibilityError(ReleaseError):
    code = "incompatible"


class UnsupportedPlatformError(CompatibilityError):
    code = "unsupported_platform"


class SignatureConflictError(ReleaseError):
    code = "signature_conflict"


class DeviceUnavailableError(ReleaseError):
    code = "device_unavailable"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def semver_tuple(version: str) -> tuple[int, int, int]:
    if not isinstance(version, str) or not SEMVER_RE.match(version):
        raise ManifestError(f"invalid stable semantic version: {version!r}")
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def is_semver(version: Any) -> bool:
    return isinstance(version, str) and bool(SEMVER_RE.match(version))


def version_from_tag(tag: Any) -> str:
    if not isinstance(tag, str):
        raise ManifestError("release tag must be a string")
    match = TAG_RE.match(tag)
    if not match:
        raise ManifestError(f"release tag is not a stable vMAJOR.MINOR.PATCH tag: {tag!r}")
    return match.group(1)


def tag_for_version(version: str) -> str:
    semver_tuple(version)
    return f"v{version}"


def default_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))).expanduser()


def default_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))).expanduser()


# ---------------------------------------------------------------------------
# Manifest, checksum and GitHub API validation
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class ComponentSpec:
    name: str
    version: str
    asset: str
    sha256: str
    package: str = ""
    signing_mode: str = ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "version": self.version,
            "asset": self.asset,
            "sha256": self.sha256,
        }
        if self.name == "android_editor":
            data["package"] = self.package
            data["signing_mode"] = self.signing_mode
        return data


@dataclasses.dataclass(frozen=True)
class Manifest:
    schema_version: int
    product: str
    version: str
    tag: str
    commit: str
    architecture: str
    platform: str
    components: dict[str, ComponentSpec]
    compatibility: dict[str, Any]
    raw: dict[str, Any]

    @property
    def signing_mode(self) -> str:
        return self.components["android_editor"].signing_mode

    @property
    def apk_asset(self) -> str:
        return self.components["android_editor"].asset

    def component_asset(self, name: str) -> str:
        return self.components[name].asset

    def component_sha256(self, name: str) -> str:
        return self.components[name].sha256

    def compatibility_errors(self, app_version: str | None = None) -> list[str]:
        errors: list[str] = []
        schema = self.compatibility.get("profile_schema")
        if not isinstance(schema, int) or isinstance(schema, bool):
            errors.append("compatibility.profile_schema must be an integer")
        if self.compatibility.get("protocol") != "WTCH-v2":
            errors.append("compatibility.protocol must be WTCH-v2")
        if self.compatibility.get("mouse_protocol") != "WTM3":
            errors.append("compatibility.mouse_protocol must be WTM3")
        minimum = self.compatibility.get("minimum_appimage_version")
        if not is_semver(minimum):
            errors.append("compatibility.minimum_appimage_version must be X.Y.Z")
        elif semver_tuple(minimum) > semver_tuple(self.version):
            errors.append(
                f"minimum_appimage_version {minimum} is newer than release version {self.version}"
            )
        if app_version is not None:
            if not is_semver(app_version):
                errors.append(f"running AppImage version is invalid: {app_version!r}")
            elif is_semver(minimum) and semver_tuple(app_version) < semver_tuple(minimum):
                errors.append(
                    f"AppImage {app_version} is older than the required minimum {minimum}"
                )
        return errors

    @classmethod
    def from_dict(cls, data: Any, expected_tag: str | None = None, expected_version: str | None = None) -> "Manifest":
        errors = validate_manifest_dict(data)
        if errors:
            raise ManifestError("; ".join(errors))
        assert isinstance(data, dict)
        version = data["version"]
        if expected_tag is not None and data["tag"] != expected_tag:
            raise ManifestError(
                f"manifest tag {data['tag']!r} does not match release tag {expected_tag!r}"
            )
        if expected_version is not None and version != expected_version:
            raise ManifestError(
                f"manifest version {version!r} does not match release version {expected_version!r}"
            )
        components: dict[str, ComponentSpec] = {}
        for name in COMPONENT_KEYS:
            raw = data["components"][name]
            components[name] = ComponentSpec(
                name=name,
                version=raw["version"],
                asset=raw["asset"],
                sha256=raw["sha256"],
                package=str(raw.get("package", "")),
                signing_mode=str(raw.get("signing_mode", "")),
            )
        compatibility = dict(data["compatibility"])
        manifest = cls(
            schema_version=data["schema_version"],
            product=data["product"],
            version=version,
            tag=data["tag"],
            commit=data["commit"],
            architecture=data["architecture"],
            platform=data["platform"],
            components=components,
            compatibility=compatibility,
            raw=dict(data),
        )
        compat_errors = manifest.compatibility_errors()
        if compat_errors:
            raise ManifestError("; ".join(compat_errors))
        return manifest

    def to_dict(self) -> dict[str, Any]:
        data = dict(self.raw)
        data["components"] = {name: self.components[name].to_dict() for name in COMPONENT_KEYS}
        data["compatibility"] = dict(self.compatibility)
        return data


def _manifest_error(errors: list[str], message: str) -> None:
    errors.append(message)


def validate_manifest_dict(data: Any) -> list[str]:
    """Return a list of schema/compatibility errors (empty means valid)."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["manifest root must be a JSON object"]
    if data.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        _manifest_error(errors, f"schema_version must be {MANIFEST_SCHEMA_VERSION}")
    if data.get("product") != PRODUCT:
        _manifest_error(errors, f"product must be {PRODUCT!r}")
    version = data.get("version")
    if not is_semver(version):
        _manifest_error(errors, "version must be a stable X.Y.Z semantic version")
    tag = data.get("tag")
    if not isinstance(tag, str) or not TAG_RE.match(tag):
        _manifest_error(errors, "tag must be vMAJOR.MINOR.PATCH")
    elif is_semver(version) and tag != f"v{version}":
        _manifest_error(errors, f"tag {tag!r} does not match version {version!r}")
    commit = data.get("commit")
    if not isinstance(commit, str) or not COMMIT_RE.match(commit):
        _manifest_error(errors, "commit must be a hexadecimal commit id")
    if data.get("architecture") != ARCHITECTURE:
        _manifest_error(errors, f"architecture must be {ARCHITECTURE!r}")
    if data.get("platform") != PLATFORM:
        _manifest_error(errors, f"platform must be {PLATFORM!r}")
    components = data.get("components")
    if not isinstance(components, dict):
        _manifest_error(errors, "components must be an object")
        components = {}
    for name in COMPONENT_KEYS:
        raw = components.get(name)
        if not isinstance(raw, dict):
            _manifest_error(errors, f"components.{name} is missing")
            continue
        component_version = raw.get("version")
        if component_version != version:
            _manifest_error(
                errors,
                f"components.{name}.version {component_version!r} does not match manifest version {version!r}",
            )
        asset = raw.get("asset")
        allowed = COMPONENT_ASSETS[name]
        allowed_names = (allowed,) if isinstance(allowed, str) else allowed
        if asset not in allowed_names:
            _manifest_error(errors, f"components.{name}.asset must be one of {list(allowed_names)}")
        digest = raw.get("sha256")
        if not isinstance(digest, str) or not SHA256_RE.match(digest):
            _manifest_error(errors, f"components.{name}.sha256 must be a lowercase SHA-256 digest")
        if name == "android_editor":
            if raw.get("package") != PACKAGE_NAME:
                _manifest_error(errors, f"components.android_editor.package must be {PACKAGE_NAME!r}")
            mode = raw.get("signing_mode")
            if mode not in ("release", "debug"):
                _manifest_error(errors, "components.android_editor.signing_mode must be 'release' or 'debug'")
            elif mode == "release" and asset != APK_RELEASE_ASSET:
                _manifest_error(errors, "release-signed editor must use asset waytouch-editor.apk")
            elif mode == "debug" and asset != APK_DEBUG_ASSET:
                _manifest_error(errors, "debug-signed editor must use asset waytouch-editor-debug.apk")
    compatibility = data.get("compatibility")
    if not isinstance(compatibility, dict):
        _manifest_error(errors, "compatibility must be an object")
        compatibility = {}
    schema = compatibility.get("profile_schema")
    if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
        _manifest_error(errors, "compatibility.profile_schema must be a positive integer")
    if compatibility.get("protocol") != "WTCH-v2":
        _manifest_error(errors, "compatibility.protocol must be 'WTCH-v2'")
    if compatibility.get("mouse_protocol") != "WTM3":
        _manifest_error(errors, "compatibility.mouse_protocol must be 'WTM3'")
    minimum = compatibility.get("minimum_appimage_version")
    if not is_semver(minimum):
        _manifest_error(errors, "compatibility.minimum_appimage_version must be X.Y.Z")
    elif is_semver(version) and semver_tuple(minimum) > semver_tuple(version):
        _manifest_error(errors, "minimum_appimage_version cannot be newer than the release version")
    return errors


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse a strict ``sha256sum`` manifest (``<64 hex>  <name>``)."""
    entries: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([0-9a-fA-F]{64}) [ *](.+)$", line)
        if not match:
            raise ChecksumError(f"malformed SHA256SUMS line: {raw_line!r}")
        digest = match.group(1).lower()
        name = match.group(2)
        if (
            not name
            or "/" in name
            or "\\" in name
            or name in (".", "..")
            or Path(name).name != name
        ):
            raise ChecksumError(f"unsafe file name in SHA256SUMS: {name!r}")
        if name in entries:
            raise ChecksumError(f"duplicate SHA256SUMS entry: {name!r}")
        entries[name] = digest
    if not entries:
        raise ChecksumError("SHA256SUMS is empty")
    return entries


@dataclasses.dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int = 0
    digest: str = ""


@dataclasses.dataclass(frozen=True)
class ReleaseCandidate:
    tag: str
    version: str
    draft: bool
    prerelease: bool
    published_at: str
    assets: dict[str, Asset]
    html_url: str = ""
    body: str = ""
    name: str = ""

    def asset(self, name: str) -> Asset:
        try:
            return self.assets[name]
        except KeyError:
            raise MissingAssetError(f"release {self.tag} is missing required asset {name!r}") from None


def _validate_asset_url(url: str, tag: str, name: str) -> str | None:
    if not isinstance(url, str) or not url:
        return "asset download URL is missing"
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https":
        return f"asset {name!r} URL must use HTTPS"
    if parsed.hostname != "github.com":
        return f"asset {name!r} URL host is not github.com"
    expected_prefix = f"/{REPOSITORY}/releases/download/{tag}/"
    if not parsed.path.startswith(expected_prefix):
        return f"asset {name!r} URL does not belong to {REPOSITORY} at tag {tag}"
    if parsed.path.rsplit("/", 1)[-1] != name:
        return f"asset {name!r} URL file name does not match the asset name"
    if parsed.query or parsed.fragment:
        return f"asset {name!r} URL must not contain a query or fragment"
    return None


def parse_release_payload(payload: Any, require_stable: bool = True) -> ReleaseCandidate:
    """Validate and normalise one GitHub release JSON object."""
    if not isinstance(payload, dict):
        raise ManifestError("GitHub release payload must be an object")
    tag = payload.get("tag_name")
    version = version_from_tag(tag)
    draft = payload.get("draft", False)
    prerelease = payload.get("prerelease", False)
    if not isinstance(draft, bool) or not isinstance(prerelease, bool):
        raise ManifestError("release draft/prerelease flags must be booleans")
    if require_stable and (draft or prerelease):
        raise CompatibilityError(
            f"release {tag} is {'a draft' if draft else 'a prerelease'}; only published stable releases are accepted",
            code="unstable_release",
        )
    html_url = payload.get("html_url", "")
    if html_url:
        expected_html_prefix = f"https://github.com/{REPOSITORY}/releases/tag/"
        if not isinstance(html_url, str) or not html_url.startswith(expected_html_prefix):
            raise ManifestError("release html_url does not belong to the official repository")
        if html_url.rsplit("/", 1)[-1] != tag:
            raise ManifestError("release html_url tag does not match tag_name")
    release_url = payload.get("url", "")
    if release_url:
        expected_api_prefix = f"{API_ROOT}/releases/"
        if not isinstance(release_url, str) or not release_url.startswith(expected_api_prefix):
            raise ManifestError("release API url does not belong to the official repository")
    raw_assets = payload.get("assets", [])
    if not isinstance(raw_assets, list):
        raise ManifestError("release assets must be a list")
    assets: dict[str, Asset] = {}
    for raw in raw_assets:
        if not isinstance(raw, dict):
            raise ManifestError("each release asset must be an object")
        name = raw.get("name")
        if not isinstance(name, str) or not name or "/" in name or "\\" in name or Path(name).name != name:
            raise ManifestError(f"invalid asset name in release payload: {name!r}")
        url = raw.get("browser_download_url", "")
        error = _validate_asset_url(url, tag, name)
        if error:
            raise ManifestError(error)
        size = raw.get("size", 0)
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise ManifestError(f"asset {name!r} has an invalid size")
        digest = raw.get("digest") or ""
        if digest and not (isinstance(digest, str) and digest.startswith("sha256:")):
            raise ManifestError(f"asset {name!r} has an unsupported digest")
        if name not in KNOWN_ASSETS:
            continue  # Unknown, well-formed future assets are ignored, never executed.
        if name in assets:
            raise ManifestError(f"duplicate release asset: {name!r}")
        assets[name] = Asset(name=name, url=url, size=size, digest=digest)
    published_at = payload.get("published_at") or ""
    if not isinstance(published_at, str):
        raise ManifestError("published_at must be a string")
    body = payload.get("body") or ""
    if not isinstance(body, str):
        body = ""
    name_value = payload.get("name") or ""
    if not isinstance(name_value, str):
        name_value = ""
    return ReleaseCandidate(
        tag=tag,
        version=version,
        draft=draft,
        prerelease=prerelease,
        published_at=published_at,
        assets=assets,
        html_url=html_url if isinstance(html_url, str) else "",
        body=body,
        name=name_value,
    )


def select_latest_stable(payload: Any) -> ReleaseCandidate:
    """Select the highest stable published release from a release or a list."""
    if isinstance(payload, list):
        candidates: list[ReleaseCandidate] = []
        for item in payload:
            try:
                candidates.append(parse_release_payload(item, require_stable=True))
            except CompatibilityError:
                continue
        if not candidates:
            raise CompatibilityError(
                "no published stable WayTouch release was found", code="no_stable_release"
            )
        candidates.sort(key=lambda item: (semver_tuple(item.version), item.published_at), reverse=True)
        return candidates[0]
    return parse_release_payload(payload, require_stable=True)


def validate_release_manifest_against_checksums(
    manifest: Manifest, manifest_bytes: bytes, checksums: dict[str, str]
) -> None:
    """Ensure SHA256SUMS pins the manifest and every component the manifest names."""
    expected_manifest = checksums.get(MANIFEST_ASSET)
    if expected_manifest is None:
        raise ChecksumError(f"SHA256SUMS does not list {MANIFEST_ASSET}")
    actual_manifest = sha256_bytes(manifest_bytes)
    if actual_manifest != expected_manifest:
        raise ChecksumError(
            f"SHA256SUMS pin for {MANIFEST_ASSET} does not match the downloaded manifest"
        )
    for name in COMPONENT_KEYS:
        spec = manifest.components[name]
        if spec.asset not in checksums:
            raise ChecksumError(f"SHA256SUMS does not list required component asset {spec.asset!r}")
        if checksums[spec.asset] != spec.sha256:
            raise ChecksumError(
                f"SHA256SUMS and release-manifest.json disagree on the hash of {spec.asset!r}"
            )


# ---------------------------------------------------------------------------
# Filesystem paths, downloads and binary verification
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class RuntimePaths:
    data_home: Path
    config_home: Path

    @property
    def root(self) -> Path:
        return self.data_home / "waytouch"

    @property
    def releases(self) -> Path:
        return self.root / "releases"

    @property
    def current(self) -> Path:
        return self.root / "current"

    @property
    def previous(self) -> Path:
        return self.root / "previous"

    @property
    def downloads(self) -> Path:
        return self.root / "downloads"

    @property
    def update_config(self) -> Path:
        return self.config_home / "waytouch" / "update.json"

    def release_dir(self, version: str) -> Path:
        semver_tuple(version)
        return self.releases / version

    @classmethod
    def from_env(cls, data_home: str | Path | None = None, config_home: str | Path | None = None) -> "RuntimePaths":
        return cls(
            data_home=Path(data_home).expanduser() if data_home else default_data_home(),
            config_home=Path(config_home).expanduser() if config_home else default_config_home(),
        )


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(SHA256_RE.match(value))


def inspect_elf_architecture(path: Path) -> str:
    """Return the ELF machine architecture string (``x86_64``, ``aarch64``...)."""
    try:
        with path.open("rb") as handle:
            header = handle.read(20)
    except OSError as exc:
        raise CompatibilityError(f"cannot read host binary: {exc}") from exc
    if len(header) < 20 or header[:4] != b"\x7fELF":
        raise CompatibilityError("host binary is not an ELF executable")
    elf_class = header[4]
    data = header[5]
    if data != 1:
        raise CompatibilityError("host binary is not a little-endian ELF executable")
    if elf_class != 2:
        raise CompatibilityError("host binary is not a 64-bit ELF executable")
    machine = int.from_bytes(header[18:20], "little")
    names = {62: "x86_64", 183: "aarch64", 3: "i386", 40: "arm"}
    architecture = names.get(machine, f"elf-machine-{machine}")
    return architecture


def read_host_version(path: Path, timeout: float = 5.0) -> str:
    """Run ``waytouch-host --version`` after checksum validation and parse it."""
    try:
        result = subprocess.run(
            [str(path), "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CompatibilityError(f"cannot execute host --version: {exc}") from exc
    if result.returncode != 0:
        raise CompatibilityError(
            f"host --version exited with {result.returncode}: {result.stdout.strip()[:200]}"
        )
    output = result.stdout.strip()
    match = re.search(rf"waytouch-host\s+({SEMVER_PATTERN})", output)
    if not match:
        raise CompatibilityError(f"unrecognised host --version output: {output[:200]!r}")
    return match.group(1)


def validate_dex(path: Path) -> None:
    try:
        with path.open("rb") as handle:
            magic = handle.read(8)
    except OSError as exc:
        raise CompatibilityError(f"cannot read DEX: {exc}") from exc
    if not magic.startswith(b"dex\n") or len(magic) < 8:
        raise CompatibilityError("Android server file is not a DEX binary")


def validate_apk(path: Path, require_dalvik: bool = True) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise CompatibilityError("Android editor APK is missing or empty")
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            bad = archive.testzip()
            if bad is not None:
                raise CompatibilityError(f"Android editor APK is corrupt at {bad!r}")
            if "AndroidManifest.xml" not in names:
                raise CompatibilityError("Android editor APK has no AndroidManifest.xml")
            if require_dalvik and not any(name.endswith(".dex") for name in names):
                raise CompatibilityError("Android editor APK contains no DEX bytecode")
    except zipfile.BadZipFile as exc:
        raise CompatibilityError(f"Android editor APK is not a valid ZIP archive: {exc}") from exc


class UrllibFetcher:
    """HTTPS-only downloader with resumable range requests and GitHub identity checks."""

    def __init__(self, timeout: float = 30.0, user_agent: str | None = None) -> None:
        self.timeout = timeout
        self.user_agent = user_agent or f"WayTouch/{__version__} (+https://github.com/{REPOSITORY})"

    def _request(self, url: str, headers: dict[str, str] | None = None) -> urllib.request.Request:
        merged = {
            "User-Agent": self.user_agent,
            "Accept": "application/vnd.github+json, application/octet-stream;q=0.9, */*;q=0.1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if headers:
            merged.update(headers)
        request = urllib.request.Request(url, headers=merged)
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https":
            raise DownloadError(f"refusing non-HTTPS URL: {url}")
        return request

    @staticmethod
    def _check_redirect_host(url: str) -> None:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        allowed = (
            host == "github.com"
            or host == "api.github.com"
            or host.endswith(".githubusercontent.com")
        )
        if not allowed:
            raise DownloadError(f"download redirected to an untrusted host: {host or 'unknown'}")

    def get_bytes(self, url: str, max_bytes: int = 4 * 1024 * 1024) -> bytes:
        request = self._request(url)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                self._check_redirect_host(response.geturl())
                length = response.headers.get("Content-Length")
                if length and length.isdigit() and int(length) > max_bytes:
                    raise DownloadError(f"response for {url} exceeds {max_bytes} bytes")
                data = response.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise DownloadError(f"response for {url} exceeds {max_bytes} bytes")
                return data
        except urllib.error.HTTPError as exc:
            raise DownloadError(f"HTTP {exc.code} while fetching {url}") from exc
        except urllib.error.URLError as exc:
            raise DownloadError(f"network error while fetching {url}: {exc.reason}") from exc
        except TimeoutError as exc:
            raise DownloadError(f"timed out while fetching {url}") from exc

    def get_json(self, url: str) -> Any:
        data = self.get_bytes(url)
        try:
            return json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ManifestError(f"GitHub returned invalid JSON for {url}: {exc}") from exc

    def download(
        self,
        url: str,
        destination: Path,
        *,
        expected_size: int = 0,
        progress: Callable[[int, int], None] | None = None,
    ) -> None:
        """Download ``url`` to ``destination``, resuming a previous ``.part`` file."""
        part = destination.with_name(destination.name + ".part")
        destination.parent.mkdir(parents=True, exist_ok=True)
        resume_from = part.stat().st_size if part.exists() else 0
        if expected_size and resume_from > expected_size:
            part.unlink(missing_ok=True)
            resume_from = 0
        if expected_size and resume_from == expected_size and resume_from > 0:
            os.replace(part, destination)
            return
        headers: dict[str, str] = {}
        if resume_from:
            headers["Range"] = f"bytes={resume_from}-"
        request = self._request(url, headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                self._check_redirect_host(response.geturl())
                status = getattr(response, "status", 200)
                mode = "wb"
                written = resume_from
                if resume_from and status == 206:
                    content_range = response.headers.get("Content-Range", "")
                    match = re.match(r"bytes (\d+)-", content_range)
                    if not match or int(match.group(1)) != resume_from:
                        raise DownloadError(f"server returned an unexpected Content-Range: {content_range!r}")
                    mode = "ab"
                elif resume_from and status == 200:
                    written = 0  # Server ignored Range; restart cleanly.
                elif status not in (200, 206):
                    raise DownloadError(f"unexpected HTTP status {status} for {url}")
                if expected_size and written == 0:
                    length = response.headers.get("Content-Length")
                    if length and length.isdigit() and int(length) != expected_size:
                        raise DownloadError(
                            f"server reported {length} bytes, expected {expected_size} for {url}"
                        )
                with part.open(mode) as output:
                    while True:
                        chunk = response.read(1024 * 256)
                        if not chunk:
                            break
                        output.write(chunk)
                        written += len(chunk)
                        if expected_size and written > expected_size:
                            raise DownloadError(f"download exceeded expected size {expected_size} for {url}")
                        if progress:
                            progress(written, expected_size)
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and resume_from and expected_size and resume_from == expected_size:
                os.replace(part, destination)
                return
            raise DownloadError(f"HTTP {exc.code} while downloading {url}") from exc
        except urllib.error.URLError as exc:
            raise DownloadError(f"network error while downloading {url}: {exc.reason}") from exc
        except TimeoutError as exc:
            raise DownloadError(f"timed out while downloading {url}") from exc
        if expected_size and part.stat().st_size != expected_size:
            raise DownloadError(
                f"incomplete download for {url}: got {part.stat().st_size} of {expected_size} bytes"
            )
        os.replace(part, destination)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return f"UrllibFetcher(timeout={self.timeout!r})"


@dataclasses.dataclass
class RuntimeState:
    ok: bool = False
    version: str = ""
    directory: Path | None = None
    manifest: Manifest | None = None
    host: Path | None = None
    dex: Path | None = None
    apk: Path | None = None
    source: str = "none"
    offline: bool = False
    update_available: bool = False
    available_version: str = ""
    pending_android: bool = False
    message: str = ""
    android: dict[str, Any] = dataclasses.field(default_factory=dict)
    errors: list[str] = dataclasses.field(default_factory=list)

    @property
    def signing_mode(self) -> str:
        return self.manifest.signing_mode if self.manifest else ""

    def summary(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "version": self.version,
            "source": self.source,
            "offline": self.offline,
            "update_available": self.update_available,
            "available_version": self.available_version,
            "pending_android": self.pending_android,
            "message": self.message,
            "directory": str(self.directory) if self.directory else "",
            "host": str(self.host) if self.host else "",
            "dex": str(self.dex) if self.dex else "",
            "apk": str(self.apk) if self.apk else "",
            "signing_mode": self.signing_mode,
            "android": self.android,
            "errors": list(self.errors),
        }


def _completed(returncode: int, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


class ReleaseManager:
    """Discover, verify, install and activate WayTouch runtime releases."""

    def __init__(
        self,
        root: str | Path | None = None,
        data_home: str | Path | None = None,
        config_home: str | Path | None = None,
        fetcher: Any | None = None,
        adb: str = "adb",
        platform_name: str | None = None,
        architecture: str | None = None,
        app_version: str = __version__,
        elf_checker: Callable[[Path], str] | None = None,
        host_version_reader: Callable[[Path], str] | None = None,
        adb_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
        offline: bool = False,
    ) -> None:
        self.paths = RuntimePaths.from_env(data_home, config_home)
        self.root = Path(root).expanduser().resolve() if root else None
        self.fetcher = fetcher if fetcher is not None else UrllibFetcher()
        self.adb = adb
        self.platform_name = (platform_name or sys.platform).lower()
        if self.platform_name.startswith("linux"):
            self.platform_name = "linux"
        if architecture:
            machine = architecture
        elif hasattr(os, "uname"):
            machine = os.uname().machine
        else:
            machine = "x86_64"
        self.architecture = {"amd64": "x86_64"}.get(machine, machine)
        self.app_version = app_version
        self.elf_checker = elf_checker or inspect_elf_architecture
        self.host_version_reader = host_version_reader or read_host_version
        self.adb_runner = adb_runner
        self.offline = offline
        self._config_cache: dict[str, Any] | None = None
        self.events: list[str] = []

    # -- update configuration ------------------------------------------------

    def load_config(self) -> dict[str, Any]:
        if self._config_cache is not None:
            return dict(self._config_cache)
        data: dict[str, Any] = {"auto_check": True}
        try:
            loaded = json.loads(self.paths.update_config.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                if isinstance(loaded.get("auto_check"), bool):
                    data["auto_check"] = loaded["auto_check"]
        except (OSError, json.JSONDecodeError, ValueError):
            pass
        self._config_cache = data
        return dict(data)

    def save_config(self, values: dict[str, Any]) -> None:
        data = self.load_config()
        data.update(values)
        path = self.paths.update_config
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".update.", suffix=".tmp")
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
        self._config_cache = data

    def auto_check_enabled(self) -> bool:
        return bool(self.load_config().get("auto_check", True))

    def set_auto_check(self, value: bool) -> None:
        self.save_config({"auto_check": bool(value)})

    # -- local release discovery and verification ----------------------------

    def _log(self, message: str) -> None:
        self.events.append(message)

    def _release_dir_for_link(self, link: Path) -> tuple[str, Path] | None:
        try:
            if not link.is_symlink():
                return None
            target = os.readlink(link)
            resolved = (link.parent / target).resolve(strict=False)
        except OSError:
            return None
        releases = self.paths.releases.resolve(strict=False)
        if resolved.parent != releases:
            return None
        version = resolved.name
        if not is_semver(version):
            return None
        return version, resolved

    def current_link(self) -> tuple[str, Path] | None:
        return self._release_dir_for_link(self.paths.current)

    def previous_link(self) -> tuple[str, Path] | None:
        return self._release_dir_for_link(self.paths.previous)

    def installed_versions(self) -> list[str]:
        try:
            entries = [entry.name for entry in self.paths.releases.iterdir() if entry.is_dir()]
        except OSError:
            return []
        return sorted((name for name in entries if is_semver(name)), key=semver_tuple, reverse=True)

    def read_manifest(self, directory: Path) -> Manifest:
        manifest_path = directory / MANIFEST_ASSET
        try:
            raw = manifest_path.read_bytes()
        except OSError as exc:
            raise ManifestError(f"cannot read {manifest_path}: {exc}") from exc
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ManifestError(f"invalid manifest JSON: {exc}") from exc
        manifest = Manifest.from_dict(data, expected_tag=tag_for_version(data.get("version")) if is_semver(data.get("version")) else None)
        if manifest.version != directory.name:
            raise ManifestError(
                f"release directory {directory.name} does not match manifest version {manifest.version}"
            )
        return manifest

    def verify_release_dir(
        self,
        directory: Path,
        *,
        check_host_version: bool = True,
        expected_version: str | None = None,
    ) -> tuple[Manifest | None, list[str]]:
        """Verify a complete release directory without mutating anything."""
        errors: list[str] = []
        manifest: Manifest | None = None
        try:
            if not directory.is_dir():
                raise ManifestError(f"release directory is missing: {directory}")
            manifest = self.read_manifest(directory)
        except ManifestError as exc:
            return None, [str(exc)]
        if expected_version is not None and manifest.version != expected_version:
            errors.append(f"manifest version {manifest.version} != expected version {expected_version}")
        if manifest.architecture != self.architecture:
            errors.append(
                f"release architecture {manifest.architecture!r} does not match host {self.architecture!r}"
            )
        if manifest.platform != self.platform_name:
            errors.append(
                f"release platform {manifest.platform!r} does not match host {self.platform_name!r}"
            )
        errors.extend(manifest.compatibility_errors(self.app_version))
        for name in COMPONENT_KEYS:
            spec = manifest.components[name]
            path = directory / spec.asset
            if not path.is_file():
                errors.append(f"missing release component {spec.asset}")
                continue
            try:
                size = path.stat().st_size
            except OSError as exc:
                errors.append(f"cannot stat {spec.asset}: {exc}")
                continue
            if size <= 0:
                errors.append(f"release component {spec.asset} is empty")
                continue
            try:
                actual = sha256_file(path)
            except OSError as exc:
                errors.append(f"cannot hash {spec.asset}: {exc}")
                continue
            if actual != spec.sha256:
                errors.append(
                    f"SHA-256 mismatch for {spec.asset}: expected {spec.sha256}, got {actual}"
                )
                continue
            if name == "host":
                try:
                    if not os.access(path, os.X_OK):
                        errors.append(f"host binary {spec.asset} is not executable")
                    detected = self.elf_checker(path)
                    if detected != ARCHITECTURE:
                        errors.append(
                            f"host architecture {detected!r} is not supported (need {ARCHITECTURE})"
                        )
                    if check_host_version and not errors:
                        version = self.host_version_reader(path)
                        if version != manifest.version:
                            errors.append(
                                f"host --version reports {version!r}, manifest requires {manifest.version!r}"
                            )
                except (CompatibilityError, ReleaseError, OSError) as exc:
                    errors.append(str(exc))
            elif name == "android_server":
                try:
                    validate_dex(path)
                except CompatibilityError as exc:
                    errors.append(str(exc))
            elif name == "android_editor":
                try:
                    validate_apk(path)
                except CompatibilityError as exc:
                    errors.append(str(exc))
        return manifest, errors

    def state_from_dir(
        self,
        directory: Path,
        manifest: Manifest,
        source: str,
        offline: bool = False,
        message: str = "",
    ) -> RuntimeState:
        return RuntimeState(
            ok=True,
            version=manifest.version,
            directory=directory,
            manifest=manifest,
            host=directory / HOST_ASSET,
            dex=directory / DEX_ASSET,
            apk=directory / manifest.apk_asset,
            source=source,
            offline=offline,
            message=message,
        )

    def load_cached_state(self, repair: bool = False) -> RuntimeState:
        """Return the newest verified local release (prefer current, then previous)."""
        candidates: list[tuple[str, Path, str]] = []
        seen: set[str] = set()
        for link, source in ((self.paths.current, "cache"), (self.paths.previous, "cache-rollback")):
            linked = self._release_dir_for_link(link)
            if linked and linked[0] not in seen:
                candidates.append((linked[0], linked[1], source))
                seen.add(linked[0])
        for version in self.installed_versions():
            if version not in seen:
                candidates.append((version, self.paths.release_dir(version), "cache-scan"))
                seen.add(version)
        errors: list[str] = []
        for version, directory, source in candidates:
            manifest, problems = self.verify_release_dir(directory, expected_version=version)
            if manifest is not None and not problems:
                if repair:
                    linked = self._release_dir_for_link(self.paths.current)
                    if not linked or linked[0] != version:
                        try:
                            self.activate_release(version)
                        except ReleaseError:
                            pass
                return self.state_from_dir(directory, manifest, source)
            errors.extend(problems)
        return RuntimeState(ok=False, source="none", message="No verified local release is installed.", errors=errors)

    def active_state(self) -> RuntimeState:
        linked = self._release_dir_for_link(self.paths.current)
        if not linked:
            return RuntimeState(ok=False, source="none", message="No active release is installed.")
        version, directory = linked
        manifest, problems = self.verify_release_dir(directory, expected_version=version)
        if manifest is None or problems:
            return RuntimeState(
                ok=False,
                version=version,
                directory=directory,
                source="cache",
                message="The active release failed local integrity verification.",
                errors=problems,
            )
        return self.state_from_dir(directory, manifest, "cache")

    # -- atomic activation and rollback --------------------------------------

    @staticmethod
    def _atomic_symlink(link: Path, target: str) -> None:
        link.parent.mkdir(parents=True, exist_ok=True)
        temporary = link.with_name(f".{link.name}.tmp.{os.getpid()}.{time.time_ns()}")
        try:
            if temporary.exists() or temporary.is_symlink():
                temporary.unlink()
            os.symlink(target, temporary)
            os.replace(temporary, link)
        finally:
            if temporary.is_symlink() or temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass

    def activate_release(self, version: str) -> RuntimeState:
        semver_tuple(version)
        directory = self.paths.release_dir(version)
        manifest, problems = self.verify_release_dir(directory, expected_version=version)
        if manifest is None or problems:
            raise CompatibilityError(
                "refusing to activate an invalid release: " + "; ".join(problems or ["missing manifest"])
            )
        self.paths.releases.mkdir(parents=True, exist_ok=True)
        old = self._release_dir_for_link(self.paths.current)
        if old and old[0] != version and old[1].is_dir():
            old_manifest, old_problems = self.verify_release_dir(old[1], expected_version=old[0])
            if old_manifest is not None and not old_problems:
                self._atomic_symlink(self.paths.previous, f"releases/{old[0]}")
        relative_target = f"releases/{version}"
        self._atomic_symlink(self.paths.current, relative_target)
        self._fsync_directory(self.paths.root)
        self._log(f"activated release {version}")
        return self.state_from_dir(directory, manifest, "activated")

    @staticmethod
    def _fsync_directory(directory: Path) -> None:
        try:
            descriptor = os.open(str(directory), os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except OSError:
            pass

    def rollback(self) -> RuntimeState:
        previous = self._release_dir_for_link(self.paths.previous)
        if not previous:
            raise CompatibilityError("no previous release is available for rollback")
        version, directory = previous
        manifest, problems = self.verify_release_dir(directory, expected_version=version)
        if manifest is None or problems:
            raise CompatibilityError(
                "previous release failed verification: " + "; ".join(problems or ["missing manifest"])
            )
        current = self._release_dir_for_link(self.paths.current)
        self._atomic_symlink(self.paths.current, f"releases/{version}")
        if current and current[0] != version:
            self._atomic_symlink(self.paths.previous, f"releases/{current[0]}")
        self._fsync_directory(self.paths.root)
        self._log(f"rolled back to release {version}")
        return self.state_from_dir(directory, manifest, "rollback")

    # -- GitHub discovery ----------------------------------------------------

    def _require_supported_platform(self) -> None:
        if self.platform_name != PLATFORM or self.architecture != ARCHITECTURE:
            raise UnsupportedPlatformError(
                f"WayTouch releases require Linux {ARCHITECTURE}; detected {self.platform_name}/{self.architecture}"
            )

    def fetch_release(self, version: str | None = None) -> ReleaseCandidate:
        self._require_supported_platform()
        if version is not None:
            tag_for_version(version)
            url = f"{API_ROOT}/releases/tags/v{version}"
        else:
            url = API_LATEST_URL
        try:
            payload = self.fetcher.get_json(url)
        except ReleaseError:
            raise
        except Exception as exc:  # third-party fetchers should surface a clear error
            raise DownloadError(f"GitHub release lookup failed: {exc}") from exc
        candidate = select_latest_stable(payload)
        if version is not None and candidate.version != version:
            raise CompatibilityError(
                f"requested release {version} but GitHub returned {candidate.version}"
            )
        return candidate

    def fetch_manifest_bundle(
        self, candidate: ReleaseCandidate
    ) -> tuple[Manifest, bytes, dict[str, str], str]:
        _manifest_asset = candidate.asset(MANIFEST_ASSET)
        checksums_asset = candidate.asset(CHECKSUMS_ASSET)
        try:
            manifest_bytes = self.fetcher.get_bytes(_manifest_asset.url)
            checksums_bytes = self.fetcher.get_bytes(checksums_asset.url)
        except ReleaseError:
            raise
        except Exception as exc:
            raise DownloadError(f"failed to download release metadata: {exc}") from exc
        try:
            data = json.loads(manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ManifestError(f"release-manifest.json is not valid JSON: {exc}") from exc
        manifest = Manifest.from_dict(data, expected_tag=candidate.tag, expected_version=candidate.version)
        try:
            checksums_text = checksums_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ChecksumError(f"SHA256SUMS is not valid UTF-8: {exc}") from exc
        checksums = parse_sha256sums(checksums_text)
        validate_release_manifest_against_checksums(manifest, manifest_bytes, checksums)
        for name in COMPONENT_KEYS:
            spec = manifest.components[name]
            asset = candidate.asset(spec.asset)
            if asset.digest and asset.digest != f"sha256:{spec.sha256}":
                raise ChecksumError(
                    f"GitHub asset digest for {spec.asset} disagrees with release-manifest.json"
                )
        compat = manifest.compatibility_errors(self.app_version)
        if compat:
            raise CompatibilityError("; ".join(compat))
        return manifest, manifest_bytes, checksums, checksums_text

    # -- staging, download and installation ----------------------------------

    def _download_and_verify(
        self,
        asset: Asset,
        destination: Path,
        expected_sha256: str,
        progress: Callable[[int, int], None] | None = None,
    ) -> None:
        if destination.is_file() and destination.stat().st_size > 0:
            if sha256_file(destination) == expected_sha256:
                self._log(f"reusing already-verified {asset.name}")
                return
            destination.unlink(missing_ok=True)
        if asset.size < 0:
            raise DownloadError(f"asset {asset.name} has a negative size")
        try:
            self.fetcher.download(
                asset.url,
                destination,
                expected_size=asset.size,
                progress=progress,
            )
        except ReleaseError:
            raise
        except Exception as exc:
            raise DownloadError(f"failed to download {asset.name}: {exc}") from exc
        if not destination.is_file():
            part = destination.with_name(destination.name + ".part")
            if part.exists() and asset.size:
                raise DownloadError(
                    f"incomplete download for {asset.name}: got {part.stat().st_size} of {asset.size} bytes"
                )
            raise DownloadError(f"download did not produce {asset.name}")
        if asset.size and destination.stat().st_size != asset.size:
            destination.unlink(missing_ok=True)
            raise DownloadError(
                f"size mismatch for {asset.name}: expected {asset.size}, got {destination.stat().st_size}"
            )
        actual = sha256_file(destination)
        if actual != expected_sha256:
            # A complete but wrong payload must never be resumed or kept cached.
            destination.unlink(missing_ok=True)
            part = destination.with_name(destination.name + ".part")
            part.unlink(missing_ok=True)
            raise ChecksumError(
                f"SHA-256 mismatch for {asset.name}: expected {expected_sha256}, got {actual}"
            )

    def stage_release(
        self,
        candidate: ReleaseCandidate,
        manifest: Manifest,
        manifest_bytes: bytes,
        checksums: dict[str, str],
        progress: Callable[[int, int], None] | None = None,
        progress_by_asset: Callable[[str, int, int], None] | None = None,
    ) -> Path:
        """Download, verify and stage a release; never touches the active release."""
        version = manifest.version
        self.paths.releases.mkdir(parents=True, exist_ok=True)
        target = self.paths.release_dir(version)
        # Partial downloads live in a stable per-version directory so an
        # interrupted transfer can be resumed with an HTTP Range request on
        # the next attempt instead of being discarded with the stage dir.
        download_dir = self.paths.downloads / version
        download_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        stage = self.paths.releases / f".staging-{version}-{os.getpid()}-{time.time_ns()}"
        stage.mkdir(mode=0o755, parents=False, exist_ok=False)
        try:
            (stage / MANIFEST_ASSET).write_bytes(manifest_bytes)
            for name in COMPONENT_KEYS:
                spec = manifest.components[name]
                asset = candidate.asset(spec.asset)
                if checksums.get(spec.asset) != spec.sha256:
                    raise ChecksumError(
                        f"SHA256SUMS does not pin {spec.asset} to the manifest hash"
                    )
                destination = stage / spec.asset
                cached_download = download_dir / spec.asset
                callback = None
                if progress or progress_by_asset:
                    def callback(done: int, total: int, _asset: str = spec.asset) -> None:
                        if progress_by_asset:
                            progress_by_asset(_asset, done, total)
                        if progress:
                            progress(done, total)
                self._download_and_verify(asset, cached_download, spec.sha256, callback)
                os.replace(cached_download, destination)
                if name == "host":
                    os.chmod(destination, 0o755)
                else:
                    os.chmod(destination, 0o644)
            # Binary format and host version are checked only after SHA-256.
            host = stage / HOST_ASSET
            if self.elf_checker(host) != ARCHITECTURE:
                raise CompatibilityError(f"downloaded host is not a Linux {ARCHITECTURE} ELF binary")
            reported = self.host_version_reader(host)
            if reported != version:
                raise CompatibilityError(
                    f"downloaded host reports version {reported!r}, expected {version!r}"
                )
            validate_dex(stage / DEX_ASSET)
            validate_apk(stage / manifest.apk_asset)

            replaced: Path | None = None
            if target.exists():
                existing_manifest, existing_problems = self.verify_release_dir(
                    target, expected_version=version
                )
                # A self-consistent directory is not necessarily this release:
                # a re-published tag keeps the version but changes the hashes.
                # Reuse it only when its manifest is byte-for-byte the new one
                # (its files were just verified against that manifest).
                if (
                    existing_manifest is not None
                    and not existing_problems
                    and (target / MANIFEST_ASSET).read_bytes() == manifest_bytes
                ):
                    shutil.rmtree(stage, ignore_errors=True)
                    return target
                replaced = self.paths.releases / f".replaced-{version}-{os.getpid()}-{time.time_ns()}"
                os.replace(target, replaced)
            try:
                os.replace(stage, target)
            except OSError:
                if replaced is not None and replaced.exists() and not target.exists():
                    os.replace(replaced, target)
                raise
            if replaced is not None:
                shutil.rmtree(replaced, ignore_errors=True)
            shutil.rmtree(download_dir, ignore_errors=True)
            self._fsync_directory(self.paths.releases)
            self._log(f"staged verified release {version}")
            return target
        except Exception:
            # Keep only resumable .part files for the next attempt; the
            # private staging directory is always discarded.
            shutil.rmtree(stage, ignore_errors=True)
            for leftover in download_dir.glob("*.part"):
                if leftover.stat().st_size <= 0:
                    leftover.unlink(missing_ok=True)
            raise

    def ensure_latest(
        self,
        *,
        auto_check: bool | None = None,
        version: str | None = None,
        allow_network: bool = True,
        install_android: bool = True,
        launch_editor: bool = True,
        progress: Callable[[int, int], None] | None = None,
        progress_by_asset: Callable[[str, int, int], None] | None = None,
    ) -> RuntimeState:
        """Load cache, check GitHub, install missing assets, activate atomically."""
        self._require_supported_platform()
        local = self.load_cached_state()
        if auto_check is None:
            auto_check = self.auto_check_enabled()
        if self.offline or not allow_network or not auto_check:
            if local.ok:
                local.offline = True
                local.source = "cache-offline"
                local.message = (
                    f"Update check skipped; using verified cached release {local.version}."
                )
                if install_android:
                    local.android = self.sync_android_editor(local, install=True, launch=launch_editor)
                    local.pending_android = local.android.get("status") in {"deferred", "failed", "signature_conflict", "verification_failed"}
            else:
                local.message = (
                    "Automatic update checks are disabled and no verified local release is available. "
                    "Enable update checks or click Check for updates."
                )
            return local

        try:
            candidate = self.fetch_release(version)
            manifest, manifest_bytes, checksums, _ = self.fetch_manifest_bundle(candidate)
        except (ReleaseError, OSError, ValueError) as exc:
            if local.ok:
                rejected = isinstance(
                    exc, (ManifestError, ChecksumError, CompatibilityError, MissingAssetError)
                )
                local.offline = not rejected
                local.source = "cache-rollback" if rejected else "cache-offline"
                local.update_available = rejected
                local.message = (
                    f"Update candidate was rejected ({exc}); keeping verified release {local.version}."
                    if rejected
                    else f"Update check failed ({exc}); continuing with verified cached release {local.version}."
                )
                local.errors = [str(exc)]
                if install_android:
                    local.android = self.sync_android_editor(local, install=True, launch=launch_editor)
                    local.pending_android = local.android.get("status") in {"deferred", "failed", "signature_conflict", "verification_failed"}
                return local
            return RuntimeState(
                ok=False,
                source="none",
                message=(
                    "No usable WayTouch release is available: update check failed and no verified "
                    f"local release exists ({exc}). Check the network connection or retry."
                ),
                errors=[str(exc)],
            )

        try:
            existing_dir = self.paths.release_dir(manifest.version)
            existing_manifest = None
            if existing_dir.is_dir():
                existing_manifest, existing_problems = self.verify_release_dir(
                    existing_dir, expected_version=manifest.version
                )
                if existing_manifest is not None and existing_problems:
                    existing_manifest = None
            if existing_manifest is not None and all(
                existing_manifest.components[key].sha256 == manifest.components[key].sha256
                and existing_manifest.components[key].asset == manifest.components[key].asset
                for key in COMPONENT_KEYS
            ):
                self._log(f"release {manifest.version} is already fully cached")
                source = "cache"
            else:
                self.stage_release(
                    candidate,
                    manifest,
                    manifest_bytes,
                    checksums,
                    progress=progress,
                    progress_by_asset=progress_by_asset,
                )
                source = "remote"
            self.activate_release(manifest.version)
            state = self.state_from_dir(self.paths.release_dir(manifest.version), manifest, source)
            state.update_available = bool(local.ok and semver_tuple(manifest.version) > semver_tuple(local.version))
            state.available_version = manifest.version
            state.message = (
                f"Activated WayTouch {manifest.version} ({source})."
                if source == "remote"
                else f"WayTouch {manifest.version} is already installed and verified."
            )
        except (ReleaseError, OSError, ValueError) as exc:
            # A failed installation must leave the previous installation active.
            if local.ok:
                local.offline = False
                local.source = "cache-rollback"
                local.available_version = manifest.version
                local.update_available = True
                local.message = (
                    f"Update to {manifest.version} was rejected ({exc}); keeping verified release {local.version}."
                )
                local.errors = [str(exc)]
                if install_android:
                    local.android = self.sync_android_editor(local, install=True, launch=launch_editor)
                    local.pending_android = local.android.get("status") in {"deferred", "failed", "signature_conflict", "verification_failed"}
                return local
            return RuntimeState(
                ok=False,
                source="none",
                available_version=manifest.version,
                message=f"Release {manifest.version} failed verification: {exc}",
                errors=[str(exc)],
            )

        if install_android:
            state.android = self.sync_android_editor(state, install=True, launch=launch_editor)
            state.pending_android = state.android.get("status") in {"deferred", "failed", "signature_conflict", "verification_failed"}
            if state.android.get("status") == "installed":
                state.message += " Android editor installed/updated."
            elif state.android.get("status") == "up-to-date":
                state.message += " Android editor already up to date."
            elif state.android.get("status") == "deferred":
                state.message += " Android editor cached; installation deferred until ADB is connected."
            elif state.android.get("status") == "signature_conflict":
                state.message += " Android editor was NOT replaced: signing key conflict."
        return state

    # -- ADB / Android editor ------------------------------------------------

    def _adb(self, *args: str, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
        command = [self.adb, *args]
        if self.adb_runner is not None:
            return self.adb_runner(command, timeout)
        try:
            return subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            return _completed(127, "", f"{self.adb} is not installed")
        except subprocess.TimeoutExpired:
            return _completed(124, "", f"{' '.join(command)} timed out")

    def adb_available(self) -> bool:
        if self.adb_runner is None and shutil.which(self.adb) is None:
            return False
        result = self._adb("get-state", timeout=5.0)
        return result.returncode == 0 and result.stdout.strip() == "device"

    def android_package_info(self, package: str = PACKAGE_NAME) -> dict[str, Any] | None:
        """Return installed package version info, or None when absent/unreachable."""
        if not self.adb_available():
            return None
        result = self._adb("shell", "dumpsys", "package", package, timeout=10.0)
        if result.returncode != 0:
            return None
        text = result.stdout
        if package not in text:
            return None
        version_name_match = re.search(r"versionName=([^\s]+)", text)
        version_code_match = re.search(r"versionCode=(\d+)", text)
        if not version_name_match:
            path = self._adb("shell", "pm", "path", package, timeout=10.0)
            if path.returncode != 0 or "package:" not in path.stdout:
                return None
            return {"package": package, "version_name": "", "version_code": 0, "installed": True}
        return {
            "package": package,
            "version_name": version_name_match.group(1).strip(),
            "version_code": int(version_code_match.group(1)) if version_code_match else 0,
            "installed": True,
        }

    def installed_apk_sha256(self, package: str = PACKAGE_NAME) -> str | None:
        """Return the SHA-256 of the installed base APK, or None if unreadable."""
        result = self._adb("shell", "pm", "path", package, timeout=10.0)
        if result.returncode != 0:
            return None
        paths = [
            line.strip()[len("package:"):]
            for line in result.stdout.splitlines()
            if line.strip().startswith("package:")
        ]
        base = [path for path in paths if path.endswith("/base.apk")] or paths
        if len(base) != 1:
            return None
        # adb joins arguments into a device-side shell command line.
        digest = self._adb("shell", "sha256sum", shlex.quote(base[0]), timeout=30.0)
        fields = digest.stdout.split()
        if digest.returncode != 0 or not fields or not _is_sha256(fields[0]):
            return None
        return fields[0]

    def apk_signing_mode(self, apk: Path, declared: str = "") -> str:
        """Return 'release' or 'debug' without ever guessing a debug APK is release."""
        if declared in ("release", "debug"):
            return declared
        apksigner = shutil.which("apksigner")
        if apksigner is None:
            candidate = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or ""
            if candidate:
                for build_tools in sorted((Path(candidate) / "build-tools").glob("*")):
                    tool = build_tools / "apksigner"
                    if tool.is_file() and os.access(tool, os.X_OK):
                        apksigner = str(tool)
                        break
        if apksigner:
            try:
                result = subprocess.run(
                    [apksigner, "verify", "--print-certs", str(apk)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=30,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                result = None
            if result is not None and result.returncode == 0:
                if "WayTouch Local Debug" in result.stdout:
                    return "debug"
                if "Signer #1 certificate DN:" in result.stdout:
                    return "release"
        # Unknown local builds are treated as testing builds, never as production.
        return "testing"

    SIGNATURE_CONFLICT_MARKERS = (
        "INSTALL_FAILED_UPDATE_INCOMPATIBLE",
        "signatures do not match",
        "INSTALL_PARSE_FAILED_INCONSISTENT_CERTIFICATES",
        "UPDATE_INCOMPATIBLE",
    )

    @staticmethod
    def _signature_conflict_message(mode: str, output: str) -> str:
        if mode == "debug":
            return (
                "The installed WayTouch Editor APK was signed with a different key. This release ships a "
                "debug-signed TESTING build; Android refuses in-place upgrades across different signing keys. "
                "WayTouch will not uninstall your existing app automatically. Manually back up your layouts, "
                "then uninstall com.waytouch.editor yourself if you accept losing its local data, or install a "
                "release-signed build that matches the installed key. Details: " + output.strip()[:300]
            )
        return (
            "The installed WayTouch Editor APK was signed with a different key than this release. "
            "WayTouch will not uninstall your existing app automatically. Install a build signed with the "
            "same release keystore, or manually uninstall com.waytouch.editor yourself after backing up "
            "layouts. Details: " + output.strip()[:300]
        )

    def install_apk(
        self,
        apk: Path,
        expected_version: str,
        signing_mode: str = "",
        *,
        package: str = PACKAGE_NAME,
        launch: bool = True,
    ) -> dict[str, Any]:
        """Install/upgrade the editor only when needed. Raises on signature conflict."""
        if not self.adb_available():
            raise DeviceUnavailableError("No connected Waydroid/ADB device; APK installation deferred.")
        mode = self.apk_signing_mode(apk, signing_mode)
        result: dict[str, Any] = {
            "package": package,
            "signing_mode": mode,
            "testing_build": mode in ("debug", "testing"),
            "target_version": expected_version,
        }
        if mode in ("debug", "testing"):
            result["warning"] = (
                "This is a debug-signed TESTING build. It is not a production-signed APK and cannot "
                "upgrade an app signed with the release key."
            )
        current = self.android_package_info(package)
        result["installed_version"] = current["version_name"] if current else ""
        # versionName alone cannot tell a debug build from a release build of
        # the same version. Skip only when the installed bytes (and therefore
        # the signer) are identical; otherwise let Android check the signature.
        if (
            current
            and current.get("version_name") == expected_version
            and self.installed_apk_sha256(package) == sha256_file(apk)
        ):
            result["status"] = "up-to-date"
            result["message"] = f"{package} {expected_version} is already installed."
            return result
        install = self._adb("install", "-r", str(apk), timeout=180.0)
        output = (install.stdout or "") + (install.stderr or "")
        result["install_output"] = output.strip()[:1000]
        if install.returncode != 0:
            if any(marker in output for marker in self.SIGNATURE_CONFLICT_MARKERS):
                result["status"] = "signature_conflict"
                result["message"] = self._signature_conflict_message(mode, output)
                raise SignatureConflictError(result["message"])
            if "INSTALL_FAILED_VERSION_DOWNGRADE" in output:
                result["status"] = "failed"
                result["message"] = "Android refused a version downgrade; existing app was left untouched."
                raise ReleaseError(result["message"], code="version_downgrade")
            result["status"] = "failed"
            result["message"] = "adb install -r failed: " + output.strip()[:400]
            raise ReleaseError(result["message"], code="apk_install_failed")
        verified = self.android_package_info(package)
        if not verified:
            result["status"] = "verification_failed"
            result["message"] = "APK installation could not be verified with dumpsys package."
            raise ReleaseError(result["message"], code="apk_verify_failed")
        result["installed_version"] = verified.get("version_name", "")
        if verified.get("version_name") and verified["version_name"] != expected_version:
            result["status"] = "verification_failed"
            result["message"] = (
                f"Installed version {verified['version_name']} does not match expected {expected_version}."
            )
            raise ReleaseError(result["message"], code="apk_version_mismatch")
        # Post-install permissions and launch actions preserved from the original script.
        self._adb("shell", "appops", "set", package, "SYSTEM_ALERT_WINDOW", "allow", timeout=10.0)
        self._adb(
            "shell", "pm", "grant", package, "android.permission.POST_NOTIFICATIONS", timeout=10.0
        )
        if launch:
            self._adb("shell", "am", "force-stop", package, timeout=10.0)
            self._adb("shell", "am", "start", "-n", f"{package}/.MainActivity", timeout=10.0)
        result["status"] = "installed"
        result["message"] = f"{package} {expected_version} installed and verified ({mode}-signed)."
        return result

    def sync_android_editor(
        self, state: RuntimeState, *, install: bool = True, launch: bool = True
    ) -> dict[str, Any]:
        """Install/update the release APK when ADB is ready, otherwise defer safely."""
        if not state.ok or not state.apk or state.manifest is None:
            return {"status": "unavailable", "message": "No verified release APK is available."}
        spec = state.manifest.components["android_editor"]
        mode = self.apk_signing_mode(state.apk, spec.signing_mode)
        base: dict[str, Any] = {
            "package": spec.package,
            "signing_mode": mode,
            "testing_build": mode in ("debug", "testing"),
            "target_version": spec.version,
            "apk": str(state.apk),
        }
        if not self.adb_available():
            deferred_message = (
                f"No connected ADB device. {spec.asset} {spec.version} is cached and will be "
                "installed when Waydroid becomes available."
            )
            if mode in ("debug", "testing"):
                deferred_message += (
                    " This is a debug-signed TESTING build, not a production-signed APK; it cannot "
                    "upgrade an app signed with the release key."
                )
            base.update(status="deferred", message=deferred_message)
            return base
        if not install:
            base.update(status="pending", message="Android installation disabled for this run.")
            return base
        try:
            installed = self.install_apk(
                state.apk, spec.version, mode, package=spec.package, launch=launch
            )
            base.update(installed)
            return base
        except DeviceUnavailableError as exc:
            base.update(status="deferred", message=str(exc))
            return base
        except SignatureConflictError as exc:
            base.update(status="signature_conflict", message=str(exc))
            return base
        except ReleaseError as exc:
            base.update(status="failed", message=str(exc), error_code=exc.code)
            return base

    # -- central runtime component resolver ---------------------------------

    def dev_project_version(self) -> str | None:
        if self.root is None:
            return None
        cargo = self.root / "rust-host" / "Cargo.toml"
        try:
            text = cargo.read_text(encoding="utf-8")
        except OSError:
            return None
        match = re.search(r'^version\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"', text, re.MULTILINE)
        return match.group(1) if match else None

    def _dev_component_path(self, name: str) -> Path | None:
        if self.root is None:
            return None
        mapping = {
            "host": self.root / "rust-host" / "target" / "release" / "waytouch-host",
            "android_server": self.root / "android-server" / "build" / "dex" / "classes.dex",
            "android_editor": self.root / "android-editor" / "build" / "waytouch-editor.apk",
        }
        return mapping.get(name)

    def resolve_component_path(
        self,
        name: str,
        *,
        root: str | Path | None = None,
        allow_dev: bool = True,
        ensure: bool = False,
    ) -> Path:
        """Resolve host/android_server/android_editor from active release or dev build."""
        if root is not None:
            self.root = Path(root).expanduser().resolve()
        if name not in COMPONENT_KEYS:
            raise ValueError(f"unknown component: {name}")
        state = self.load_cached_state()
        if not state.ok and ensure:
            state = self.ensure_latest(install_android=False)
        if state.ok and state.manifest is not None:
            path = {"host": state.host, "android_server": state.dex, "android_editor": state.apk}[name]
            if path is not None and path.is_file():
                return path
            raise ReleaseError(f"active release {state.version} is missing component {name}")
        if allow_dev:
            dev = self._dev_component_path(name)
            if dev is not None and dev.is_file():
                if name == "host":
                    if not os.access(dev, os.X_OK):
                        raise CompatibilityError(f"development host is not executable: {dev}")
                    detected = self.elf_checker(dev)
                    if detected != ARCHITECTURE:
                        raise CompatibilityError(
                            f"development host architecture {detected!r} is not supported"
                        )
                    reported = self.host_version_reader(dev)
                    expected = self.dev_project_version()
                    if expected and reported != expected:
                        raise CompatibilityError(
                            f"development host reports {reported!r} but Cargo.toml requires {expected!r}"
                        )
                return dev
        raise ReleaseError(
            f"No active release runtime and no development build provides {name}. "
            "Run make build or check for updates."
        )

    def resolve_host_path(self, root: str | Path | None = None, allow_dev: bool = True) -> Path | None:
        try:
            return self.resolve_component_path("host", root=root, allow_dev=allow_dev)
        except ReleaseError:
            return None

    def version_info(self) -> dict[str, Any]:
        state = self.load_cached_state()
        return {
            "app_version": self.app_version,
            "runtime": state.summary(),
            "config": self.load_config(),
        }


# ---------------------------------------------------------------------------
# Android bootstrap helpers (moved out of start-server.sh so the AppImage's
# bundled runtime can run them without a system python3)
# ---------------------------------------------------------------------------


def build_layout_envelope(profile_path: str | Path, output_path: str | Path) -> None:
    with Path(profile_path).open(encoding="utf-8") as source:
        profile = json.load(source)
    layout = {
        "movement": {
            "center": profile["movement"]["center"],
            "radius": profile["movement"]["radius"],
            "keys": profile["movement"]["keys"],
        },
        "buttons": [
            {
                "name": item["name"],
                "position": item["position"],
                "source": item["source"],
                "code": item["code"],
            }
            for item in profile.get("buttons", [])
        ],
    }
    envelope = {
        "revision": int(profile.get("layout_revision", 0)),
        "layout": layout,
    }
    with Path(output_path).open("w", encoding="utf-8") as output:
        json.dump(envelope, output, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def probe_channel(host: str, port: int, token_path: str | Path, timeout: float = 0.5) -> None:
    token = Path(token_path).read_text(encoding="ascii").strip()
    with socket.create_connection((host, port), timeout=timeout) as connection:
        connection.settimeout(timeout)
        connection.sendall(("AUTH " + token + "\n").encode("ascii"))
        with connection.makefile("r", encoding="ascii") as reader:
            if reader.readline().strip() != "OK AUTH":
                raise SystemExit(f"channel {port} authentication failed")
            connection.sendall(b"PING\n")
            if reader.readline().strip() != "PONG":
                raise SystemExit(f"channel {port} PING health check failed")


def migrate_layout(
    profile_path: str | Path,
    default_layout_path: str | Path,
    token_path: str | Path,
) -> None:
    profile = json.loads(Path(profile_path).read_text(encoding="utf-8"))
    default_envelope = json.loads(Path(default_layout_path).read_text(encoding="utf-8"))
    token = Path(token_path).read_text(encoding="ascii").strip()
    address = ("127.0.0.1", 27184)

    def request(command: str) -> str:
        with socket.create_connection(address, timeout=1.5) as connection:
            connection.settimeout(1.5)
            connection.sendall(("AUTH " + token + "\n").encode("ascii"))
            with connection.makefile("r", encoding="utf-8") as reader:
                if reader.readline().strip() != "OK AUTH":
                    raise SystemExit("Android rejected layout IPC authentication")
                connection.sendall((command + "\n").encode("utf-8"))
                return reader.readline().strip()

    raw = request("GET")
    if raw == "NONE":
        default_payload = json.dumps(
            default_envelope["layout"], ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
        seeded = request("SEED " + default_payload)
        if not seeded.startswith("OK "):
            raise SystemExit("Could not recover an empty/corrupt Android layout: " + seeded)
        print("Corrupt or missing Android layout recovered from validated default profile: " + seeded)
        raw = request("GET")
    if not raw or raw.startswith("ERR"):
        raise SystemExit("Could not read Android layout for schema migration: " + raw)
    envelope = json.loads(raw)
    layout = envelope["layout"]
    movement = layout["movement"]
    buttons = layout["buttons"]
    local_buttons = {item["name"]: item for item in profile.get("buttons", [])}
    needs_migration = (
        "keys" not in movement
        or movement.get("keys") != profile["movement"]["keys"]
        or any("source" not in item or "code" not in item for item in buttons)
    )
    if not needs_migration:
        print(
            "Android layout schema and movement keys are current; revision="
            + str(envelope["revision"])
        )
        return
    movement["keys"] = dict(profile["movement"]["keys"])
    for item in buttons:
        local = local_buttons.get(item["name"])
        if local is not None and ("source" not in item or "code" not in item):
            item["source"] = local["source"]
            item["code"] = int(local["code"])
    current = int(envelope["revision"])
    next_revision = max(current + 1, time.time_ns() // 1_000_000)
    payload = json.dumps(layout, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    reply = request(f"SYNC {current} {next_revision} {payload}")
    if not reply.startswith("OK "):
        raise SystemExit("Android layout migration failed: " + reply)
    print(
        "Android movement/binding schema migrated; all existing control coordinates and custom "
        "bindings preserved: " + reply
    )


# ---------------------------------------------------------------------------
# Command line interface used by AppRun, start-server.sh and release tooling
# ---------------------------------------------------------------------------


def _manager_from_args(args: argparse.Namespace) -> ReleaseManager:
    return ReleaseManager(
        root=getattr(args, "root", None),
        data_home=getattr(args, "data_home", None),
        config_home=getattr(args, "config_home", None),
        offline=bool(getattr(args, "offline", False)),
    )


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))


def _cmd_status(args: argparse.Namespace) -> int:
    manager = _manager_from_args(args)
    info = manager.version_info()
    if args.json:
        _print_json(info)
    else:
        runtime = info["runtime"]
        if runtime["ok"]:
            print(f"WayTouch {runtime['version']} ({runtime['source']}): {runtime['directory']}")
            print(f"Host: {runtime['host']}")
            print(f"DEX:  {runtime['dex']}")
            print(f"APK:  {runtime['apk']} ({runtime['signing_mode']}-signed)")
            if runtime.get("message"):
                print(runtime["message"])
        else:
            print(f"No verified release runtime: {runtime.get('message', '')}")
            for error in runtime.get("errors", []):
                print(f"  - {error}", file=sys.stderr)
    return 0 if info["runtime"]["ok"] else 1


def _cmd_update(args: argparse.Namespace) -> int:
    manager = _manager_from_args(args)
    auto_check = True if getattr(args, "force", False) else None
    if getattr(args, "offline", False):
        auto_check = False
    state = manager.ensure_latest(
        auto_check=auto_check,
        version=getattr(args, "version", None),
        allow_network=not getattr(args, "offline", False),
        install_android=not getattr(args, "no_android", False),
        launch_editor=not getattr(args, "no_launch", False),
        progress=None,
    )
    if args.json:
        _print_json(state.summary())
    else:
        print(state.message or ("OK" if state.ok else "Update failed"))
        if state.ok:
            print(f"Runtime: {state.version} ({state.source}) at {state.directory}")
        for error in state.errors:
            print(f"  - {error}", file=sys.stderr)
    return 0 if state.ok else 1


def _cmd_rollback(args: argparse.Namespace) -> int:
    manager = _manager_from_args(args)
    state = manager.rollback()
    if args.json:
        _print_json(state.summary())
    else:
        print(f"Rolled back to WayTouch {state.version} ({state.directory})")
    return 0


def _cmd_resolve(args: argparse.Namespace, component: str) -> int:
    manager = _manager_from_args(args)
    try:
        path = manager.resolve_component_path(
            component,
            root=getattr(args, "root", None),
            allow_dev=not getattr(args, "no_dev", False),
            ensure=bool(getattr(args, "ensure", False)),
        )
    except ReleaseError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(path)
    return 0


def _cmd_verify_runtime(args: argparse.Namespace) -> int:
    manager = _manager_from_args(args)
    state = manager.active_state()
    if args.json:
        _print_json(state.summary())
    else:
        if state.ok:
            print(f"Verified active release {state.version} at {state.directory}")
        else:
            print(f"Active release is not usable: {state.message}")
            for error in state.errors:
                print(f"  - {error}", file=sys.stderr)
    return 0 if state.ok else 1


def _cmd_install_apk(args: argparse.Namespace) -> int:
    manager = _manager_from_args(args)
    state = manager.load_cached_state()
    expected_version = args.version
    signing_mode = args.signing_mode
    apk: Path | None = Path(args.apk).expanduser().resolve() if args.apk else None
    if apk is None:
        if state.ok and state.apk and state.manifest is not None:
            apk = state.apk
            expected_version = expected_version or state.manifest.components["android_editor"].version
            signing_mode = signing_mode or state.manifest.signing_mode
        else:
            try:
                apk = manager.resolve_component_path("android_editor", root=args.root, allow_dev=not args.no_dev)
            except ReleaseError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1
            if expected_version is None and manager.root is not None:
                manifest = manager.root / "android-editor" / "src" / "main" / "AndroidManifest.xml"
                try:
                    match = re.search(
                        r'android:versionName="([0-9]+\.[0-9]+\.[0-9]+)"',
                        manifest.read_text(encoding="utf-8"),
                    )
                    if match:
                        expected_version = match.group(1)
                except OSError:
                    pass
            if expected_version is None:
                expected_version = manager.dev_project_version() or manager.app_version
            if not signing_mode:
                signing_mode = manager.apk_signing_mode(apk)
    else:
        if expected_version is None:
            expected_version = state.manifest.components["android_editor"].version if state.ok and state.manifest else manager.app_version
        if not signing_mode:
            signing_mode = manager.apk_signing_mode(apk)
    try:
        result = manager.install_apk(
            apk,
            expected_version,
            signing_mode,
            package=args.package,
            launch=not args.no_launch,
        )
    except SignatureConflictError as exc:
        if args.json:
            _print_json({"status": "signature_conflict", "message": str(exc), "apk": str(apk)})
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except DeviceUnavailableError as exc:
        payload = {"status": "deferred", "message": str(exc), "apk": str(apk)}
        if args.json:
            _print_json(payload)
        else:
            print(payload["message"])
        return 0 if args.defer else 3
    except ReleaseError as exc:
        if args.json:
            _print_json({"status": "failed", "message": str(exc), "code": exc.code, "apk": str(apk)})
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _print_json(result)
    else:
        print(result.get("message", result.get("status", "")))
        if result.get("warning"):
            print("WARNING: " + result["warning"])
    return 0


def _cmd_layout_envelope(args: argparse.Namespace) -> int:
    build_layout_envelope(args.profile, args.output)
    return 0


def _cmd_probe_channel(args: argparse.Namespace) -> int:
    probe_channel(args.host, int(args.port), args.token, timeout=args.timeout)
    return 0


def _cmd_migrate_layout(args: argparse.Namespace) -> int:
    migrate_layout(args.profile, args.layout, args.token)
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=os.environ.get("WAYTOUCH_DEV_ROOT"), help="WayTouch project root for development fallbacks")
    common.add_argument("--data-home", help="Override $XDG_DATA_HOME")
    common.add_argument("--config-home", help="Override $XDG_CONFIG_HOME")
    common.add_argument("--offline", action="store_true", help="Never contact GitHub")
    common.add_argument("--no-dev", action="store_true", help="Do not fall back to local dev builds")

    parser = argparse.ArgumentParser(prog="waytouch-release-manager", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", parents=[common], help="Show active runtime status")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=_cmd_status)

    update = sub.add_parser("update", parents=[common], help="Check GitHub and activate the latest stable release")
    update.add_argument("--version", help="Install a specific stable X.Y.Z release")
    update.add_argument("--no-android", action="store_true", help="Skip APK installation")
    update.add_argument("--no-launch", action="store_true", help="Do not launch the editor activity after install")
    update.add_argument("--force", action="store_true", help="Ignore the auto_check setting")
    update.add_argument("--json", action="store_true")
    update.set_defaults(func=_cmd_update)

    rollback = sub.add_parser("rollback", parents=[common], help="Re-activate the previous verified release")
    rollback.add_argument("--json", action="store_true")
    rollback.set_defaults(func=_cmd_rollback)

    for name, component in (
        ("resolve-host", "host"),
        ("resolve-dex", "android_server"),
        ("resolve-apk", "android_editor"),
    ):
        command = sub.add_parser(name, parents=[common], help=f"Print path to the {component} component")
        command.add_argument("--ensure", action="store_true", help="Download the release if no runtime is active")
        command.set_defaults(func=lambda a, _component=component: _cmd_resolve(a, _component))

    verify = sub.add_parser("verify-runtime", parents=[common], help="Verify the active release integrity")
    verify.add_argument("--json", action="store_true")
    verify.set_defaults(func=_cmd_verify_runtime)

    install = sub.add_parser("install-apk", parents=[common], help="Install or update the Android editor APK on ADB")
    install.add_argument("--apk", help="Explicit APK path (defaults to active release or dev build)")
    install.add_argument("--version", help="Expected versionName")
    install.add_argument("--signing-mode", choices=("release", "debug"), help="Declared signing mode")
    install.add_argument("--package", default=PACKAGE_NAME)
    install.add_argument("--no-launch", action="store_true")
    install.add_argument("--if-needed", action="store_true", help="Only install when the installed APK differs (default)")
    install.add_argument("--defer", action="store_true", help="Exit 0 when no ADB device is connected")
    install.add_argument("--json", action="store_true")
    install.set_defaults(func=_cmd_install_apk)

    envelope = sub.add_parser("layout-envelope", help=argparse.SUPPRESS)
    envelope.add_argument("profile")
    envelope.add_argument("output")
    envelope.set_defaults(func=_cmd_layout_envelope)

    probe = sub.add_parser("probe-channel", help=argparse.SUPPRESS)
    probe.add_argument("host")
    probe.add_argument("port")
    probe.add_argument("token")
    probe.add_argument("--timeout", type=float, default=0.5)
    probe.set_defaults(func=_cmd_probe_channel)

    migrate = sub.add_parser("migrate-layout", help=argparse.SUPPRESS)
    migrate.add_argument("profile")
    migrate.add_argument("layout")
    migrate.add_argument("token")
    migrate.set_defaults(func=_cmd_migrate_layout)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ReleaseError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except SystemExit as exc:
        if isinstance(exc.code, int):
            return exc.code
        if exc.code:
            print(str(exc.code), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

