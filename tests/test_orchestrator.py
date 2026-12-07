# -*- coding: utf-8 -*-
"""Unit tests for Shinobu Orchestrator and sleep-time Consolidator."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import threading
from unittest.mock import patch
from pathlib import Path
import tempfile
import unittest

from shinobu_core.core.kernel import ShinobuKernel
from shinobu_core.engines.mock_engine import MockEngine
from shinobu_core.memory.consolidator import ConsolidationResult, consolidate_episode
from shinobu_core.memory.store import MemoryStore
from shinobu_core.protocol.engine import ToolSpec, TurnRequest
from shinobu_core.runtime.orchestrator import Orchestrator, load_soul
from shinobu_core.soul.prefix_freezer import verify_frozen


class TestOrchestratorAndConsolidator(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.home = Path(self._tmpdir.name) / "shinobu_home"
        self.store = MemoryStore(self.home / "memory.db")
        self.kernel = ShinobuKernel()

    def tearDown(self) -> None:
        self.store.close()
        self._tmpdir.cleanup()

    def test_mid_episode_soul_edit_preserves_frozen_prefix_hash(self) -> None:
        engine = MockEngine(scripted_replies=["First hello!", "Second hello!"])
        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine,
            kernel=self.kernel,
        )

        events1 = list(orch.send_message("Hi Shinobu"))
        ep1 = orch.active_prefix
        self.assertIsNotNone(ep1)
        assert ep1 is not None
        self.assertTrue(verify_frozen(ep1))

        # Mutate SOUL.md and MEMORY.md on disk while the episode is still active.
        soul_path = self.home / "soul" / "SOUL.md"
        memory_path = self.home / "soul" / "MEMORY.md"
        soul_path.write_text("# Mutated Soul\nMID_EPISODE_MUTATION_MARKER\n", encoding="utf-8")
        memory_path.write_text("# Mutated Memory\nMID_EPISODE_MEMORY_MARKER\n", encoding="utf-8")

        events2 = list(orch.send_message("Still in same episode"))
        ep2 = orch.active_prefix
        assert ep2 is not None

        self.assertEqual(ep1.episode_id, ep2.episode_id)
        self.assertEqual(ep1.sha256, ep2.sha256)
        self.assertEqual(len(engine.requests), 2)
        self.assertEqual(engine.requests[0].system_prefix, engine.requests[1].system_prefix)
        self.assertNotIn("MID_EPISODE_MUTATION_MARKER", engine.requests[1].system_prefix)
        self.assertNotIn("MID_EPISODE_MEMORY_MARKER", engine.requests[1].system_prefix)

        done1 = [e for e in events1 if e.kind == "done"][-1]
        done2 = [e for e in events2 if e.kind == "done"][-1]
        self.assertEqual(done1.payload["prefix_sha256"], done2.payload["prefix_sha256"])

        # A fresh Orchestrator resuming the same active episode must also keep DB prefix.
        orch_resumed = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine,
            kernel=self.kernel,
        )
        resumed_prefix = orch_resumed.ensure_episode(ep1.episode_id)
        self.assertEqual(resumed_prefix.sha256, ep1.sha256)
        self.assertEqual(resumed_prefix.text, ep1.text)

    def test_trailing_tool_execution_mood_and_hook_bus(self) -> None:
        hook_events: list[str] = []
        self.kernel.hooks.on("tool_call", lambda ev: hook_events.append(f"tool:{ev.payload['name']}"))
        self.kernel.hooks.on("mood_changed", lambda ev: hook_events.append(f"mood:{ev.payload['mood']}"))
        self.kernel.hooks.on("done", lambda ev: hook_events.append("done"))

        # Register an extra plugin tool on the kernel to verify merge with memory tools.
        self.kernel.register_tool(
            ToolSpec(
                name="ping_plugin",
                description="Simple ping plugin tool.",
                parameters={"type": "object", "properties": {"tag": {"type": "string"}}},
                handler=lambda tag="ok": json.dumps({"pong": tag}),
            )
        )

        def _trigger(req: TurnRequest):
            if req.history and req.history[-1].get("role") == "tool":
                return None
            return [
                {
                    "id": "call_note_1",
                    "name": "note_memory",
                    "arguments": {"key": "favorite_drink", "value": "oolong tea", "confidence": 0.95},
                },
                {
                    "id": "call_mood_1",
                    "name": "set_mood",
                    "arguments": {"mood": "cheerful", "reason": "shared tea preference"},
                },
                {
                    "id": "call_ping_1",
                    "name": "ping_plugin",
                    "arguments": {"tag": "tea"},
                },
            ]

        engine = MockEngine(
            scripted_replies=["Noted! I will remember you like oolong tea."],
            tool_trigger=_trigger,
        )
        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine,
            kernel=self.kernel,
        )

        events = list(orch.send_message("I love drinking oolong tea."))
        kinds = [e.kind for e in events]

        self.assertIn("state_changed", kinds)
        self.assertIn("tool_call", kinds)
        self.assertIn("mood_changed", kinds)
        self.assertIn("token_delta", kinds)
        self.assertEqual(kinds[-1], "done")

        # Engine called twice (initial + trailing tool follow-up) with identical frozen prefix.
        self.assertEqual(len(engine.requests), 2)
        self.assertEqual(engine.requests[0].system_prefix, engine.requests[1].system_prefix)
        self.assertEqual(engine.requests[1].history[-1]["role"], "tool")

        # Same-turn assistant tool_calls ids must match trailing role="tool" tool_call_id entries.
        hist_r2 = engine.requests[1].history
        asst_tc_msgs = [m for m in hist_r2 if m.get("role") == "assistant" and m.get("tool_calls")]
        tool_msgs = [m for m in hist_r2 if m.get("role") == "tool"]
        self.assertEqual(len(asst_tc_msgs), 1)
        declared_ids = [tc.get("id") for tc in asst_tc_msgs[0]["tool_calls"]]
        self.assertTrue(all(isinstance(cid, str) and cid for cid in declared_ids))
        self.assertEqual([m.get("tool_call_id") for m in tool_msgs], declared_ids)

        # Verify SQLite persisted append-only role="tool" turns and fact.
        ep_id = orch.active_episode_id
        assert ep_id is not None
        turns = self.store.get_turns(ep_id, limit=20)
        tool_turns = [t for t in turns if t["role"] == "tool"]
        self.assertEqual(len(tool_turns), 3)

        hits = self.store.search("oolong tea", limit=5)
        self.assertTrue(any(h.get("value") == "oolong tea" for h in hits))
        self.assertEqual(orch.mood, "cheerful")

        # Verify HookBus received events.
        self.assertIn("tool:note_memory", hook_events)
        self.assertIn("tool:set_mood", hook_events)
        self.assertIn("tool:ping_plugin", hook_events)
        self.assertIn("mood:cheerful", hook_events)
        self.assertIn("done", hook_events)

        # Next user turn must NOT inject persisted SQLite role="tool" audit rows into initial history.
        before_count = len(engine.requests)
        next_events = list(orch.send_message("What tea did I mention?"))
        self.assertEqual(next_events[-1].kind, "done")
        self.assertGreater(len(engine.requests), before_count)
        next_initial_history = engine.requests[before_count].history
        self.assertFalse(any(m.get("role") == "tool" for m in next_initial_history))

    def test_tool_loop_respects_four_round_cap(self) -> None:
        call_counter = {"n": 0}

        def _always_call_tool(req: TurnRequest):
            call_counter["n"] += 1
            return {
                "id": f"call_loop_{call_counter['n']}",
                "name": "recall_memory",
                "arguments": {"query": "loop"},
            }

        engine = MockEngine(
            scripted_replies=["fallback reply"],
            tool_trigger=_always_call_tool,
        )
        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine,
            kernel=self.kernel,
        )

        events = list(orch.send_message("Keep recalling"))
        done = [e for e in events if e.kind == "done"][-1]
        self.assertEqual(done.payload["tool_rounds"], 4)
        # 1 initial turn + 4 trailing tool follow-up turns = 5 requests max.
        self.assertEqual(len(engine.requests), 5)

    def test_sleep_consolidate_persists_journal_versions_and_loads_yesterday_next_episode(self) -> None:
        chat_engine = MockEngine(
            scripted_replies=[
                "Goodnight! Rest well.",
                "Good morning! Ready for our study plan?",
                "Second night wrap-up.",
            ]
        )
        consolidator_engine = MockEngine(
            json_replies=[
                {
                    "summary": "Discussed Rust async study plan and decided to start tomorrow morning.",
                    "new_facts": [
                        {"key": "study_topic", "value": "Rust async runtime", "confidence": 0.92}
                    ],
                    "open_loops": [
                        {
                            "label": "Review Tokio tutorial chapter 1",
                            "trigger_at": "2026-11-22T09:00:00+00:00",
                            "payload": {"priority": "high"},
                        }
                    ],
                    "memory_entries": ["User is learning Rust async runtime."],
                },
                {
                    "summary": "Completed Tokio chapter 1 walkthrough smoothly.",
                    "new_facts": [
                        {"key": "tokio_progress", "value": "chapter 1 done", "confidence": 0.9}
                    ],
                    "open_loops": [],
                    "memory_entries": ["Finished Tokio chapter 1."],
                },
            ]
        )

        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=chat_engine,
            kernel=self.kernel,
            consolidator_engine=consolidator_engine,
        )

        # Episode 1
        list(orch.send_message("I want to study Rust async tomorrow, goodnight!"))
        ep1 = orch.active_prefix
        assert ep1 is not None
        self.assertNotIn("## YESTERDAY", ep1.text)

        memory_path = self.home / "soul" / "MEMORY.md"
        original_memory_text = memory_path.read_text(encoding="utf-8")

        res1 = orch.sleep_and_consolidate(date_str="2026-11-21")
        self.assertIsInstance(res1, ConsolidationResult)
        self.assertEqual(res1.episode_id, ep1.episode_id)
        self.assertIn("Rust async study plan", res1.summary)
        self.assertEqual(len(res1.new_facts), 1)
        self.assertEqual(len(res1.open_loops), 1)
        self.assertTrue(res1.journal_path.exists())
        self.assertEqual(res1.journal_path, self.home / "journals" / "2026-11-21.md")

        # Verify journal content
        journal_text_1 = res1.journal_path.read_text(encoding="utf-8")
        self.assertIn(ep1.episode_id, journal_text_1)
        self.assertIn("Rust async study plan", journal_text_1)
        self.assertIn("Review Tokio tutorial chapter 1", journal_text_1)

        # Verify MEMORY.md versioned backup (_versions/MEMORY_v1.md) & non-destructive update
        v1_backup = self.home / "_versions" / "MEMORY_v1.md"
        self.assertTrue(v1_backup.exists())
        self.assertEqual(v1_backup.read_text(encoding="utf-8"), original_memory_text)
        updated_memory_1 = memory_path.read_text(encoding="utf-8")
        self.assertIn("User is learning Rust async runtime.", updated_memory_1)

        # Verify SQLite facts, timemap, and closed episode summary
        self.assertEqual(
            self.store.latest_closed_summary(),
            "Discussed Rust async study plan and decided to start tomorrow morning.",
        )
        due = self.store.pop_due_schedules("2026-11-22T10:00:00+00:00")
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]["label"], "Review Tokio tutorial chapter 1")
        fact_hits = self.store.search("Rust async runtime", limit=5)
        self.assertTrue(any(h.get("key") == "study_topic" for h in fact_hits))

        # Active episode cleared; next turn must open Episode 2 with YESTERDAY summary loaded
        self.assertIsNone(orch.active_episode_id)
        list(orch.send_message("Morning! Let's start."))
        ep2 = orch.active_prefix
        assert ep2 is not None
        self.assertNotEqual(ep2.episode_id, ep1.episode_id)
        self.assertNotEqual(ep2.sha256, ep1.sha256)
        self.assertIn("## YESTERDAY", ep2.text)
        self.assertIn("Discussed Rust async study plan", ep2.text)
        self.assertIn("User is learning Rust async runtime.", ep2.text)
        self.assertEqual(chat_engine.requests[-1].system_prefix, ep2.text)

        # Episode 2 consolidation must APPEND to same-day journal and create MEMORY_v2.md
        res2 = orch.sleep_and_consolidate(date_str="2026-11-21")
        v2_backup = self.home / "_versions" / "MEMORY_v2.md"
        self.assertTrue(v1_backup.exists())
        self.assertTrue(v2_backup.exists())
        self.assertEqual(v2_backup.read_text(encoding="utf-8"), updated_memory_1)

        journal_text_2 = res2.journal_path.read_text(encoding="utf-8")
        self.assertIn(ep1.episode_id, journal_text_2)
        self.assertIn(ep2.episode_id, journal_text_2)
        self.assertIn("Completed Tokio chapter 1 walkthrough smoothly.", journal_text_2)

    def test_consolidate_episode_rejects_unknown_episode(self) -> None:
        engine = MockEngine(json_replies=[{"summary": "unused"}])
        with self.assertRaises(KeyError):
            consolidate_episode(self.home, self.store, engine, "ep-does-not-exist")

    def test_idle_hooks_can_wait_for_cross_thread_cancellation(self) -> None:
        for fail in (False, True):
            with self.subTest(fail=fail), ThreadPoolExecutor(max_workers=1) as pool:
                orch = Orchestrator(self.home, self.store, MockEngine(), kernel=ShinobuKernel(home=self.home))
                observed = []
                def listen(event):
                    if event.payload.get("to") == "idle":
                        observed.append(orch._meta_lock._is_owned())
                        observed.append(pool.submit(orch.cancel_active_turns).result(timeout=0.5))
                orch.kernel.hooks.on("state_changed", listen)
                with patch.object(self.store, "append_turn_batch", side_effect=RuntimeError("injected") if fail else None,
                                  wraps=self.store.append_turn_batch):
                    if fail:
                        with self.assertRaisesRegex(RuntimeError, "injected"):
                            list(orch.send_message("error"))
                    else:
                        list(orch.send_message("normal"))
                self.assertEqual(observed, [False, 1])
                self.assertEqual((orch._in_flight_turns, orch.state), (0, "idle"))


class TestHeartbeatAutoSleep(unittest.TestCase):
    def test_auto_sleep_disabled_by_default_zero_token(self) -> None:
        import time
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        sm = PetStateMachine()
        calls = {"count": 0}
        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            on_auto_sleep=lambda: calls.__setitem__("count", calls["count"] + 1),
        )
        self.assertEqual(hb.auto_sleep_after_sec, 0.0)
        time.sleep(0.05)
        hb.tick_once()
        self.assertEqual(calls["count"], 0)

    def test_auto_sleep_triggers_once_per_idle_cycle_and_resets_after_activity(self) -> None:
        import time
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        sm = PetStateMachine()
        calls = {"count": 0}
        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            donut_after_sec=10.0,
            sleepy_after_sec=20.0,
            auto_sleep_after_sec=0.06,
            on_auto_sleep=lambda: calls.__setitem__("count", calls["count"] + 1),
        )

        # Below threshold: does not trigger
        hb.tick_once()
        self.assertEqual(calls["count"], 0)

        # Cross threshold: triggers exactly once despite repeated ticks
        time.sleep(0.08)
        hb.tick_once()
        hb.tick_once()
        hb.tick_once()
        self.assertEqual(calls["count"], 1)

        # New activity resets idle timer; next tick resets debounce flag
        sm.transition("idle", reason="user_chat", touch_activity=True)
        hb.tick_once()
        self.assertEqual(calls["count"], 1)

        # Cross threshold again in the new idle cycle: triggers once more
        time.sleep(0.08)
        hb.tick_once()
        hb.tick_once()
        self.assertEqual(calls["count"], 2)

    def test_auto_sleep_fault_isolated(self) -> None:
        import time
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        sm = PetStateMachine()
        calls = {"count": 0}

        def _failing_sleep() -> None:
            calls["count"] += 1
            raise RuntimeError("auto sleep failure")

        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            auto_sleep_after_sec=0.04,
            on_auto_sleep=_failing_sleep,
        )
        time.sleep(0.06)
        hb.tick_once()
        hb.tick_once()
        self.assertEqual(calls["count"], 1)


class TestEpisodeRecoveryAndFastReset(unittest.TestCase):
    def test_concurrent_first_turns_share_episode(self) -> None:
        import time
        orch = Orchestrator(self.home, self.store, MockEngine())
        start = threading.Barrier(2)
        def send():
            start.wait(timeout=2)
            return list(orch.send_message("first", ephemeral=True))
        def slow_load(*args, **kwargs):
            time.sleep(0.05)
            return load_soul(*args, **kwargs)
        with patch("shinobu_core.runtime.orchestrator.load_soul", side_effect=slow_load), ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(send) for _ in range(2)]
            episodes = {f.result(timeout=3)[-1].episode_id for f in futures}
        self.assertEqual((len(episodes), sum(row["status"] == "active" for row in self.store.list_episodes())), (1, 1))
        self.assertEqual(Orchestrator(self.home, self.store, MockEngine()).ensure_episode().episode_id, orch.active_episode_id)

    def test_rotation_drains_and_rejects_external_close(self) -> None:
        orch = Orchestrator(self.home, self.store, MockEngine())
        turn = orch.send_message("pending")
        ep_id = next(turn).episode_id
        with self.assertRaisesRegex(RuntimeError, "active turns in flight"):
            orch.archive_and_reset(drain_timeout_sec=0.01)
        with ThreadPoolExecutor(1) as pool:
            archived = pool.submit(orch.archive_and_reset)
            with self.assertRaises(TimeoutError):
                archived.result(timeout=0.05)
            list(turn)
            result = archived.result(timeout=2)
        self.assertEqual((result["turn_count"], self.store.count_turns(ep_id)), (2, 2))
        turn = orch.send_message("externally closed")
        ep_id = next(turn).episode_id
        self.store.close_episode(ep_id, "external")
        with self.assertRaisesRegex(RuntimeError, "episode changed or closed"):
            list(turn)
        self.assertEqual((self.store.count_turns(ep_id), orch._in_flight_turns), (0, 0))

    def test_failed_consolidation_keeps_prefix_and_reasoning(self) -> None:
        from dataclasses import replace
        orch = Orchestrator(self.home, self.store, MockEngine(), kernel=self.kernel)
        prefix = orch.ensure_episode()
        orch.set_manual_reasoning_effort("high")
        entered, resume = threading.Event(), threading.Event()
        def invalid_json(*_):
            self.assertFalse(orch._meta_lock._is_owned())
            entered.set()
            self.assertTrue(resume.wait(2))
            return "invalid-json"
        with patch.object(orch.consolidator_engine, "complete_json", side_effect=invalid_json), \
                patch.object(orch._freezer, "release") as release, patch.object(orch, "_emit_hook") as hook, ThreadPoolExecutor(2) as pool:
            sleeping = pool.submit(orch.sleep_and_consolidate)
            try:
                self.assertTrue(entered.wait(1))
                waiting = pool.submit(orch.archive_and_reset, drain_timeout_sec=0.01)
                with self.assertRaisesRegex(RuntimeError, "episode is rotating"):
                    waiting.result(timeout=0.3)
                self.assertTrue(orch._rotating)
            finally:
                resume.set()
            result = sleeping.result(timeout=1)
            self.assertEqual((orch._rotating, result.parse_failed), (False, True))
            with patch("shinobu_core.runtime.orchestrator.consolidate_episode", return_value=replace(result, parse_failed=False)):
                self.assertFalse(orch.sleep_and_consolidate().parse_failed)
            self.assertEqual((release.call_count, hook.call_count), (0, 0))
        self.assertIs(orch.active_prefix, prefix)
        self.assertEqual((self.store.get_episode(prefix.episode_id)["status"], orch.reasoning_snapshot()["manual_effort"]), ("active", "high"))
        list(orch.send_message("continue"))
        self.assertEqual(orch.active_episode_id, prefix.episode_id)

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.home = Path(self._tmpdir.name) / "shinobu_home"
        self.store = MemoryStore(self.home / "memory.db")
        self.kernel = ShinobuKernel()

    def tearDown(self) -> None:
        self.store.close()
        self._tmpdir.cleanup()

    def test_sleep_and_consolidate_recovers_active_episode_after_restart(self) -> None:
        engine1 = MockEngine(scripted_replies=["Hello before restart"])
        orch1 = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine1,
            kernel=self.kernel,
        )
        list(orch1.send_message("Hi there"))
        assert orch1.active_prefix is not None
        ep1_id = orch1.active_prefix.episode_id

        # Simulate daemon restart with a fresh Orchestrator (in-memory _active_prefix is None).
        consolidator_reply = json.dumps(
            {
                "journal": "Short test journal.",
                "summary": "Recovered episode summary",
                "facts": [],
                "timemap": [],
            }
        )
        engine2 = MockEngine(scripted_replies=[consolidator_reply])
        orch2 = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine2,
            kernel=self.kernel,
        )
        self.assertIsNone(orch2.active_prefix)

        result = orch2.sleep_and_consolidate()
        self.assertEqual(result.episode_id, ep1_id)
        self.assertIsNone(self.store.get_active_episode())

        # Calling again when no active episode exists still raises RuntimeError.
        with self.assertRaisesRegex(RuntimeError, "No active episode to consolidate"):
            orch2.sleep_and_consolidate()

    def test_archive_and_reset_fast_closes_without_llm_and_recovers_after_restart(self) -> None:
        engine1 = MockEngine(scripted_replies=["First reply", "Second reply"])
        orch1 = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine1,
            kernel=self.kernel,
        )

        # Idle when no active episode exists.
        idle_res = orch1.archive_and_reset()
        self.assertEqual(
            idle_res,
            {"status": "idle", "closed_episode_id": None, "turn_count": 0},
        )

        # Send a turn, verify store active episode + turn count.
        list(orch1.send_message("Save this history"))
        assert orch1.active_prefix is not None
        ep1_id = orch1.active_prefix.episode_id
        active_row = self.store.get_active_episode()
        self.assertIsNotNone(active_row)
        assert active_row is not None
        self.assertEqual(active_row["id"], ep1_id)
        self.assertEqual(self.store.count_turns(ep1_id), 2)

        # Simulate restart and fast-archive without calling LLM.
        engine_unused = MockEngine(scripted_replies=[])
        orch2 = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine_unused,
            kernel=self.kernel,
        )
        archived_res = orch2.archive_and_reset(summary="  自定义快速归档  ")
        self.assertEqual(
            archived_res,
            {"status": "archived", "closed_episode_id": ep1_id, "turn_count": 2},
        )
        self.assertEqual(len(engine_unused.requests), 0)
        self.assertIsNone(self.store.get_active_episode())
        self.assertEqual(len(self.store.get_turns(ep1_id)), 2)
        self.assertEqual(self.store.latest_closed_summary(), "自定义快速归档")

        # Next turn opens a fresh episode, and default summary falls back to (手动快速归档).
        orch1._active_prefix = None
        list(orch1.send_message("Fresh start"))
        assert orch1.active_prefix is not None
        ep2_id = orch1.active_prefix.episode_id
        self.assertNotEqual(ep2_id, ep1_id)

        default_res = orch1.archive_and_reset()
        self.assertEqual(default_res["status"], "archived")
        self.assertEqual(default_res["closed_episode_id"], ep2_id)
        self.assertEqual(default_res["turn_count"], 2)
        self.assertEqual(self.store.latest_closed_summary(), "(手动快速归档)")


class TestZeroCacheBreakAutoRecall(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.home = Path(self._tmpdir.name) / "shinobu_home"
        self.store = MemoryStore(self.home / "memory.db")
        self.kernel = ShinobuKernel()

    def tearDown(self) -> None:
        self.store.close()
        self._tmpdir.cleanup()

    def test_extract_recall_queries_filters_smalltalk_and_extracts_keywords(self) -> None:
        from shinobu_core.runtime.orchestrator import _extract_recall_queries

        for msg in ("", "   ", "嗯", "好的！", "hi", "Hello!", "谢谢", "在吗？"):
            self.assertEqual(_extract_recall_queries(msg), [], f"should skip smalltalk: {msg!r}")

        zh_q = _extract_recall_queries("你还记得我之前说过喜欢喝乌龙茶吗？")
        self.assertIn("乌龙茶", zh_q)
        self.assertLessEqual(len(zh_q), 3)

        mix_q = _extract_recall_queries("上次聊的 Rust async runtime 进度如何？")
        self.assertTrue(any(q.lower() == "rust" for q in mix_q))
        self.assertLessEqual(len(mix_q), 3)

    def test_auto_recall_preserves_prefix_hash_keeps_sqlite_raw_and_skips_active_turns(self) -> None:
        # Seed a closed historical episode with both a fact (via note_memory) and a past turn.
        def _seed_fact(req: TurnRequest):
            if req.history and req.history[-1].get("role") == "tool":
                return None
            return {
                "id": "call_seed_tea",
                "name": "note_memory",
                "arguments": {"key": "favorite_tea", "value": "凤凰单丛乌龙茶", "confidence": 0.95},
            }

        seed_engine = MockEngine(scripted_replies=["记住啦！"], tool_trigger=_seed_fact)
        seed_orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=seed_engine,
            kernel=self.kernel,
        )
        list(seed_orch.send_message("我最喜欢在下午泡一壶凤凰单丛乌龙茶。"))
        seed_orch.archive_and_reset(summary="聊到了下午喜欢喝凤凰单丛乌龙茶")

        engine = MockEngine(scripted_replies=["好的", "当然记得凤凰单丛乌龙茶！", "明白", "收到"])
        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine,
            kernel=self.kernel,
        )

        # Turn 1: short smalltalk -> establishes active episode & frozen prefix, no recall injected.
        events1 = list(orch.send_message("hi"))
        ep_prefix = orch.active_prefix
        assert ep_prefix is not None
        sha_before = ep_prefix.sha256
        prefix_before = ep_prefix.text
        self.assertEqual(engine.requests[0].user_text, "hi")
        done1 = [e for e in events1 if e.kind == "done"][-1]
        self.assertEqual(done1.payload["prefix_sha256"], sha_before)

        # Turn 2: relevant query -> receives recall block while frozen prefix SHA-256 & SQLite stay clean.
        raw_query = "你还记得我之前喜欢喝的乌龙茶吗？"
        events2 = list(orch.send_message(raw_query))
        ep_prefix_after = orch.active_prefix
        assert ep_prefix_after is not None
        self.assertEqual(ep_prefix_after.sha256, sha_before)
        self.assertEqual(engine.requests[1].system_prefix, prefix_before)
        done2 = [e for e in events2 if e.kind == "done"][-1]
        self.assertEqual(done2.payload["prefix_sha256"], sha_before)

        sent_user_text = engine.requests[1].user_text
        self.assertTrue(sent_user_text.startswith(raw_query))
        self.assertIn("[Auto Memory Recall (read-only hints)]", sent_user_text)
        self.assertIn("凤凰单丛乌龙茶", sent_user_text)

        # SQLite must store ONLY raw user text, never recall hints.
        active_turns = self.store.get_turns(ep_prefix.episode_id, limit=20)
        user_turns = [t["content"] for t in active_turns if t["role"] == "user"]
        self.assertIn(raw_query, user_turns)
        self.assertTrue(all("[Auto Memory Recall" not in content for content in user_turns))

        # Turn 3 & 4: active episode's own turns must NOT be echoed back via auto recall.
        list(orch.send_message("本轮专属暗号ALPHA999"))
        list(orch.send_message("再提一下本轮专属暗号ALPHA999"))
        self.assertNotIn("[Auto Memory Recall", engine.requests[3].user_text)
        self.assertEqual(engine.requests[3].user_text, "再提一下本轮专属暗号ALPHA999")

    def test_auto_recall_respects_disable_flag_max_chars_tool_loop_and_error_isolation(self) -> None:
        from shinobu_core.runtime.orchestrator import _build_auto_recall_block

        def _seed_facts(req: TurnRequest):
            if req.history and req.history[-1].get("role") == "tool":
                return None
            return [
                {
                    "id": "call_seed_1",
                    "name": "note_memory",
                    "arguments": {
                        "key": "project_codename",
                        "value": "NebulaHyperion" + ("X" * 260),
                        "confidence": 0.99,
                    },
                },
                {
                    "id": "call_seed_2",
                    "name": "note_memory",
                    "arguments": {
                        "key": "project_owner",
                        "value": "NebulaHyperion lead architect",
                        "confidence": 0.92,
                    },
                },
            ]

        seed_engine = MockEngine(scripted_replies=["Noted!"], tool_trigger=_seed_facts)
        seed_orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=seed_engine,
            kernel=self.kernel,
        )
        list(seed_orch.send_message("Remember NebulaHyperion project details."))
        seed_orch.archive_and_reset(summary="NebulaHyperion kickoff")

        # 1) auto_recall_limit=0 completely disables recall.
        eng_off = MockEngine(scripted_replies=["ok"])
        orch_off = Orchestrator(
            home=self.home,
            store=self.store,
            engine=eng_off,
            kernel=self.kernel,
            auto_recall_limit=0,
        )
        list(orch_off.send_message("Check NebulaHyperion status"))
        self.assertEqual(eng_off.requests[0].user_text, "Check NebulaHyperion status")

        # 2) auto_recall_max_chars truncates recall block strictly within budget.
        block = _build_auto_recall_block(
            self.store,
            "Check NebulaHyperion status",
            active_episode_id="ep-current",
            limit=4,
            max_chars=120,
        )
        self.assertTrue(block.startswith("\n\n[Auto Memory Recall (read-only hints)]\n- "))
        self.assertLessEqual(len(block), 120)

        # 3) Tool loop keeps working_history user message clean (without recall block).
        def _trigger_once(req: TurnRequest):
            if req.history and req.history[-1].get("role") == "tool":
                return None
            return {
                "id": "call_recall_check",
                "name": "recall_memory",
                "arguments": {"query": "NebulaHyperion"},
            }

        eng_tool = MockEngine(scripted_replies=["Done checking."], tool_trigger=_trigger_once)
        orch_tool = Orchestrator(
            home=self.home,
            store=self.store,
            engine=eng_tool,
            kernel=self.kernel,
            auto_recall_limit=2,
            auto_recall_max_chars=160,
        )
        raw_msg = "Inspect NebulaHyperion details"
        list(orch_tool.send_message(raw_msg))
        self.assertEqual(len(eng_tool.requests), 2)
        self.assertIn("[Auto Memory Recall (read-only hints)]", eng_tool.requests[0].user_text)
        self.assertEqual(eng_tool.requests[1].user_text, "")
        hist_users = [m["content"] for m in eng_tool.requests[1].history if m.get("role") == "user"]
        self.assertIn(raw_msg, hist_users)
        self.assertTrue(all("[Auto Memory Recall" not in c for c in hist_users))

        # 4) Store error fails silently without raising.
        class _BrokenStore:
            def search(self, query: str, limit: int = 6):
                raise RuntimeError("fts5 broken")

        self.assertEqual(
            _build_auto_recall_block(
                _BrokenStore(),  # type: ignore[arg-type]
                "Inspect NebulaHyperion details",
                active_episode_id="ep-current",
                limit=4,
                max_chars=480,
            ),
            "",
        )


class TestHeartbeatDailyBriefing(unittest.TestCase):
    def test_daily_briefing_disabled_by_default_zero_overhead(self) -> None:
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        sm = PetStateMachine()
        builder_calls = {"count": 0}
        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            briefing_builder=lambda: (
                builder_calls.__setitem__("count", builder_calls["count"] + 1) or "should not run"
            ),
        )
        self.assertIsNone(hb.daily_briefing_hour)
        events = hb.tick_once("2026-11-23T01:05:00Z")
        self.assertFalse(
            any(e.kind == "bubble" and e.payload.get("source") == "briefing" for e in events)
        )
        self.assertEqual(builder_calls["count"], 0)

    def test_daily_briefing_triggers_once_per_day_at_target_local_hour(self) -> None:
        from shinobu_core.protocol.events import EventKind
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        sm = PetStateMachine()
        published: list[object] = []
        calls = {"count": 0}

        def _build() -> str:
            calls["count"] += 1
            return f"早安简报 #{calls['count']}"

        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            publish=published.append,
            daily_briefing_hour=9,
            tz_offset_hours=8.0,
            briefing_builder=_build,
        )

        # 08:30+08:00 -> not target hour
        ev_early = hb.tick_once("2026-11-23T00:30:00Z")
        self.assertEqual(calls["count"], 0)
        self.assertFalse(any(e.payload.get("source") == "briefing" for e in ev_early))

        # 09:05+08:00 -> triggers exactly once
        ev_hit = hb.tick_once("2026-11-23T01:05:00Z")
        briefings = [
            e for e in ev_hit if e.kind == EventKind.BUBBLE and e.payload.get("source") == "briefing"
        ]
        self.assertEqual(len(briefings), 1)
        self.assertEqual(briefings[0].payload["label"], "daily_briefing")
        self.assertEqual(briefings[0].payload["text"], "早安简报 #1")
        self.assertEqual(calls["count"], 1)
        self.assertIn(briefings[0], published)

        # 09:40+08:00 same day -> deduplicated
        ev_dup = hb.tick_once("2026-11-23T01:40:00Z")
        self.assertFalse(any(e.payload.get("source") == "briefing" for e in ev_dup))
        self.assertEqual(calls["count"], 1)

        # Next day 09:01+08:00 -> triggers once for the new day
        ev_next_day = hb.tick_once("2026-11-24T01:01:00Z")
        briefings_next = [
            e
            for e in ev_next_day
            if e.kind == EventKind.BUBBLE and e.payload.get("source") == "briefing"
        ]
        self.assertEqual(len(briefings_next), 1)
        self.assertEqual(briefings_next[0].payload["text"], "早安简报 #2")
        self.assertEqual(calls["count"], 2)

    def test_daily_briefing_validation_none_and_fault_isolation(self) -> None:
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        sm = PetStateMachine()
        with self.assertRaises(ValueError):
            HeartbeatLoop(store=None, state_machine=sm, daily_briefing_hour=24)
        with self.assertRaises(ValueError):
            HeartbeatLoop(store=None, state_machine=sm, daily_briefing_hour=-1)

        # Builder returning None emits no briefing event
        hb_none = HeartbeatLoop(
            store=None,
            state_machine=sm,
            daily_briefing_hour=8,
            tz_offset_hours=8.0,
            briefing_builder=lambda: None,
        )
        ev_none = hb_none.tick_once("2026-11-23T00:10:00Z")
        self.assertFalse(any(e.payload.get("source") == "briefing" for e in ev_none))

        # Fault-isolated builder failure does not crash tick or repeat on same day
        err_calls = {"count": 0}

        def _boom() -> str:
            err_calls["count"] += 1
            raise RuntimeError("briefing builder exploded")

        hb_err = HeartbeatLoop(
            store=None,
            state_machine=sm,
            daily_briefing_hour=8,
            tz_offset_hours=8.0,
            briefing_builder=_boom,
        )
        hb_err.tick_once("2026-11-23T00:10:00Z")
        hb_err.tick_once("2026-11-23T00:20:00Z")
        self.assertEqual(err_calls["count"], 1)

        # Default zero-token builder (briefing_builder=None) emits a valid briefing
        hb_default = HeartbeatLoop(
            store=None,
            state_machine=sm,
            daily_briefing_hour=8,
            tz_offset_hours=8.0,
        )
        ev_def = hb_default.tick_once("2026-11-23T00:15:00Z")
        def_briefings = [e for e in ev_def if e.payload.get("source") == "briefing"]
        self.assertEqual(len(def_briefings), 1)
        self.assertEqual(def_briefings[0].payload["label"], "daily_briefing")
        self.assertIn("2026-11-23", def_briefings[0].payload["text"])


class TestHeartbeatAutoArchive(unittest.TestCase):
    def test_auto_archive_disabled_by_default_zero_token(self) -> None:
        import time
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        sm = PetStateMachine()
        calls = {"count": 0}
        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            on_auto_archive=lambda: calls.__setitem__("count", calls["count"] + 1),
        )
        self.assertEqual(hb.auto_archive_after_sec, 0.0)
        time.sleep(0.05)
        hb.tick_once()
        self.assertEqual(calls["count"], 0)

    def test_auto_archive_triggers_independently_and_resets_after_activity(self) -> None:
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        now = {"t": 100.0}
        sm = PetStateMachine(clock=lambda: now["t"])
        archive_calls = {"count": 0}
        sleep_calls = {"count": 0}
        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            donut_after_sec=10.0,
            sleepy_after_sec=20.0,
            auto_archive_after_sec=30.0,
            on_auto_archive=lambda: archive_calls.__setitem__(
                "count", archive_calls["count"] + 1
            ),
            auto_sleep_after_sec=120.0,
            on_auto_sleep=lambda: sleep_calls.__setitem__(
                "count", sleep_calls["count"] + 1
            ),
        )

        hb.tick_once()
        self.assertEqual(archive_calls["count"], 0)
        self.assertEqual(sleep_calls["count"], 0)

        # Cross archive threshold first (sleep threshold not reached yet)
        now["t"] += 35.0
        hb.tick_once()
        hb.tick_once()
        self.assertEqual(archive_calls["count"], 1)
        self.assertEqual(sleep_calls["count"], 0)

        # Cross sleep threshold too: sleep fires once, archive does not double-fire
        now["t"] += 90.0
        hb.tick_once()
        hb.tick_once()
        self.assertEqual(archive_calls["count"], 1)
        self.assertEqual(sleep_calls["count"], 1)

        # Activity resets both debounce flags
        sm.transition("idle", reason="user_chat", touch_activity=True)
        hb.tick_once()
        now["t"] += 35.0
        hb.tick_once()
        self.assertEqual(archive_calls["count"], 2)
        self.assertEqual(sleep_calls["count"], 1)

    def test_auto_archive_fault_isolated(self) -> None:
        import time
        from shinobu_core.runtime.heartbeat import HeartbeatLoop
        from shinobu_core.runtime.state_machine import PetStateMachine

        sm = PetStateMachine()
        calls = {"count": 0}

        def _boom() -> None:
            calls["count"] += 1
            raise RuntimeError("auto archive failure")

        hb = HeartbeatLoop(
            store=None,
            state_machine=sm,
            auto_archive_after_sec=0.04,
            on_auto_archive=_boom,
        )
        time.sleep(0.06)
        hb.tick_once()
        hb.tick_once()
        self.assertEqual(calls["count"], 1)


class TestEpisodeReasoningRatchetAndIdleArchive(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.home = Path(self._tmpdir.name) / "shinobu_home"
        self.store = MemoryStore(self.home / "memory.db")
        self.kernel = ShinobuKernel()

    def tearDown(self) -> None:
        self.store.close()
        self._tmpdir.cleanup()

    def _make_recording_engine(self, *, emit_tool_on_first_round: bool = False):
        from shinobu_core.protocol.engine import TurnChunk, TurnRequest

        class _RecordingEngine:
            def __init__(self) -> None:
                self.requests: list[TurnRequest] = []
                self._tool_emitted = False

            def stream_turn(self, req: TurnRequest):
                self.requests.append(req)
                if emit_tool_on_first_round and not self._tool_emitted and req.tools:
                    self._tool_emitted = True
                    tool_name = req.tools[0].name
                    probe = TurnChunk()
                    if hasattr(probe, "tool_calls"):
                        yield TurnChunk(
                            tool_calls=[
                                {"id": "tc-1", "name": tool_name, "arguments": {}}
                            ]
                        )
                    else:
                        yield TurnChunk(
                            tool_call={"id": "tc-1", "name": tool_name, "arguments": {}}
                        )
                    return
                yield TurnChunk(delta="ok")

        return _RecordingEngine()

    def _make_consolidator_engine(self):
        from shinobu_core.protocol.engine import TurnChunk, TurnRequest

        class _ConsolidatorEngine:
            def __init__(self) -> None:
                self.calls = 0

            def complete_json(self, system_prompt: str, user_prompt: str) -> dict:
                self.calls += 1
                return {
                    "summary": "consolidated",
                    "journal": "ok",
                    "facts": [],
                    "memory_md": "",
                }

            def stream_turn(self, req: TurnRequest):
                self.calls += 1
                yield TurnChunk(
                    delta='{"summary":"consolidated","journal":"ok","facts":[],"memory_md":""}'
                )

        return _ConsolidatorEngine()

    def test_default_without_classifier_zero_drift(self) -> None:
        from shinobu_core.runtime.orchestrator import Orchestrator

        engine = self._make_recording_engine()
        orch = Orchestrator(self.home, self.store, engine, kernel=self.kernel)

        events = list(orch.send_message("hello world"))
        self.assertTrue(any(e.kind == "done" for e in events))
        self.assertEqual(len(engine.requests), 1)
        self.assertEqual(engine.requests[0].reasoning_effort, "")
        snap = orch.reasoning_snapshot()
        self.assertEqual(snap["mode"], "default")
        self.assertEqual(snap["effective_effort"], "")
        self.assertEqual(snap["manual_effort"], "")

    def test_monotonic_ratchet_and_prefix_sha256_immutable(self) -> None:
        from shinobu_core.runtime.classifier import ClassificationResult
        from shinobu_core.runtime.orchestrator import Orchestrator

        planned = ["low", "medium", "low", "high", "low"]

        class _ScriptedClassifier:
            min_effort = "low"
            max_effort = "high"

            def __init__(self) -> None:
                self.calls: list[tuple[str, str]] = []

            def classify(self, user_text: str, *, current_effort: str = "low", recent_context: str = ""):
                idx = len(self.calls)
                self.calls.append((user_text, current_effort))
                tier = planned[idx]
                return ClassificationResult(
                    effort=tier,
                    backend="stub",
                    elapsed_ms=2,
                    upgraded=False,
                    reason=f"step-{idx}",
                )

        engine = self._make_recording_engine()
        cls = _ScriptedClassifier()
        orch = Orchestrator(
            self.home,
            self.store,
            engine,
            kernel=self.kernel,
            classifier=cls,
        )

        done_hashes: list[str] = []
        for idx in range(len(planned)):
            evs = list(orch.send_message(f"prompt-{idx}"))
            done = [e for e in evs if e.kind == "done"][-1]
            done_hashes.append(done.payload["prefix_sha256"])

        self.assertEqual(
            [r.reasoning_effort for r in engine.requests],
            ["low", "medium", "medium", "high", "high"],
        )
        # Prefix SHA-256 and frozen system_prefix must never change across upgrades
        self.assertEqual(len(set(done_hashes)), 1)
        self.assertEqual(len({r.system_prefix for r in engine.requests}), 1)
        snap = orch.reasoning_snapshot()
        self.assertEqual(snap["mode"], "auto")
        self.assertEqual(snap["episode_effort"], "high")
        self.assertEqual(snap["effective_effort"], "high")
        self.assertEqual(snap["manual_effort"], "")
        self.assertIsNotNone(snap["last_classification"])
        self.assertEqual(snap["last_classification"]["effort"], "high")

    def test_tool_continuation_reuses_round0_effort_without_reclassifying(self) -> None:
        from shinobu_core.runtime.classifier import ClassificationResult
        from shinobu_core.runtime.orchestrator import Orchestrator

        class _CountingClassifier:
            min_effort = "low"
            max_effort = "high"

            def __init__(self) -> None:
                self.count = 0

            def classify(self, user_text: str, *, current_effort: str = "low"):
                self.count += 1
                return ClassificationResult(
                    effort="medium",
                    backend="stub",
                    elapsed_ms=1,
                    upgraded=True,
                )

        engine = self._make_recording_engine(emit_tool_on_first_round=True)
        cls = _CountingClassifier()
        orch = Orchestrator(
            self.home,
            self.store,
            engine,
            kernel=self.kernel,
            classifier=cls,
        )

        list(orch.send_message("check memory tool"))
        self.assertEqual(cls.count, 1)
        self.assertEqual(len(engine.requests), 2)
        self.assertEqual(
            [r.reasoning_effort for r in engine.requests],
            ["medium", "medium"],
        )

    def test_manual_lock_bypass_and_auto_recovery_on_episode_rotations(self) -> None:
        from shinobu_core.runtime.classifier import ClassificationResult
        from shinobu_core.runtime.orchestrator import Orchestrator

        class _ConstantMediumClassifier:
            min_effort = "low"
            max_effort = "high"

            def __init__(self) -> None:
                self.count = 0

            def classify(self, user_text: str, *, current_effort: str = "low"):
                self.count += 1
                return ClassificationResult(
                    effort="medium",
                    backend="stub",
                    elapsed_ms=1,
                    upgraded=True,
                )

        engine = self._make_recording_engine()
        consolidator = self._make_consolidator_engine()
        cls = _ConstantMediumClassifier()
        resets: list[dict] = []
        orch = Orchestrator(
            self.home,
            self.store,
            engine,
            kernel=self.kernel,
            consolidator_engine=consolidator,
            classifier=cls,
            on_episode_reset=lambda payload: resets.append(payload),
        )

        # Manual lock before first turn must bypass classifier and survive initial ensure_episode
        self.assertEqual(orch.set_manual_reasoning_effort("high"), "high")
        list(orch.send_message("first locked message"))
        self.assertEqual(cls.count, 0)
        self.assertEqual(engine.requests[-1].reasoning_effort, "high")
        self.assertEqual(orch.reasoning_snapshot()["mode"], "manual")

        # Clearing manual lock with "auto" / "default" / "" restores automatic classification
        self.assertEqual(orch.set_manual_reasoning_effort("auto"), "")
        self.assertEqual(orch.reasoning_snapshot()["mode"], "auto")
        list(orch.send_message("back to auto"))
        self.assertEqual(cls.count, 1)
        self.assertEqual(engine.requests[-1].reasoning_effort, "medium")

        # archive_and_reset clears manual lock, resets episode_effort to low, and fires callback
        orch.set_manual_reasoning_effort("high")
        orch.archive_and_reset(summary="manual test")
        self.assertEqual(orch.reasoning_snapshot()["mode"], "auto")
        self.assertEqual(orch.reasoning_snapshot()["manual_effort"], "")
        self.assertEqual(orch.reasoning_snapshot()["episode_effort"], "low")
        self.assertEqual(len(resets), 1)
        self.assertEqual(resets[-1]["reason"], "archive_and_reset")

        # sleep_and_consolidate also resets manual lock and episode_effort
        list(orch.send_message("turn before sleep"))
        orch.set_manual_reasoning_effort("high")
        orch.sleep_and_consolidate()
        self.assertEqual(orch.reasoning_snapshot()["manual_effort"], "")
        self.assertEqual(orch.reasoning_snapshot()["episode_effort"], "low")
        self.assertEqual(len(resets), 2)
        self.assertEqual(resets[-1]["reason"], "sleep_and_consolidate")

        # Explicit episode_id switch resets manual lock and episode_effort
        ep1 = orch.ensure_episode("ep-switch-1")
        self.assertEqual(ep1.episode_id, "ep-switch-1")
        orch.set_manual_reasoning_effort("high")
        ep2 = orch.ensure_episode("ep-switch-2")
        self.assertEqual(ep2.episode_id, "ep-switch-2")
        self.assertEqual(orch.reasoning_snapshot()["manual_effort"], "")
        self.assertEqual(orch.reasoning_snapshot()["episode_effort"], "low")
        self.assertEqual(len(resets), 3)
        self.assertEqual(resets[-1]["reason"], "episode_switch")

    def test_inactivity_30min_zero_token_archive_and_restart_db_fallback(self) -> None:
        from datetime import UTC, datetime, timedelta
        from shinobu_core.runtime.classifier import ClassificationResult
        from shinobu_core.runtime.orchestrator import Orchestrator

        class _RealishClassifier:
            min_effort = "low"
            max_effort = "high"

            def __init__(self, tiers: list[str]) -> None:
                self._tiers = list(tiers)
                self.count = 0

            def classify(self, user_text: str, *, current_effort: str = "low"):
                tier = self._tiers[min(self.count, len(self._tiers) - 1)]
                self.count += 1
                return ClassificationResult(
                    effort=tier,
                    backend="stub",
                    elapsed_ms=1,
                    upgraded=False,
                )

        now = [1000.0]
        engine = self._make_recording_engine()
        consolidator = self._make_consolidator_engine()
        cls = _RealishClassifier(["high", "low"])
        resets: list[dict] = []
        orch = Orchestrator(
            self.home,
            self.store,
            engine,
            kernel=self.kernel,
            consolidator_engine=consolidator,
            classifier=cls,
            inactivity_archive_sec=1800.0,
            on_episode_reset=lambda payload: resets.append(payload),
            clock=lambda: now[0],
        )

        # Empty active episode (0 turns) must NOT archive even if time advances
        orch.ensure_episode("ep-empty-check")
        now[0] += 3600.0
        self.assertIsNone(orch.check_and_archive_inactive())
        self.assertEqual(orch.active_episode_id, "ep-empty-check")

        # Send a complex message -> ratchets to high; lock manual effort as well
        list(orch.send_message("complex architecture analysis"))
        first_ep = orch.active_episode_id
        self.assertEqual(first_ep, "ep-empty-check")
        self.assertEqual(engine.requests[-1].reasoning_effort, "high")
        orch.set_manual_reasoning_effort("high")

        # 29m59s later -> still active, no archive
        now[0] += 1799.0
        self.assertIsNone(orch.check_and_archive_inactive())
        self.assertEqual(orch.active_episode_id, first_ep)

        # 30m00s reached -> send_message lazily archives old episode (0 consolidator calls)
        # and starts a fresh episode reset back to auto/low
        now[0] += 1.0
        list(orch.send_message("hi"))
        second_ep = orch.active_episode_id
        self.assertIsNotNone(second_ep)
        self.assertNotEqual(second_ep, first_ep)
        self.assertEqual(consolidator.calls, 0)
        closed_row = self.store.get_episode(first_ep)
        self.assertEqual(closed_row["status"], "closed")
        self.assertEqual(closed_row["summary"], "(超时无活跃自动归档)")
        self.assertEqual(engine.requests[-1].reasoning_effort, "low")
        self.assertEqual(orch.reasoning_snapshot()["mode"], "auto")
        self.assertEqual(orch.reasoning_snapshot()["manual_effort"], "")
        self.assertEqual(len(resets), 1)

        # Cross-restart SQLite created_at UTC fallback (new Orchestrator without mono state)
        stale_ts = (
            (datetime.now(UTC) - timedelta(minutes=35))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        self.store._conn.execute(
            "UPDATE turns SET created_at = ? WHERE episode_id = ?",
            (stale_ts, second_ep),
        )
        self.store._conn.commit()

        orch_restarted = Orchestrator(
            self.home,
            self.store,
            engine,
            kernel=self.kernel,
            inactivity_archive_sec=1800.0,
        )
        archived = orch_restarted.check_and_archive_inactive()
        self.assertIsNotNone(archived)
        self.assertEqual(archived["status"], "archived")
        self.assertEqual(archived["closed_episode_id"], second_ep)
        self.assertEqual(self.store.get_episode(second_ep)["status"], "closed")

    def test_integration_with_real_model_complexity_classifier(self) -> None:
        from shinobu_core.runtime.classifier import ModelComplexityClassifier
        from shinobu_core.runtime.orchestrator import Orchestrator

        calls = {"n": 0}

        def _fake_agy_call(prompt: str) -> str:
            calls["n"] += 1
            return "high" if "分布式" in prompt else "medium"

        real_cls = ModelComplexityClassifier(
            backend="agy",
            agy_callable=_fake_agy_call,
            min_effort="low",
            max_effort="high",
        )
        engine = self._make_recording_engine()
        orch = Orchestrator(
            self.home,
            self.store,
            engine,
            kernel=self.kernel,
            classifier=real_cls,
        )

        # Smalltalk short-circuits at 0ms without invoking backend -> stays low
        list(orch.send_message("好的"))
        self.assertEqual(calls["n"], 0)
        self.assertEqual(engine.requests[-1].reasoning_effort, "low")

        # Medium task upgrades to medium
        list(orch.send_message("帮我对比一下这两个排序算法的时间复杂度"))
        self.assertEqual(calls["n"], 1)
        self.assertEqual(engine.requests[-1].reasoning_effort, "medium")

        # Complex task upgrades to high
        list(orch.send_message("请设计一个高并发分布式共识协议的状态机"))
        self.assertEqual(calls["n"], 2)
        self.assertEqual(engine.requests[-1].reasoning_effort, "high")

        # Ceiling short-circuits at 0ms without invoking backend -> remains high
        list(orch.send_message("顺便再给我讲一个更长的技术背景故事"))
        self.assertEqual(calls["n"], 2)
        self.assertEqual(engine.requests[-1].reasoning_effort, "high")

    def test_superseded_builtin_tools_and_skip_auto_recall(self) -> None:
        # Seed a closed episode with searchable memory so legacy auto-recall would normally trigger.
        seed_orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=MockEngine(scripted_replies=["记住你喜欢乌龙茶啦"]),
            kernel=ShinobuKernel(),
        )
        list(seed_orch.send_message("我喜欢喝冷泡乌龙茶和抹茶拿铁"))
        seed_orch.archive_and_reset(summary="聊了乌龙茶喜好")

        class _SupersededPlugin:
            name = "mock_memory_extension"
            superseded_builtin_tools = ("recall_memory", "note_memory", "set_mood")

        self.kernel.attach_plugin("mock_memory_extension", _SupersededPlugin())
        self.kernel.register_tool(
            ToolSpec(
                name="ext_hybrid_recall",
                description="External hybrid recall tool.",
                parameters={"type": "object", "properties": {}},
                handler=lambda: "ok",
            )
        )

        engine = MockEngine(scripted_replies=["好的，记住乌龙茶了！"])
        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine,
            kernel=self.kernel,
        )

        list(orch.send_message("我之前喜欢喝什么乌龙茶？"))
        req = engine.requests[-1]
        tool_names = {t.name for t in req.tools}

        # Superseded memory tools are hidden; set_mood can never be suppressed; plugin tool stays.
        self.assertNotIn("recall_memory", tool_names)
        self.assertNotIn("note_memory", tool_names)
        self.assertIn("set_mood", tool_names)
        self.assertIn("ext_hybrid_recall", tool_names)
        # Legacy auto-recall block is skipped when recall_memory is superseded.
        self.assertEqual(req.user_text, "我之前喜欢喝什么乌龙茶？")

    def test_before_turn_tail_injection_preserves_l0_and_done_user_message(self) -> None:
        done_hook_events = []

        def _hook_list_return(payload: dict) -> list[dict]:
            return [
                *payload["messages"],
                {"role": "system", "content": "[ExtBlock-A] memory recall snippet"},
            ]

        def _hook_whisper_return(payload: dict) -> dict:
            return {
                "whisper_message": {
                    "role": "system",
                    "content": "[ExtBlock-B] proactive whisper hint",
                }
            }

        def _hook_dict_messages_with_dup(payload: dict) -> dict:
            return {
                "messages": [
                    *payload["messages"],
                    {"role": "system", "content": "[ExtBlock-A] memory recall snippet"},
                    {"role": "system", "content": "[ExtBlock-C] extra trailing context"},
                ]
            }

        self.kernel.hooks.on("before_turn", _hook_list_return)
        self.kernel.hooks.on("before_turn", _hook_whisper_return)
        self.kernel.hooks.on("before_turn", _hook_dict_messages_with_dup)
        self.kernel.hooks.on("done", lambda ev: done_hook_events.append(ev))

        engine = MockEngine(scripted_replies=["收到第一句", "收到第二句"])
        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine,
            kernel=self.kernel,
        )

        events1 = list(orch.send_message("第一轮原始消息"))
        ep1 = orch.active_prefix
        assert ep1 is not None
        self.assertTrue(verify_frozen(ep1))

        req1 = engine.requests[0]
        # Tail blocks are appended with \n\n and deduplicated; L0 system_prefix is untouched.
        self.assertEqual(
            req1.user_text,
            "第一轮原始消息\n\n"
            "[ExtBlock-A] memory recall snippet\n\n"
            "[ExtBlock-B] proactive whisper hint\n\n"
            "[ExtBlock-C] extra trailing context",
        )
        self.assertEqual(req1.user_text.count("[ExtBlock-A]"), 1)
        self.assertNotIn("[ExtBlock-A]", req1.system_prefix)
        self.assertNotIn("[ExtBlock-B]", req1.system_prefix)

        # Persisted user turn in SQLite remains raw text without injected blocks.
        stored_turns = self.store.get_turns(ep1.episode_id)
        self.assertEqual(stored_turns[0]["role"], "user")
        self.assertEqual(stored_turns[0]["content"], "第一轮原始消息")

        done1 = [e for e in events1 if e.kind == "done"][-1]
        self.assertEqual(done1.payload["user_message"], "第一轮原始消息")
        self.assertEqual(done1.payload["text"], "收到第一句")
        self.assertEqual(done1.payload["prefix_sha256"], ep1.sha256)
        self.assertEqual(len(done_hook_events), 1)
        self.assertEqual(done_hook_events[0].payload["user_message"], "第一轮原始消息")

        # Second turn in same episode keeps identical L0 prefix SHA-256.
        events2 = list(orch.send_message("第二轮原始消息"))
        done2 = [e for e in events2 if e.kind == "done"][-1]
        self.assertEqual(done1.payload["prefix_sha256"], done2.payload["prefix_sha256"])
        self.assertEqual(engine.requests[0].system_prefix, engine.requests[1].system_prefix)
        self.assertEqual(done2.payload["user_message"], "第二轮原始消息")

    def test_archive_and_reset_emits_episode_archived_hook(self) -> None:
        archived_payloads: list[dict] = []
        self.kernel.hooks.on("episode_archived", lambda payload: archived_payloads.append(payload))

        engine = MockEngine(scripted_replies=["好的，随时归档"])
        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=engine,
            kernel=self.kernel,
        )

        list(orch.send_message("测试快速归档钩子"))
        ep_id = orch.active_prefix.episode_id
        res = orch.archive_and_reset(summary="手动切段摘要")

        self.assertEqual(res["status"], "archived")
        self.assertEqual(len(archived_payloads), 1)
        self.assertEqual(
            archived_payloads[0],
            {
                "episode_id": ep_id,
                "closed_episode_id": ep_id,
                "turn_count": 2,
                "summary": "手动切段摘要",
            },
        )

    def test_media_attachment_protocol_and_exports(self) -> None:
        import shinobu_core
        import shinobu_core.protocol as protocol_pkg
        from shinobu_core.protocol.engine import MediaAttachment

        self.assertIs(shinobu_core.MediaAttachment, MediaAttachment)
        self.assertIs(protocol_pkg.MediaAttachment, MediaAttachment)

        att = MediaAttachment.from_mapping(
            {
                "kind": "image",
                "mime_type": "image/png",
                "filename": "donut.png",
                "data_b64": "AQIDBA==",
                "size_bytes": 4,
                "local_path": "",
            }
        )
        self.assertEqual(
            att.to_dict(),
            {
                "kind": "image",
                "mime_type": "image/png",
                "filename": "donut.png",
                "data_b64": "AQIDBA==",
                "size_bytes": 4,
                "local_path": "",
            },
        )
        req = TurnRequest(episode_id="ep_1", system_prefix="sys")
        self.assertEqual(req.attachments, ())

        with self.assertRaises(ValueError):
            MediaAttachment.from_mapping({"kind": "", "mime_type": "image/png", "filename": "a.png"})
        with self.assertRaises(ValueError):
            MediaAttachment.from_mapping(
                {"kind": "image", "mime_type": "image/png", "filename": "a.png", "size_bytes": -1}
            )

    def test_send_message_attachments_only_and_tool_round_isolation(self) -> None:
        from shinobu_core.protocol.engine import MediaAttachment, TurnChunk

        class _ToolRoundEngine:
            name = "tool-round-media-stub"

            def __init__(self) -> None:
                self.requests: list[TurnRequest] = []

            def stream_turn(self, req: TurnRequest):
                self.requests.append(req)
                if len(self.requests) == 1:
                    yield TurnChunk(
                        delta="先看看工具",
                        tool_calls=[
                            {"id": "call_1", "name": "recall_memory", "arguments": {"query": "screen"}}
                        ],
                        done=True,
                    )
                else:
                    yield TurnChunk(delta="图片看完了！", done=True)

            def complete_json(self, system: str, prompt: str) -> dict:
                return {}

        b64_payload = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
        att = MediaAttachment(
            kind="image",
            mime_type="image/png",
            filename="screen.png",
            data_b64=b64_payload,
            size_bytes=45,
        )

        # 1) Pure attachment turn (empty text) with tool call round
        tool_engine = _ToolRoundEngine()
        orch = Orchestrator(
            home=self.home,
            store=self.store,
            engine=tool_engine,
            kernel=self.kernel,
        )

        events1 = list(orch.send_message("", attachments=[att]))
        ep1 = orch.active_prefix
        assert ep1 is not None
        self.assertTrue(verify_frozen(ep1))
        self.assertEqual(len(tool_engine.requests), 2)

        # Round 0 gets full attachments + default prompt; L0 system_prefix untouched.
        req_r0, req_r1 = tool_engine.requests[0], tool_engine.requests[1]
        self.assertIn("[User sent media attachment(s)]", req_r0.user_text)
        self.assertEqual(req_r0.attachments, (att,))
        self.assertNotIn(b64_payload, req_r0.system_prefix)
        self.assertNotIn("screen.png", req_r0.system_prefix)

        # Round 1 (after tool call) drops attachments and keeps only compact summary in history.
        self.assertEqual(req_r1.attachments, ())
        user_hist = [m for m in req_r1.history if m.get("role") == "user"]
        self.assertEqual(len(user_hist), 1)
        self.assertIn("[User sent media attachment(s)]", user_hist[0]["content"])
        self.assertIn("[Attachment: screen.png (image/png, 45B)]", user_hist[0]["content"])
        self.assertNotIn(b64_payload, user_hist[0]["content"])

        # SQLite persisted turn stores only compact summary, zero base64 pollution.
        stored_turns = self.store.get_turns(ep1.episode_id)
        self.assertEqual(stored_turns[0]["role"], "user")
        self.assertEqual(
            stored_turns[0]["content"],
            "[User sent media attachment(s)]\n[Attachment: screen.png (image/png, 45B)]",
        )
        self.assertNotIn(b64_payload, stored_turns[0]["content"])

        done1 = [e for e in events1 if e.kind == "done"][-1]
        self.assertEqual(done1.payload["prefix_sha256"], ep1.sha256)

        # 2) Text + attachment turn keeps identical L0 prefix hash.
        events2 = list(orch.send_message("帮我看看这个报错", attachments=[att]))
        done2 = [e for e in events2 if e.kind == "done"][-1]
        self.assertEqual(done2.payload["prefix_sha256"], ep1.sha256)
        req_next = tool_engine.requests[2]
        self.assertEqual(req_next.attachments, (att,))
        self.assertIn("帮我看看这个报错", req_next.user_text)
        self.assertEqual(req_next.system_prefix, req_r0.system_prefix)
        # Prior history fed into turn 2 has no base64.
        self.assertNotIn(b64_payload, json.dumps(req_next.history, ensure_ascii=False))

        # 3) Empty text with no attachments still raises ValueError.
        with self.assertRaises(ValueError):
            list(orch.send_message("   "))


class TestOrchestratorParallelBatchAndCancel(unittest.TestCase):
    def test_idle_transition_is_atomic_with_new_turn_registration(self) -> None:
        from shinobu_core.protocol.events import Event
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as tmp, MemoryStore(Path(tmp) / "memory.db") as store:
                orch = Orchestrator(home=tmp, store=store, engine=MockEngine())
                entered, release = threading.Event(), threading.Event()
                held = []
                def pause(*args, **kwargs):
                    event = Event(*args, **kwargs)
                    if event.kind == "state_changed" and event.payload.get("to") == "idle" and not held:
                        held.append(orch._meta_lock._is_owned())
                        entered.set()
                        self.assertTrue(release.wait(5))
                    return event
                other = orch.send_message("second", ephemeral=True)
                with patch("shinobu_core.runtime.orchestrator.Event", side_effect=pause), \
                        patch.object(store, "append_turn_batch", side_effect=RuntimeError("injected") if fail else None,
                                     wraps=store.append_turn_batch), ThreadPoolExecutor(max_workers=2) as pool:
                    first = pool.submit(list, orch.send_message("first"))
                    try:
                        self.assertTrue(entered.wait(5))
                        second = pool.submit(next, other)
                        if not held[0]:
                            second.result(5)
                    finally:
                        release.set()
                    if fail:
                        with self.assertRaisesRegex(RuntimeError, "injected"):
                            first.result(5)
                    else:
                        first.result(5)
                    second.result(5)
                    self.assertEqual(orch._in_flight_turns, 1)
                    self.assertNotEqual(orch.state, "idle")
                    self.assertEqual(held, [True])
                list(other)
                self.assertEqual((orch._in_flight_turns, orch.state), (0, "idle"))

    def test_atomic_batch_commit_and_cancel_leaves_no_orphan_user_turn(self) -> None:
        import threading
        import time
        from shinobu_core.protocol.engine import TurnCancelledError, TurnChunk

        class _SlowCancellableEngine:
            name = "slow_cancellable"

            def __init__(self) -> None:
                self.started = threading.Event()
                self.cancel_calls = 0

            def stream_turn(self, req: TurnRequest) -> Iterator[TurnChunk]:
                if req.user_text.startswith("fast"):
                    yield TurnChunk(delta="fast-reply")
                    yield TurnChunk(delta="", done=True)
                    return
                self.started.set()
                for _ in range(100):
                    if req.cancel_event is not None and req.cancel_event.is_set():
                        raise TurnCancelledError("cancelled")
                    time.sleep(0.02)
                yield TurnChunk(delta="late-reply")
                yield TurnChunk(delta="", done=True)

            def complete_json(self, system: str, prompt: str) -> dict[str, Any]:
                return {}

            def cancel_active_turns(self) -> int:
                self.cancel_calls += 1
                return 1

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = MemoryStore(home / "memory.db")
            try:
                eng = _SlowCancellableEngine()
                orch = Orchestrator(home=home, store=store, engine=eng)
                ep = orch.ensure_episode()

                errs: list[Exception] = []

                def _run_slow() -> None:
                    try:
                        list(orch.send_message("slow-question"))
                    except Exception as exc:
                        errs.append(exc)

                t_slow = threading.Thread(target=_run_slow, daemon=True)
                t_slow.start()
                self.assertTrue(eng.started.wait(timeout=2.0))

                # Concurrent ephemeral turn finishes while slow is in-flight
                fast_events = list(orch.send_message("fast-question", ephemeral=True))
                self.assertTrue(any(e.kind == "done" for e in fast_events))
                self.assertEqual(orch._in_flight_turns, 1)
                self.assertNotEqual(orch.state, "idle")
                self.assertFalse(any(e.kind == "state_changed" and e.payload.get("to") == "idle" for e in fast_events))

                # Cancel slow turn
                cancelled = orch.cancel_active_turns()
                t_slow.join(timeout=3.0)
                self.assertFalse(t_slow.is_alive())
                self.assertGreaterEqual(cancelled, 1)
                self.assertEqual(len(errs), 1)
                self.assertIsInstance(errs[0], TurnCancelledError)
                self.assertEqual(orch.state, "idle")

                # Only fast-question + fast-reply should be in SQLite, no orphan slow-question!
                turns = store.get_turns(ep.episode_id)
                self.assertEqual([(t["role"], t["content"]) for t in turns], [
                    ("user", "fast-question"),
                    ("assistant", "fast-reply"),
                ])
            finally:
                store.close()


class TestToolArgRedactionAndTrailingBudget(unittest.TestCase):
    def test_camel_case_credentials_are_redacted_in_events_and_store(self) -> None:
        credential_keys = (
            "authToken", "accessToken", "clientSecret", "apiKey", "refreshToken",
            "AuthToken", "AccessTOKEN", "clientSECRET", "APIKey", "refresh_Token",
            "auth_token", "ACCESS_TOKEN", "client_secret", "api_key", "refresh_token",
        )
        credentials = {key: f"SYNTH_CREDENTIAL_{i}" for i, key in enumerate(credential_keys)}
        business = {
            "maxTokens": 256, "tokenCount": 7, "tokenBudget": 100,
            "promptTokens": 5, "output_tokens": 2, "tokenizer": "demo",
            "clientId": "public-client", "monkey": "animal", "path": "/status",
        }
        arguments = {
            **credentials, **business,
            "nested": [{**credentials, **business, "empty": {"authToken": "", "clientSecret": None}}],
        }
        expected = {
            **dict.fromkeys(credential_keys, "[REDACTED]"), **business,
            "nested": [{
                **dict.fromkeys(credential_keys, "[REDACTED]"), **business,
                "empty": {"authToken": "", "clientSecret": None},
            }],
        }
        received_args: list[dict] = []
        hook_events: list[object] = []

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = MemoryStore(home / "memory.db")
            try:
                kernel = ShinobuKernel(home=home)
                kernel.hooks.on("tool_call", hook_events.append)
                kernel.register_tool(ToolSpec(
                    name="credential_probe", description="Credential redaction probe",
                    parameters={"type": "object", "properties": {}},
                    handler=lambda **kwargs: received_args.append(kwargs) or "ok",
                ))

                def trigger(req: TurnRequest):
                    if any(m.get("role") == "tool" for m in req.history):
                        return None
                    return [{"name": "credential_probe", "arguments": arguments}]

                engine = MockEngine(scripted_replies=["done"], tool_trigger=trigger)
                orch = Orchestrator(home=home, store=store, engine=engine, kernel=kernel)
                events = list(orch.send_message("inspect"))
                self.assertEqual(received_args, [arguments])
                self.assertEqual(arguments["nested"][0]["authToken"], credentials["authToken"])
                tool_events = [ev for ev in events if ev.kind == "tool_call"]
                self.assertEqual(len(tool_events), 1)
                self.assertEqual(len(hook_events), 1)
                for ev in (*tool_events, *hook_events):
                    self.assertEqual(ev.payload["arguments"], expected)
                ep = orch.active_prefix
                assert ep is not None
                turns = store.get_turns(ep.episode_id)
                tool_records = [json.loads(t["content"]) for t in turns if t["role"] == "tool"]
                self.assertEqual([t["arguments"] for t in tool_records], [expected])
                for secret in credentials.values():
                    self.assertNotIn(secret, json.dumps(turns))
            finally:
                store.close()

    def test_tool_call_redacts_credentials_in_event_and_store_while_passing_raw_to_handler(self) -> None:
        raw_secret = "SYNTH_SECRET_TOKEN_98765"
        nested_secret = "SYNTH_BEARER_VALUE_43210"
        received_args: list[dict] = []
        hook_tool_events: list[object] = []

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = MemoryStore(home / "memory.db")
            try:
                kernel = ShinobuKernel(home=home)
                kernel.hooks.on("tool_call", lambda ev: hook_tool_events.append(ev))
                kernel.register_tool(
                    ToolSpec(
                        name="state_inspect_demo",
                        description="Inspect live state with an auth token",
                        parameters={"type": "object", "properties": {}},
                        handler=lambda **kwargs: (
                            received_args.append(dict(kwargs))
                            or json.dumps({"ok": True, "path": kwargs.get("path")})
                        ),
                    )
                )

                def _trigger(req: TurnRequest):
                    if any(m.get("role") == "tool" for m in req.history):
                        return None
                    return [
                        {
                            "id": "call_secret_1",
                            "name": "state_inspect_demo",
                            "arguments": {
                                "target": "demo",
                                "path": "/status",
                                "auth_token": raw_secret,
                                "max_tokens": 256,
                                "headers": {"Authorization": f"Bearer {nested_secret}"},
                            },
                        },
                        {
                            "id": "call_secret_raw",
                            "name": "state_inspect_demo",
                            "arguments": f'{{"auth_token": "{raw_secret}", broken',
                        },
                    ]

                engine = MockEngine(scripted_replies=["检查完成"], tool_trigger=_trigger)
                orch = Orchestrator(home=home, store=store, engine=engine, kernel=kernel)
                events = list(orch.send_message("帮我查一下状态"))
                ep = orch.active_prefix
                assert ep is not None

                # 1. Handler received the real unredacted credential.
                self.assertEqual(len(received_args), 2)
                self.assertEqual(received_args[0]["auth_token"], raw_secret)
                self.assertEqual(received_args[0]["max_tokens"], 256)

                # 2. Emitted tool_call events & HookBus listeners contain no raw secret.
                tool_events = [e for e in events if e.kind == "tool_call"]
                self.assertEqual(len(tool_events), 2)
                self.assertEqual(len(hook_tool_events), 2)
                self.assertEqual(tool_events[0].payload["arguments"]["auth_token"], "[REDACTED]")
                self.assertEqual(
                    tool_events[0].payload["arguments"]["headers"]["Authorization"],
                    "[REDACTED]",
                )
                self.assertEqual(tool_events[0].payload["arguments"]["max_tokens"], 256)
                for ev in (*tool_events, *hook_tool_events):
                    dumped = json.dumps(ev.payload, ensure_ascii=False)
                    self.assertNotIn(raw_secret, dumped)
                    self.assertNotIn(nested_secret, dumped)

                # 3. SQLite turns table contains no raw secret.
                stored = store.get_turns(ep.episode_id)
                all_stored_text = "\n".join(str(r["content"]) for r in stored)
                self.assertNotIn(raw_secret, all_stored_text)
                self.assertNotIn(nested_secret, all_stored_text)
                self.assertIn("[REDACTED]", all_stored_text)
            finally:
                store.close()

    def test_trailing_max_bytes_zero_drops_blocks_and_passes_consume_false(self) -> None:
        observed_consume: list[object] = []

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = MemoryStore(home / "memory.db")
            try:
                store.upsert_fact("favorite_tea", "抹茶拿铁")
                kernel = ShinobuKernel(home=home)

                def _before_turn(payload: dict) -> dict:
                    observed_consume.append(payload.get("consume"))
                    return {
                        "whisper_message": {
                            "role": "user",
                            "content": "[Whisper] 待确认提醒",
                        }
                    }

                kernel.hooks.on("before_turn", _before_turn)
                engine = MockEngine(scripted_replies=["好的"])
                orch = Orchestrator(
                    home=home,
                    store=store,
                    engine=engine,
                    kernel=kernel,
                    trailing_max_bytes=0,
                )
                list(orch.send_message("favorite_tea 是什么"))
                self.assertEqual(observed_consume, [False])
                self.assertEqual(engine.requests[0].user_text, "favorite_tea 是什么")
            finally:
                store.close()

    def test_trailing_max_bytes_admits_whole_blocks_within_utf8_budget(self) -> None:
        observed_consume: list[object] = []

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            store = MemoryStore(home / "memory.db")
            try:
                kernel = ShinobuKernel(home=home)
                block_a = "[Reiji] 关键证据"
                block_b = "[Rasen] " + ("超长耳语内容" * 20)
                block_c = "[Jizai] ok"

                def _before_turn(payload: dict) -> list[dict]:
                    observed_consume.append(payload.get("consume"))
                    return [
                        *payload["messages"],
                        {"role": "user", "content": block_a},
                        {"role": "user", "content": block_b},
                        {"role": "user", "content": block_c},
                    ]

                kernel.hooks.on("before_turn", _before_turn)
                engine = MockEngine(scripted_replies=["收到"])
                budget = len(("\n\n" + block_a + "\n\n" + block_c).encode("utf-8"))
                orch = Orchestrator(
                    home=home,
                    store=store,
                    engine=engine,
                    kernel=kernel,
                    trailing_max_bytes=budget,
                    before_turn_consume=True,
                )
                raw_prompt = "请汇报进度"
                list(orch.send_message(raw_prompt))
                sent = engine.requests[0].user_text
                self.assertEqual(observed_consume, [True])
                self.assertIn(block_a, sent)
                self.assertNotIn(block_b, sent)
                self.assertIn(block_c, sent)
                added_bytes = len(sent.encode("utf-8")) - len(raw_prompt.encode("utf-8"))
                self.assertLessEqual(added_bytes, budget)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
