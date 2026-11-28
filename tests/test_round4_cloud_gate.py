# -*- coding: utf-8 -*-
"""Round 4 hardening tests for cloud approval, sandbox/edge-node path checks, and TTS CLI."""

from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from shinobu_core.cloud.approval import (
    ApprovalGate,
    CommandTier,
    _SHELL_WRITE_OR_CHAIN_RE,
    classify_command,
)
from shinobu_core.cloud.edge_node import _validate_argv_paths as edge_validate_argv_paths
from shinobu_core.cloud.sandbox import CloudSandboxTerminal, SandboxPathError
from shinobu_core.cloud.tts_gateway import (
    register_tts_gateway_arguments,
    run_tts_gateway_cli,
)


class TestApprovalSingleAmpersand(unittest.TestCase):
    def test_single_ampersand_is_not_l0(self) -> None:
        tier, _ = classify_command(["dir", "&", "calc.exe"])
        self.assertNotEqual(tier, CommandTier.L0_READONLY)
        self.assertEqual(tier, CommandTier.L1_APPROVAL)

    def test_cmd_caret_escaped_metachar_is_not_l0(self) -> None:
        for argv in (
            ["dir", "foo^&calc.exe"],
            ["dir", "foo^|findstr"],
            ["dir", "foo^>out.txt"],
            ["dir", "foo^<in.txt"],
        ):
            with self.subTest(argv=argv):
                tier, _ = classify_command(argv)
                self.assertEqual(tier, CommandTier.L1_APPROVAL)

    def test_caret_anchor_not_blocked_as_chaining_and_l0_allowed(self) -> None:
        self.assertIsNone(_SHELL_WRITE_OR_CHAIN_RE.search("^foo"))
        # `grep` itself is outside the L0 direct allowlist, so verify ^foo does not
        # trigger shell-chaining rejection and L0 commands with ^foo remain L0.
        _, grep_reason = classify_command(["grep", "^foo", "a.txt"])
        self.assertNotIn("chaining", grep_reason)
        for argv in (["git", "log", "--grep=^foo"], ["cat", "^foo"]):
            with self.subTest(argv=argv):
                tier, _ = classify_command(argv)
                self.assertEqual(tier, CommandTier.L0_READONLY)


class TestSandboxAndEdgeNodePathHardening(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self._tmp.name).resolve()
        (self.workspace / "a.txt").write_text("123 foo\n", encoding="utf-8")
        self.sandbox = CloudSandboxTerminal(self.workspace, ApprovalGate())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sandbox_allows_regex_backslash_and_colon_text(self) -> None:
        for argv in (
            ["grep", "-E", r"\d+", "a.txt"],
            ["findstr", r"\<x", "a.txt"],
            ["echo", "x: hello"],
            ["grep", "x: hello", "a.txt"],
            ["echo", "a:b:c"],
        ):
            with self.subTest(argv=argv):
                self.sandbox._validate_argv_paths(argv, self.workspace)

    def test_sandbox_still_rejects_drive_relative_and_windows_root_relative(self) -> None:
        with self.assertRaises(SandboxPathError):
            self.sandbox._validate_argv_paths(["grep", "foo", r"C:Windows\x"], self.workspace)

        if os.name == "nt":
            with self.assertRaises(SandboxPathError):
                self.sandbox._validate_argv_paths(
                    ["grep", "foo", r"\Windows\System32"], self.workspace
                )
            with self.assertRaises(SandboxPathError):
                self.sandbox._validate_argv_paths(
                    ["cat", r"\Windows\System32"], self.workspace
                )

    def test_edge_node_allows_regex_backslash_and_colon_text(self) -> None:
        roots = [self.workspace]
        for args in (
            ["-E", r"\d+", "a.txt"],
            [r"\<x", "a.txt"],
            ["x: hello"],
            ["a:b:c"],
        ):
            with self.subTest(args=args):
                err = edge_validate_argv_paths(args, self.workspace, roots)
                self.assertIsNone(err)

    def test_edge_node_still_rejects_root_relative_drive_relative_and_traversal(self) -> None:
        roots = [self.workspace]
        for bad_arg in (r"\Windows\System32", r"C:Windows\x", r"\a+\..\Windows"):
            with self.subTest(bad_arg=bad_arg):
                err = edge_validate_argv_paths([bad_arg], self.workspace, roots)
                self.assertIsNotNone(err)


class TestTTSGatewayCLIHardening(unittest.TestCase):
    def test_admin_token_option_and_env_default(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SHINOBU_TTS_ADMIN_TOKEN", None)
            parser = register_tts_gateway_arguments(argparse.ArgumentParser())
            dests = [a.dest for a in parser._actions]
            self.assertIn("admin_token", dests)
            args = parser.parse_args([])
            self.assertIsNone(args.admin_token)

        with patch.dict(os.environ, {"SHINOBU_TTS_ADMIN_TOKEN": "env-secret"}, clear=False):
            parser = register_tts_gateway_arguments(argparse.ArgumentParser())
            args = parser.parse_args([])
            self.assertEqual(args.admin_token, "env-secret")
            args_override = parser.parse_args(["--admin-token", "cli-secret"])
            self.assertEqual(args_override.admin_token, "cli-secret")

    def test_admin_token_passed_to_server(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            upstream = Path(tmp) / "upstream.json"
            parser = register_tts_gateway_arguments(argparse.ArgumentParser())
            args = parser.parse_args(
                ["--upstream-config", str(upstream), "--admin-token", "tok-123"]
            )
            fake_server = MagicMock()
            fake_server.upstream_path = upstream
            fake_server.server_address = ("127.0.0.1", 5050)
            fake_server.serve_forever.side_effect = KeyboardInterrupt()

            with patch(
                "shinobu_core.cloud.tts_gateway.EdgeTTSServer", return_value=fake_server
            ) as mock_cls:
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = run_tts_gateway_cli(args)

            self.assertEqual(rc, 0)
            mock_cls.assert_called_once()
            _, kwargs = mock_cls.call_args
            self.assertEqual(kwargs.get("admin_token"), "tok-123")

    def test_set_upstream_invalid_url_returns_2_text_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            upstream = Path(tmp) / "upstream.json"
            parser = register_tts_gateway_arguments(argparse.ArgumentParser())

            # Text mode -> stderr one line, exit code 2
            args_text = parser.parse_args(
                ["--upstream-config", str(upstream), "--set-upstream", "ftp://gpu.lan:9000"]
            )
            out_text, err_text = io.StringIO(), io.StringIO()
            with redirect_stdout(out_text), redirect_stderr(err_text):
                rc_text = run_tts_gateway_cli(args_text)
            self.assertEqual(rc_text, 2)
            self.assertIn("ftp://gpu.lan:9000", err_text.getvalue())

            # JSON mode -> {"ok": false, "error": ...}, exit code 2
            args_json = parser.parse_args(
                [
                    "--upstream-config",
                    str(upstream),
                    "--set-upstream",
                    "ftp://gpu.lan:9000",
                    "--json",
                ]
            )
            out_json, err_json = io.StringIO(), io.StringIO()
            with redirect_stdout(out_json), redirect_stderr(err_json):
                rc_json = run_tts_gateway_cli(args_json)
            self.assertEqual(rc_json, 2)
            payload = json.loads(out_json.getvalue().strip())
            self.assertFalse(payload["ok"])
            self.assertIn("ftp://gpu.lan:9000", payload["error"])


if __name__ == "__main__":
    unittest.main()
