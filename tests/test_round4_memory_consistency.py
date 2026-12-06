# -*- coding: utf-8 -*-
"""Round-4 T03 unit tests: memory_search plugin quota, naive TZ consistency, consolidator bad JSON."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from http import HTTPStatus
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import Mock, patch

from shinobu_core.cloud.telegram_bridge import TelegramBotBridge
from shinobu_core.memory.consolidator import ConsolidationResult, consolidate_episode
from shinobu_core.memory import consolidator
from shinobu_core.memory.store import MemoryStore, _is_due
from shinobu_core.server.daemon import _DaemonRequestHandler


class _FakeStore:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self._items = items

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        return list(self._items[:limit])


class _FakeHookBus:
    def __init__(self, batches: list[Any]) -> None:
        self._batches = batches

    def emit(self, event: str, payload: dict[str, Any]) -> list[Any]:
        assert event == "memory_search"
        return list(self._batches)


class _FakeEngine:
    def __init__(self, output: Any) -> None:
        self._output = output

    def complete_json(self, system_prompt: str, user_prompt: str) -> Any:
        return self._output


def _invoke_memory_search(
    store_items: list[dict[str, Any]],
    hook_batches: list[Any] | None,
    *,
    q: str = "shinobu",
    limit: int = 20,
) -> tuple[HTTPStatus, dict[str, Any]]:
    handler = object.__new__(_DaemonRequestHandler)
    bus = _FakeHookBus(hook_batches) if hook_batches is not None else None
    orchestrator = SimpleNamespace(
        store=_FakeStore(store_items),
        _get_hook_bus=(lambda: bus),
    )
    handler.server = SimpleNamespace(daemon_ctx=SimpleNamespace(orchestrator=orchestrator))  # type: ignore[assignment]
    captured: list[tuple[HTTPStatus, dict[str, Any]]] = []

    def _fake_send_json(status: HTTPStatus, payload: dict[str, Any]) -> None:
        captured.append((status, payload))

    handler._send_json = _fake_send_json  # type: ignore[method-assign]
    handler._handle_api_memory_search({"q": [q], "limit": [str(limit)]})
    assert len(captured) == 1
    return captured[0]


class TestMemorySearchPluginQuota(unittest.TestCase):
    def test_store_full_limit_still_preserves_plugin_quota(self) -> None:
        store_items = [
            {"id": f"s{i}", "src": "store", "content": f"store item {i}"}
            for i in range(25)
        ]
        plugin_items = [
            {"id": f"p{i}", "src": "reiji_card", "content": f"plugin item {i}"}
            for i in range(8)
        ]
        status, payload = _invoke_memory_search(store_items, [plugin_items], limit=20)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(payload["query"], "shinobu")
        results = payload["results"]
        self.assertEqual(len(results), 20)
        plugin_kept = [r for r in results if r.get("src") == "reiji_card"]
        store_kept = [r for r in results if r.get("src") == "store"]
        # k = min(8, max(1, 20 // 4)) = 5
        self.assertEqual(len(plugin_kept), 5)
        self.assertEqual(len(store_kept), 15)
        self.assertEqual([r["id"] for r in store_kept], [f"s{i}" for i in range(15)])
        self.assertEqual([r["id"] for r in plugin_kept], [f"p{i}" for i in range(5)])

    def test_small_limit_reserves_at_least_one_plugin_slot(self) -> None:
        store_items = [{"id": f"s{i}", "src": "store", "content": f"s-{i}"} for i in range(5)]
        plugin_items = [{"id": f"p{i}", "src": "plugin", "content": f"p-{i}"} for i in range(3)]
        _, payload_4 = _invoke_memory_search(store_items, [plugin_items], limit=4)
        self.assertEqual(len(payload_4["results"]), 4)
        self.assertEqual(
            sum(1 for r in payload_4["results"] if r["src"] == "plugin"),
            1,
        )

        _, payload_1 = _invoke_memory_search(store_items, [plugin_items], limit=1)
        self.assertEqual(len(payload_1["results"]), 1)
        self.assertEqual(payload_1["results"][0]["src"], "plugin")

    def test_dedup_by_id_or_content_and_backfill_empty_slots(self) -> None:
        store_items = [
            {"id": f"s{i}", "src": "store", "content": f"store-content-{i}"}
            for i in range(8)
        ]
        plugin_items = [
            {"id": "s0", "src": "plugin", "content": "different content same id"},
            {"id": "p-dup-content", "src": "plugin", "content": "store-content-1"},
            {"id": "p-unique", "src": "plugin", "content": "unique plugin memory"},
        ]
        # limit=8 -> k=min(3, 2)=2, store_quota=6 (s0..s5).
        # plugin yields only 1 unique item (p-unique), leaving 1 slot backfilled by s6.
        _, payload = _invoke_memory_search(store_items, [plugin_items], limit=8)
        results = payload["results"]
        self.assertEqual(len(results), 8)
        ids = [r["id"] for r in results]
        self.assertEqual(ids, ["s0", "s1", "s2", "s3", "s4", "s5", "p-unique", "s6"])

    def test_store_fewer_than_quota_backfills_from_remaining_plugins(self) -> None:
        store_items = [{"id": f"s{i}", "src": "store", "content": f"s-{i}"} for i in range(2)]
        plugin_items = [{"id": f"p{i}", "src": "plugin", "content": f"p-{i}"} for i in range(6)]
        _, payload = _invoke_memory_search(store_items, [plugin_items], limit=10)
        results = payload["results"]
        self.assertEqual(len(results), 8)
        self.assertEqual(sum(1 for r in results if r["src"] == "store"), 2)
        self.assertEqual(sum(1 for r in results if r["src"] == "plugin"), 6)

    def test_no_hook_results_returns_store_results_unchanged(self) -> None:
        store_items = [{"id": f"s{i}", "content": f"s-{i}"} for i in range(5)]
        _, payload = _invoke_memory_search(store_items, None, limit=5)
        self.assertEqual(payload["results"], store_items)


class TestNaiveTimezoneConsistency(unittest.TestCase):
    def test_naive_timestamp_matches_store_is_due_local_interpretation(self) -> None:
        naive_iso = "2026-11-29T10:00:00"
        local_dt = datetime.fromisoformat(naive_iso).astimezone()
        local_offset = local_dt.utcoffset() or timedelta(0)
        # Pick an explicit display timezone distinct from the machine's local timezone.
        alt_offset = local_offset + timedelta(hours=3)
        if alt_offset >= timedelta(hours=14):
            alt_offset = local_offset - timedelta(hours=3)
        alt_tz = timezone(alt_offset)

        # Verify store._is_due treats naive_iso as system local time.
        before_utc = (local_dt - timedelta(seconds=1)).astimezone(UTC).isoformat()
        at_utc = local_dt.astimezone(UTC).isoformat()
        self.assertFalse(_is_due(naive_iso, before_utc))
        self.assertTrue(_is_due(naive_iso, at_utc))

        # Verify TelegramBotBridge._format_remind_local_time interprets naive_iso
        # in system local time first, then converts to self._tz for display.
        bridge = object.__new__(TelegramBotBridge)
        bridge._tz = alt_tz
        formatted = bridge._format_remind_local_time(naive_iso)
        expected = local_dt.astimezone(alt_tz).strftime("%Y-%m-%d %H:%M")
        self.assertEqual(formatted, expected)
        self.assertNotEqual(formatted, "2026-11-29 10:00")

    def test_aware_timestamp_still_converts_to_display_tz(self) -> None:
        bridge = object.__new__(TelegramBotBridge)
        bridge._tz = timezone(timedelta(hours=8))
        self.assertEqual(
            bridge._format_remind_local_time("2026-11-29T02:00:00Z"),
            "2026-11-29 10:00",
        )


class TestConsolidatorBadJsonSafety(unittest.TestCase):
    def _run_case(self, raw_output: Any, *, close_episode: bool = True) -> tuple[ConsolidationResult, dict[str, Any]]:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            store = MemoryStore(home / "memory.db")
            try:
                store.create_or_get_active_episode("ep-test-1", "prefix")
                store.append_turn("ep-test-1", "user", "Remember my favorite tea is oolong.")
                store.append_turn("ep-test-1", "assistant", "Noted!")
                result = consolidate_episode(
                    home,
                    store,
                    _FakeEngine(raw_output),
                    "ep-test-1",
                    date_str="2026-11-29",
                    close_episode=close_episode,
                )
                ep = store.get_episode("ep-test-1")
                assert ep is not None
                if result.parse_failed:
                    self.assertFalse(result.journal_path.exists())
                    self.assertFalse((home / "soul").exists())
                    self.assertIsNone(store.get_consolidation_run("ep-test-1"))
                    self.assertEqual(store.list_facts(), [])
                    self.assertEqual(store.list_schedules(include_done=True), [])
                return result, ep
            finally:
                close_fn = getattr(store, "close", None)
                if callable(close_fn):
                    close_fn()

    def test_invalid_json_logs_warning_and_does_not_close_episode(self) -> None:
        with self.assertLogs("shinobu_core.memory.consolidator", level="WARNING") as cm:
            result, ep = self._run_case("{broken json", close_episode=True)
        self.assertTrue(result.parse_failed)
        self.assertIsNone(ep.get("closed_at"))
        self.assertEqual(ep.get("status"), "active")
        self.assertTrue(any("failed to parse" in msg.lower() for msg in cm.output))

    def test_non_dict_json_and_non_string_output_keep_episode_open(self) -> None:
        for bad_output in ("[1, 2, 3]", None):
            with self.subTest(bad_output=bad_output):
                with self.assertLogs("shinobu_core.memory.consolidator", level="WARNING"):
                    result, ep = self._run_case(bad_output, close_episode=True)
                self.assertTrue(result.parse_failed)
                self.assertIsNone(ep.get("closed_at"))
                self.assertEqual(ep.get("status"), "active")

    def test_valid_json_sets_parse_failed_false_and_closes_episode(self) -> None:
        valid_payload = json.dumps(
            {
                "summary": "User likes oolong tea.",
                "new_facts": [{"key": "tea", "value": "oolong", "confidence": 0.9}],
                "open_loops": [],
            }
        )
        result, ep = self._run_case(valid_payload, close_episode=True)
        self.assertFalse(result.parse_failed)
        self.assertIsNotNone(ep.get("closed_at"))
        self.assertEqual(ep.get("status"), "closed")


class TestConsolidationRecovery(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.store = MemoryStore(self.home / "memory.db")
        self.addCleanup(lambda: self.store.close())
        self.store.create_or_get_active_episode("ep", "prefix")
        self.engine = Mock(complete_json=Mock(return_value={
            "summary": "recap", "new_facts": [{"key": "tea", "value": "oolong"}],
            "open_loops": ["follow up", "follow up"], "memory_entries": ["keep tea"],
        }))

    def test_compaction_rejects_concurrent_changes(self) -> None:
        memory = self.home / "soul" / "MEMORY.md"
        memory.parent.mkdir()
        memory.write_text("original", encoding="utf-8")
        for i in range(301):
            self.store.upsert_fact(str(i), "original")
        for change in ("consolidation", "memory", "facts"):
            with self.subTest(change=change), ThreadPoolExecutor(max_workers=1) as pool:
                entered, release = threading.Event(), threading.Event()
                def infer(*args):
                    self.assertFalse(self.store._lock._is_owned())
                    entered.set()
                    self.assertTrue(release.wait(5))
                    return {"compacted_memory_md": "stale", "remove_fact_ids": [301],
                            "upsert_facts": [{"key": "tea", "value": "stale"}]}
                future = pool.submit(consolidator.compact_memory, self.home, self.store,
                                     Mock(complete_json=infer))
                try:
                    self.assertTrue(entered.wait(5))
                    with MemoryStore(self.home / "memory.db") as other:
                        if change == "consolidation":
                            consolidate_episode(self.home, other, self.engine, "ep")
                        elif change == "memory":
                            memory.write_text("manual update", encoding="utf-8")
                        else:
                            other.upsert_fact("0", "outside the first 300 facts")
                    before = (memory.read_bytes(), self.store.list_facts(limit=1000),
                              sorted((self.home / "_versions").glob("*")))
                finally:
                    release.set()
                with self.assertRaisesRegex(RuntimeError, "^memory changed during compaction; please retry$"):
                    future.result(5)
                self.assertEqual((memory.read_bytes(), self.store.list_facts(limit=1000),
                                  sorted((self.home / "_versions").glob("*"))), before)

    def test_failed_plan_refreshes_after_new_turns_and_replaces_blocks(self) -> None:
        memory = self.home / "soul" / "MEMORY.md"
        atomic = consolidator._atomic_write_text
        def infer(system, prompt):
            self.assertFalse(self.store._lock._is_owned())
            value = "NEW" if "NEW replaces OLD" in prompt else "OLD"
            return {"summary": value, "new_facts": [{"key": "tea", "value": value}],
                    "memory_entries": [value], "open_loops": ["follow up"]}
        def fail_after_write(path, text):
            atomic(path, text)
            if path == memory:
                raise OSError("injected partial document failure")
        self.engine.complete_json.side_effect = infer
        self.store.append_turn("ep", "user", "OLD")
        with patch.object(consolidator, "_atomic_write_text", side_effect=fail_after_write):
            with self.assertRaises(OSError):
                consolidate_episode(self.home, self.store, self.engine, "ep", date_str="2028-02-29", turn_limit=1)
        self.assertEqual(self.store.get_consolidation_run("ep")["applied"], 0)
        self.store.append_turn("ep", "user", "NEW replaces OLD")
        result = consolidate_episode(self.home, self.store, self.engine, "ep", turn_limit=1)
        self.assertEqual(self.engine.complete_json.call_count, 2)
        self.assertIn("Episode Transcript:\n[user] OLD\n[user] NEW replaces OLD\n", self.engine.complete_json.call_args.args[1])
        self.assertEqual((result.summary, self.store.list_facts()[0]["value"]), ("NEW", "NEW"))
        for path in (memory, result.journal_path):
            text = path.read_text(encoding="utf-8")
            self.assertEqual(text.count("<!-- shinobu:episode:ep:start -->"), 1)
            self.assertIn("NEW", text)
            self.assertNotIn("OLD", text)
        self.assertEqual(len(self.store.list_schedules(include_done=True)), 1)

    def test_turn_added_while_planning_cannot_commit_a_stale_watermark(self) -> None:
        def infer(*args):
            self.assertFalse(self.store._lock._is_owned())
            self.store.append_turn("ep", "user", "new while planning")
            return {"summary": "stale"}
        self.engine.complete_json.side_effect = infer
        with self.assertRaisesRegex(RuntimeError, "episode changed during consolidation"):
            consolidate_episode(self.home, self.store, self.engine, "ep")
        self.assertIsNone(self.store.get_consolidation_run("ep"))
        self.assertEqual(self.store.get_episode("ep")["status"], "active")
        self.assertFalse((self.home / "journals").exists())

    def test_compaction_rolls_back_document_and_facts_on_failure(self) -> None:
        memory = self.home / "soul" / "MEMORY.md"
        memory.parent.mkdir()
        memory.write_text("original", encoding="utf-8")
        old = self.store.upsert_fact("old", "original")
        engine = Mock(complete_json=Mock(return_value={"compacted_memory_md": "replacement",
            "remove_fact_ids": [old["id"]], "upsert_facts": [{"key": "new", "value": "new"}]}))
        for failure in ("document", "facts", "commit"):
            with self.subTest(failure=failure):
                before = self.store.list_facts()
                if failure != "document":
                    body = ("SELECT RAISE(ABORT, 'injected failure');" if failure == "facts" else
                            "INSERT INTO turns (episode_id, role, content, created_at) VALUES ('missing', 'user', 'bad', 'now');")
                    self.store._conn.execute("CREATE TRIGGER fail_compaction AFTER INSERT ON facts BEGIN " + body + " END")
                    self.store._conn.execute("PRAGMA defer_foreign_keys=ON")
                try:
                    with patch.object(consolidator.os, "replace", side_effect=OSError("injected failure") if failure == "document" else None,
                                      wraps=consolidator.os.replace):
                        with self.assertRaises((OSError, sqlite3.IntegrityError)):
                            consolidator.compact_memory(self.home, self.store, engine)
                    self.assertEqual(memory.read_text(encoding="utf-8"), "original")
                    self.assertEqual(self.store.list_facts(), before)
                    self.assertFalse(self.store._conn.in_transaction)
                finally:
                    self.store._conn.execute("DROP TRIGGER IF EXISTS fail_compaction")
                    self.store._conn.commit()

    def test_date_validation_and_direct_journal_bypass(self) -> None:
        for value in ("../../escape", "/escape", "C:\\escape", "\\\\host\\share", " 2028-02-29",
                      "2028-02-29 ", "2028-2-29", "2026-02-30", "２０２８-02-29", "", True, 1, object()):
            with self.subTest(value=value), self.assertRaises(ValueError):
                consolidate_episode(self.home, self.store, self.engine, "ep", date_str=value)
            with self.subTest(direct=value), self.assertRaises(ValueError):
                consolidator._append_journal(self.home, "ep", value, "recap", [], [])
        self.engine.complete_json.assert_not_called()
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["memory.db", "memory.db-shm", "memory.db-wal"])
        result = consolidate_episode(self.home, self.store, self.engine, "ep", date_str="2028-02-29")
        self.assertEqual(result.journal_path.name, "2028-02-29.md")

    def test_external_journal_links_rejected_before_engine(self) -> None:
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        journals = self.home / "journals"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(journals))
        else:
            journals.symlink_to(outside, target_is_directory=True)
        for direct in (False, True):
            with self.assertRaises(ValueError):
                if direct:
                    consolidator._append_journal(self.home, "ep", "2028-02-29", "recap", [], [])
                else:
                    consolidate_episode(self.home, self.store, self.engine, "ep", date_str="2028-02-29")
        if os.name == "nt":
            journals.rmdir()
        else:
            journals.unlink()
        journals.mkdir()
        if os.name == "nt":
            _winapi.CreateJunction(str(outside), str(journals / "2028-02-29.md"))
        else:
            (journals / "2028-02-29.md").symlink_to(outside / "escape.md")
        for direct in (False, True):
            with self.assertRaises(ValueError):
                if direct:
                    consolidator._append_journal(self.home, "ep", "2028-02-29", "recap", [], [])
                else:
                    consolidate_episode(self.home, self.store, self.engine, "ep", date_str="2028-02-29")
        self.engine.complete_json.assert_not_called()
        self.assertEqual(list(outside.iterdir()), [])

    def test_partial_failure_reopens_and_reuses_plan(self) -> None:
        previous_facts = []
        for failure in ("journal", "memory", "backup", "db"):
            with self.subTest(failure=failure):
                ep = f"ep-{failure}"
                self.store.create_or_get_active_episode(ep, "prefix")
                soul = self.home / "soul"
                soul.mkdir(exist_ok=True)
                memory = soul / "MEMORY.md"
                if not memory.exists():
                    memory.write_text("# User notes\nkeep manual text\n", encoding="utf-8")
                original = memory.read_bytes()
                atomic = consolidator._atomic_write_text
                def write(path, text):
                    if (failure == "journal" and path.parent.name == "journals") or (failure == "memory" and path == memory):
                        raise OSError("injected write failure")
                    atomic(path, text)
                if failure == "db":
                    self.store._conn.execute("CREATE TRIGGER fail_apply BEFORE UPDATE OF applied ON consolidation_runs BEGIN SELECT RAISE(ABORT, 'injected db failure'); END")
                target = "_backup_memory_md" if failure == "backup" else "_atomic_write_text"
                with patch.object(consolidator, target, side_effect=OSError("backup failed") if failure == "backup" else write):
                    with self.assertRaises((OSError, sqlite3.IntegrityError)):
                        consolidate_episode(self.home, self.store, self.engine, ep, date_str="2028-02-29")
                if failure != "db":
                    self.assertEqual(memory.read_bytes(), original)
                self.assertEqual(self.store.list_facts(), previous_facts)
                self.assertEqual(self.store.list_schedules(include_done=True), [])
                self.assertEqual(self.store._conn.execute("SELECT count(*) FROM consolidation_schedules WHERE episode_id=?", (ep,)).fetchone()[0], 0)
                self.assertEqual(self.store.get_episode(ep)["status"], "active")
                run = self.store.get_consolidation_run(ep)
                self.assertEqual(run["applied"], 0)
                plan = json.loads(run["payload_json"])
                if failure == "db":
                    self.store._conn.execute("DROP TRIGGER fail_apply")
                    self.store._conn.commit()
                self.store.close()
                self.store = MemoryStore(self.home / "memory.db")
                calls = self.engine.complete_json.call_count
                with patch.object(consolidator, "_utc_now_iso", side_effect=AssertionError("must reuse plan")):
                    result = consolidate_episode(self.home, self.store, self.engine, ep)
                self.assertEqual(self.engine.complete_json.call_count, calls)
                self.assertEqual(result.journal_path, self.home / "journals" / "2028-02-29.md")
                self.assertEqual(result.open_loops, plan["open_loops"])
                self.assertEqual(self.store.get_episode(ep)["status"], "closed")
                self.assertEqual(len(self.store.list_schedules(include_done=True)), 1)
                for path in (memory, result.journal_path):
                    self.assertEqual(path.read_text(encoding="utf-8").count(f"<!-- shinobu:episode:{ep}:start -->"), 1)
                self.assertIn("keep manual text", memory.read_text(encoding="utf-8"))
                self.store.delete_schedule(self.store.list_schedules(include_done=True)[0]["id"])
                previous_facts = self.store.list_facts()

    def test_concurrent_plans_and_document_appends_across_connections(self) -> None:
        barrier = threading.Barrier(2)
        def infer(*args):
            barrier.wait(timeout=10)
            return {"summary": threading.current_thread().name, "open_loops": ["reminder"]}
        self.engine.complete_json.side_effect = infer
        def run(ep):
            with MemoryStore(self.home / "memory.db") as store:
                return consolidate_episode(self.home, store, self.engine, ep, date_str="2028-02-29")
        for episodes in (("ep", "ep"), ("left", "right")):
            for ep in set(episodes):
                self.store.create_or_get_active_episode(ep, "prefix")
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(run, episodes))
            if episodes[0] == episodes[1]:
                self.assertEqual(results[0], results[1])
        for ep in ("ep", "left", "right"):
            for path in (self.home / "journals" / "2028-02-29.md", self.home / "soul" / "MEMORY.md"):
                self.assertEqual(path.read_text(encoding="utf-8").count(f"<!-- shinobu:episode:{ep}:start -->"), 1)
        self.assertEqual(len(self.store.list_schedules(include_done=True)), 3)
        self.assertEqual(len(list((self.home / "journals" / "_versions").glob("*.md"))), 2)

    def test_exclusive_backups_and_atomic_replace_failure(self) -> None:
        memory = self.home / "MEMORY.md"
        memory.write_text("original", encoding="utf-8")
        versions = self.home / "_versions"
        original_open = Path.open
        def race(path, *args, **kwargs):
            if path.name == "MEMORY_v1.md" and args == ("xb",):
                with original_open(path, "xb") as fh:
                    fh.write(b"concurrent backup")
                raise FileExistsError(path)
            return original_open(path, *args, **kwargs)
        with patch.object(Path, "open", race):
            backup = consolidator._backup_memory_md(memory, versions)
        self.assertEqual(backup.name, "MEMORY_v2.md")
        self.assertEqual((versions / "MEMORY_v1.md").read_bytes(), b"concurrent backup")
        self.assertEqual(backup.read_bytes(), b"original")
        with patch.object(consolidator.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                consolidator._atomic_write_text(memory, "replacement")
        self.assertEqual(memory.read_bytes(), b"original")
        self.assertEqual(list(self.home.glob("*.tmp")), [])

    def test_applied_retry_only_closes_and_never_revives_reminders(self) -> None:
        result = consolidate_episode(self.home, self.store, self.engine, "ep", date_str="2028-02-29", close_episode=False)
        self.assertEqual(len(self.store.pop_due_schedules("2099-01-01T00:00:00Z")), 1)
        memory = self.home / "soul" / "MEMORY.md"
        before = (memory.read_bytes(), result.journal_path.read_bytes())
        self.store.upsert_fact("tea", "updated manually")
        with patch.object(consolidator, "_atomic_write_text", side_effect=AssertionError("must not rewrite")):
            self.assertEqual(consolidate_episode(self.home, self.store, self.engine, "ep"), result)
        self.assertEqual(self.store.get_episode("ep")["status"], "closed")
        self.assertEqual(self.store.list_facts()[0]["value"], "updated manually")
        self.assertEqual(self.store.pop_due_schedules("2099-01-01T00:00:00Z"), [])
        self.store.delete_schedule(self.store.list_schedules(include_done=True)[0]["id"])
        consolidate_episode(self.home, self.store, self.engine, "ep")
        self.assertEqual(self.store.list_schedules(include_done=True), [])
        self.assertEqual(self.store._conn.execute("SELECT count(*) FROM consolidation_schedules").fetchone()[0], 1)
        self.assertEqual((memory.read_bytes(), result.journal_path.read_bytes()), before)
        self.engine.complete_json.assert_called_once()
        with self.assertRaises(ValueError):
            consolidate_episode(self.home, self.store, self.engine, "ep", date_str="2028-03-01")


if __name__ == "__main__":
    unittest.main()
