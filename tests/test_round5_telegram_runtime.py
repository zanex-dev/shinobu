from __future__ import annotations

import logging
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shinobu_core.cloud.telegram_bridge import TelegramApiError, TelegramBotBridge
from shinobu_core.runtime.heartbeat import HeartbeatLoop
from shinobu_core.runtime.orchestrator import MemoryStore, Orchestrator
from shinobu_core.runtime.state_machine import PetStateMachine


class _FakeStreamEngine:
    """Minimal EngineAdapter double yielding controlled stream chunks."""

    def __init__(self, chunks: list[str]) -> None:
        self._chunks = list(chunks)

    def stream_turn(self, req: Any):  # noqa: ANN401
        for text in self._chunks:
            yield SimpleNamespace(delta=text, tool_calls=None)


class TestRound5TelegramBridgeFixes(unittest.TestCase):
    TOKEN = "123456:SECRET_ROUND5_TOKEN_VALUE"
    CHAT_ID = 90001

    def _make_bridge(
        self,
        *,
        on_status: Any = None,
        on_nodes: Any = None,
        on_sleep: Any = None,
        on_session: Any = None,
        on_new_session: Any = None,
        on_route: Any = None,
        on_reasoning: Any = None,
        on_approval_decision: Any = None,
        edit_error: Exception | None = None,
    ) -> tuple[TelegramBotBridge, list[tuple[str, dict[str, Any]]]]:
        calls: list[tuple[str, dict[str, Any]]] = []

        bridge = TelegramBotBridge(
            bot_token=self.TOKEN,
            allowed_chat_id=self.CHAT_ID,
            on_chat=lambda text: f"echo:{text}",
            on_approval_decision=on_approval_decision
            or (lambda approval_id, decision, **kw: {"ok": True, "id": approval_id, "decision": decision}),
            on_status=on_status or (lambda: {"state": "idle", "mood": "calm"}),
            on_nodes=on_nodes or (lambda: []),
            on_route=on_route or (lambda mode=None: {"ok": True, "mode": mode or "auto", "effective": mode or "auto"}),
            on_reasoning=on_reasoning
            or (lambda effort=None: {"ok": True, "effort": effort or "high", "effective": effort or "high"}),
            on_sleep=on_sleep,
            on_session=on_session or (lambda: {"ok": True, "episode_id": "ep_1", "turns": 2}),
            on_new_session=on_new_session,
        )

        def fake_call_json_api(method: str, payload: dict[str, Any]) -> dict[str, Any]:
            calls.append((method, dict(payload)))
            if method == "editMessageText" and edit_error is not None:
                raise edit_error
            return {"ok": True, "result": {"message_id": 777}}

        bridge._call_json_api = fake_call_json_api  # type: ignore[method-assign]
        return bridge, calls

    def _private_callback_update(self, data: str, message_id: int = 42) -> dict[str, Any]:
        return {
            "update_id": 1001,
            "callback_query": {
                "id": "cb_1001",
                "from": {"id": self.CHAT_ID, "is_bot": False},
                "data": data,
                "message": {
                    "message_id": message_id,
                    "text": "Original panel text",
                    "chat": {"id": self.CHAT_ID, "type": "private"},
                },
            },
        }

    def _private_command_update(self, text: str) -> dict[str, Any]:
        return {
            "update_id": 2001,
            "message": {
                "message_id": 55,
                "from": {"id": self.CHAT_ID, "is_bot": False},
                "chat": {"id": self.CHAT_ID, "type": "private"},
                "text": text,
            },
        }

    # ------------------------------------------------------------------
    # Contract 1: session:new fallback to _on_sleep checks dict / None / idle
    # ------------------------------------------------------------------
    def test_session_new_fallback_sleep_failure_not_misreported(self) -> None:
        bridge, calls = self._make_bridge(
            on_new_session=None,
            on_sleep=lambda: {
                "ok": False,
                "error": f"archive failed with token={self.TOKEN}",
            },
        )
        res = bridge.handle_update(self._private_callback_update("session:new"))
        self.assertTrue(res["allowed"])
        self.assertTrue(res["handled"])
        self.assertEqual(res["action"], "session_callback")
        self.assertFalse(res["ok"])

        answer_texts = [p.get("text", "") for m, p in calls if m == "answerCallbackQuery"]
        edit_texts = [p.get("text", "") for m, p in calls if m == "editMessageText"]
        self.assertTrue(answer_texts)
        self.assertTrue(edit_texts)
        self.assertIn("归档失败", answer_texts[0])
        self.assertNotIn("已归档旧对话", answer_texts[0])
        self.assertNotIn(self.TOKEN, answer_texts[0])
        self.assertIn("归档失败", edit_texts[0])
        self.assertNotIn("已归档旧对话", edit_texts[0])
        self.assertNotIn(self.TOKEN, edit_texts[0])

    def test_session_new_fallback_sleep_none_and_idle(self) -> None:
        for sleep_return in (None, {"status": "idle"}):
            with self.subTest(sleep_return=sleep_return):
                bridge, calls = self._make_bridge(
                    on_new_session=None,
                    on_sleep=lambda ret=sleep_return: ret,
                )
                res = bridge.handle_update(self._private_callback_update("session:new"))
                self.assertTrue(res["ok"])
                answer_texts = [p.get("text", "") for m, p in calls if m == "answerCallbackQuery"]
                edit_texts = [p.get("text", "") for m, p in calls if m == "editMessageText"]
                self.assertIn("无活跃对话", answer_texts[0])
                self.assertNotIn("已归档旧对话", answer_texts[0])
                self.assertNotIn("已归档旧对话", edit_texts[0])

    def test_session_new_fallback_sleep_success(self) -> None:
        bridge, calls = self._make_bridge(
            on_new_session=None,
            on_sleep=lambda: {"ok": True, "status": "consolidated"},
        )
        res = bridge.handle_update(self._private_callback_update("session:new"))
        self.assertTrue(res["ok"])
        answer_texts = [p.get("text", "") for m, p in calls if m == "answerCallbackQuery"]
        self.assertIn("已归档旧对话", answer_texts[0])

    # ------------------------------------------------------------------
    # Contract 2: 4 callback editMessageText tolerate TelegramApiError
    # ------------------------------------------------------------------
    def test_four_callbacks_tolerate_edit_message_telegram_api_error(self) -> None:
        err = TelegramApiError(
            f"Bad Request: message can't be edited (secret={self.TOKEN})"
        )
        cases = [
            ("approve:apr_123", "approval_callback"),
            ("brain:auto", "brain_callback"),
            ("think:high", "think_callback"),
            ("session:refresh", "session_callback"),
        ]
        for cb_data, expected_action in cases:
            with self.subTest(callback_data=cb_data):
                bridge, _calls = self._make_bridge(edit_error=err)
                with self.assertLogs(
                    "shinobu_core.cloud.telegram_bridge", level=logging.WARNING
                ) as cm:
                    res = bridge.handle_update(self._private_callback_update(cb_data))
                self.assertTrue(res["allowed"])
                self.assertTrue(res["handled"])
                self.assertEqual(res["action"], expected_action)
                if "updated_message" in res:
                    self.assertFalse(res["updated_message"])
                joined_logs = "\n".join(cm.output)
                self.assertIn("editMessageText failed", joined_logs)
                self.assertNotIn(self.TOKEN, joined_logs)

    # ------------------------------------------------------------------
    # Contract 3: /status and /nodes catch exceptions and redact output
    # ------------------------------------------------------------------
    def test_status_and_nodes_commands_catch_exception_and_redact(self) -> None:
        bridge, calls = self._make_bridge(
            on_status=lambda: (_ for _ in ()).throw(
                RuntimeError(f"status exploded token={self.TOKEN}")
            ),
            on_nodes=lambda: (_ for _ in ()).throw(
                RuntimeError(f"nodes exploded token={self.TOKEN}")
            ),
        )

        with self.assertLogs(
            "shinobu_core.cloud.telegram_bridge", level=logging.WARNING
        ) as cm_status:
            res_status = bridge.handle_update(self._private_command_update("/status"))
        self.assertTrue(res_status["allowed"])
        self.assertTrue(res_status["handled"])
        self.assertEqual(res_status["action"], "command_status")
        self.assertFalse(res_status["ok"])
        self.assertIn("获取状态失败", res_status["reply"])
        self.assertNotIn(self.TOKEN, res_status["reply"])
        self.assertNotIn(self.TOKEN, "\n".join(cm_status.output))

        with self.assertLogs(
            "shinobu_core.cloud.telegram_bridge", level=logging.WARNING
        ) as cm_nodes:
            res_nodes = bridge.handle_update(self._private_command_update("/nodes"))
        self.assertTrue(res_nodes["allowed"])
        self.assertTrue(res_nodes["handled"])
        self.assertEqual(res_nodes["action"], "command_nodes")
        self.assertFalse(res_nodes["ok"])
        self.assertIn("获取节点列表失败", res_nodes["reply"])
        self.assertNotIn(self.TOKEN, res_nodes["reply"])
        self.assertNotIn(self.TOKEN, "\n".join(cm_nodes.output))

        sent_texts = [p.get("text", "") for m, p in calls if m == "sendMessage"]
        self.assertEqual(len(sent_texts), 2)
        for sent in sent_texts:
            self.assertNotIn(self.TOKEN, sent)


