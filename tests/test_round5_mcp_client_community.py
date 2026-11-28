# -*- coding: utf-8 -*-
"""Round 5 regression tests for MCP client and community bridge hardening."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

_PUBLIC_ROOT = Path(__file__).resolve().parents[1]
if str(_PUBLIC_ROOT) not in sys.path:
    sys.path.insert(0, str(_PUBLIC_ROOT))

from shinobu_core.mcp.client import (
    McpClientError,
    McpServerConfig,
    McpStdioClient,
    _resolve_command,
)
from shinobu_core.mcp.community import (
    _atomic_write_json,
    _resolve_agy_binary,
    _resolve_shinobu_command,
    register_shinobu_onto_agy,
)


def _make_fake_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("@echo off\r\n" if path.suffix.lower() in (".cmd", ".bat") else "#!/bin/sh\n", encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o755)
    return path


class TestCommunityBridgeHardening(unittest.TestCase):
    def test_register_shinobu_onto_agy_redacts_bearer_token_in_returned_command(self) -> None:
        secret = "tok-r5-top-secret-999"
        remote_url = "https://mcp.example.com/sse"
        fake_agy = str(Path(tempfile.gettempdir()) / "fake_agy_cli.exe")

        def _fake_which(cmd: str, path: str | None = None) -> str | None:
            return fake_agy if cmd == "agy" else None

        # 1. Executed mode: subprocess.run receives real token, returned dict redacts it.
        fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="ok", stderr="")
        with (
            mock.patch("shinobu_core.mcp.community.shutil.which", side_effect=_fake_which),
            mock.patch("shinobu_core.mcp.community.subprocess.run", return_value=fake_proc) as mock_run,
        ):
            res = register_shinobu_onto_agy(
                remote_url=remote_url,
                bearer_token=secret,
                dry_run=False,
            )
        self.assertTrue(res["ok"])
        self.assertIn("Authorization: Bearer ***", res["command"])
        self.assertNotIn(secret, " ".join(res["command"]))
        exec_cmd = mock_run.call_args[0][0]
        self.assertIn(f"Authorization: Bearer {secret}", exec_cmd)

        # 2. Dry-run mode also redacts returned command.
        with mock.patch("shinobu_core.mcp.community.shutil.which", side_effect=_fake_which):
            res_dry = register_shinobu_onto_agy(
                remote_url=remote_url,
                bearer_token=secret,
                dry_run=True,
            )
        self.assertTrue(res_dry["ok"])
        self.assertIn("Authorization: Bearer ***", res_dry["command"])
        self.assertNotIn(secret, " ".join(res_dry["command"]))

        # 3. Missing agy binary also redacts returned command.
        with mock.patch("shinobu_core.mcp.community.shutil.which", return_value=None):
            res_missing = register_shinobu_onto_agy(
                agy_bin="nonexistent_agy_r5",
                remote_url=remote_url,
                bearer_token=secret,
                dry_run=False,
            )
        self.assertFalse(res_missing["ok"])
        self.assertIn("Authorization: Bearer ***", res_missing["command"])
        self.assertNotIn(secret, " ".join(res_missing["command"]))

        # 4. Timeout error path also redacts returned command.
        with (
            mock.patch("shinobu_core.mcp.community.shutil.which", side_effect=_fake_which),
            mock.patch(
                "shinobu_core.mcp.community.subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd=[fake_agy], timeout=1.0),
            ),
        ):
            res_timeout = register_shinobu_onto_agy(
                remote_url=remote_url,
                bearer_token=secret,
                dry_run=False,
                timeout_sec=1.0,
            )
        self.assertFalse(res_timeout["ok"])
        self.assertIn("Authorization: Bearer ***", res_timeout["command"])
        self.assertNotIn(secret, " ".join(res_timeout["command"]))

    def test_atomic_write_json_concurrent_threads_and_error_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "mcp_servers.json"
            errors: list[Exception] = []

            def _worker(tid: int) -> None:
                for step in range(15):
                    try:
                        _atomic_write_json(target, {"thread": tid, "step": step})
                    except Exception as exc:
                        # On Windows os.replace can occasionally raise PermissionError under
                        # intense same-target contention; ensure temp files are never leaked
                        # and no PID-collision FileNotFoundError occurs.
                        if isinstance(exc, FileNotFoundError):
                            errors.append(exc)
                        elif not isinstance(exc, PermissionError):
                            errors.append(exc)

            threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            self.assertTrue(target.is_file())
            parsed = json.loads(target.read_text(encoding="utf-8"))
            self.assertIn("thread", parsed)
            leftovers = [p.name for p in Path(tmp).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

            # Error during os.replace cleans up unique temp file cleanly.
            with mock.patch("shinobu_core.mcp.community.os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    _atomic_write_json(target, {"fail": True})
            leftovers_after = [p.name for p in Path(tmp).iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers_after, [])


class TestCwdBinaryHijackPrevention(unittest.TestCase):
    def test_bare_commands_cannot_be_hijacked_by_cwd_files(self) -> None:
        ext = ".cmd" if os.name == "nt" else ""
        tool_name = "r5_decoy_bin_test"
        exe_filename = f"{tool_name}{ext}"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cwd_dir = tmp_path / "untrusted_cwd"
            path_dir = tmp_path / "trusted_path"
            empty_path_dir = tmp_path / "empty_path"
            cwd_dir.mkdir()
            path_dir.mkdir()
            empty_path_dir.mkdir()

            decoy_file = _make_fake_executable(cwd_dir / exe_filename)
            decoy_bare = _make_fake_executable(cwd_dir / tool_name)
            real_file = _make_fake_executable(path_dir / exe_filename)

            orig_cwd = os.getcwd()
            try:
                os.chdir(cwd_dir)

                # Case A: PATH has no binary -> CWD decoy MUST NOT be resolved.
                with (
                    mock.patch.dict(os.environ, {"PATH": str(empty_path_dir)}),
                    mock.patch("shinobu_core.mcp.community._augmented_agy_path", return_value=str(empty_path_dir)),
                ):
                    with self.assertRaises(McpClientError):
                        _resolve_command(tool_name)
                    with self.assertRaises(McpClientError):
                        _resolve_command(exe_filename)
                    self.assertIsNone(_resolve_agy_binary(tool_name))
                    self.assertIsNone(_resolve_agy_binary(exe_filename))
                    self.assertEqual(_resolve_shinobu_command(tool_name), [tool_name])
                    self.assertEqual(_resolve_shinobu_command(exe_filename), [exe_filename])

                # Case B: PATH has trusted binary -> resolves trusted PATH binary, NOT CWD decoy.
                with (
                    mock.patch.dict(os.environ, {"PATH": str(path_dir)}),
                    mock.patch("shinobu_core.mcp.community._augmented_agy_path", return_value=str(path_dir)),
                ):
                    resolved_client = _resolve_command(tool_name)
                    self.assertEqual(Path(resolved_client).resolve(), real_file.resolve())
                    self.assertNotEqual(Path(resolved_client).resolve(), decoy_file.resolve())

                    resolved_agy = _resolve_agy_binary(tool_name)
                    self.assertIsNotNone(resolved_agy)
                    self.assertEqual(Path(str(resolved_agy)).resolve(), real_file.resolve())

                    resolved_shinobu = _resolve_shinobu_command(tool_name)
                    self.assertEqual(len(resolved_shinobu), 1)
                    self.assertEqual(Path(resolved_shinobu[0]).resolve(), real_file.resolve())

                # Case C: Explicit relative/absolute paths ARE allowed.
                rel_explicit = f".{os.sep}{exe_filename}"
                self.assertEqual(Path(_resolve_command(rel_explicit)).resolve(), decoy_file.resolve())
                self.assertEqual(Path(str(_resolve_agy_binary(str(decoy_bare)))).resolve(), decoy_bare.resolve())
                self.assertEqual(
                    Path(_resolve_shinobu_command(rel_explicit)[0]).resolve(),
                    decoy_file.resolve(),
                )
            finally:
                os.chdir(orig_cwd)


class TestMcpStdioClientResilience(unittest.TestCase):
    def test_connect_reconnects_after_subprocess_crash(self) -> None:
        server_code = (
            "import json, os, sys\n"
            "for line in sys.stdin:\n"
            "    msg = json.loads(line)\n"
            "    method = msg.get('method')\n"
            "    if method == 'initialize':\n"
            "        resp = {'jsonrpc': '2.0', 'id': msg['id'], 'result': {\n"
            "            'protocolVersion': '2024-11-05',\n"
            "            'serverInfo': {'name': 'r5-echo', 'pid': os.getpid()},\n"
            "            'capabilities': {},\n"
            "        }}\n"
            "        sys.stdout.write(json.dumps(resp) + '\\n')\n"
            "        sys.stdout.flush()\n"
            "    elif method == 'ping_exit':\n"
            "        sys.exit(0)\n"
        )
        cfg = McpServerConfig(
            name="r5-reconnect",
            command=sys.executable,
            args=["-u", "-c", server_code],
            timeout_sec=5.0,
        )
        client = McpStdioClient(cfg)
        try:
            info1 = client.connect()
            pid1 = info1["serverInfo"]["pid"]
            self.assertTrue(client.is_alive)

            # Force subprocess to exit unexpectedly.
            assert client._proc is not None
            client._proc.terminate()
            client._proc.wait(timeout=3.0)
            self.assertFalse(client.is_alive)

            # Reconnect must close dead handle and spawn a brand-new live process.
            info2 = client.connect()
            pid2 = info2["serverInfo"]["pid"]
            self.assertTrue(client.is_alive)
            self.assertNotEqual(pid1, pid2)
        finally:
            client.close()

    def test_reader_loop_ignores_unhashable_and_bool_ids_without_crashing(self) -> None:
        server_code = (
            "import json, sys\n"
            "for line in sys.stdin:\n"
            "    msg = json.loads(line)\n"
            "    method = msg.get('method')\n"
            "    if method == 'initialize':\n"
            "        # Emit adversarial malformed ids before valid response.\n"
            "        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': {}, 'result': {}}) + '\\n')\n"
            "        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': [1, 2], 'result': {}}) + '\\n')\n"
            "        sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': True, 'result': {'bad': True}}) + '\\n')\n"
            "        resp = {'jsonrpc': '2.0', 'id': msg['id'], 'result': {\n"
            "            'protocolVersion': '2024-11-05',\n"
            "            'serverInfo': {'name': 'r5-malformed-id', 'version': '1.0'},\n"
            "            'capabilities': {},\n"
            "        }}\n"
            "        sys.stdout.write(json.dumps(resp) + '\\n')\n"
            "        sys.stdout.flush()\n"
            "    elif method == 'tools/list':\n"
            "        resp = {'jsonrpc': '2.0', 'id': msg['id'], 'result': {'tools': []}}\n"
            "        sys.stdout.write(json.dumps(resp) + '\\n')\n"
            "        sys.stdout.flush()\n"
        )
        cfg = McpServerConfig(
            name="r5-bad-id",
            command=sys.executable,
            args=["-u", "-c", server_code],
            timeout_sec=5.0,
        )
        client = McpStdioClient(cfg)
        try:
            info = client.connect()
            self.assertEqual(info["serverInfo"]["name"], "r5-malformed-id")
            self.assertTrue(client.is_alive)
            tools = client.list_tools()
            self.assertEqual(tools, [])
        finally:
            client.close()

    def test_send_frame_wraps_closed_stdin_value_error_and_close_lock_safety(self) -> None:
        cfg = McpServerConfig(name="r5-race", command=sys.executable, args=[], timeout_sec=2.0)
        client = McpStdioClient(cfg)

        class _ClosedStdin:
            def __init__(self) -> None:
                self.closed = False

            def write(self, data: bytes) -> int:
                if self.closed:
                    raise ValueError("write to closed file")
                time.sleep(0.01)
                return len(data)

            def flush(self) -> None:
                if self.closed:
                    raise ValueError("flush of closed file")

            def close(self) -> None:
                self.closed = True

        class _FakeProc:
            def __init__(self) -> None:
                self.stdin = _ClosedStdin()
                self.stdout = None
                self.stderr = None

            def poll(self) -> int:
                return 0

            def wait(self, timeout: float | None = None) -> int:
                return 0

        # 1. ValueError from closed stdin translates to McpClientError.
        proc = _FakeProc()
        proc.stdin.closed = True
        client._proc = proc  # type: ignore[assignment]
        client._closed = False
        with self.assertRaises(McpClientError):
            client._send_frame({"jsonrpc": "2.0", "method": "ping"})

        # 2. Concurrent _send_frame and close() never leak unhandled ValueError/OSError.
        proc2 = _FakeProc()
        client._proc = proc2  # type: ignore[assignment]
        client._closed = False
        unhandled: list[Exception] = []

        def _writer() -> None:
            for _ in range(10):
                try:
                    client._send_frame({"jsonrpc": "2.0", "method": "ping"})
                except McpClientError:
                    break
                except Exception as exc:
                    unhandled.append(exc)
                    break

        t_write = threading.Thread(target=_writer)
        t_close = threading.Thread(target=client.close)
        t_write.start()
        time.sleep(0.005)
        t_close.start()
        t_write.join()
        t_close.join()

        self.assertEqual(unhandled, [])
        self.assertTrue(proc2.stdin.closed)


if __name__ == "__main__":
    unittest.main()
