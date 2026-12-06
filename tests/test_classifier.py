# -*- coding: utf-8 -*-
"""Unit tests for shinobu_core.runtime.classifier."""

from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from typing import Any
from unittest import mock

from shinobu_core.engines.agy_engines import AgySdkEngine
from shinobu_core.engines.openai_compat import GCP_METADATA_API_KEY, OpenAICompatEngine
from shinobu_core.protocol.engine import TurnChunk
from shinobu_core.runtime.classifier import (
    EFFORT_RANK,
    GEMINI_DEFAULT_CLASSIFIER_MODEL,
    VERTEX_DEFAULT_CLASSIFIER_MODEL,
    ClassificationResult,
    ModelComplexityClassifier,
    build_classifier_from_env,
    parse_classified_effort,
    ratchet_effort,
)


class _FakeHttpResponse(io.BytesIO):
    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__(json.dumps(payload).encode("utf-8"))

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.close()
        return False


class TestRatchetAndParsing(unittest.TestCase):
    def test_effort_rank_order(self) -> None:
        self.assertEqual(
            EFFORT_RANK,
            {"minimal": 0, "low": 1, "medium": 2, "high": 3, "max": 4},
        )

    def test_ratchet_effort_monotonic_and_clamping(self) -> None:
        # Upgrade within bounds
        self.assertEqual(ratchet_effort("low", "medium"), "medium")
        self.assertEqual(ratchet_effort("low", "high"), "high")

        # Monotonic: never downgrade
        self.assertEqual(ratchet_effort("high", "low"), "high")
        self.assertEqual(ratchet_effort("medium", "low"), "medium")

        # Clamp upper and lower bounds
        self.assertEqual(
            ratchet_effort("low", "max", min_effort="low", max_effort="high"),
            "high",
        )
        self.assertEqual(
            ratchet_effort("low", "minimal", min_effort="low", max_effort="high"),
            "low",
        )
        # Preserve current if already above max_effort
        self.assertEqual(
            ratchet_effort("max", "low", min_effort="low", max_effort="high"),
            "max",
        )

        with self.assertRaises(ValueError):
            ratchet_effort("low", "high", min_effort="high", max_effort="low")

    def test_parse_classified_effort_variants(self) -> None:
        self.assertEqual(parse_classified_effort("high"), ("high", ""))
        self.assertEqual(parse_classified_effort("  MEDIUM.\n"), ("medium", ""))
        self.assertEqual(
            parse_classified_effort('```json\n{"effort": "high", "reason": "math"}\n```'),
            ("high", "math"),
        )
        self.assertEqual(
            parse_classified_effort("Classification result: low"),
            ("low", ""),
        )
        with self.assertRaises(ValueError):
            parse_classified_effort("uncertain complexity")


