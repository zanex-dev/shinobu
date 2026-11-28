# -*- coding: utf-8 -*-
"""Round-5 regression tests for Web Console `last_route` formatting and Web/UI SSE EOF flushing."""

from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
import sys
import threading
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from shinobu_core.ui.client import DaemonClient
from shinobu_core.ui.web_console import render_console_html


def _encode_http_chunked(payload: bytes) -> bytes:
    if not payload:
        return b"0\r\n\r\n"
    return f"{len(payload):x}\r\n".encode("ascii") + payload + b"\r\n0\r\n\r\n"


class _StubSSEClient(DaemonClient):
    """Subclass overriding only `_open_sse_socket` so `iter_events` runs unmodified over real sockets."""

    def __init__(self, payloads: list[tuple[bytes, bool, bytes]]) -> None:
        self._payloads = list(payloads)
        self._idx = 0

    def _open_sse_socket(self, *, connect_timeout: float = 3.0):  # type: ignore[override]
        if self._idx >= len(self._payloads):
            raise RuntimeError("No more stub SSE streams")
        stream_bytes, is_chunked, leftover = self._payloads[self._idx]
        self._idx += 1
        server_sock, client_sock = socket.socketpair()

        def _sender() -> None:
            try:
                if stream_bytes:
                    server_sock.sendall(stream_bytes)
            finally:
                try:
                    server_sock.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                server_sock.close()

        threading.Thread(target=_sender, daemon=True).start()
        client_sock.settimeout(None)
        return client_sock, leftover, is_chunked


class TestClientSseEofFlush(unittest.TestCase):
    def _collect_single_connection(
        self,
        stream_bytes: bytes,
        *,
        is_chunked: bool = False,
        leftover: bytes = b"",
    ) -> list[object]:
        stop_event = threading.Event()
        events: list[object] = []

        def _on_disconnect(_err: Exception | None) -> None:
            stop_event.set()

        client = _StubSSEClient([(stream_bytes, is_chunked, leftover)])
        for ev in client.iter_events(
            stop_event,
            initial_backoff=0.05,
            poll_interval=0.05,
            on_disconnect=_on_disconnect,
        ):
            events.append(ev)
        return events

    def test_non_chunked_eof_flushes_frame_without_trailing_blank_line(self) -> None:
        raw = b'event: done\ndata: {"kind":"done","payload":{"ok":true}}\n'
        events = self._collect_single_connection(raw, is_chunked=False)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, "done")
        self.assertEqual(events[0].payload.get("ok"), True)

    def test_non_chunked_eof_flushes_frame_without_trailing_newline(self) -> None:
        raw = b'event: done\ndata: {"kind":"done","payload":{"text":"tail-no-nl"}}'
        events = self._collect_single_connection(raw, is_chunked=False)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, "done")
        self.assertEqual(events[0].payload.get("text"), "tail-no-nl")

    def test_non_chunked_eof_flushes_trailing_frame_after_complete_frame(self) -> None:
        raw = (
            b'event: token_delta\ndata: {"kind":"token_delta","payload":{"delta":"hi"}}\n\n'
            b'event: error\ndata: {"kind":"error","payload":{"error":"eof-cut"}}'
        )
        events = self._collect_single_connection(raw, is_chunked=False)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].kind, "token_delta")
        self.assertEqual(events[0].payload.get("delta"), "hi")
        self.assertEqual(events[1].kind, "error")
        self.assertEqual(events[1].payload.get("error"), "eof-cut")

    def test_chunked_eof_flushes_trailing_frame_without_newline(self) -> None:
        body = b'event: done\ndata: {"kind":"done","payload":{"chunked":true}}'
        raw = _encode_http_chunked(body)
        events = self._collect_single_connection(raw, is_chunked=True)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, "done")
        self.assertEqual(events[0].payload.get("chunked"), True)

    def test_chunked_complete_frame_does_not_duplicate_on_eof(self) -> None:
        body = b'event: done\ndata: {"kind":"done","payload":{"once":1}}\n\n'
        raw = _encode_http_chunked(body)
        events = self._collect_single_connection(raw, is_chunked=True)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, "done")
        self.assertEqual(events[0].payload.get("once"), 1)

    def test_eof_ignores_comment_only_tail_and_preserves_preceding_data(self) -> None:
        comment_only = self._collect_single_connection(b": keepalive", is_chunked=False)
        self.assertEqual(comment_only, [])

        with_data = self._collect_single_connection(
            b'data: {"kind":"done","payload":{"v":7}}\n: trailing comment',
            is_chunked=False,
        )
        self.assertEqual(len(with_data), 1)
        self.assertEqual(with_data[0].kind, "done")
        self.assertEqual(with_data[0].payload.get("v"), 7)


