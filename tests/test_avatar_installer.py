# -*- coding: utf-8 -*-
"""Unit tests for the generic non-destructive avatar pack installer, CLI, and CI workflow."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from shinobu_core.server import cli as cli_mod
from shinobu_core.ui import avatar_installer as installer
from shinobu_core.ui.avatar import (
    ACTIVE_POINTER_FILENAME,
    AVATARS_DIR_NAME,
    MANIFEST_FILENAME,
)
from shinobu_core.ui.avatar_installer import (
    DEFAULT_AVATAR_PACK_NAME,
    VALID_AVATAR_KEYS,
    apply_avatar_pack,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


class AvatarInstallerTest(unittest.TestCase):
    def test_backup_reserves_name_exclusively_and_flushes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "idle.svg"
            target.write_bytes(b"original")
            versions = root / "_versions"
            real_open = Path.open

            def competing_open(path, mode="r", *args, **kwargs):
                if mode == "xb" and path.name == "idle_v1.svg":
                    with real_open(path, "wb") as fh:
                        fh.write(b"reserved by another writer")
                    raise FileExistsError(path)
                return real_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", competing_open), patch.object(
                installer.os, "fsync", wraps=installer.os.fsync
            ) as sync:
                backup = installer._backup_file_non_destructive(target, versions, "idle")
            self.assertEqual(backup.name, "idle_v2.svg")
            self.assertEqual(backup.read_bytes(), b"original")
            self.assertEqual((versions / "idle_v1.svg").read_bytes(), b"reserved by another writer")
            sync.assert_called_once()

    def test_atomic_replace_failure_preserves_assets_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "source"
            src.mkdir()
            sprite = src / "idle.svg"
            sprite.write_bytes(b"original")
            home = root / "home"
            result = apply_avatar_pack(src, home=home)
            target = Path(result["pack_dir"]) / "idle.svg"
            sprite.write_bytes(b"replacement")
            with patch.object(installer.os, "replace", side_effect=OSError("replace failed")):
                with self.assertRaisesRegex(OSError, "replace failed"):
                    apply_avatar_pack(src, home=home, force=True)
                manifest = Path(result["manifest_path"])
                original = manifest.read_bytes()
                with self.assertRaisesRegex(OSError, "replace failed"):
                    installer._write_json_non_destructive(manifest, {}, home / "_versions", "manifest")
            self.assertEqual(target.read_bytes(), b"original")
            self.assertEqual(manifest.read_bytes(), original)
            self.assertEqual((home / "_versions" / "avatars_custom_idle_v1.svg").read_bytes(), b"original")
            self.assertEqual(sorted(p.name for p in target.parent.iterdir()), ["idle.svg", "manifest.json"])

    def test_source_file_and_assets_directory_cannot_escape(self) -> None:
        for directory_link in (False, True):
            with self.subTest(directory_link=directory_link), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src = root / "source"
                src.mkdir()
                outside = root / "outside"
                outside.mkdir()
                (outside / "idle.svg").write_bytes(b"outside")
                link = src / ("assets" if directory_link else "idle.svg")
                if directory_link:
                    link.mkdir()
                else:
                    link.write_bytes(b"placeholder")
                real_resolve = Path.resolve

                def escaped_resolve(path, *args, **kwargs):
                    if path == link:
                        return outside if directory_link else outside / "idle.svg"
                    return real_resolve(path, *args, **kwargs)

                with patch.object(Path, "resolve", escaped_resolve):
                    with self.assertRaisesRegex(ValueError, "escapes"):
                        apply_avatar_pack(src, home=root / "home")
                self.assertFalse((root / "home").exists())

    def test_destination_links_cannot_escape_before_any_write(self) -> None:
        for relative in ("avatars", "avatars/custom", "_versions", "avatars/custom/idle.svg",
                         "avatars/custom/manifest.json", "avatars/active.json"):
            with self.subTest(relative=relative), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src = root / "source"
                src.mkdir()
                (src / "idle.svg").write_bytes(b"new")
                outside = root / "outside"
                outside.mkdir()
                original = outside / "original"
                original.write_bytes(b"keep")
                link = root / "home" / relative
                link.parent.mkdir(parents=True, exist_ok=True)
                real_resolve = Path.resolve

                def escaped_resolve(path, *args, **kwargs):
                    return original if path == link else real_resolve(path, *args, **kwargs)

                with patch.object(Path, "resolve", escaped_resolve):
                    with self.assertRaisesRegex(ValueError, "escapes"):
                        apply_avatar_pack(src, home=root / "home", force=True)
                self.assertEqual(sorted(p.name for p in outside.iterdir()), ["original"])
                self.assertEqual(original.read_bytes(), b"keep")

    def test_scan_copy_manifest_and_active_pointer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            src = root / "source_pack"
            assets = src / "assets"
            assets.mkdir(parents=True)

            # Mix of extensions, casing, hyphens, assets/ subdir, and ignored files
            (src / "idle.svg").write_text("<svg>idle-svg</svg>", encoding="utf-8")
            (src / "idle.png").write_bytes(b"\x89PNG\r\n\x1a\nfake-png")
            (src / "Thinking-Happy.webp").write_bytes(b"RIFF....WEBP")
            (assets / "sleepy.gif").write_bytes(b"GIF89a")
            (src / "notes.txt").write_text("ignored text", encoding="utf-8")
            (src / "unknown_pose.png").write_bytes(b"\x89PNG\r\n\x1a\nunknown")
            (src / MANIFEST_FILENAME).write_text("{}", encoding="utf-8")

            result = apply_avatar_pack(src, name="my_pack", home=home)

            self.assertTrue(result["activated"])
            self.assertEqual(result["pack_name"], "my_pack")
            # .svg has higher priority than .png for the same key
            self.assertEqual(
                result["states"],
                {
                    "idle": "idle.svg",
                    "sleepy": "sleepy.gif",
                    "thinking_happy": "thinking_happy.webp",
                },
            )
            self.assertEqual(sorted(result["copied"]), ["idle.svg", "sleepy.gif", "thinking_happy.webp"])
            self.assertEqual(result["ignored_files"], ["notes.txt", "unknown_pose.png"])
            self.assertEqual(result["protected"], [])
            self.assertEqual(result["backed_up"], [])

            manifest_path = home / AVATARS_DIR_NAME / "my_pack" / MANIFEST_FILENAME
            active_path = home / AVATARS_DIR_NAME / ACTIVE_POINTER_FILENAME
            self.assertTrue(manifest_path.is_file())
            self.assertTrue(active_path.is_file())

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema_version"], 1)
            self.assertEqual(manifest["name"], "my_pack")
            self.assertEqual(manifest["states"], result["states"])
            for rel_path in manifest["states"].values():
                self.assertFalse(Path(rel_path).is_absolute())
                self.assertNotIn("..", rel_path)

            active = json.loads(active_path.read_text(encoding="utf-8"))
            self.assertEqual(active["active_pack"], "my_pack")
            self.assertEqual(active["manifest"], f"my_pack/{MANIFEST_FILENAME}")

    def test_non_destructive_protection_and_force_version_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            src = root / "src"
            src.mkdir()

            idle_src = src / "idle.svg"
            idle_src.write_text("<svg>v1</svg>", encoding="utf-8")
            first = apply_avatar_pack(src, home=home)
            self.assertEqual(first["pack_name"], DEFAULT_AVATAR_PACK_NAME)
            self.assertEqual(first["copied"], ["idle.svg"])

            # Idempotent re-run produces no backups and marks unchanged
            second = apply_avatar_pack(src, home=home)
            self.assertEqual(second["unchanged"], ["idle.svg"])
            self.assertEqual(second["copied"], [])
            self.assertEqual(second["backed_up"], [])

            # Modified source without force preserves target
            idle_src.write_text("<svg>v2</svg>", encoding="utf-8")
            third = apply_avatar_pack(src, home=home, force=False)
            self.assertEqual(third["protected"], ["idle.svg"])
            self.assertEqual(third["copied"], [])
            target_idle = home / AVATARS_DIR_NAME / DEFAULT_AVATAR_PACK_NAME / "idle.svg"
            self.assertEqual(target_idle.read_text(encoding="utf-8"), "<svg>v1</svg>")

            # With force=True, backs up v1 under <home>/_versions/ before replacing
            fourth = apply_avatar_pack(src, home=home, force=True)
            self.assertEqual(fourth["copied"], ["idle.svg"])
            self.assertEqual(target_idle.read_text(encoding="utf-8"), "<svg>v2</svg>")
            backup_v1 = home / "_versions" / "avatars_custom_idle_v1.svg"
            self.assertTrue(backup_v1.is_file())
            self.assertEqual(backup_v1.read_text(encoding="utf-8"), "<svg>v1</svg>")

            # Updating manifest & active pointer also backs up prior JSON files
            (src / "speaking.svg").write_text("<svg>speak</svg>", encoding="utf-8")
            fifth = apply_avatar_pack(src, home=home)
            self.assertIn("speaking.svg", fifth["copied"])
            self.assertTrue((home / "_versions" / "avatars_custom_manifest_v1.json").is_file())

            other = apply_avatar_pack(src, name="alt", home=home)
            self.assertTrue(other["activated"])
            self.assertTrue((home / "_versions" / "avatars_active_v1.json").is_file())

    def test_in_place_scan_and_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            pack_dir = home / AVATARS_DIR_NAME / "local_pack"
            pack_dir.mkdir(parents=True)
            (pack_dir / "idle.svg").write_text("<svg>local</svg>", encoding="utf-8")

            res = apply_avatar_pack(None, name="local_pack", home=home)
            self.assertTrue(res["activated"])
            self.assertEqual(res["states"], {"idle": "idle.svg"})
            self.assertEqual(res["unchanged"], ["idle.svg"])

            with self.assertRaises(ValueError):
                apply_avatar_pack(None, name="../escape", home=home)

            with self.assertRaises(FileNotFoundError):
                apply_avatar_pack(Path(tmp) / "missing_dir", home=home)

    def test_valid_avatar_keys_contract(self) -> None:
        self.assertIn("idle", VALID_AVATAR_KEYS)
        self.assertIn("speaking", VALID_AVATAR_KEYS)
        self.assertIn("thinking", VALID_AVATAR_KEYS)
        self.assertIn("sleepy", VALID_AVATAR_KEYS)
        self.assertIn("idle_happy", VALID_AVATAR_KEYS)

    def test_cli_avatar_subcommand_and_no_plugin_conflict(self) -> None:
        parser = cli_mod.build_parser(kernel=None)
        subparser_actions = [
            action for action in parser._actions if getattr(action, "choices", None) is not None
        ]
        self.assertTrue(subparser_actions)
        choices = subparser_actions[0].choices
        self.assertIn("avatar", choices)
        # Ensure built-in subcommand does not collide with external plugin command `avatar-apply`
        self.assertNotIn("avatar-apply", choices)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            src = root / "sprites"
            src.mkdir()
            (src / "idle.svg").write_text("<svg>cli</svg>", encoding="utf-8")

            args = parser.parse_args(["avatar", "--source", str(src), "--name", "cli_pack", "--json"])
            buf = io.StringIO()
            fake_kernel = SimpleNamespace(home=home)
            with contextlib.redirect_stdout(buf):
                rc = args.func(args, fake_kernel)
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["pack_name"], "cli_pack")
            self.assertTrue(payload["activated"])
            self.assertEqual(payload["states"], {"idle": "idle.svg"})

            # Human-readable output path
            args_text = parser.parse_args(["avatar", "--name", "cli_pack"])
            buf_text = io.StringIO()
            with contextlib.redirect_stdout(buf_text):
                rc_text = args_text.func(args_text, fake_kernel)
            self.assertEqual(rc_text, 0)
            self.assertIn("Avatar pack 'cli_pack'", buf_text.getvalue())

            # Missing source directory returns non-zero exit code cleanly
            args_err = parser.parse_args(["avatar", "--source", str(root / "nope"), "--json"])
            buf_err = io.StringIO()
            with contextlib.redirect_stdout(buf_err):
                rc_err = args_err.func(args_err, fake_kernel)
            self.assertEqual(rc_err, 1)
            err_payload = json.loads(buf_err.getvalue())
            self.assertFalse(err_payload["ok"])

    def test_docker_python_satisfies_package_minimum(self) -> None:
        import re
        import tomllib

        project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        minimum = re.search(r">=\s*(\d+)\.(\d+)", project["project"]["requires-python"])
        image = re.search(r"^FROM python:(\d+)\.(\d+)", (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8"), re.M)
        self.assertIsNotNone(minimum)
        self.assertIsNotNone(image)
        self.assertGreaterEqual(tuple(map(int, image.groups())), tuple(map(int, minimum.groups())))

    def test_github_actions_ci_workflow_present_and_valid(self) -> None:
        ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
        self.assertTrue(ci_path.is_file(), f"Missing CI workflow: {ci_path}")
        text = ci_path.read_text(encoding="utf-8")
        for expected in (
            "push:",
            "pull_request:",
            'branches: ["main"]',
            "ubuntu-latest",
            "windows-latest",
            "macos-latest",
            '"3.15"',
            "actions/checkout@v7",
            "actions/setup-python@v7",
            "pip install -e .",
            "SHINOBU_DISABLE_PLUGINS",
            "python -m unittest discover -s tests -v",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("requirements.txt", text)


if __name__ == "__main__":
    unittest.main()