class TestModelComplexityClassifier(unittest.TestCase):
    def test_short_circuit_ceiling_zero_ms(self) -> None:
        calls = 0

        def _never_called(_sys: str, _usr: str, _timeout: float) -> str:
            nonlocal calls
            calls += 1
            return "high"

        clf = ModelComplexityClassifier(api_caller=_never_called, max_effort="high")
        # Even when user_text is smalltalk, ceiling check comes first.
        res = clf.classify("你好", current_effort="high")
        self.assertIsInstance(res, ClassificationResult)
        self.assertEqual(res.effort, "high")
        self.assertEqual(res.backend, "short_circuit_ceiling")
        self.assertEqual(res.elapsed_ms, 0)
        self.assertFalse(res.upgraded)
        self.assertEqual(calls, 0)

        res_max = clf.classify("design a distributed consensus protocol", current_effort="max")
        self.assertEqual(res_max.effort, "max")
        self.assertEqual(res_max.backend, "short_circuit_ceiling")
        self.assertEqual(res_max.elapsed_ms, 0)
        self.assertEqual(calls, 0)

    def test_short_circuit_smalltalk_zero_ms(self) -> None:
        calls = 0

        def _never_called(_sys: str, _usr: str, _timeout: float) -> str:
            nonlocal calls
            calls += 1
            return "high"

        clf = ModelComplexityClassifier(api_caller=_never_called)
        for phrase in ("好的！", "  谢谢你~ ", "hello!", "嗯嗯", "   "):
            res = clf.classify(phrase, current_effort="low")
            self.assertEqual(res.effort, "low")
            self.assertEqual(res.backend, "short_circuit_smalltalk")
            self.assertEqual(res.elapsed_ms, 0)
            self.assertFalse(res.upgraded)
        self.assertEqual(calls, 0)

    def test_api_lean_request_payload_and_truncation(self) -> None:
        captured: dict[str, Any] = {}

        def _fake_urlopen(req: Any, timeout: float = 0.0) -> _FakeHttpResponse:
            captured["url"] = req.full_url
            captured["timeout"] = timeout
            captured["headers"] = dict(req.header_items())
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return _FakeHttpResponse(
                {
                    "choices": [
                        {"message": {"role": "assistant", "content": '{"effort":"high","reason":"arch"}'}}
                    ]
                }
            )

        clf = ModelComplexityClassifier(
            backend="api",
            api_base_url="https://api.example.test/v1",
            api_key="test-token-123",
            api_model="gemini-2.5-flash-lite",
        )
        long_ctx = "C" * 350
        long_user = "U" * 750

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            res = clf.classify(long_user, current_effort="low", recent_context=long_ctx)

        self.assertEqual(res.effort, "high")
        self.assertEqual(res.backend, "api")
        self.assertTrue(res.upgraded)
        self.assertEqual(res.reason, "arch")

        self.assertEqual(captured["url"], "https://api.example.test/v1/chat/completions")
        self.assertLessEqual(captured["timeout"], 0.6)
        body = captured["body"]
        self.assertEqual(body["model"], "gemini-2.5-flash-lite")
        self.assertEqual(body["max_tokens"], 16)
        self.assertEqual(body["temperature"], 0)
        self.assertEqual(body["reasoning_effort"], "minimal")
        self.assertFalse(body["stream"])

        user_prompt = body["messages"][1]["content"]
        self.assertIn("C" * 200, user_prompt)
        self.assertNotIn("C" * 201, user_prompt)
        self.assertIn("U" * 500, user_prompt)
        self.assertNotIn("U" * 501, user_prompt)

    def test_gcp_metadata_token_fetching_and_cache(self) -> None:
        urls_called: list[str] = []

        def _fake_urlopen(req: Any, timeout: float = 0.0) -> _FakeHttpResponse:
            urls_called.append(req.full_url)
            if "metadata.google.internal" in req.full_url:
                return _FakeHttpResponse({"access_token": "ya29.mock_gcp", "expires_in": 3600})
            auth = req.get_header("Authorization")
            self.assertEqual(auth, "Bearer ya29.mock_gcp")
            return _FakeHttpResponse(
                {"choices": [{"message": {"content": "medium"}}]}
            )

        clf = ModelComplexityClassifier(
            backend="api",
            api_base_url="https://us-central1-aiplatform.googleapis.com/v1/projects/p/locations/l/endpoints/openapi",
            api_key=GCP_METADATA_API_KEY,
            api_model=VERTEX_DEFAULT_CLASSIFIER_MODEL,
        )
        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            r1 = clf.classify("Explain lock-free ring buffer memory ordering", current_effort="low")
            r2 = clf.classify("Compare Raft vs Paxos leader election", current_effort="low")

        self.assertEqual(r1.effort, "medium")
        self.assertEqual(r2.effort, "medium")
        # Metadata token fetched only once due to caching.
        self.assertEqual(sum("metadata.google.internal" in u for u in urls_called), 1)
        self.assertEqual(sum("/chat/completions" in u for u in urls_called), 2)

    def test_auto_ema_prefers_faster_channel_and_switches_on_slowdown(self) -> None:
        def _slow_api(_sys: str, _usr: str, _timeout: float) -> str:
            time.sleep(0.06)
            return "medium"

        def _fast_agy(_sys: str, _usr: str) -> str:
            return "high"

        clf = ModelComplexityClassifier(
            backend="auto",
            api_caller=_slow_api,
            agy_callable=_fast_agy,
            ema_alpha=0.8,
            initial_api_ema_ms=20.0,
            initial_agy_ema_ms=40.0,
        )
        # First call routes to API (20ms < 40ms), but actual latency ~60ms pushes API EMA > 40ms.
        first = clf.classify("Analyze deadlock in async pool", current_effort="low")
        self.assertEqual(first.backend, "api")
        self.assertEqual(first.effort, "medium")
        self.assertGreater(clf.ema_ms["api"], clf.ema_ms["agy"])

        # Subsequent call automatically selects faster AGY channel.
        second = clf.classify("Prove soundness of type inference", current_effort="low")
        self.assertEqual(second.backend, "agy")
        self.assertEqual(second.effort, "high")

    def test_channel_fallback_and_hard_timeout_fail_open(self) -> None:
        def _broken_api(_sys: str, _usr: str, _timeout: float) -> str:
            raise urllib.error.URLError("connection refused")

        def _working_agy(_sys: str, _usr: str) -> str:
            return "high"

        clf_fallback = ModelComplexityClassifier(
            backend="auto",
            api_caller=_broken_api,
            agy_callable=_working_agy,
        )
        res = clf_fallback.classify("Design zero-downtime schema migration", current_effort="low")
        self.assertEqual(res.backend, "agy")
        self.assertEqual(res.effort, "high")
        self.assertTrue(res.upgraded)

        # Both channels fail / AGY hangs past hard timeout -> fail-open to current_effort promptly.
        def _hanging_agy(_sys: str, _usr: str) -> str:
            time.sleep(0.4)
            return "high"

        clf_timeout = ModelComplexityClassifier(
            backend="auto",
            api_caller=_broken_api,
            agy_callable=_hanging_agy,
            agy_timeout_sec=0.05,
        )
        t0 = time.perf_counter()
        res_open = clf_timeout.classify("Refactor distributed scheduler", current_effort="medium")
        elapsed = time.perf_counter() - t0

        self.assertLess(elapsed, 0.25)
        self.assertEqual(res_open.backend, "fallback")
        self.assertEqual(res_open.effort, "medium")
        self.assertFalse(res_open.upgraded)

    def test_agy_engine_uses_no_tools_and_no_persistence(self) -> None:
        recorded: dict[str, Any] = {}

        class _StubAgyEngine:
            def _stream_with_config(self, req: Any, *, use_persistence: bool):
                raise AssertionError("private method must not be called")

            def stream_turn(self, req: Any):
                recorded["episode_id"] = req.episode_id
                recorded["tools"] = req.tools
                recorded["ephemeral"] = req.ephemeral
                recorded["cancel_event"] = req.cancel_event
                yield TurnChunk(delta="high", done=True)

        clf = ModelComplexityClassifier(backend="agy", agy_engine=_StubAgyEngine())
        res = clf.classify("Write a formal TLA+ specification", current_effort="low")
        self.assertEqual(res.backend, "agy")
        self.assertEqual(res.effort, "high")
        self.assertEqual(recorded["episode_id"], "")
        self.assertEqual(recorded["tools"], [])
        self.assertTrue(recorded["ephemeral"])
        self.assertIsNotNone(recorded["cancel_event"])

    def test_agy_cooperative_timeout_cancels_and_closes_stream(self) -> None:
        requests, workers = [], []
        cancelled, closed, overconsumed = (threading.Event() for _ in range(3))

        def stream(req):
            requests.append(req)
            workers.append(threading.current_thread())
            if req.cancel_event.wait(1):
                cancelled.set()
            try:
                yield TurnChunk(delta="high")
                overconsumed.set()
            finally:
                closed.set()

        engine = mock.Mock(spec=["stream_turn", "cancel_active_turns"], stream_turn=mock.Mock(side_effect=stream))
        clf = ModelComplexityClassifier(backend="agy", agy_engine=engine, agy_timeout_sec=0.05)
        start = time.perf_counter()
        result = clf.classify("Analyze distributed scheduler", current_effort="medium")
        self.assertLess(time.perf_counter() - start, 0.25)
        self.assertEqual((result.backend, result.effort, result.upgraded), ("fallback", "medium", False))
        self.assertTrue(requests[0].cancel_event.is_set())
        self.assertTrue(cancelled.wait(0.5))
        workers[0].join(0.5)
        self.assertFalse(workers[0].is_alive())
        self.assertTrue(closed.is_set())
        self.assertFalse(overconsumed.is_set())
        engine.cancel_active_turns.assert_not_called()
        self.assertTrue(clf._remote_slot.acquire(blocking=False))
        clf._remote_slot.release()

    def test_agy_noncooperative_worker_is_bounded_and_late_result_ignored(self) -> None:
        release = threading.Event()
        workers, requests, results = [], [], []
        peak = 0

        def stream(req):
            nonlocal peak
            workers.append(threading.current_thread())
            requests.append(req)
            peak = max(peak, sum(t.is_alive() and t.name == "shinobu-classifier-agy" for t in workers))
            release.wait(5)
            yield TurnChunk(delta="high", done=True)

        engine = mock.Mock(spec=["stream_turn", "cancel_active_turns"], stream_turn=mock.Mock(side_effect=stream))
        api = mock.Mock(return_value="medium")
        clf = ModelComplexityClassifier(
            backend="auto", api_caller=api, agy_engine=engine,
            agy_timeout_sec=0.05, initial_api_ema_ms=450,
        )
        callers = []
        try:
            first = clf.classify("Analyze scheduler", current_effort="medium")
            ema = clf.ema_ms
            start = time.perf_counter()
            for _ in range(20):
                results.append(clf.classify("Analyze scheduler", current_effort="medium"))
            callers = [threading.Thread(target=lambda: results.append(
                clf.classify("Analyze scheduler", current_effort="medium")
            )) for _ in range(24)]
            for caller in callers:
                caller.start()
            for caller in callers:
                caller.join(0.5)
                self.assertFalse(caller.is_alive())
            self.assertLess(time.perf_counter() - start, 0.25)
            self.assertEqual(len(results), 44)
            self.assertTrue(all((r.backend, r.effort, r.upgraded) == ("fallback", "medium", False)
                                for r in [first, *results]))
            self.assertEqual(peak, 1)
            self.assertEqual(len(workers), 1)
            self.assertTrue(workers[0].is_alive())
            self.assertTrue(requests[0].cancel_event.is_set())
            self.assertEqual(clf.ema_ms, ema)
            api.assert_not_called()
        finally:
            release.set()
            for thread in [*callers, *workers]:
                thread.join(1)
        self.assertEqual(clf.ema_ms, ema)
        self.assertEqual((first.backend, first.effort), ("fallback", "medium"))
        clf.backend = "agy"
        recovered = clf.classify("Analyze scheduler")
        self.assertEqual((recovered.backend, recovered.effort), ("agy", "high"))
        self.assertIsNot(requests[0].cancel_event, requests[1].cancel_event)
        engine.cancel_active_turns.assert_not_called()

    def test_api_busy_slot_and_release_on_success_parse_error_or_failure(self) -> None:
        entered, release = threading.Event(), threading.Event()
        results = []

        def api(*_args):
            entered.set()
            release.wait(2)
            return "high"

        caller = mock.Mock(side_effect=api)
        clf = ModelComplexityClassifier(backend="api", api_caller=caller)
        worker = threading.Thread(target=lambda: results.append(clf.classify("Analyze scheduler")))
        worker.start()
        try:
            self.assertTrue(entered.wait(0.5))
            ema = clf.ema_ms
            start = time.perf_counter()
            busy = clf.classify("Analyze scheduler", current_effort="medium")
            self.assertLess(time.perf_counter() - start, 0.25)
            self.assertEqual((busy.backend, busy.effort), ("fallback", "medium"))
            self.assertEqual(clf.ema_ms, ema)
            self.assertEqual(caller.call_count, 1)
        finally:
            release.set()
            worker.join(1)
        self.assertEqual(results[0].backend, "api")
        caller.side_effect = ["invalid", RuntimeError("API unavailable"), "medium"]
        self.assertEqual(clf.classify("Analyze scheduler").backend, "fallback")
        self.assertEqual(clf.classify("Analyze scheduler").backend, "fallback")
        self.assertEqual(clf.classify("Analyze scheduler").backend, "api")

    def test_agy_start_failure_releases_slot_and_single_argument_callable_recovers(self) -> None:
        clf = ModelComplexityClassifier(backend="agy", agy_callable=lambda prompt: "high")
        with mock.patch("threading.Thread.start", side_effect=RuntimeError("cannot start thread")):
            result = clf.classify("Analyze scheduler", current_effort="medium")
        self.assertEqual((result.backend, result.effort), ("fallback", "medium"))
        self.assertEqual(clf.classify("Analyze scheduler").backend, "agy")

    def test_api_content_length_success_and_drip_deadline(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        finished = threading.Event()
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = b'{"choices":[{"message":{"content":"high"}}]}' + b" " * 30
                chunk_size = 3 if self.path == "/chat/completions" else len(body)
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    for i in range(0, len(body), chunk_size):
                        self.wfile.write(body[i:i + chunk_size])
                        self.wfile.flush()
                        time.sleep(0.02 if chunk_size == 3 else 0)
                except OSError:
                    return
                finally:
                    finished.set()

            def log_message(self, *_args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        serving = threading.Thread(target=server.serve_forever, daemon=True)
        serving.start()
        self.addCleanup(serving.join, 1)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        clf = ModelComplexityClassifier(backend="api", api_model="test",
            api_base_url=f"http://127.0.0.1:{server.server_port}", api_timeout_sec=0.06)
        start = time.monotonic()
        result = clf.classify("Analyze scheduler", current_effort="medium")
        self.assertLess(time.monotonic() - start, 0.25)
        self.assertEqual((result.backend, result.effort), ("fallback", "medium"))
        ema = clf.ema_ms
        self.assertTrue(finished.wait(1))
        self.assertEqual(clf.ema_ms, ema)
        clf.api_base_url += "/complete"
        clf.api_timeout_sec = 0.6
        completed = clf.classify("Analyze scheduler")
        self.assertEqual((completed.backend, completed.effort, completed.reason), ("api", "high", "classified_high"))
        self.assertLess(clf.ema_ms["api"], ema["api"])
        response = _FakeHttpResponse({"choices": [{"message": {"content": "high"}}], "padding": "x" * (256 * 1024)})
        with mock.patch("urllib.request.urlopen", return_value=response):
            self.assertIn("ValueError", clf.classify("Analyze scheduler").reason)
        self.assertTrue(response.closed)

    def test_api_late_worker_holds_slot_and_start_failure_recovers(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        release, workers = threading.Event(), []
        def api(*_args):
            workers.append(threading.current_thread())
            release.wait(2)
            return "high"
        clf = ModelComplexityClassifier(backend="api", api_caller=api, api_timeout_sec=0.06)
        try:
            self.assertEqual(clf.classify("Analyze scheduler").backend, "fallback")
            ema = clf.ema_ms
            with ThreadPoolExecutor(max_workers=4) as callers:
                busy = list(callers.map(lambda _: clf.classify("Analyze scheduler"), range(4)))
            self.assertEqual(len(busy), 4)
            self.assertTrue(all("remote_busy" in result.reason for result in busy))
            self.assertEqual(len(workers), 1)
        finally:
            release.set()
            for worker in workers:
                worker.join(1)
        self.assertEqual(clf.ema_ms, ema)
        for target in ("threading.Thread", "threading.Thread.start"):
            with mock.patch(target, side_effect=RuntimeError("cannot start")):
                self.assertEqual(clf.classify("Analyze scheduler").backend, "fallback")
            self.assertEqual(clf.classify("Analyze scheduler").backend, "api")


class TestBuildClassifierFromEnv(unittest.TestCase):
    def _clean_classifier_env(self) -> dict[str, str]:
        return {
            k: v for k, v in os.environ.items() if not k.startswith("SHINOBU_CLASSIFIER_")
        }

    def test_disabled_or_no_backend_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = self._clean_classifier_env()
            env["SHINOBU_CLASSIFIER_ENABLED"] = "false"
            main_eng = OpenAICompatEngine(
                base_url="https://generativelanguage.googleapis.com/v1beta/openai",
                model="gemini-2.5-pro",
                api_key="key-1",
            )
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertIsNone(build_classifier_from_env(home, main_eng))

            env_empty = self._clean_classifier_env()
            with (
                mock.patch.dict(os.environ, env_empty, clear=True),
                mock.patch(
                    "shinobu_core.runtime.classifier._is_agy_sdk_available",
                    return_value=False,
                ),
            ):
                self.assertIsNone(build_classifier_from_env(home, None))

    def test_inherits_vertex_and_gemini_compat_defaults_from_main_engine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = self._clean_classifier_env()

            vertex_engine = OpenAICompatEngine(
                base_url="https://aiplatform.googleapis.com/v1/projects/demo/locations/global/endpoints/openapi",
                model="google/gemini-2.5-pro",
                api_key=GCP_METADATA_API_KEY,
            )
            gemini_engine = OpenAICompatEngine(
                base_url="https://generativelanguage.googleapis.com/v1beta/openai",
                model="gemini-2.5-pro",
                api_key="ai-studio-key",
            )

            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch(
                    "shinobu_core.runtime.classifier._is_agy_sdk_available",
                    return_value=False,
                ),
            ):
                clf_vertex = build_classifier_from_env(home, vertex_engine)
                self.assertIsNotNone(clf_vertex)
                assert clf_vertex is not None
                self.assertEqual(clf_vertex.api_model, VERTEX_DEFAULT_CLASSIFIER_MODEL)
                self.assertEqual(clf_vertex.api_key, GCP_METADATA_API_KEY)
                self.assertTrue(clf_vertex.has_api_backend)
                self.assertFalse(clf_vertex.has_agy_backend)

                clf_gemini = build_classifier_from_env(home, gemini_engine)
                self.assertIsNotNone(clf_gemini)
                assert clf_gemini is not None
                self.assertEqual(clf_gemini.api_model, GEMINI_DEFAULT_CLASSIFIER_MODEL)
                self.assertEqual(clf_gemini.api_key, "ai-studio-key")

    def test_env_overrides_and_agy_sdk_inheritance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            env = self._clean_classifier_env()
            env.update(
                {
                    "SHINOBU_CLASSIFIER_BACKEND": "auto",
                    "SHINOBU_CLASSIFIER_BASE_URL": "https://custom.gateway.test/v1",
                    "SHINOBU_CLASSIFIER_API_KEY": "override-key",
                    "SHINOBU_CLASSIFIER_MODEL": "custom-fast-classifier",
                    "SHINOBU_CLASSIFIER_TIMEOUT_SEC": "0.45",
                    "SHINOBU_CLASSIFIER_MIN_EFFORT": "minimal",
                    "SHINOBU_CLASSIFIER_MAX_EFFORT": "max",
                }
            )
            agy_main = AgySdkEngine(
                mode="gemini",
                api_key="main-agy-key",
                save_dir=str(home / "sessions"),
                session_map_path=str(home / "map.json"),
            )
            with mock.patch.dict(os.environ, env, clear=True):
                clf = build_classifier_from_env(home, agy_main)

            self.assertIsNotNone(clf)
            assert clf is not None
            self.assertTrue(clf.has_api_backend)
            self.assertTrue(clf.has_agy_backend)
            self.assertEqual(clf.api_base_url, "https://custom.gateway.test/v1")
            self.assertEqual(clf.api_key, "override-key")
            self.assertEqual(clf.api_model, "custom-fast-classifier")
            self.assertAlmostEqual(clf.api_timeout_sec, 0.45)
            self.assertAlmostEqual(clf.agy_timeout_sec, 0.45)
            self.assertEqual(clf.min_effort, "minimal")
            self.assertEqual(clf.max_effort, "max")
            # Cloned AGY classifier engine must strip persistence paths.
            self.assertIsNone(clf._agy_engine.save_dir)
            self.assertIsNone(clf._agy_engine.session_map_path)
            self.assertTrue(clf._agy_engine.disable_builtin_tools)

    def test_agy_backend_requires_credentials_or_ready_main_engine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            env_empty = self._clean_classifier_env()

            # SDK installed but no API key -> must NOT attach classifier_agy_sdk.
            with (
                mock.patch.dict(os.environ, env_empty, clear=True),
                mock.patch(
                    "shinobu_core.runtime.classifier._is_agy_sdk_available",
                    return_value=True,
                ),
            ):
                self.assertIsNone(build_classifier_from_env(home, None))

            # Main engine is unconfigured gemini AgySdkEngine with no key -> skip AGY.
            unready_main = AgySdkEngine(mode="gemini")
            with mock.patch.dict(os.environ, env_empty, clear=True):
                self.assertIsNone(build_classifier_from_env(home, unready_main))

            # Non-gemini litert AgySdkEngine is ready even without API key.
            local_main = AgySdkEngine(mode="litert", model_path=str(home / "m.task"))
            with mock.patch.dict(os.environ, env_empty, clear=True):
                clf_local = build_classifier_from_env(home, local_main)
                self.assertIsNotNone(clf_local)
                assert clf_local is not None
                self.assertTrue(clf_local.has_agy_backend)

            # SDK installed + GEMINI_API_KEY / SHINOBU_API_KEY -> AGY backend enabled.
            for key_name in ("GEMINI_API_KEY", "SHINOBU_API_KEY"):
                env_with_key = dict(env_empty)
                env_with_key[key_name] = "test-api-key"
                with (
                    mock.patch.dict(os.environ, env_with_key, clear=True),
                    mock.patch(
                        "shinobu_core.runtime.classifier._is_agy_sdk_available",
                        return_value=True,
                    ),
                ):
                    clf = build_classifier_from_env(home, None)
                    self.assertIsNotNone(clf)
                    assert clf is not None
                    self.assertTrue(clf.has_agy_backend)


if __name__ == "__main__":
    unittest.main()