class TestWebConsoleLastRouteAndSse(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = render_console_html()
        match = re.search(r"<script[^>]*>([\s\S]*?)</script>", cls.html)
        assert match is not None, "Expected inline <script> block in web console HTML"
        cls.script = match.group(1)

    def test_static_guards_for_last_route_and_sse_flush(self) -> None:
        self.assertIn("function formatLastRoute(", self.script)
        self.assertNotIn('routeDetails.push("上次命中：" + data.last_route)', self.script)
        self.assertIn("decoder.decode()", self.script)
        self.assertIn("processSseBlock", self.script)

    def _run_node(self, js_code: str) -> dict:
        node = shutil.which("node")
        if not node:
            self.skipTest("node runtime not available")
        proc = subprocess.run(
            [node, "-e", js_code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Node execution failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        return json.loads(proc.stdout.strip())

    def test_web_console_script_syntax_is_valid(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node runtime not available")
        proc = subprocess.run(
            [node, "--check", "-"],
            input=self.script,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"JS syntax error:\n{proc.stderr}")

    def test_format_last_route_handles_dict_and_string_without_object_object(self) -> None:
        fn_match = re.search(
            r"function formatLastRoute\(val\)\s*\{[\s\S]*?\n        \}",
            self.script,
        )
        self.assertIsNotNone(fn_match, "Could not locate formatLastRoute definition")
        fn_src = fn_match.group(0)

        harness = f"""
{fn_src}
const out = {{
  str: formatLastRoute("local"),
  dictFull: formatLastRoute({{ route: "brain", engine: "gpt-4o", reason: "complex", mode: "auto" }}),
  dictSameEngine: formatLastRoute({{ route: "local", engine: "local", reason: "" }}),
  dictModeOnly: formatLastRoute({{ mode: "brain_only" }}),
  dictUnknown: formatLastRoute({{ custom: 123 }}),
  emptyObj: formatLastRoute({{}}),
  nil: formatLastRoute(null),
  undef: formatLastRoute(undefined),
}};
console.log(JSON.stringify(out));
"""
        res = self._run_node(harness)
        self.assertEqual(res["str"], "local")
        self.assertIn("brain", res["dictFull"])
        self.assertIn("gpt-4o", res["dictFull"])
        self.assertIn("complex", res["dictFull"])
        self.assertNotIn("[object Object]", res["dictFull"])
        self.assertEqual(res["dictSameEngine"], "local")
        self.assertEqual(res["dictModeOnly"], "brain_only")
        self.assertEqual(res["dictUnknown"], '{"custom":123}')
        self.assertNotIn("[object Object]", res["dictUnknown"])
        self.assertEqual(res["emptyObj"], "")
        self.assertEqual(res["nil"], "")
        self.assertEqual(res["undef"], "")

    def test_web_sse_loop_flushes_eof_tail_frames_and_utf8(self) -> None:
        loop_match = re.search(
            r"const reader = resp\.body\.getReader\(\);[\s\S]*?loadEpisodes\(\)\.catch\(\(\) => \{\}\);",
            self.script,
        )
        self.assertIsNotNone(loop_match, "Could not locate SSE reader loop in web console JS")
        loop_src = loop_match.group(0)

        harness = f"""
async function runCase(chunks) {{
  let idx = 0;
  const resp = {{
    body: {{
      getReader() {{
        return {{
          async read() {{
            if (idx < chunks.length) {{
              return {{ value: chunks[idx++], done: false }};
            }}
            return {{ value: undefined, done: true }};
          }}
        }};
      }}
    }}
  }};
  const assistantBody = {{ dataset: {{}}, textContent: "" }};
  const chatLog = {{ scrollTop: 0, scrollHeight: 100 }};
  const $ = (id) => (id === "chat-log" ? chatLog : null);
  let lastRendered = null;
  let lastEpisode = null;
  const setMessageContent = (el, text, _md) => {{ lastRendered = text; el.textContent = text; }};
  const updateStateDisplay = (_a, _b, ep) => {{ lastEpisode = ep; }};
  const loadEpisodes = () => Promise.resolve();

  {loop_src}

  return {{
    assembled,
    hadError,
    textContent: assistantBody.textContent,
    rawText: assistantBody.dataset.rawText || "",
    lastRendered,
    lastEpisode,
  }};
}}

(async () => {{
  const enc = new TextEncoder();

  // Case 1: trailing done frame without trailing \\n\\n
  const c1 = await runCase([
    enc.encode('event: token_delta\\ndata: {{"kind":"token_delta","payload":{{"delta":"你好"}}}}\\n\\n'),
    enc.encode('event: done\\ndata: {{"kind":"done","episode_id":"ep-42","payload":{{"text":"你好"}}}}'),
  ]);

  // Case 2: trailing error frame without trailing \\n\\n
  const c2 = await runCase([
    enc.encode('event: error\\ndata: {{"kind":"error","payload":{{"error":"upstream timeout"}}}}'),
  ]);

  // Case 3: multi-byte UTF-8 split across chunks + missing trailing \\n\\n
  const raw3 = enc.encode('event: token_delta\\ndata: {{"kind":"token_delta","payload":{{"delta":"测试中文"}}}}');
  const splitPos = raw3.length - 4; // splits inside multi-byte UTF-8 sequence
  const c3 = await runCase([raw3.slice(0, splitPos), raw3.slice(splitPos)]);

  // Case 4: single done frame with payload.text and no trailing \\n\\n
  const c4 = await runCase([
    enc.encode('event: done\\ndata: {{"kind":"done","episode_id":"ep-99","payload":{{"text":"最终回复"}}}}'),
  ]);

  console.log(JSON.stringify({{ c1, c2, c3, c4 }}));
}})();
"""
        res = self._run_node(harness)
        self.assertEqual(res["c1"]["assembled"], "你好")
        self.assertEqual(res["c1"]["lastEpisode"], "ep-42")
        self.assertFalse(res["c1"]["hadError"])

        self.assertTrue(res["c2"]["hadError"])
        self.assertIn("upstream timeout", res["c2"]["textContent"])

        self.assertEqual(res["c3"]["assembled"], "测试中文")
        self.assertEqual(res["c3"]["lastRendered"], "测试中文")
        self.assertFalse(res["c3"]["hadError"])

        self.assertEqual(res["c4"]["assembled"], "最终回复")
        self.assertEqual(res["c4"]["lastRendered"], "最终回复")
        self.assertEqual(res["c4"]["lastEpisode"], "ep-99")


if __name__ == "__main__":
    unittest.main()
