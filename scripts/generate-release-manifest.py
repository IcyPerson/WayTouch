#!/usr/bin/env python3
"""Generate release-manifest.json and SHA256SUMS for a WayTouch release.

Reads the built assets from --assets-dir (default: dist), validates the single
product version across Cargo.toml, Cargo.lock, AndroidManifest.xml,
release_manager.py, the optional release tag and the host ``--version`` output,
then writes:

    release-manifest.json   machine-readable release metadata
    SHA256SUMS              manifest + every downloadable component artifact

Never invents hashes: every digest is computed from the actual files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT_DEFAULT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DEFAULT / "gui"))
sys.path.insert(0, str(ROOT_DEFAULT / "scripts"))

import release_manager as rm  # noqa: E402
import version_sync  # noqa: E402


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fail(message: str) -> "None":
    raise SystemExit(f"ERROR: {message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT_DEFAULT))
    parser.add_argument("--assets-dir", default=None, help="Directory with built release assets (default: <root>/dist)")
    parser.add_argument("--tag", default=os.environ.get("GITHUB_REF_NAME", ""), help="Release tag vX.Y.Z")
    parser.add_argument("--commit", default=os.environ.get("GITHUB_SHA", ""), help="Commit SHA for the manifest")
    parser.add_argument("--signing-mode", choices=("release", "debug"), help="Android editor signing mode (inferred from filename if omitted)")
    parser.add_argument("--android-asset", choices=rm.APK_ASSETS, help="APK asset file name")
    parser.add_argument("--profile-schema", type=int, default=2)
    parser.add_argument("--minimum-appimage-version", help="Defaults to the product version")
    parser.add_argument("--skip-apk-inspection", action="store_true", help="Do not require aapt for APK version verification")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    assets_dir = Path(args.assets_dir).resolve() if args.assets_dir else root / "dist"
    if not assets_dir.is_dir():
        fail(f"assets directory does not exist: {assets_dir}")

    tag = args.tag or ""
    if not tag:
        # Local/default generation: derive the tag from the product version.
        ok, errors, report = version_sync.validate_versions(root)
        if not ok:
            fail("; ".join(errors))
        tag = f"v{report.product_version}"
    ok, errors, report = version_sync.validate_versions(root, tag=tag)
    if not ok:
        fail("version synchronization failed:\n  - " + "\n  - ".join(errors))
    version = report.product_version

    appimage = assets_dir / rm.APPIMAGE_ASSET
    host = assets_dir / rm.HOST_ASSET
    dex = assets_dir / rm.DEX_ASSET
    for path in (appimage, host, dex):
        if not path.is_file() or path.stat().st_size == 0:
            fail(f"required release asset is missing or empty: {path}")

    if args.android_asset:
        apk_name = args.android_asset
    elif (assets_dir / rm.APK_RELEASE_ASSET).is_file():
        apk_name = rm.APK_RELEASE_ASSET
    elif (assets_dir / rm.APK_DEBUG_ASSET).is_file():
        apk_name = rm.APK_DEBUG_ASSET
    else:
        fail(
            f"no Android editor APK found in {assets_dir} "
            f"(expected {rm.APK_RELEASE_ASSET} or {rm.APK_DEBUG_ASSET})"
        )
    apk = assets_dir / apk_name
    if not apk.is_file() or apk.stat().st_size == 0:
        fail(f"Android editor APK is missing or empty: {apk}")

    inferred_mode = "debug" if apk_name == rm.APK_DEBUG_ASSET else "release"
    signing_mode = args.signing_mode or inferred_mode
    if signing_mode != inferred_mode:
        fail(
            f"APK asset {apk_name} does not match declared signing mode {signing_mode!r} "
            f"(debug-signed APKs must be named {rm.APK_DEBUG_ASSET})"
        )

    commit = args.commit.strip()
    if not commit:
        try:
            import subprocess

            commit = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                stdout=subprocess.PIPE,
                text=True,
                check=True,
            ).stdout.strip()
        except Exception as exc:
            fail(f"cannot determine commit SHA (pass --commit or set GITHUB_SHA): {exc}")
    if not rm.COMMIT_RE.match(commit):
        fail(f"commit SHA is not hexadecimal: {commit!r}")

    host_version = version_sync.read_host_binary_version(host)
    if host_version != version:
        fail(f"host --version reports {host_version!r}, expected {version!r}")
    if rm.inspect_elf_architecture(host) != rm.ARCHITECTURE:
        fail(f"host binary is not Linux {rm.ARCHITECTURE}")
    rm.validate_dex(dex)
    rm.validate_apk(apk)
    if os.environ.get("WAYTOUCH_SKIP_SIGNING_CHECK") != "1":
        detected_mode = rm.ReleaseManager(root=root).apk_signing_mode(apk, "")
        if detected_mode in ("release", "debug") and detected_mode != signing_mode:
            fail(
                f"APK certificate indicates {detected_mode}-signed but the manifest declares "
                f"signing_mode={signing_mode!r}; refusing to mislabel the artifact"
            )
    if not args.skip_apk_inspection:
        try:
            package, apk_version, apk_code = version_sync.read_apk_badging(apk, root)
        except ValueError as exc:
            if "aapt is not available" in str(exc) and os.environ.get("WAYTOUCH_ALLOW_NO_AAPT") == "1":
                print(f"WARNING: {exc}; skipping APK badging verification", file=sys.stderr)
            else:
                fail(str(exc))
        else:
            if package != rm.PACKAGE_NAME:
                fail(f"APK package {package!r} != {rm.PACKAGE_NAME!r}")
            if apk_version != version:
                fail(f"APK versionName {apk_version!r} != product version {version!r}")
            if report.android_version_code and apk_code != report.android_version_code:
                fail(f"APK versionCode {apk_code} != AndroidManifest.xml {report.android_version_code}")

    minimum = args.minimum_appimage_version or rm.MINIMUM_APPIMAGE_VERSION
    rm.semver_tuple(minimum)

    manifest = {
        "schema_version": rm.MANIFEST_SCHEMA_VERSION,
        "product": rm.PRODUCT,
        "version": version,
        "tag": f"v{version}",
        "commit": commit,
        "architecture": rm.ARCHITECTURE,
        "platform": rm.PLATFORM,
        "components": {
            "host": {
                "version": version,
                "asset": rm.HOST_ASSET,
                "sha256": sha256_file(host),
            },
            "android_server": {
                "version": version,
                "asset": rm.DEX_ASSET,
                "sha256": sha256_file(dex),
            },
            "android_editor": {
                "version": version,
                "asset": apk_name,
                "sha256": sha256_file(apk),
                "package": rm.PACKAGE_NAME,
                "signing_mode": signing_mode,
            },
        },
        "compatibility": {
            "profile_schema": args.profile_schema,
            "protocol": "WTCH-v2",
            "mouse_protocol": "WTM3",
            "minimum_appimage_version": minimum,
        },
    }
    # Validate with the same parser the runtime uses before publishing anything.
    try:
        rm.Manifest.from_dict(manifest, expected_tag=tag, expected_version=version)
    except rm.ReleaseError as exc:
        fail(f"generated manifest failed runtime validation: {exc}")

    manifest_path = assets_dir / rm.MANIFEST_ASSET
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    manifest_path.write_bytes(manifest_bytes)

    checksum_targets = [
        (rm.APPIMAGE_ASSET, appimage),
        (rm.HOST_ASSET, host),
        (rm.DEX_ASSET, dex),
        (apk_name, apk),
        (rm.MANIFEST_ASSET, manifest_path),
    ]
    lines = []
    for name, path in checksum_targets:
        lines.append(f"{sha256_file(path)}  {name}")
    checksums_path = assets_dir / rm.CHECKSUMS_ASSET
    checksums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Final self-check against the runtime parser.
    parsed = rm.parse_sha256sums(checksums_path.read_text(encoding="utf-8"))
    loaded = rm.Manifest.from_dict(json.loads(manifest_path.read_text(encoding="utf-8")), expected_tag=tag, expected_version=version)
    rm.validate_release_manifest_against_checksums(loaded, manifest_path.read_bytes(), parsed)

    print(f"Generated {manifest_path}")
    print(f"Generated {checksums_path}")
    for line in lines:
        print("  " + line)
    print(
        f"WayTouch {version} manifest OK: signing_mode={signing_mode} apk={apk_name} "
        f"minimum_appimage_version={minimum} commit={commit[:12]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
