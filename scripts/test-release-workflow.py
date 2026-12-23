#!/usr/bin/env python3
"""Regression checks for the GitHub Release workflow and release tooling.

Static consistency checks (no publishing, no GitHub API) plus an end-to-end
release-manifest generation test using fixture artifacts and mocked binary
validators. Also verifies the AppImage is a lightweight bootstrapper.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "gui"))
sys.path.insert(0, str(ROOT / "scripts"))

import release_manager as rm  # noqa: E402
import version_sync  # noqa: E402


def load_script(name: str):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_").replace(".py", ""), path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


generate_manifest = load_script("generate-release-manifest.py")


def make_apk() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("AndroidManifest.xml", "manifest")
        archive.writestr("classes.dex", b"dex\n035\x00")
    return buffer.getvalue()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ReleaseWorkflowConsistencyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        cls.ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        cls.release_sh = (ROOT / "scripts/release.sh").read_text(encoding="utf-8")
        cls.appimage = (ROOT / "scripts/build-appimage.sh").read_text(encoding="utf-8")
        cls.apprun = (ROOT / "AppImage/AppRun").read_text(encoding="utf-8")
        cls.build_sh = (ROOT / "scripts/build.sh").read_text(encoding="utf-8")

    def test_only_one_release_workflow_exists(self) -> None:
        workflows = sorted(path.name for path in (ROOT / ".github/workflows").glob("*.yml"))
        self.assertIn("release.yml", workflows)
        release_like = [
            name for name in workflows
            if "release" in name.lower() or "publish" in name.lower()
        ]
        self.assertEqual(release_like, ["release.yml"])

    def test_release_workflow_triggers(self) -> None:
        self.assertRegex(self.workflow, r"push:\s*\n\s*tags:\s*\n\s*- 'v\*'")
        self.assertIn("workflow_dispatch:", self.workflow)
        self.assertRegex(self.workflow, r"workflow_dispatch:\s*\n\s*inputs:\s*\n\s*tag:")
        self.assertIn("required: true", self.workflow)
        self.assertIn("ref: ${{ github.event_name == 'workflow_dispatch' && inputs.tag || github.ref }}", self.workflow)
        self.assertIn("^v[0-9]+\\.[0-9]+\\.[0-9]+$", self.workflow)
        self.assertIn("workflow_dispatch requires an existing stable version tag", self.workflow)

    def test_release_workflow_permissions_concurrency_and_tokens(self) -> None:
        self.assertIn("permissions:\n  contents: write", self.workflow)
        self.assertIn("concurrency:", self.workflow)
        self.assertIn("cancel-in-progress: false", self.workflow)
        self.assertNotIn("CANCEL", self.workflow)
        self.assertIn("GH_TOKEN: ${{ github.token }}", self.workflow)
        self.assertNotIn("secrets.GITHUB_TOKEN", self.workflow)
        self.assertNotRegex(self.workflow, r"ghp_[A-Za-z0-9]{20,}")
        self.assertNotIn("WAYTOUCH_RELEASE_", self.ci)
        self.assertNotIn("secrets.", self.ci)

    def test_release_workflow_uses_pinned_tools_and_make_targets(self) -> None:
        self.assertIn("java-version: '21'", self.workflow)
        self.assertIn("source scripts/build-versions.sh", self.workflow)
        self.assertIn('rustup toolchain install "$WAYTOUCH_RUST_VERSION"', self.workflow)
        self.assertIn('platforms;android-$WAYTOUCH_ANDROID_PLATFORM', self.workflow)
        self.assertIn('build-tools;$WAYTOUCH_BUILD_TOOLS', self.workflow)
        for target in ("make setup", "make doctor", "make build", "make appimage"):
            self.assertIn(target, self.workflow)

    def test_steps_run_in_safe_order_before_publish(self) -> None:
        ordered = [
            "Validate stable release tag",
            "make setup",
            "make doctor",
            "make build",
            "Sign Android editor",
            "make appimage",
            "check-version-sync.py",
            "generate-release-manifest.py",
            "sha256sum --check SHA256SUMS",
            "Upload release bundle",
            "Publish GitHub Release",
        ]
        positions = [self.workflow.index(item) for item in ordered]
        self.assertEqual(positions, sorted(positions))
        # Publish is the final step and refuses missing assets.
        self.assertIn("Refusing to publish missing/empty asset", self.workflow)

    def test_release_workflow_publishes_all_required_assets(self) -> None:
        for asset in (
            "dist/WayTouch-x86_64.AppImage",
            "dist/waytouch-host-linux-x86_64",
            "dist/waytouch-server.dex",
            '"dist/$ANDROID_ASSET_NAME"',
            "dist/release-manifest.json",
            "dist/SHA256SUMS",
            "dist/RELEASE-NOTES.md",
        ):
            self.assertIn(asset, self.workflow)
        self.assertIn("gh release create", self.workflow)
        self.assertIn("--verify-tag", self.workflow)
        self.assertIn("gh release upload", self.workflow)
        self.assertIn("--clobber", self.workflow)
        # --clobber is only allowed on the existing-release retry branch.
        upload_pos = self.workflow.index("gh release upload")
        create_pos = self.workflow.index("gh release create")
        self.assertLess(upload_pos, create_pos)
        self.assertIn('if gh release view "$tag" >/dev/null 2>&1; then', self.workflow)

    def test_release_command_supports_required_forms_and_lock_sync(self) -> None:
        for form in ("patch|minor|major)", "--version)", "scripts/check-version-sync.py", "--tag \"$TAG\""):
            self.assertIn(form, self.release_sh)
        for filename in (
            "android-editor/src/main/AndroidManifest.xml",
            "rust-host/Cargo.toml",
            "rust-host/Cargo.lock",
        ):
            self.assertIn(filename, self.release_sh)
        self.assertIn("git push --atomic", self.release_sh)
        self.assertIn("git tag -a", self.release_sh)

    def test_appimage_is_lightweight_bootstrapper(self) -> None:
        self.assertNotIn('install -m 0755 "$HOST"', self.appimage)
        self.assertNotIn('install -m 0644 "$DEX"', self.appimage)
        self.assertNotIn('install -m 0644 "$APK"', self.appimage)
        self.assertIn("WayTouch-x86_64.AppImage", self.appimage)
        self.assertIn("gui/release_manager.py", self.appimage)
        self.assertIn("WAYTOUCH_NO_UPDATE=1", self.appimage)
        self.assertIn("WAYTOUCH_BUNDLED_PYTHON", self.apprun)
        self.assertIn("WAYTOUCH_NO_UPDATE=1", self.apprun)
        # AppRun must never write into APPDIR.
        self.assertNotRegex(self.apprun, r"(cp|install|mv|rm|tee).*\$APPDIR|>\s*\$APPDIR")

    def test_scripts_use_central_runtime_resolver(self) -> None:
        start_server = (ROOT / "scripts/start-server.sh").read_text(encoding="utf-8")
        self.assertIn("resolve-dex --ensure", start_server)
        self.assertNotIn('DEX="$ROOT/android-server/build/dex/classes.dex"', start_server)
        self.assertIn("probe-channel", start_server)
        self.assertIn("migrate-layout", start_server)
        self.assertIn('install-android-editor.sh" --if-needed', start_server)
        self.assertIn("WTCH_RUNTIME version=", start_server)
        install_script = (ROOT / "scripts/install-android-editor.sh").read_text(encoding="utf-8")
        self.assertIn("waytouch-python", install_script)
        self.assertIn("install-apk", install_script)

    def test_build_runs_version_sync_and_new_tests(self) -> None:
        for command in (
            "scripts/check-version-sync.py",
            "gui/test_release_manager.py",
            "scripts/test-release-workflow.py",
            "--locked",
        ):
            self.assertIn(command, self.build_sh)
        self.assertIn("cargo test --locked", self.build_sh)
        self.assertIn("cargo clippy --locked", self.build_sh)
        self.assertIn("cargo build --locked --release", self.build_sh)
        doctor = (ROOT / "scripts/doctor.sh").read_text(encoding="utf-8")
        self.assertIn("Cargo.toml", doctor)
        self.assertIn("AndroidManifest.xml", doctor)

    def test_workflow_yaml_is_syntactically_valid_when_pyyaml_is_available(self) -> None:
        try:
            import yaml  # type: ignore
        except ImportError:
            self.skipTest("PyYAML is not installed")
        parsed = yaml.safe_load(self.workflow)
        self.assertIsInstance(parsed, dict)
        self.assertIn("jobs", parsed)
        self.assertIn("build", parsed["jobs"])
        self.assertIn("workflow_dispatch", parsed.get("on", parsed.get(True, {})))


class ReleaseScriptBumpTest(unittest.TestCase):
    """Run the real release.sh against a throwaway repository and fake gh."""

    VERSION_FILES = (
        "android-editor/src/main/AndroidManifest.xml",
        "rust-host/Cargo.toml",
        "rust-host/Cargo.lock",
        "gui/release_manager.py",
    )

    def test_patch_minor_and_major_keep_every_version_in_sync(self) -> None:
        current = version_sync.read_cargo_toml_version(ROOT)
        major, minor, patch = map(int, current.split("."))
        expected = {
            "patch": f"{major}.{minor}.{patch + 1}",
            "minor": f"{major}.{minor + 1}.0",
            "major": f"{major + 1}.0.0",
        }
        for bump, version in expected.items():
            with self.subTest(bump=bump), tempfile.TemporaryDirectory() as tmp:
                repo, remote, tools = Path(tmp) / "repo", Path(tmp) / "remote.git", Path(tmp) / "bin"
                for name in (
                    *self.VERSION_FILES,
                    ".github/workflows/release.yml",
                    "scripts/release.sh",
                    "scripts/version_sync.py",
                    "scripts/check-version-sync.py",
                ):
                    (repo / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(ROOT / name, repo / name)
                (repo / ".gitignore").write_text("__pycache__/\n")
                tools.mkdir()
                gh = tools / "gh"
                gh.write_text('#!/bin/sh\n[ "$1" = repo ] && echo IcyPerson/WayTouch\nexit 0\n')
                gh.chmod(0o755)
                env = {k: v for k, v in os.environ.items() if not k.startswith(("WAYTOUCH_", "GIT_"))}
                env.update(
                    PATH=f"{tools}{os.pathsep}{env['PATH']}",
                    GIT_CONFIG_GLOBAL=os.devnull,
                    GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                    GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com",
                )

                def run(*command: str) -> subprocess.CompletedProcess[str]:
                    result = subprocess.run(command, cwd=repo, env=env, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    return result

                run("git", "init", "-q", "--bare", str(remote))
                run("git", "init", "-q")
                run("git", "checkout", "-q", "-b", "main")
                run("git", "add", "-A")
                run("git", "commit", "-qm", "base")
                run("git", "remote", "add", "origin", str(remote))
                run("git", "push", "-q", "origin", "main")
                run("bash", "scripts/release.sh", bump, "--skip-build", "--no-wait")
                self.assertEqual(version_sync.read_release_manager_version(repo), version)
                ok, errors, _ = version_sync.validate_versions(repo, tag=f"v{version}")
                self.assertTrue(ok, errors)
                self.assertEqual(run("git", "status", "--porcelain").stdout, "")


class ReleaseManifestGenerationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="waytouch-manifest-test-")
        self.root = Path(self._tmp.name) / "repo"
        self.dist = self.root / "dist"
        (self.root / "rust-host").mkdir(parents=True)
        (self.root / "android-editor/src/main").mkdir(parents=True)
        (self.root / "gui").mkdir(parents=True)
        self.dist.mkdir()
        version = version_sync.read_cargo_toml_version(ROOT)
        self.version = version
        (self.root / "rust-host/Cargo.toml").write_text(
            f'[package]\nname = "waytouch-host"\nversion = "{version}"\n', encoding="utf-8"
        )
        (self.root / "rust-host/Cargo.lock").write_text(
            f'version = 4\n\n[[package]]\nname = "waytouch-host"\nversion = "{version}"\ndependencies = []\n',
            encoding="utf-8",
        )
        (self.root / "android-editor/src/main/AndroidManifest.xml").write_text(
            f'<manifest package="com.waytouch.editor" android:versionCode="7" android:versionName="{version}"/>',
            encoding="utf-8",
        )
        (self.root / "gui/release_manager.py").write_text(
            f'__version__ = "{version}"\n', encoding="utf-8"
        )
        (self.dist / rm.APPIMAGE_ASSET).write_bytes(b"\x7fELF appimage fixture")
        (self.dist / rm.HOST_ASSET).write_text(f"#!/bin/sh\necho waytouch-host {version}\n")
        (self.dist / rm.DEX_ASSET).write_bytes(b"dex\n035\x00" + b"\x00" * 32)
        (self.dist / rm.APK_RELEASE_ASSET).write_bytes(make_apk())
        (self.dist / rm.APK_DEBUG_ASSET).write_bytes(make_apk())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_generator(self, argv: list[str]):
        with mock.patch.object(rm, "inspect_elf_architecture", return_value="x86_64"), mock.patch.object(
            version_sync, "read_host_binary_version", return_value=self.version
        ), mock.patch.object(
            version_sync, "read_apk_badging", return_value=(rm.PACKAGE_NAME, self.version, 7)
        ):
            return generate_manifest.main(argv)

    def test_generates_manifest_and_checksums_with_real_hashes(self) -> None:
        code = self.run_generator(
            [
                "--root", str(self.root),
                "--assets-dir", str(self.dist),
                "--tag", f"v{self.version}",
                "--commit", "c" * 40,
                "--android-asset", rm.APK_RELEASE_ASSET,
                "--signing-mode", "release",
            ]
        )
        self.assertEqual(code, 0)
        manifest = json.loads((self.dist / rm.MANIFEST_ASSET).read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], self.version)
        self.assertEqual(manifest["tag"], f"v{self.version}")
        self.assertEqual(manifest["components"]["android_editor"]["signing_mode"], "release")
        self.assertEqual(manifest["compatibility"]["minimum_appimage_version"], rm.MINIMUM_APPIMAGE_VERSION)
        for key, asset in (
            ("host", rm.HOST_ASSET),
            ("android_server", rm.DEX_ASSET),
            ("android_editor", rm.APK_RELEASE_ASSET),
        ):
            self.assertEqual(
                manifest["components"][key]["sha256"], sha((self.dist / asset).read_bytes())
            )
        sums = rm.parse_sha256sums((self.dist / rm.CHECKSUMS_ASSET).read_text(encoding="utf-8"))
        for name in (
            rm.APPIMAGE_ASSET,
            rm.HOST_ASSET,
            rm.DEX_ASSET,
            rm.APK_RELEASE_ASSET,
            rm.MANIFEST_ASSET,
        ):
            self.assertIn(name, sums)
            self.assertEqual(sums[name], sha((self.dist / name).read_bytes()))
        rm.Manifest.from_dict(manifest, expected_tag=f"v{self.version}", expected_version=self.version)

    def test_debug_signing_mode_rejects_release_asset_name(self) -> None:
        with self.assertRaises(SystemExit) as context:
            self.run_generator(
                [
                    "--root", str(self.root),
                    "--assets-dir", str(self.dist),
                    "--tag", f"v{self.version}",
                    "--commit", "d" * 40,
                    "--android-asset", rm.APK_RELEASE_ASSET,
                    "--signing-mode", "debug",
                ]
            )
        self.assertIn("does not match declared signing mode", str(context.exception))

    def test_debug_signing_mode_success(self) -> None:
        code = self.run_generator(
            [
                "--root", str(self.root),
                "--assets-dir", str(self.dist),
                "--tag", f"v{self.version}",
                "--commit", "d" * 40,
                "--android-asset", rm.APK_DEBUG_ASSET,
                "--signing-mode", "debug",
            ]
        )
        self.assertEqual(code, 0)
        manifest = json.loads((self.dist / rm.MANIFEST_ASSET).read_text(encoding="utf-8"))
        self.assertEqual(manifest["components"]["android_editor"]["signing_mode"], "debug")
        self.assertEqual(manifest["components"]["android_editor"]["asset"], rm.APK_DEBUG_ASSET)

    def test_generator_rejects_version_drift(self) -> None:
        with self.assertRaises(SystemExit) as context:
            self.run_generator(
                [
                    "--root", str(self.root),
                    "--assets-dir", str(self.dist),
                    "--tag", "v9.9.9",
                    "--commit", "e" * 40,
                ]
            )
        self.assertIn("version synchronization failed", str(context.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
