from __future__ import annotations

import io
import json
import sys
import unittest
from urllib import error as urllib_error
from unittest import mock

from shinobu_core.engines.agy_engines import AgyCliEngine
from shinobu_core.mcp import server as mcp_server
from shinobu_core.mcp.server import DaemonBackendError, LoopbackDaemonBackend, McpStdioServer
from shinobu_core.protocol.engine import TurnRequest


class _FakeHttpResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class Round4AgySingleStderrTests(unittest.TestCase):
    def test_single_attempt_drains_256kb_stderr_and_succeeds(self) -> None:
        script = (
            "import json, sys\n"
            "line = 'E' * 63 + '\\n'\n"
            "for _ in range(4096):\n"
            "    sys.stderr.write(line)\n"
            "sys.stderr.flush()\n"
            "sys.stdout.write(json.dumps({'type': 'result', 'result': 'ok-after-256kb'}) + '\\n')\n"
            "sys.stdout.flush()\n"
        )
        engine = AgyCliEngine(
            binary=sys.executable,
            persistent=False,
            timeout=5.0,
            max_retries=0,
        )
        req = TurnRequest(episode_id="", system_prefix="", user_text="ping")
        attempt_state = {"emitted_text": False}
        with mock.patch.object(engine, "_build_command", return_value=[sys.executable, "-c", script]):
            chunks = list(engine._stream_single_attempt(sys.executable, req, attempt_state))

        deltas = "".join(chunk.delta for chunk in chunks)
        self.assertEqual(deltas, "ok-after-256kb")
        self.assertTrue(any(chunk.done for chunk in chunks))

    def test_single_attempt_nonzero_exit_reports_drained_stderr(self) -> None:
        script = (
            "import sys\n"
            "for i in range(100):\n"
            "    sys.stderr.write(f'log-{i}\\n')\n"
            "sys.stderr.write('boom-tail-marker\\n')\n"
            "sys.stderr.flush()\n"
            "sys.exit(2)\n"
        )
        engine = AgyCliEngine(
            binary=sys.executable,
            persistent=False,
            timeout=5.0,
            max_retries=0,
        )
        req = TurnRequest(episode_id="", system_prefix="", user_text="ping")
        attempt_state = {"emitted_text": False}
        with mock.patch.object(engine, "_build_command", return_value=[sys.executable, "-c", script]):
            with self.assertRaises(RuntimeError) as ctx:
                list(engine._stream_single_attempt(sys.executable, req, attempt_state))

        self.assertIn("exited with code 2", str(ctx.exception))
        self.assertIn("boom-tail-marker", str(ctx.exception))


