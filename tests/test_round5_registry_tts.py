"""Round 5 regression tests for shinobu_core.cloud registry, tts_router, and tts_gateway."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from email.message import Message
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from shinobu_core.cloud.registry import WorkerRecord, WorkerRegistry
from shinobu_core.cloud.tts_gateway import (
    EdgeTTSHandler,
    _is_allowed_host_header,
    save_upstream_config,
)
from shinobu_core.cloud.tts_router import TtsRouter, _default_http_post


class TestWorkerRecordValidationAndClock(unittest.TestCase):
    def test_base_url_rejects_non_http_empty_and_control_chars(self) -> None:
        bad_urls = [
            "",
            "   ",
            "ftp://127.0.0.1:8080",
            "file:///etc/passwd",
            "gopher://127.0.0.1:70/_1",
            "http://",
            "https://",
            "http://:8080",
            "http://user:pass@",
            "http://127.0.0.1:99999",
            "http://127.0.0.1:8080\r\nX-Evil: 1",
            "http://127.0.0.1:8080\x00",
            "http://evil host:8080",
            "127.0.0.1:8080",
        ]
        for bad in bad_urls:
            with self.subTest(base_url=bad):
                with self.assertRaises(ValueError):
                    WorkerRecord(worker_id="w1", role="tts", base_url=bad)

    def test_base_url_accepts_valid_http_https_and_ipv6(self) -> None:
        r1 = WorkerRecord(worker_id="w1", role="tts", base_url="  http://127.0.0.1:8080/  ")
        self.assertEqual(r1.base_url, "http://127.0.0.1:8080")
        r2 = WorkerRecord(worker_id="w2", role="tts", base_url="https://[::1]:8443/v1/")
        self.assertEqual(r2.base_url, "https://[::1]:8443/v1")
        r3 = WorkerRecord(worker_id="w3", role="tts", base_url="HTTP://100.64.0.5:5050")
        self.assertEqual(r3.base_url, "HTTP://100.64.0.5:5050")

    def test_ttl_sec_and_last_seen_reject_nan_inf_and_nonpositive_ttl(self) -> None:
        for bad_ttl in (float("nan"), float("inf"), float("-inf"), 0.0, -5.0):
            with self.subTest(ttl_sec=bad_ttl):
                with self.assertRaises(ValueError):
                    WorkerRecord(
                        worker_id="w1",
                        role="tts",
                        base_url="http://127.0.0.1:8080",
                        ttl_sec=bad_ttl,
                    )
        for bad_seen in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(last_seen=bad_seen):
                with self.assertRaises(ValueError):
                    WorkerRecord(
                        worker_id="w1",
                        role="tts",
                        base_url="http://127.0.0.1:8080",
                        last_seen=bad_seen,
                    )

    def test_last_seen_none_fallback_in_is_expired_and_to_dict(self) -> None:
        rec = WorkerRecord(
            worker_id="w1",
            role="tts",
            base_url="http://127.0.0.1:8080",
            ttl_sec=10.0,
        )
        self.assertIsNone(rec.last_seen)
        self.assertFalse(rec.is_expired(now=500.0))
        payload = rec.to_dict(now=500.0)
        self.assertEqual(payload["last_seen"], 500.0)
        self.assertEqual(payload["age_sec"], 0.0)
        self.assertTrue(payload["online"])
        self.assertFalse(payload["expired"])

    def test_monotonic_clock_registry_expires_worker_instead_of_immortality(self) -> None:
        now = [100.0]
        registry = WorkerRegistry(clock=lambda: now[0])

        rec = WorkerRecord(
            worker_id="gpu-mono",
            role="tts",
            base_url="http://100.64.0.12:9000",
            capabilities=("tts",),
            ttl_sec=10.0,
        )
        stored = registry.register(rec)
        self.assertEqual(stored.last_seen, 100.0)
        self.assertIsNotNone(registry.get_online("tts"))

        now[0] = 109.5
        self.assertIsNotNone(registry.get_online("tts"))

        now[0] = 110.5
        self.assertIsNone(registry.get_online("tts"))

    def test_register_preserves_explicit_positive_last_seen_and_falls_back_for_nonpositive(self) -> None:
        now = [200.0]
        registry = WorkerRegistry(clock=lambda: now[0])

        explicit = WorkerRecord(
            worker_id="w-explicit",
            role="tts",
            base_url="http://127.0.0.1:9001",
            ttl_sec=30.0,
            last_seen=195.0,
        )
        self.assertEqual(registry.register(explicit).last_seen, 195.0)

        zero_seen = WorkerRecord(
            worker_id="w-zero",
            role="tts",
            base_url="http://127.0.0.1:9002",
            ttl_sec=30.0,
            last_seen=0.0,
        )
        self.assertEqual(registry.register(zero_seen).last_seen, 200.0)


class TestTtsRouterUrlSchemeGuard(unittest.TestCase):
    def test_default_http_post_blocks_illegal_schemes_before_urlopen(self) -> None:
        bad_urls = [
            "file:///etc/passwd",
            "ftp://attacker.example/leak",
            "http://",
            "http://127.0.0.1:8080\r\nX-Injected: 1",
        ]
        with mock.patch("urllib.request.urlopen") as mock_urlopen:
            for url in bad_urls:
                with self.subTest(url=url):
                    with self.assertRaises(ValueError):
                        _default_http_post(
                            url,
                            {"Authorization": "Bearer top-secret"},
                            b"{}",
                            5.0,
                        )
            mock_urlopen.assert_not_called()

    def test_router_rejects_mutated_illegal_base_url_without_leaking_token(self) -> None:
        for bad_url in (
            "ftp://attacker.example/steal",
            "file:///etc/passwd",
            "http://127.0.0.1:8080\r\nX-Leak: 1",
        ):
            with self.subTest(bad_url=bad_url):
                mutated = WorkerRecord(
                    worker_id="gpu-1",
                    role="tts",
                    base_url="http://127.0.0.1:8080",
                    capabilities=("tts",),
                    token="super-secret-token",
                    ttl_sec=60.0,
                )
                # Simulate post-construction mutation bypassing WorkerRecord.__post_init__
                mutated.base_url = bad_url
                registry = WorkerRegistry(clock=lambda: 100.0)

                calls: list[tuple[str, dict[str, str]]] = []

                def spy_post(
                    url: str,
                    headers: dict[str, str],
                    body: bytes,
                    timeout_sec: float,
                ) -> tuple[int, dict[str, str], bytes]:
                    calls.append((url, dict(headers)))
                    return (200, {"content-type": "audio/ogg"}, b"OggS-fake")

                router = TtsRouter(registry, http_post=spy_post)
                with mock.patch.object(registry, "get_online", return_value=mutated):
                    with self.assertRaises(RuntimeError):
                        router.synthesize("hello world")
                self.assertEqual(calls, [])


class TestTtsGatewayHostCheckAndAtomicSave(unittest.TestCase):
    def _make_handler(
        self,
        host_header: str | None,
        bind_host: str,
    ) -> tuple[EdgeTTSHandler, list[tuple[HTTPStatus, dict[str, object]]]]:
        handler = EdgeTTSHandler.__new__(EdgeTTSHandler)
        headers = Message()
        if host_header is not None:
            headers["Host"] = host_header
        handler.headers = headers
        handler.server = SimpleNamespace(
            bind_host=bind_host,
            server_address=(bind_host, 5050),
        )
        sent: list[tuple[HTTPStatus, dict[str, object]]] = []
        handler._send_json = lambda status, payload: sent.append((status, payload))  # type: ignore[method-assign]
        return handler, sent

    def test_allowed_host_header_accepts_loopback_and_bound_private_hosts(self) -> None:
        # Tailscale / private IPv4 bind host
        for ok_host in (
            "localhost",
            "localhost:5050",
            "127.0.0.1",
            "127.0.0.1:5050",
            "[::1]",
            "[::1]:5050",
            "100.64.0.12",
            "100.64.0.12:5050",
        ):
            with self.subTest(ok_host=ok_host):
                self.assertTrue(_is_allowed_host_header(ok_host, bind_host="100.64.0.12"))

        for bad_host in (
            None,
            "",
            "100.64.0.99",
            "100.64.0.99:5050",
            "evil.example.com",
            "evil.example.com:5050",
            "100.64.0.12@evil.com",
            "100.64.0.12/admin",
            "100.64.0.12:5050\r\nX-Inject: 1",
        ):
            with self.subTest(bad_host=bad_host):
                self.assertFalse(_is_allowed_host_header(bad_host, bind_host="100.64.0.12"))

        # Private IPv6 bind host (canonical comparison across compressed/expanded forms)
        self.assertTrue(
            _is_allowed_host_header("[fd7a:115c:a1e0::1]:5050", bind_host="fd7a:115c:a1e0::1")
        )
        self.assertTrue(
            _is_allowed_host_header("[fd7a:115c:a1e0:0:0:0:0:1]:5050", bind_host="fd7a:115c:a1e0::1")
        )
        self.assertTrue(
            _is_allowed_host_header("[fd7a:115c:a1e0::1]", bind_host="[fd7a:115c:a1e0::1]")
        )
        self.assertFalse(
            _is_allowed_host_header("[fd7a:115c:a1e0::2]:5050", bind_host="fd7a:115c:a1e0::1")
        )
        # Unspecified bind address must never match
        self.assertFalse(_is_allowed_host_header("0.0.0.0:5050", bind_host="0.0.0.0"))

    def test_handler_check_loopback_host_with_private_bind_host(self) -> None:
        ok_handler, ok_sent = self._make_handler("100.64.0.12:5050", bind_host="100.64.0.12")
        self.assertTrue(ok_handler._check_loopback_host())
        self.assertEqual(ok_sent, [])

        ok_v6, ok_v6_sent = self._make_handler("[fd7a:115c:a1e0::1]:5050", bind_host="fd7a:115c:a1e0::1")
        self.assertTrue(ok_v6._check_loopback_host())
        self.assertEqual(ok_v6_sent, [])

        bad_handler, bad_sent = self._make_handler("100.64.0.99:5050", bind_host="100.64.0.12")
        self.assertFalse(bad_handler._check_loopback_host())
        self.assertEqual(len(bad_sent), 1)
        self.assertEqual(bad_sent[0][0], HTTPStatus.FORBIDDEN)

    def test_save_upstream_config_concurrent_threads_no_race_or_leftover_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "tts_upstream.json"
            errors: list[BaseException] = []
            barrier = threading.Barrier(8)

            def worker(tid: int) -> None:
                try:
                    barrier.wait()
                    for idx in range(20):
                        save_upstream_config(
                            cfg_path,
                            {
                                "enabled": True,
                                "base_url": f"http://127.0.0.1:{9000 + tid}",
                                "api_key": f"key-{tid}-{idx}",
                                "timeout_sec": 15.0,
                            },
                        )
                except BaseException as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            parsed = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertTrue(parsed["enabled"])
            self.assertTrue(str(parsed["base_url"]).startswith("http://127.0.0.1:"))
            leftovers = [p.name for p in Path(tmpdir).iterdir() if p.suffix == ".tmp"]
            self.assertEqual(leftovers, [])

    def test_save_upstream_config_cleans_up_temp_file_on_replace_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "tts_upstream.json"
            with mock.patch.object(os, "replace", side_effect=OSError("simulated replace failure")):
                with self.assertRaises(OSError):
                    save_upstream_config(
                        cfg_path,
                        {
                            "enabled": True,
                            "base_url": "http://127.0.0.1:8080",
                            "api_key": "k",
                            "timeout_sec": 10.0,
                        },
                    )
            leftovers = list(Path(tmpdir).iterdir())
            self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
