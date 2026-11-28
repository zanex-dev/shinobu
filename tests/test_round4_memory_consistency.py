# -*- coding: utf-8 -*-
"""Round-4 T03 unit tests: memory_search plugin quota, naive TZ consistency, consolidator bad JSON."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from http import HTTPStatus
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from typing import Any
import unittest

from shinobu_core.cloud.telegram_bridge import TelegramBotBridge
from shinobu_core.memory.consolidator import ConsolidationResult, consolidate_episode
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
        before_utc = (local_dt - timedelta(seconds=1)).astimezone(timezone.utc).isoformat()
        at_utc = local_dt.astimezone(timezone.utc).isoformat()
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


if __name__ == "__main__":
    unittest.main()
