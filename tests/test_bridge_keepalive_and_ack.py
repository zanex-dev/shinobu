# -*- coding: utf-8 -*-
"""Regression tests for long-turn keepalive, sliding watchdog, anti-resend, and ACK-before-execute."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import queue
import sys
import threading
import time
import unittest
from typing import Any
from unittest import mock

_PUBLIC_ROOT = Path(__file__).resolve().parent.parent
if str(_PUBLIC_ROOT) not in sys.path:
    sys.path.insert(0, str(_PUBLIC_ROOT))

from shinobu_core.cloud.hybrid_engine import HybridRouterEngine
from shinobu_core.cloud.registry import WorkerRecord, WorkerRegistry
from shinobu_core.cloud.telegram_bridge import TelegramBotBridge
from shinobu_core.engines.agy_engines import AgyCliEngine
from shinobu_core.protocol.engine import TurnChunk, TurnRequest


class _DelayedOneShotProc:
    """Fake one-shot Popen process emitting timed stream-json lines."""

    def __init__(self, schedule: list[tuple[float, str]], returncode: int = 0) -> None:
        self._schedule = list(schedule)
        self._returncode = returncode
        self._rc: int | None = None
        self.terminated = False
        self.killed = False
        self._stop = threading.Event()
        self.stdout = self._TimedStdout(self)
        self.stderr = io.StringIO("")

    class _TimedStdout:
        def __init__(self, owner: "_DelayedOneShotProc") -> None:
            self._owner = owner
            self.closed = False
            self._idx = 0

        def __iter__(self):
            return self

        def __next__(self) -> str:
            if self.closed or self._owner._stop.is_set():
                raise StopIteration
            if self._idx >= len(self._owner._schedule):
                self._owner._rc = self._owner._returncode
                raise StopIteration
            delay, line = self._owner._schedule[self._idx]
            self._idx += 1
            if delay > 0 and self._owner._stop.wait(timeout=delay):
                raise StopIteration
            if self.closed:
                raise StopIteration
            return line

        def close(self) -> None:
            self.closed = True
            self._owner._stop.set()

    def poll(self) -> int | None:
        return self._rc

    def wait(self, timeout: float | None = None) -> int:
        if self._rc is None:
            self._rc = self._returncode
        return self._rc

    def terminate(self) -> None:
        self.terminated = True
        self._rc = -15
        self._stop.set()

    def kill(self) -> None:
        self.killed = True
        self._rc = -9
        self._stop.set()


class _TimedPersistentProc:
    """Fake persistent Popen process supporting delayed per-turn stream-json lines."""

    def __init__(self, turn_schedules: list[list[tuple[float, str]] | str]) -> None:
        self._turn_schedules = list(turn_schedules)
        self._turn_idx = 0
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._stop = threading.Event()
        self._rc: int | None = None
        self.terminated = False
        self.killed = False
        self.written_lines: list[str] = []
        self.stdin = self._Stdin(self)
        self.stdout = self._Stdout(self)
        self.stderr = io.StringIO("")

    class _Stdin:
        def __init__(self, owner: "_TimedPersistentProc") -> None:
            self._owner = owner
            self.closed = False

        def write(self, data: str) -> int:
            if self.closed:
                raise ValueError("I/O operation on closed file.")
            self._owner.written_lines.append(data)
            idx = self._owner._turn_idx
            self._owner._turn_idx += 1
            if idx < len(self._owner._turn_schedules):
                plan = self._owner._turn_schedules[idx]
                if plan != "HANG":
                    assert isinstance(plan, list)

                    def _feeder(items: list[tuple[float, str]] = plan) -> None:
                        for delay, line in items:
                            if delay > 0 and self._owner._stop.wait(timeout=delay):
                                return
                            if self._owner._stop.is_set():
                                return
                            self._owner._queue.put(line)

                    threading.Thread(target=_feeder, daemon=True).start()
            return len(data)

        def flush(self) -> None:
            if self.closed:
                raise ValueError("I/O operation on closed file.")

        def close(self) -> None:
            self.closed = True

    class _Stdout:
        def __init__(self, owner: "_TimedPersistentProc") -> None:
            self._owner = owner
            self.closed = False

        def readline(self) -> str:
            if self.closed:
                raise ValueError("I/O operation on closed file.")
            item = self._owner._queue.get()
            return "" if item is None else item

        def close(self) -> None:
            if not self.closed:
                self.closed = True
                self._owner._queue.put(None)

    def poll(self) -> int | None:
        return self._rc

    def wait(self, timeout: float | None = None) -> int:
        if self._rc is None:
            self._rc = 0
        return self._rc

    def terminate(self) -> None:
        self.terminated = True
        self._rc = -15
        self._stop.set()
        self._queue.put(None)

    def kill(self) -> None:
        self.killed = True
        self._rc = -9
        self._stop.set()
        self._queue.put(None)


class TestAgyCliSlidingWatchdogAndAntiResend(unittest.TestCase):
    def test_oneshot_sliding_watchdog_survives_beyond_idle_timeout_with_activity(self) -> None:
        schedule = [
            (0.08, json.dumps({"event": "init", "conversation_id": "conv-long-1"}) + "\n"),
            (0.08, json.dumps({"event": "step_update", "step_update": {"status": "RUNNING", "tool_info": {"name": "read_file"}}}) + "\n"),
            (0.08, json.dumps({"event": "step_update", "step_update": {"status": "RUNNING", "tool_info": {"name": "run_tests"}}}) + "\n"),
            (0.08, json.dumps({"event": "step_update", "step_update": {"text_delta": "all done"}}) + "\n"),
            (0.02, json.dumps({"event": "result", "result": {"status": "SUCCESS"}}) + "\n"),
        ]
        proc = _DelayedOneShotProc(schedule, returncode=0)
        activities: list[dict[str, Any]] = []

        with (
            mock.patch("shutil.which", return_value="/opt/agy/bin/agy"),
            mock.patch("subprocess.Popen", return_value=proc) as popen_mock,
        ):
            engine = AgyCliEngine(
                binary="agy",
                timeout=0.25,
                max_retries=2,
                on_activity=activities.append,
            )
            chunks = list(
                engine.stream_turn(
                    TurnRequest(episode_id="ep-long-1", system_prefix="sys", user_text="long task")
                )
            )

        self.assertEqual("".join(c.delta for c in chunks), "all done")
        self.assertTrue(chunks[-1].done)
        self.assertEqual(popen_mock.call_count, 1)
        self.assertTrue(any(ev.get("has_tool") for ev in activities))

    def test_persistent_sliding_watchdog_survives_beyond_idle_timeout_and_reuses_process(self) -> None:
        proc = _TimedPersistentProc(
            [
                [
                    (0.08, json.dumps({"event": "init", "conversation_id": "conv-p-long"}) + "\n"),
                    (0.08, json.dumps({"event": "step_update", "step_update": {"status": "RUNNING", "tool_info": {"name": "edit_file"}}}) + "\n"),
                    (0.08, json.dumps({"event": "step_update", "step_update": {"status": "RUNNING"}}) + "\n"),
                    (0.08, json.dumps({"event": "step_update", "step_update": {"text_delta": "turn1-long-ok"}}) + "\n"),
                    (0.02, json.dumps({"event": "result", "result": {"status": "SUCCESS"}}) + "\n"),
                ],
                [
                    (0.02, json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "turn2-reused"}}) + "\n"),
                ],
            ]
        )

        with (
            mock.patch("shutil.which", return_value="/opt/agy/bin/agy"),
            mock.patch("subprocess.Popen", return_value=proc) as popen_mock,
        ):
            engine = AgyCliEngine(binary="agy", persistent=True, timeout=0.25, max_retries=2)
            try:
                r1 = "".join(
                    c.delta
                    for c in engine.stream_turn(
                        TurnRequest(episode_id="ep-p-long", system_prefix="sys", user_text="step 1")
                    )
                )
                self.assertEqual(r1, "turn1-long-ok")
                self.assertFalse(proc.terminated)

                r2 = "".join(
                    c.delta
                    for c in engine.stream_turn(
                        TurnRequest(episode_id="ep-p-long", system_prefix="sys", user_text="step 2")
                    )
                )
                self.assertEqual(r2, "turn2-reused")
                self.assertEqual(popen_mock.call_count, 1)
                self.assertEqual(len(proc.written_lines), 2)
            finally:
                engine.close()

    def test_watchdog_timeout_does_not_retry_or_resend_message(self) -> None:
        for persistent in (False, True):
            with self.subTest(persistent=persistent):
                created: list[Any] = []

                def _spawn(*_args: Any, **_kwargs: Any) -> Any:
                    if persistent:
                        p = _TimedPersistentProc(["HANG"])
                    else:
                        p = _DelayedOneShotProc([(5.0, "")])
                    created.append(p)
                    return p

                with (
                    mock.patch("shutil.which", return_value="/opt/agy/bin/agy"),
                    mock.patch("subprocess.Popen", side_effect=_spawn) as popen_mock,
                    mock.patch("shinobu_core.engines.agy_engines.time.sleep") as sleep_mock,
                ):
                    engine = AgyCliEngine(
                        binary="agy",
                        persistent=persistent,
                        timeout=0.06,
                        max_retries=2,
                        retry_backoff_sec=0.2,
                    )
                    try:
                        with self.assertRaises(RuntimeError) as ctx:
                            list(
                                engine.stream_turn(
                                    TurnRequest(episode_id="ep-no-resend", system_prefix="", user_text="deploy")
                                )
                            )
                    finally:
                        engine.close()

                self.assertIn("agy CLI timed out after 0.1s", str(ctx.exception))
                self.assertEqual(popen_mock.call_count, 1)
                sleep_mock.assert_not_called()
                self.assertTrue(created[0].terminated)

    def test_tool_activity_midturn_error_does_not_retry_or_resend(self) -> None:
        proc = _DelayedOneShotProc(
            [
                (0.0, json.dumps({"event": "step_update", "step_update": {"status": "RUNNING", "tool_info": {"name": "write_file"}}}) + "\n"),
                (0.0, json.dumps({"event": "result", "result": {"status": "ERROR", "error": "connection reset by peer"}}) + "\n"),
            ],
            returncode=0,
        )
        with (
            mock.patch("shutil.which", return_value="/opt/agy/bin/agy"),
            mock.patch("subprocess.Popen", return_value=proc) as popen_mock,
            mock.patch("shinobu_core.engines.agy_engines.time.sleep") as sleep_mock,
        ):
            engine = AgyCliEngine(binary="agy", max_retries=2, retry_backoff_sec=0.1)
            with self.assertRaises(RuntimeError) as ctx:
                list(
                    engine.stream_turn(
                        TurnRequest(episode_id="ep-tool-err", system_prefix="", user_text="modify files")
                    )
                )
        self.assertIn("connection reset", str(ctx.exception))
        self.assertEqual(popen_mock.call_count, 1)
        sleep_mock.assert_not_called()

    def test_max_turn_timeout_enforces_hard_wall_clock_cap(self) -> None:
        noisy_schedule = [
            (0.04, json.dumps({"event": "step_update", "step_update": {"status": "RUNNING"}}) + "\n")
            for _ in range(20)
        ]
        proc = _DelayedOneShotProc(noisy_schedule, returncode=0)
        with (
            mock.patch("shutil.which", return_value="/opt/agy/bin/agy"),
            mock.patch("subprocess.Popen", return_value=proc) as popen_mock,
        ):
            engine = AgyCliEngine(
                binary="agy",
                timeout=0.3,
                max_turn_timeout=0.14,
                max_retries=2,
            )
            with self.assertRaises(RuntimeError) as ctx:
                list(
                    engine.stream_turn(
                        TurnRequest(episode_id="ep-cap", system_prefix="", user_text="infinite")
                    )
                )
        self.assertIn("max turn limit", str(ctx.exception))
        self.assertEqual(popen_mock.call_count, 1)
        self.assertTrue(proc.terminated)


class _FakeCloudFallback:
    def __init__(self) -> None:
        self.name = "fake_cloud"
        self.model = "cloud-model"
        self.stream_calls: list[TurnRequest] = []

    def stream_turn(self, req: TurnRequest):
        self.stream_calls.append(req)
        yield TurnChunk(delta=f"cloud:{req.user_text}")
        yield TurnChunk(delta="", done=True)

    def complete_json(self, system: str, prompt: str) -> dict[str, Any]:
        return {"source": "cloud"}


class _MockEdgeServer:
    def __init__(self, handler_fn) -> None:
        self._handler_fn = handler_fn
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b""
                payload = json.loads(raw.decode("utf-8")) if raw else {}
                parent._handler_fn(self, payload)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.base_url = f"http://127.0.0.1:{int(self._server.server_address[1])}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2.0)


class TestHybridRouterKeepaliveAndAntiDuplicate(unittest.TestCase):
    def test_sse_keepalive_comments_and_progress_events_survive_long_turn_without_leaking_delta(self) -> None:
        def handle(req_handler: BaseHTTPRequestHandler, _payload: dict[str, Any]) -> None:
            req_handler.send_response(200)
            req_handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
            req_handler.end_headers()
            frames = [
                (0.07, ": keepalive\n\n"),
                (0.07, 'data: {"type":"progress","status":"running tool","text":"DO NOT LEAK"}\n\n'),
                (0.07, 'data: {"event":"heartbeat","message":"still busy"}\n\n'),
                (0.07, 'data: {"delta":"final edge answer"}\n\n'),
                (0.01, "data: [DONE]\n\n"),
            ]
            for delay, frame in frames:
                time.sleep(delay)
                req_handler.wfile.write(frame.encode("utf-8"))
                req_handler.wfile.flush()

        server = _MockEdgeServer(handle)
        self.addCleanup(server.close)

        cloud = _FakeCloudFallback()
        registry = WorkerRegistry()
        registry.register(
            WorkerRecord(
                worker_id="edge_pc",
                role="edge_node",
                base_url=server.base_url,
                capabilities=("brain",),
            )
        )
        keepalives: list[dict[str, Any]] = []
        engine = HybridRouterEngine(
            cloud,
            registry,
            remote_timeout_sec=0.16,
            on_keepalive=keepalives.append,
        )

        chunks = list(
            engine.stream_turn(TurnRequest(episode_id="ep-ka", system_prefix="", user_text="long job"))
        )
        self.assertEqual("".join(c.delta for c in chunks), "final edge answer")
        self.assertEqual(len(cloud.stream_calls), 0)
        self.assertEqual(len(keepalives), 3)
        self.assertEqual([k["kind"] for k in keepalives], ["comment", "progress", "heartbeat"])
        self.assertIsNotNone(engine.last_route)
        self.assertEqual(engine.last_route["target"], "remote")
        self.assertEqual(engine.last_route["keepalive_count"], 3)

    def test_error_after_keepalive_does_not_silently_fallback_and_duplicate_to_cloud(self) -> None:
        def handle(req_handler: BaseHTTPRequestHandler, _payload: dict[str, Any]) -> None:
            req_handler.send_response(200)
            req_handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
            req_handler.end_headers()
            req_handler.wfile.write(b'data: {"event":"ack","message":"accepted"}\n\n')
            req_handler.wfile.flush()
            req_handler.wfile.write(b'data: {"error":"agy CLI timed out after 120.0s"}\n\n')
            req_handler.wfile.flush()

        server = _MockEdgeServer(handle)
        self.addCleanup(server.close)

        cloud = _FakeCloudFallback()
        registry = WorkerRegistry()
        registry.register(
            WorkerRecord(
                worker_id="edge_pc",
                role="edge_node",
                base_url=server.base_url,
                capabilities=("brain",),
            )
        )
        engine = HybridRouterEngine(cloud, registry, remote_timeout_sec=2.0, route_mode="auto")

        with self.assertRaises(RuntimeError) as ctx:
            list(
                engine.stream_turn(TurnRequest(episode_id="ep-no-dup", system_prefix="", user_text="run task"))
            )
        self.assertIn("failed after accepting turn", str(ctx.exception))
        self.assertEqual(len(cloud.stream_calls), 0)
        self.assertIsNotNone(engine.last_route)
        self.assertEqual(engine.last_route["target"], "remote_error")
        self.assertEqual(engine.last_route["keepalive_count"], 1)


class TestTelegramBridgeAckAndKeepalive(unittest.TestCase):
    TOKEN = "999888:KEEPALIVE_TEST_TOKEN"
    OWNER_ID = 424242

    def _make_bridge(
        self,
        *,
        on_chat: Any,
        ack_before_execute: bool = False,
        ack_delay_sec: float = 15.0,
        progress_heartbeat_sec: float = 45.0,
    ) -> tuple[TelegramBotBridge, list[tuple[str, dict[str, Any]]]]:
        calls: list[tuple[str, dict[str, Any]]] = []
        next_msg_id = [500]
        lock = threading.Lock()

        bridge = TelegramBotBridge(
            bot_token=self.TOKEN,
            allowed_chat_id=self.OWNER_ID,
            on_chat=on_chat,
            on_approval_decision=lambda *_a, **_kw: True,
            on_status=lambda: "ok",
            on_nodes=lambda: [],
            ack_before_execute=ack_before_execute,
            ack_delay_sec=ack_delay_sec,
            progress_heartbeat_sec=progress_heartbeat_sec,
        )

        def fake_api(
            method: str,
            payload: dict[str, Any] | None = None,
            *,
            timeout: float | None = None,
        ) -> dict[str, Any]:
            with lock:
                calls.append((method, dict(payload or {})))
                if method == "sendMessage":
                    mid = next_msg_id[0]
                    next_msg_id[0] += 1
                    return {"ok": True, "result": {"message_id": mid}}
                return {"ok": True, "result": True}

        bridge._call_json_api = fake_api  # type: ignore[method-assign]
        return bridge, calls

    def _msg_update(self, text: str, update_id: int = 10) -> dict[str, Any]:
        return {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "from": {"id": self.OWNER_ID, "is_bot": False},
                "chat": {"id": self.OWNER_ID, "type": "private"},
                "text": text,
            },
        }

    def test_ack_before_execute_and_inplace_progress_heartbeat(self) -> None:
        order: list[str] = []

        def slow_chat(text: str) -> str:
            order.append("on_chat_start")
            time.sleep(0.16)
            order.append("on_chat_end")
            return f"done:{text}"

        bridge, calls = self._make_bridge(
            on_chat=slow_chat,
            ack_before_execute=True,
            ack_delay_sec=0.0,
            progress_heartbeat_sec=0.05,
        )
        orig_api = bridge._call_json_api

        def tracked_api(method: str, payload: dict[str, Any] | None = None, *, timeout: float | None = None):
            if method == "sendMessage":
                order.append(f"send:{(payload or {}).get('text', '')[:6]}")
            return orig_api(method, payload, timeout=timeout)

        bridge._call_json_api = tracked_api  # type: ignore[method-assign]

        res = bridge.handle_update(self._msg_update("run long build"))
        self.assertEqual(res["action"], "chat")
        self.assertEqual(res["reply"], "done:run long build")
        self.assertTrue(res.get("ack_sent"))
        self.assertGreaterEqual(int(res.get("progress_updates", 0)), 1)

        # First sendMessage (ACK) MUST happen before on_chat starts.
        self.assertEqual(order[0], "send:⏳ 已收到，")
        self.assertEqual(order[1], "on_chat_start")
        self.assertEqual(order[-1], "send:done:r")

        send_msgs = [p for m, p in calls if m == "sendMessage"]
        edit_msgs = [p for m, p in calls if m == "editMessageText"]
        # Only 2 sendMessage calls: initial ACK + final reply (heartbeats edit in place).
        self.assertEqual(len(send_msgs), 2)
        self.assertGreaterEqual(len(edit_msgs), 1)
        self.assertEqual(edit_msgs[0]["message_id"], 500)
        self.assertIn("已耗时", edit_msgs[0]["text"])

    def test_delayed_ack_triggers_only_for_slow_turns(self) -> None:
        # Fast turn: zero extra ACK messages.
        fast_bridge, fast_calls = self._make_bridge(
            on_chat=lambda text: f"fast:{text}",
            ack_before_execute=False,
            ack_delay_sec=0.08,
            progress_heartbeat_sec=0.08,
        )
        res_fast = fast_bridge.handle_update(self._msg_update("hi"))
        self.assertEqual(res_fast["reply"], "fast:hi")
        self.assertNotIn("ack_sent", res_fast)
        self.assertEqual([m for m, _ in fast_calls], ["sendMessage"])

        # Slow turn: delayed ACK + in-place heartbeat + final reply.
        heartbeat_seen = threading.Event()

        def slow_chat(text: str) -> str:
            heartbeat_seen.wait(timeout=2.0)
            return f"slow:{text}"

        slow_bridge, slow_calls = self._make_bridge(
            on_chat=slow_chat,
            ack_before_execute=False,
            ack_delay_sec=0.05,
            progress_heartbeat_sec=0.05,
        )
        orig_slow_api = slow_bridge._call_json_api

        def tracked_slow_api(method: str, payload: dict[str, Any], *, timeout: float = 15.0) -> dict[str, Any]:
            res = orig_slow_api(method, payload, timeout=timeout)
            if method == "editMessageText":
                heartbeat_seen.set()
            return res

        slow_bridge._call_json_api = tracked_slow_api  # type: ignore[method-assign]
        res_slow = slow_bridge.handle_update(self._msg_update("deep analysis"))
        self.assertEqual(res_slow["reply"], "slow:deep analysis")
        self.assertTrue(res_slow.get("ack_sent"))
        send_msgs = [p for m, p in slow_calls if m == "sendMessage"]
        edit_msgs = [p for m, p in slow_calls if m == "editMessageText"]
        self.assertEqual(len(send_msgs), 2)
        self.assertIn("任务处理中", send_msgs[0]["text"])
        self.assertEqual(send_msgs[1]["text"], "slow:deep analysis")
        self.assertGreaterEqual(len(edit_msgs), 1)

    def test_timeout_error_formats_friendly_no_duplicate_notice(self) -> None:
        bridge, calls = self._make_bridge(
            on_chat=lambda _text: (_ for _ in ()).throw(
                RuntimeError("agy CLI timed out after 120.0s")
            ),
            ack_delay_sec=0.0,
            progress_heartbeat_sec=0.0,
        )
        res = bridge.handle_update(self._msg_update("heavy job"))
        self.assertEqual(res["action"], "chat_error")
        send_msgs = [p["text"] for m, p in calls if m == "sendMessage"]
        self.assertEqual(len(send_msgs), 1)
        self.assertIn("超时", send_msgs[0])
        self.assertIn("避免重复触发", send_msgs[0])

    def test_poll_once_deduplicates_stale_update_ids(self) -> None:
        seen_texts: list[str] = []
        bridge, _calls = self._make_bridge(
            on_chat=lambda text: (seen_texts.append(text), f"ok:{text}")[1],
            ack_delay_sec=0.0,
            progress_heartbeat_sec=0.0,
        )
        batches = [
            {"ok": True, "result": [self._msg_update("first", update_id=100)]},
            {
                "ok": True,
                "result": [
                    self._msg_update("first", update_id=100),
                    self._msg_update("second", update_id=101),
                ],
            },
        ]
        orig_api = bridge._call_json_api

        def fake_poll_api(method: str, payload: dict[str, Any] | None = None, *, timeout: float | None = None):
            if method == "getUpdates":
                return batches.pop(0)
            return orig_api(method, payload, timeout=timeout)

        bridge._call_json_api = fake_poll_api  # type: ignore[method-assign]

        out1 = bridge.poll_once(timeout=0, async_chat=False)
        out2 = bridge.poll_once(timeout=0, async_chat=False)
        self.assertEqual(len(out1), 1)
        self.assertEqual(len(out2), 1)
        self.assertEqual(seen_texts, ["first", "second"])


if __name__ == "__main__":
    unittest.main()