class TestRound5OrchestratorAndStateMachineFixes(unittest.TestCase):
    # ------------------------------------------------------------------
    # Contract 4: Orchestrator.send_message resets state on GeneratorExit / BaseException
    # ------------------------------------------------------------------
    def test_orchestrator_generator_exit_during_thinking_and_speaking_resets_idle(
        self,
    ) -> None:
        now = [1000.0]

        def clock() -> float:
            return now[0]

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = MemoryStore(home / "memory.db")
            try:
                engine = _FakeStreamEngine(["hello ", "world"])
                orch = Orchestrator(home, store, engine, clock=clock)

                # Case A: close right after entering "thinking"
                gen1 = orch.send_message("first ping")
                ev1 = next(gen1)
                self.assertEqual(ev1.kind, "state_changed")
                self.assertEqual(orch._state, "thinking")
                now[0] = 1025.0
                gen1.close()
                self.assertEqual(orch._state, "idle")

                # Case B: close mid-stream while in "speaking"
                now[0] = 1050.0
                gen2 = orch.send_message("second ping")
                saw_token = False
                for ev in gen2:
                    if ev.kind == "token_delta":
                        saw_token = True
                        self.assertEqual(orch._state, "speaking")
                        break
                self.assertTrue(saw_token)
                now[0] = 1088.0
                gen2.close()
                self.assertEqual(orch._state, "idle")
                if hasattr(orch, "_last_activity_ts"):
                    self.assertEqual(orch._last_activity_ts, 1088.0)

                # Case C: BaseException (KeyboardInterrupt) injected mid-stream
                now[0] = 1100.0
                gen3 = orch.send_message("third ping")
                next(gen3)
                self.assertEqual(orch._state, "thinking")
                with self.assertRaises(KeyboardInterrupt):
                    gen3.throw(KeyboardInterrupt("client aborted"))
                self.assertEqual(orch._state, "idle")
            finally:
                store.close()

    # ------------------------------------------------------------------
    # Contract 5: PetStateMachine.transition("idle") from donut/sleepy touches activity
    # ------------------------------------------------------------------
    def test_state_machine_wake_from_sleepy_and_donut_refreshes_activity(self) -> None:
        now = [100.0]

        def clock() -> float:
            return now[0]

        sm = PetStateMachine(state="idle", mood="calm", clock=clock)
        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            donut_after_sec=180.0,
            sleepy_after_sec=900.0,
        )

        # Advance past sleepy threshold -> HeartbeatLoop puts pet to sleepy
        now[0] = 1050.0
        hb.tick_once()
        self.assertEqual(sm.state, "sleepy")
        self.assertEqual(sm.last_activity_ts, 100.0)

        # Explicitly wake back to idle (touch_activity=None): must refresh last_activity_ts
        now[0] = 1100.0
        sm.transition("idle", reason="wake_from_sleepy")
        self.assertEqual(sm.state, "idle")
        self.assertEqual(sm.last_activity_ts, 1100.0)
        self.assertEqual(sm.idle_seconds(), 0.0)

        # Next heartbeat tick shortly after must NOT bounce back to sleepy
        now[0] = 1110.0
        hb.tick_once()
        self.assertEqual(sm.state, "idle")

        # Advance past donut threshold -> donut -> wake to idle refreshes activity too
        now[0] = 1350.0
        hb.tick_once()
        self.assertEqual(sm.state, "donut")
        now[0] = 1400.0
        sm.transition("idle", reason="wake_from_donut")
        self.assertEqual(sm.state, "idle")
        self.assertEqual(sm.last_activity_ts, 1400.0)

        # Staying idle->idle (touch_activity=None) must NOT spuriously reset timer
        now[0] = 1450.0
        sm.transition("idle", reason="noop")
        self.assertEqual(sm.last_activity_ts, 1400.0)

        # Explicit touch_activity=False from sleepy must still be respected
        now[0] = 2500.0
        hb.tick_once()
        self.assertEqual(sm.state, "sleepy")
        now[0] = 2600.0
        sm.transition("idle", reason="silent_reset", touch_activity=False)
        self.assertEqual(sm.last_activity_ts, 1400.0)


if __name__ == "__main__":
    unittest.main()
