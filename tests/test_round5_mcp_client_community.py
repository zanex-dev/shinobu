# -*- coding: utf-8 -*-
"""Round 5 regression tests for MCP client and community bridge hardening."""

from __future__ import annotations

import io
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
    McpTimeoutError,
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
    def test_old_reader_cannot_fail_or_dispatch_into_reconnected_requests(self) -> None:
        code = "import sys,json\nfor line in sys.stdin:\n m=json.loads(line)\n if 'id' in m: print(json.dumps({'id':m['id'],'result':{'ok':True}}),flush=True)"
        for late in (b"", OSError("old pipe"), b'{"id":2,"result":{"stale":true}}\n'):
            with self.subTest(late=late):
                entered, release, sent, stderr_entered = (threading.Event() for _ in range(4))
                def readline(_limit):
                    entered.set()
                    release.wait(5)
                    if isinstance(late, Exception):
                        raise late
                    return late
                stream = mock.Mock(wraps=io.BytesIO(), readline=mock.Mock(side_effect=readline))
                def read_stderr(_limit):
                    stderr_entered.set()
                    release.wait(5)
                    return b"stale stderr"
                stderr = mock.Mock(wraps=io.BytesIO(), read=mock.Mock(side_effect=read_stderr))
                client = McpStdioClient(McpServerConfig(name="generation", command=sys.executable,
                    args=["-u", "-c", code], timeout_sec=2))
                client._proc = mock.Mock(stdin=None, stdout=stream, stderr=stderr, poll=mock.Mock(return_value=0))
                old = threading.Thread(target=client._reader_loop, daemon=True)
                client._reader_thread = old
                old_stderr = threading.Thread(target=client._stderr_loop, daemon=True)
                client._stderr_thread = old_stderr
                results = []
                requester = None
                try:
                    old.start()
                    old_stderr.start()
                    self.assertTrue(entered.wait(1))
                    self.assertTrue(stderr_entered.wait(1))
                    client.close()
                    client.connect()
                    send = client._send_frame
                    with mock.patch.object(client, "_send_frame", side_effect=lambda *a, **k: sent.set()) as sending:
                        requester = threading.Thread(target=lambda: results.append(client.request("ping")), daemon=True)
                        requester.start()
                        self.assertTrue(sent.wait(1))
                        release.set()
                        old.join(1)
                        old_stderr.join(1)
                        self.assertFalse(old.is_alive())
                        self.assertEqual(len(client._pending), 1)
                        self.assertIsNone(client._eof_error)
                        self.assertEqual(client._recent_stderr(), "")
                        send(*sending.call_args.args, **sending.call_args.kwargs)
                        requester.join(1)
                    self.assertEqual(results, [{"ok": True}])
                    stream.close.assert_called()
                finally:
                    release.set()
                    old.join(1)
                    old_stderr.join(1)
                    client.close()
                    if requester is not None:
                        requester.join(1)

    def test_blocked_pipe_timeout_notify_and_concurrent_close(self) -> None:
        code = (
            "import json, sys, time\n"
            "msg = json.loads(sys.stdin.buffer.readline())\n"
            "print(json.dumps({'jsonrpc':'2.0','id':msg['id'],'result':{}}), flush=True)\n"
            "time.sleep(60)\n"
        )
        for mode, buffering in (("request", None), ("notify", None), ("close", None),
                                ("request", 0), ("request", -1), ("notify", 0), ("notify", -1),
                                ("close", 0), ("close", -1)):
            with self.subTest(mode=mode, buffering=buffering):
                client = McpStdioClient(McpServerConfig(
                    name="blocked-pipe", command=sys.executable,
                    args=["-u", "-c", code], timeout_sec=0.4,
                ))
                errors = []
                threads = []
                proc = None
                shared = None
                try:
                    if buffering is None:
                        client.connect(timeout=3)
                        proc = client._proc
                    else:
                        read_fd, write_fd = os.pipe()
                        client_stdin = os.fdopen(write_fd, "wb", buffering=buffering)
                        self.addCleanup(client_stdin.close)
                        with os.fdopen(read_fd, "rb", buffering=0) as read_end:
                            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=read_end)
                            shared = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=read_end)
                        proc.stdin = client_stdin
                        client._proc = proc
                    def send():
                        try:
                            params = {"data": "x" * (2 * 1024 * 1024)}
                            if mode == "notify":
                                client.notify("large", params)
                            else:
                                client.request("large", params, timeout=10 if mode == "close" else 0.2)
                        except Exception as exc:
                            errors.append(exc)
                    started = time.monotonic()
                    sender = threading.Thread(target=send, daemon=True)
                    threads.append(sender)
                    sender.start()
                    if mode == "close":
                        time.sleep(0.1)
                        self.assertTrue(sender.is_alive())
                        closer = threading.Thread(target=client.close, daemon=True)
                        threads.append(closer)
                        closer.start()
                        closer.join(3)
                        self.assertFalse(closer.is_alive(), "close blocked on the writer")
                    sender.join(3)
                    self.assertFalse(sender.is_alive(), "send ignored its deadline or close")
                    client.close()
                    self.assertLess(time.monotonic() - started, 5)
                    self.assertIsNotNone(proc.poll())
                    if shared is not None:
                        self.assertIsNone(shared.poll(), "close terminated an unrelated pipe holder")
                        self.assertTrue(client_stdin.closed)
                    self.assertEqual(len(errors), 1)
                    self.assertIsInstance(errors[0], McpClientError if mode == "close" else McpTimeoutError)
                    self.assertEqual(client._pending, {})
                    self.assertFalse(any(t.name.startswith("mcp-") and t.name.endswith("blocked-pipe")
                                         for t in threading.enumerate()))
                    with self.assertRaises(McpClientError):
                        client.notify("after-close")
                finally:
                    if proc is None:
                        proc = client._proc
                    for child in (proc, shared):
                        if child is not None and child.poll() is None:
                            child.kill()
                            child.wait(timeout=3)
                    for thread in threads:
                        thread.join(3)
                    client.close()

    def test_close_leaves_busy_pipe_cleanup_to_writer(self) -> None:
        entered, release = threading.Event(), threading.Event()
        stream = mock.Mock(spec=["write", "flush", "close"])
        def write(data):
            entered.set()
            release.wait(5)
            return len(data)
        stream.write.side_effect = write
        client = McpStdioClient(McpServerConfig(name="busy-cleanup", command=sys.executable))
        client._proc = mock.Mock(stdin=stream, stdout=None, stderr=None, poll=mock.Mock(return_value=0))
        errors = []
        def send():
            try:
                client.request("ping", timeout=0.1)
            except McpClientError as exc:
                errors.append(exc)
        sender = threading.Thread(target=send, daemon=True)
        try:
            sender.start()
            self.assertTrue(entered.wait(1))
            sender.join(2)
            self.assertFalse(sender.is_alive())
            self.assertIsInstance(errors[0], McpTimeoutError)
            stream.close.assert_not_called()
        finally:
            release.set()
            sender.join(2)
            client._writer_thread.join(2)
            client.close()
        self.assertFalse(client._writer_thread.is_alive())
        stream.close.assert_called()

    def test_reader_bounds_and_resynchronizes_oversized_line(self) -> None:
        from shinobu_core.mcp import client as module
        for tail in (b'\n{"id":1,"result":{"ok":true}}\n', b""):
            with self.subTest(tail=bool(tail)):
                source = io.BytesIO(b'{"id":1,"result":{"data":"' + b"x" * 200000 + b'"}}' + tail)
                stream = mock.Mock(wraps=source)
                sizes = []
                def readline(limit=-1):
                    self.assertIsInstance(limit, int)
                    self.assertGreater(limit, 0)
                    chunk = source.readline(limit)
                    sizes.append(len(chunk))
                    return chunk
                stream.readline.side_effect = readline
                client = McpStdioClient(McpServerConfig(name="bounded", command=sys.executable))
                client._proc = mock.Mock(stdout=stream, poll=mock.Mock(return_value=0))
                waiter = module._PendingCall()
                client._pending[1] = waiter
                with mock.patch.object(module, "MAX_FRAME_BYTES", 1024):
                    client._reader_loop()
                self.assertTrue(waiter.event.is_set())
                self.assertTrue(sizes)
                self.assertLessEqual(max(sizes), 65536)
                if tail:
                    self.assertEqual(waiter.response["result"], {"ok": True})
                else:
                    self.assertIsInstance(waiter.error, McpClientError)

    def test_outbound_frame_limit_counts_utf8_bytes(self) -> None:
        from shinobu_core.mcp import client as module
        client = McpStdioClient(McpServerConfig(name="frame-limit", command=sys.executable))
        stream = io.BytesIO()
        client._proc = mock.Mock(stdin=stream, stdout=None, stderr=None, poll=mock.Mock(return_value=0))
        payload = {"method": "ping", "params": {"text": "é" * 32}}
        raw = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            with mock.patch.object(module, "MAX_FRAME_BYTES", len(raw)):
                write = stream.write
                with mock.patch.object(stream, "write", side_effect=lambda data: write(data[:7])):
                    client._send_frame(payload)
                self.assertEqual(stream.getvalue(), raw)
                with self.assertRaises(McpClientError):
                    client.request("ping", {"text": "é" * 64}, timeout=0.1)
                self.assertEqual(stream.getvalue(), raw)
                self.assertEqual(client._pending, {})
        finally:
            client.close()

    def test_response_wait_uses_remaining_send_budget(self) -> None:
        from shinobu_core.mcp import client as module
        client = McpStdioClient(McpServerConfig(name="deadline", command=sys.executable))
        waiter = module._PendingCall()
        waiter.event = mock.Mock()
        waiter.event.wait.return_value = False
        with mock.patch.object(module, "_PendingCall", return_value=waiter), \
                mock.patch.object(module.time, "monotonic", side_effect=[100.0, 100.3]), \
                mock.patch.object(client, "_send_frame") as send:
            with self.assertRaises(McpTimeoutError):
                client.request("ping", timeout=0.4)
        self.assertEqual(send.call_args.kwargs["deadline"], 100.4)
        self.assertAlmostEqual(waiter.event.wait.call_args.kwargs["timeout"], 0.1)
        self.assertEqual(client._pending, {})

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