class Round4McpRetryTests(unittest.TestCase):
    def test_daemon_backend_error_retryable_default_and_from_home(self) -> None:
        err = DaemonBackendError("plain")
        self.assertFalse(err.retryable)
        self.assertIsNone(err.status)

        with mock.patch.object(mcp_server, "discover_endpoint", return_value=None):
            with self.assertRaises(DaemonBackendError) as ctx:
                LoopbackDaemonBackend.from_home()
        self.assertTrue(ctx.exception.retryable)

    def test_timeout_does_not_replay_non_idempotent_write(self) -> None:
        for exc_to_raise in (
            TimeoutError("timed out"),
            urllib_error.URLError(TimeoutError("read timed out")),
        ):
            with self.subTest(exc=type(exc_to_raise).__name__):
                open_calls = 0

                def _fake_open(req, timeout=None):
                    nonlocal open_calls
                    open_calls += 1
                    raise exc_to_raise

                fake_opener = mock.Mock()
                fake_opener.open.side_effect = _fake_open

                with (
                    mock.patch.object(
                        mcp_server,
                        "discover_endpoint",
                        return_value={"url": "http://127.0.0.1:41999", "token": "tok-1"},
                    ) as mock_discover,
                    mock.patch.object(
                        mcp_server.urllib_request,
                        "build_opener",
                        return_value=fake_opener,
                    ),
                ):
                    srv = McpStdioServer()
                    with self.assertRaises(DaemonBackendError) as ctx:
                        srv._dispatch_tool("shinobu_remember", {"key": "k", "value": "v"})

                self.assertFalse(ctx.exception.retryable)
                self.assertEqual(open_calls, 1)
                self.assertEqual(mock_discover.call_count, 1)

    def test_bad_json_does_not_replay(self) -> None:
        open_calls = 0

        def _fake_open(req, timeout=None):
            nonlocal open_calls
            open_calls += 1
            return _FakeHttpResponse(b"{broken-json")

        fake_opener = mock.Mock()
        fake_opener.open.side_effect = _fake_open

        with (
            mock.patch.object(
                mcp_server,
                "discover_endpoint",
                return_value={"url": "http://127.0.0.1:41999", "token": "tok-1"},
            ) as mock_discover,
            mock.patch.object(
                mcp_server.urllib_request,
                "build_opener",
                return_value=fake_opener,
            ),
        ):
            srv = McpStdioServer()
            with self.assertRaises(DaemonBackendError) as ctx:
                srv._dispatch_tool("shinobu_remember", {"key": "k", "value": "v"})

        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(open_calls, 1)
        self.assertEqual(mock_discover.call_count, 1)

    def test_connection_refused_replays_once(self) -> None:
        seen_urls: list[str] = []

        def _fake_open(req, timeout=None):
            seen_urls.append(req.full_url)
            if len(seen_urls) == 1:
                raise urllib_error.URLError(ConnectionRefusedError(10061, "Connection refused"))
            return _FakeHttpResponse(json.dumps({"ok": True, "saved": True}).encode("utf-8"))

        fake_opener = mock.Mock()
        fake_opener.open.side_effect = _fake_open

        endpoints = [
            {"url": "http://127.0.0.1:41001", "token": "tok-old"},
            {"url": "http://127.0.0.1:41002", "token": "tok-new"},
        ]

        with (
            mock.patch.object(
                mcp_server,
                "discover_endpoint",
                side_effect=endpoints,
            ) as mock_discover,
            mock.patch.object(
                mcp_server.urllib_request,
                "build_opener",
                return_value=fake_opener,
            ),
        ):
            srv = McpStdioServer()
            result = srv._dispatch_tool("shinobu_remember", {"key": "k", "value": "v"})

        self.assertEqual(result, {"ok": True, "saved": True})
        self.assertEqual(len(seen_urls), 2)
        self.assertTrue(seen_urls[0].startswith("http://127.0.0.1:41001/"))
        self.assertTrue(seen_urls[1].startswith("http://127.0.0.1:41002/"))
        self.assertEqual(mock_discover.call_count, 2)

    def test_http_401_replays_once_with_refreshed_token(self) -> None:
        seen_auth: list[str | None] = []

        def _fake_open(req, timeout=None):
            seen_auth.append(req.get_header("Authorization"))
            if len(seen_auth) == 1:
                raise urllib_error.HTTPError(
                    req.full_url,
                    401,
                    "Unauthorized",
                    hdrs={},
                    fp=io.BytesIO(b'{"error":"unauthorized"}'),
                )
            return _FakeHttpResponse(json.dumps({"ok": True, "replayed": True}).encode("utf-8"))

        fake_opener = mock.Mock()
        fake_opener.open.side_effect = _fake_open

        endpoints = [
            {"url": "http://127.0.0.1:41001", "token": "tok-stale"},
            {"url": "http://127.0.0.1:41001", "token": "tok-fresh"},
        ]

        with (
            mock.patch.object(
                mcp_server,
                "discover_endpoint",
                side_effect=endpoints,
            ) as mock_discover,
            mock.patch.object(
                mcp_server.urllib_request,
                "build_opener",
                return_value=fake_opener,
            ),
        ):
            srv = McpStdioServer()
            result = srv._dispatch_tool("shinobu_remember", {"key": "k", "value": "v"})

        self.assertEqual(result, {"ok": True, "replayed": True})
        self.assertEqual(seen_auth, ["Bearer tok-stale", "Bearer tok-fresh"])
        self.assertEqual(mock_discover.call_count, 2)


if __name__ == "__main__":
    unittest.main()
