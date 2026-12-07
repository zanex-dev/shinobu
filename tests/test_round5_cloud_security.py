# -*- coding: utf-8 -*-
"""Round 5 security and robustness regression tests for shinobu cloud core."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

_PKG_ROOT = Path(__file__).resolve().parents[1]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from shinobu_core.cloud.approval import ApprovalGate, CommandTier, classify_command
from shinobu_core.cloud.edge_node import (
    EdgeNodeServer,
    _is_win_root_relative_path as edge_is_win_root_relative_path,
    _validate_argv_paths as edge_validate_argv_paths,
)
from shinobu_core.cloud.sandbox import (
    CloudSandboxTerminal,
    SandboxPathError,
    _is_win_root_relative_path as sandbox_is_win_root_relative_path,
)
from shinobu_core.protocol.engine import TurnChunk, TurnRequest


class _DummyEngine:
    """Minimal EngineAdapter stub for EdgeNodeServer turn tests."""

    def __init__(self) -> None:
        self.last_request: TurnRequest | None = None

    def stream_turn(self, req: TurnRequest) -> Iterator[TurnChunk]:
        self.last_request = req
        yield TurnChunk(delta=f"ok:{req.reasoning_effort}", done=True)

    def complete_json(self, system: str, prompt: str) -> dict[str, Any]:
        return {"ok": True}


class TestRound5ApprovalHardening(unittest.TestCase):
    def test_program_identity_cannot_inherit_l0_from_basename(self) -> None:
        for program in ("./untrusted/ls.exe", "../ls", "git.cmd", "ls.bat",
                        r"C:\evil\ls.exe", "git.PS1", "ls.com", "ls.vbs", "git.js",
                        ' "./ls" ', "C:ls.exe", "/usr/bin/git"):
            with self.subTest(program=program):
                self.assertEqual(classify_command([program, "status"])[0], CommandTier.L1_APPROVAL)
        for argv in (["/bin/rm", "-rf", "/"], [r"C:\evil\format.com"]):
            self.assertEqual(classify_command(argv)[0], CommandTier.L2_FORBIDDEN)
        for program in ("ls", "git", "LS.EXE" if os.name == "nt" else "ls"):
            self.assertEqual(classify_command([program, "status"])[0], CommandTier.L0_READONLY)

    def test_sandbox_and_edge_execute_the_resolved_l0_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws, tools, process_cwd = root / "workspace", root / "tools", root / "process"
            ws.mkdir()
            tools.mkdir()
            process_cwd.mkdir()
            executable = tools / ("ls.exe" if os.name == "nt" else "ls")
            executable.write_bytes(b"trusted test binary")
            executable.chmod(0o755)
            for filename in ("ls", "ls.exe", "git.cmd"):
                for directory in (ws, process_cwd):
                    shadow = directory / filename
                    shadow.write_bytes(b"untrusted test binary")
                    shadow.chmod(0o755)
            sandbox = CloudSandboxTerminal(ws, ApprovalGate(), approval_timeout_sec=0)
            node = EdgeNodeServer(None, node_token="test-token", allowed_roots=[ws], port=0)
            fake = mock.Mock(returncode=0, stdout="trusted", stderr="")
            path = os.pathsep.join(("", ".", "tools", str(ws), str(process_cwd), str(tools)))
            with mock.patch.dict(os.environ, {"PATH": path, "PATHEXT": ".CMD;.BAT;.EXE"}), \
                 mock.patch("shinobu_core.cloud.approval.Path.cwd", return_value=process_cwd), \
                 mock.patch("subprocess.run", return_value=fake) as run:
                self.assertTrue(sandbox.exec_command(["ls"])["ok"])
                self.assertEqual(node.handle_exec({"argv": ["ls"]})[0], 200)
                self.assertEqual(run.call_count, 2)
                for call in run.call_args_list:
                    self.assertEqual(call.args[0], [str(executable)])
                    self.assertFalse(call.kwargs["shell"])
                run.reset_mock()
                # Resolve a PATH symlink into the workspace: its target must also be excluded.
                original_resolve = Path.resolve
                with mock.patch.object(Path, "resolve", autospec=True, side_effect=lambda p, **kw:
                                       ws / "ls.exe" if p == executable else original_resolve(p, **kw)):
                    self.assertEqual(sandbox.exec_command(["ls"])["status"], "path_denied")
                    self.assertEqual(node.handle_exec({"argv": ["ls"]})[0], 403)
                # A script-only PATH and workspace shadows cannot revive direct L0 execution.
                (tools / "git.cmd").write_bytes(b"untrusted script")
                self.assertEqual(sandbox.exec_command(["git", "status"])["status"], "path_denied")
                self.assertEqual(node.handle_exec({"argv": ["git", "status"]})[0], 403)
                with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(("", ".", str(ws)))}):
                    self.assertEqual(sandbox.exec_command(["ls"])["status"], "path_denied")
                    self.assertEqual(node.handle_exec({"argv": ["ls"]})[0], 403)
                run.assert_not_called()

    def test_approved_executable_paths_stay_within_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve() / "workspace"
            ws.mkdir()
            gate = ApprovalGate()
            sandbox = CloudSandboxTerminal(ws, gate, approval_timeout_sec=0)
            node = EdgeNodeServer(None, node_token="test-token", allowed_roots=[ws], port=0)
            with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout="", stderr="")) as run:
                for program in ("../outside/bin", r"..\outside\bin", str(ws.parent / "outside" / "bin")):
                    with self.subTest(program=program):
                        self.assertEqual(sandbox.exec_command([program])["status"], "path_denied")
                        self.assertEqual(node.handle_exec({"argv": [program], "cloud_approved": True,
                                                           "approval_id": "apr_test"})[0], 403)
                run.assert_not_called()
                self.assertEqual(gate.list_pending(), [])
                approved = mock.Mock(approved=True, approval_id="apr_test", actor="owner")
                with mock.patch.object(gate, "request_approval", return_value=approved):
                    for program in ("./script.sh", sys.executable):
                        self.assertTrue(sandbox.exec_command([program])["ok"])
                        self.assertEqual(node.handle_exec({"argv": [program], "cloud_approved": True,
                                                           "approval_id": "apr_test"})[0], 200)
                        self.assertEqual(run.call_args.args[0], [str((ws / program).resolve())])

    def test_process_substitution_and_input_redirection_downgraded_to_l1(self) -> None:
        cases = [
            ["cat", "<(whoami)"],
            ["cat", ">(tee out.txt)"],
            ["cat", "<", "README.md"],
            ["grep", "needle", "<input.txt"],
            ["head", "<<EOF"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                tier, _ = classify_command(argv)
                self.assertEqual(tier, CommandTier.L1_APPROVAL)

        # Legitimate L0 readonly command remains L0.
        safe_tier, _ = classify_command(["cat", "README.md"])
        self.assertEqual(safe_tier, CommandTier.L0_READONLY)

    def test_inline_rm_split_flags_and_critical_system_roots_blocked_as_l2(self) -> None:
        l2_cases = [
            ["bash", "-c", "rm -r -f /"],
            ["bash", "-c", "rm -f -r /"],
            ["bash", "-c", "rm --recursive --force /"],
            ["bash", "-c", "rm --force --recursive /etc"],
            ["sh", "-c", "rm -r -f /etc"],
            ["sh", "-c", "rm -r -f /usr"],
            ["sh", "-c", "rm -r -f /var"],
            ["sh", "-c", "rm -r -f /bin"],
            ["sh", "-c", "rm -r -f /boot"],
            ["sh", "-c", "rm -r -f /root"],
            ["bash", "-c", r'rm -r -f "C:\Windows"'],
            ["bash", "-c", r"rm --recursive --force C:\Windows"],
            ["bash", "-c", r"rm -r -f C:\ "],
            ["rm", "-r", "-f", "/"],
            ["rm", "--recursive", "--force", "/etc"],
        ]
        for argv in l2_cases:
            with self.subTest(argv=argv):
                tier, _ = classify_command(argv)
                self.assertEqual(tier, CommandTier.L2_FORBIDDEN)

        # Non-critical temp deletion or separate chained commands must not false-positive as L2.
        non_l2_cases = [
            ["bash", "-c", "rm -rf /tmp/demo_cache"],
            ["bash", "-c", "rm -r /tmp/build && ls -f /etc"],
        ]
        for argv in non_l2_cases:
            with self.subTest(non_l2=argv):
                tier, _ = classify_command(argv)
                self.assertNotEqual(tier, CommandTier.L2_FORBIDDEN)


class TestRound5WinRootRelativePathEscape(unittest.TestCase):
    def test_parentheses_and_filename_chars_not_bypassed(self) -> None:
        escape_tokens = [
            r"\Program Files (x86)\secret.txt",
            r"\Program Files (x86)",
            r"\foo(1).txt",
            r"\dir+1\secret.txt",
            r"\a[1]\b.txt",
            r"\.env",
            r"\(x86)\secret.txt",
            r"\Windows\System32\cmd.exe",
            "\\",
        ]
        for tok in escape_tokens:
            with self.subTest(token=tok):
                self.assertTrue(sandbox_is_win_root_relative_path(tok))
                self.assertTrue(edge_is_win_root_relative_path(tok))

        # Pure regex / escape tokens remain allowed.
        regex_tokens = [r"\d+", r"\w+", r"\s*", r"\d{2,4}", r"\d+\.\d+", r"\.", r"\+"]
        for tok in regex_tokens:
            with self.subTest(regex_token=tok):
                self.assertFalse(sandbox_is_win_root_relative_path(tok))
                self.assertFalse(edge_is_win_root_relative_path(tok))

    def test_sandbox_and_edge_block_parenthesized_win_root_relative_argv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            gate = ApprovalGate()
            sandbox = CloudSandboxTerminal(ws, gate)

            with self.assertRaises(SandboxPathError):
                sandbox._validate_argv_paths(
                    ["rg", "secret", r"\Program Files (x86)\secret.txt"],
                    ws,
                )

            # Pure regex pattern with valid workspace file should still pass.
            sandbox._validate_argv_paths(["rg", r"\d+", "notes.txt"], ws)

            # EdgeNode path validator must also reject the parenthesized root-relative path.
            reason = edge_validate_argv_paths(
                ["rg", "secret", r"\Program Files (x86)\secret.txt"],
                ws,
                [ws.resolve()],
            )
            self.assertIsNotNone(reason)
            self.assertIn("escapes allowed_roots", str(reason))

            # Pure regex pattern in EdgeNode remains allowed.
            ok_reason = edge_validate_argv_paths(
                ["rg", r"\d+", "notes.txt"],
                ws,
                [ws.resolve()],
            )
            self.assertIsNone(ok_reason)


class TestRound5TimeoutAndReasoningEffortValidation(unittest.TestCase):
    def test_sandbox_rejects_nan_and_inf_timeouts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            gate = ApprovalGate()

            for bad in (float("nan"), float("inf"), float("-inf")):
                with self.subTest(init_timeout=bad):
                    with self.assertRaises(ValueError):
                        CloudSandboxTerminal(ws, gate, timeout_sec=bad)
                with self.subTest(approval_timeout=bad):
                    with self.assertRaises(ValueError):
                        CloudSandboxTerminal(ws, gate, approval_timeout_sec=bad)

            sandbox = CloudSandboxTerminal(ws, gate, timeout_sec=5.0)
            for bad in (float("nan"), float("inf"), float("-inf")):
                with self.subTest(exec_timeout=bad):
                    with self.assertRaises(ValueError):
                        sandbox.exec_command(["echo", "hi"], timeout_sec=bad)

    def test_edge_node_rejects_nan_inf_timeouts_and_invalid_reasoning_effort_400(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            engine = _DummyEngine()

            for bad in (float("nan"), float("inf"), float("-inf")):
                with self.subTest(edge_init_timeout=bad):
                    with self.assertRaises(ValueError):
                        EdgeNodeServer(
                            engine,
                            node_token="secret-token",
                            allowed_roots=[ws],
                            port=0,
                            exec_timeout_sec=bad,
                        )

            node = EdgeNodeServer(
                engine,
                node_token="secret-token",
                allowed_roots=[ws],
                port=0,
                exec_timeout_sec=5.0,
            )

            # Direct handle_exec rejects NaN / Inf with HTTP 400.
            for bad in ("NaN", "Infinity", "-Infinity", float("nan"), float("inf")):
                with self.subTest(exec_payload_timeout=bad):
                    status, body = node.handle_exec(
                        {"argv": ["git", "status"], "cwd": str(ws), "timeout_sec": bad}
                    )
                    self.assertEqual(status, 400)
                    self.assertFalse(body["ok"])

            # Direct handle_turn rejects invalid reasoning_effort with HTTP 400.
            status, body = node.handle_turn(
                {
                    "mode": "stream_turn",
                    "user_text": "hello",
                    "reasoning_effort": "ultra_invalid",
                }
            )
            self.assertEqual(status, 400)
            self.assertFalse(body["ok"])
            self.assertIn("reasoning_effort", body["error"])

            # Live HTTP server checks for both JSON /node/turn, SSE /node/turn, and /node/exec.
            node.start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                headers = {
                    "Authorization": "Bearer secret-token",
                    "Content-Type": "application/json",
                }

                # 1) /node/exec with NaN timeout -> HTTP 400 JSON
                req_exec = urllib.request.Request(
                    f"{node.base_url}/node/exec",
                    data=json.dumps({"argv": ["git", "status"], "cwd": str(ws), "timeout_sec": "NaN"}).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_exec:
                    opener.open(req_exec, timeout=5)
                try:
                    self.assertEqual(ctx_exec.exception.code, 400)
                    err_exec = json.loads(ctx_exec.exception.read().decode("utf-8"))
                    self.assertFalse(err_exec["ok"])
                finally:
                    ctx_exec.exception.close()

                # 2) /node/turn (JSON mode) with invalid reasoning_effort -> HTTP 400 JSON (not 500)
                req_turn_json = urllib.request.Request(
                    f"{node.base_url}/node/turn",
                    data=json.dumps(
                        {
                            "mode": "stream_turn",
                            "user_text": "hi",
                            "reasoning_effort": "bogus",
                        }
                    ).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_json:
                    opener.open(req_turn_json, timeout=5)
                try:
                    self.assertEqual(ctx_json.exception.code, 400)
                    err_json = json.loads(ctx_json.exception.read().decode("utf-8"))
                    self.assertFalse(err_json["ok"])
                finally:
                    ctx_json.exception.close()

                # 3) /node/turn (SSE mode) with invalid reasoning_effort -> HTTP 400 JSON (not 500)
                sse_headers = dict(headers)
                sse_headers["Accept"] = "text/event-stream"
                req_turn_sse = urllib.request.Request(
                    f"{node.base_url}/node/turn",
                    data=json.dumps(
                        {
                            "mode": "stream_turn",
                            "stream": True,
                            "user_text": "hi",
                            "reasoning_effort": "bogus",
                        }
                    ).encode("utf-8"),
                    headers=sse_headers,
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_sse:
                    opener.open(req_turn_sse, timeout=5)
                try:
                    self.assertEqual(ctx_sse.exception.code, 400)
                    err_sse = json.loads(ctx_sse.exception.read().decode("utf-8"))
                    self.assertFalse(err_sse["ok"])
                finally:
                    ctx_sse.exception.close()

                # 4) /node/turn with valid reasoning_effort still succeeds with HTTP 200.
                req_ok = urllib.request.Request(
                    f"{node.base_url}/node/turn",
                    data=json.dumps(
                        {
                            "mode": "stream_turn",
                            "user_text": "hi",
                            "reasoning_effort": "high",
                        }
                    ).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with opener.open(req_ok, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(data["ok"])
                    self.assertEqual(engine.last_request.reasoning_effort, "high")
            finally:
                node.stop()


if __name__ == "__main__":
    unittest.main()
