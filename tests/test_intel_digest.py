from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from unittest.mock import Mock
from contextlib import redirect_stdout
from io import StringIO
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from shinobu_core.intel import AntigravityIntelWatcher, IntelDigestSensor
from shinobu_core.protocol.events import EventKind


class IntelWiringTests(unittest.TestCase):
    def setUp(self):
        from shinobu_core.core.kernel import ShinobuKernel
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {
            "SHINOBU_DISABLE_PLUGINS": "1", "SHINOBU_INTEL_ENABLED": "0",
            "SHINOBU_INTEL_HOUR": "9", "SHINOBU_TZ_OFFSET_HOURS": "8",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.kernel = ShinobuKernel(home=Path(self.tmp.name))

    def daemon(self):
        from shinobu_core.server.cli import build_daemon
        daemon, store = build_daemon(self.kernel, engine_name="mock", port=0)
        self.addCleanup(store.close)
        self.addCleanup(daemon.stop)
        return daemon

    def test_default_off_and_enabled_daily_event(self):
        with patch("shinobu_core.intel.antigravity_watch._http_fetch") as fetch:
            daemon = self.daemon()
            self.assertNotIn(daemon.intel_sensor, daemon.heartbeat._sensors)
            self.assertFalse(daemon.intel_sensor.snapshot()["enabled"])
            daemon.heartbeat.tick_once()
            fetch.assert_not_called()
        for hour, expected in (("11", 11), ("invalid", 9), ("24", 9)):
            with self.subTest(hour=hour), patch.dict(os.environ, {
                "SHINOBU_INTEL_ENABLED": "1", "SHINOBU_INTEL_HOUR": hour,
            }):
                enabled = self.daemon()
                sensor = enabled.intel_sensor
                self.assertIn(sensor, enabled.heartbeat._sensors)
                self.assertEqual(sensor.snapshot()["target_hour"], expected)
                with patch.object(AntigravityIntelWatcher, "run_digest", return_value={"text": "📡 日报"}):
                    events = sensor(now=NOW + timedelta(hours=4))
                    self.assertEqual(events[0].payload["label"], "dev_intel_daily")
                    self.assertEqual(sensor.snapshot()["last_date"], "2026-12-02")

    def test_http_snapshot_digest_auth_validation_and_push(self):
        daemon = self.daemon()
        daemon.start(start_heartbeat=False)

        def request(path, body=None, authenticated=True):
            headers = {"Content-Type": "application/json"}
            if authenticated:
                headers["Authorization"] = f"Bearer {daemon.token}"
            req = Request(daemon.url + path, headers=headers,
                          data=json.dumps(body).encode() if body is not None else None)
            try:
                with urlopen(req, timeout=5) as response:
                    return json.load(response)
            except HTTPError as error:
                error.close()
                raise

        for path, body in (("/api/intel", None), ("/api/intel/digest", {})):
            with self.assertRaises(HTTPError) as error:
                request(path, body, authenticated=False)
            self.assertEqual(error.exception.code, 401)
        snapshot = request("/api/intel")
        self.assertFalse(snapshot["enabled"])
        result = {"ok": True, "text": "📡 情报"}
        with patch.object(AntigravityIntelWatcher, "run_digest", return_value=result) as run, patch.object(daemon, "publish_event") as publish:
            self.assertEqual(request("/api/intel/digest", {}), result)
            run.assert_called_once_with(mark_seen=True, ignore_watermark=False)
            publish.assert_not_called()
            request("/api/intel/digest", {"full": True, "push": True})
            self.assertEqual(run.call_args.kwargs, {"mark_seen": False, "ignore_watermark": True})
            self.assertEqual(publish.call_args.args[0].payload, {
                "source": "briefing", "label": "dev_intel_manual", "text": "📡 情报",
            })
            publish.reset_mock()
            run.return_value = {"ok": True, "text": ""}
            request("/api/intel/digest", {"push": True})
            publish.assert_not_called()
            for body in ({"full": "false"}, {"push": 1}):
                with self.assertRaises(HTTPError) as error:
                    request("/api/intel/digest", body)
                self.assertEqual(error.exception.code, 400)
            run.side_effect = RuntimeError("offline")
            with self.assertRaises(HTTPError) as error:
                request("/api/intel/digest", {})
            self.assertEqual(error.exception.code, 500)
        daemon.intel_sensor = None
        for path, body in (("/api/intel", None), ("/api/intel/digest", {})):
            with self.assertRaises(HTTPError) as error:
                request(path, body)
            self.assertEqual(error.exception.code, 503)

    def test_telegram_aliases_full_errors_and_proactive_prefix(self):
        from shinobu_core.cloud.telegram_bridge import TelegramBotBridge
        callback = Mock(return_value={"ok": True, "text": "📡 简报"})
        bridge = TelegramBotBridge("123:test", 123, on_chat=Mock(),
            on_approval_decision=Mock(), on_status=Mock(), on_nodes=Mock(),
            on_intel=callback, quiet_hours="off", proactive_cooldown_sec=0)
        with patch.object(bridge, "push_text") as push:
            for command, mode in (("/intel", ""), ("/agy full", "full"), ("/news all", "full")):
                result = bridge.handle_update({"message": {
                    "chat": {"id": 123, "type": "private"}, "text": command,
                }})
                self.assertEqual(result["action"], "command_intel")
                self.assertTrue(result["ok"])
                callback.assert_called_with(mode)
                push.assert_called_with("📡 简报")
            callback.side_effect = RuntimeError("123:test offline")
            result = bridge.handle_update({"message": {
                "chat": {"id": 123, "type": "private"}, "text": "/intel",
            }})
            self.assertFalse(result["ok"])
            self.assertNotIn("123:test", result["reply"])
            for text in ("📡 简报", "☀️ 早报", "普通简报"):
                bridge.push_proactive_event({"kind": "bubble", "payload": {
                    "source": "briefing", "label": text, "text": text,
                }})
                push.assert_called_with(text if text.startswith(("📡", "☀️")) else "☀️ " + text)

    def test_telegram_callback_uses_daemon_without_duplicate_push(self):
        from shinobu_core.server.cli import build_telegram_bridge
        bridge = build_telegram_bridge(bot_token="123:test", allowed_chat_id=123,
            daemon_url="http://127.0.0.1:18790", daemon_token="test-token")
        with patch("shinobu_core.server.cli._daemon_http_call", return_value={"text": "📡 简报"}) as call:
            self.assertEqual(bridge._on_intel("full"), {"text": "📡 简报"})
            self.assertEqual(call.call_args.args[2:5], (
                "POST", "/api/intel/digest", {"full": True, "push": False},
            ))

    def test_cli_flags_json_preview_and_failure_exit(self):
        from shinobu_core.server.cli import build_parser
        for flags, expected in (([], (True, False)), (["--full"], (True, True)),
                                (["--full", "--no-mark", "--json"], (False, True))):
            args = build_parser().parse_args(["intel", *flags])
            output = StringIO()
            result = {"ok": True, "text": "📡 简报"}
            with patch.object(AntigravityIntelWatcher, "run_digest", return_value=result) as run, redirect_stdout(output):
                self.assertEqual(args.func(args, self.kernel), 0)
            run.assert_called_once_with(mark_seen=expected[0], ignore_watermark=expected[1])
            if "--json" in flags:
                self.assertEqual(json.loads(output.getvalue()), result)
            else:
                self.assertEqual(output.getvalue().strip(), result["text"])
        args = build_parser().parse_args(["intel", "--json"])
        with patch.object(AntigravityIntelWatcher, "run_digest", return_value={"ok": False, "text": ""}), redirect_stdout(StringIO()):
            self.assertEqual(args.func(args, self.kernel), 1)


DOCS = [f"https://antigravity.google/{path}" for path in (
    "docs/changelog.md", "llms.txt", "docs/permissions.md", "docs/sandbox.md",
)]
RELEASES = [
    f"https://api.github.com/repos/google-antigravity/{repo}/releases"
    for repo in ("antigravity-cli", "antigravity-sdk-python")
]
FORUM = "https://discuss.ai.google.dev"
LATEST = f"{FORUM}/c/antigravity/64/l/latest.json"
NOW = datetime(2026, 12, 2, 1, 30, tzinfo=timezone.utc)


def topic(topic_id, title, *, tags=(), posts=2, likes=0, user_id=None, created=NOW):
    return {
        "id": topic_id, "title": title, "tags": list(tags),
        "posts_count": posts, "highest_post_number": posts, "like_count": likes,
        "created_at": created.isoformat(),
        "posters": [{"user_id": user_id}] if user_id is not None else [],
    }


class IntelDigestTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.state = self.home / "intel" / "antigravity_state.json"
        self.responses = {url: "Old rule\nUnchanged\n" for url in DOCS}
        self.responses.update({url: [] for url in RELEASES})
        self.calls = []
        self.forum()
        self.watcher = AntigravityIntelWatcher(self.home, fetch_fn=self.fetch)

    def fetch(self, url, timeout):
        self.calls.append((url, timeout))
        response = self.responses[url]
        if isinstance(response, Exception):
            raise response
        return response if isinstance(response, str) else json.dumps(response)

    def forum(self, *topics, users=()):
        self.responses[LATEST] = {"users": list(users), "topic_list": {"topics": list(topics)}}

    def detail(self, topic_id, **data):
        self.responses[f"{FORUM}/t/{topic_id}.json"] = data

    def run_digest(self, **kwargs):
        return self.watcher.run_digest(now=NOW, **kwargs)

    def test_baseline_preview_document_diff_and_release_watermarks(self):
        self.responses[RELEASES[0]] = [{"id": 1, "tag_name": "v1"}]
        self.assertTrue(self.run_digest(mark_seen=False)["is_baseline"])
        self.assertFalse(self.state.exists())
        baseline = self.run_digest()
        self.assertTrue(baseline["ok"])
        self.assertTrue(baseline["is_baseline"])
        self.assertFalse(baseline["has_updates"])
        self.assertIn("基线", baseline["text"])
        self.assertIn("v1", baseline["text"])
        self.assertEqual(set(self.calls), {(url, 8.0) for url in [*DOCS, *RELEASES, LATEST]})
        original_state = self.state.read_bytes()

        self.responses[DOCS[2]] = "New restricted rule\nUnchanged\n"
        self.responses[DOCS[3]] = "Unchanged\n"
        self.responses[RELEASES[0]].insert(0, {"id": 2, "tag_name": "v2"})
        preview = self.run_digest(mark_seen=False)
        self.assertTrue(preview["has_updates"])
        self.assertFalse(preview["is_baseline"])
        self.assertEqual(preview["sections"]["docs"][0]["added"], ["New restricted rule"])
        self.assertEqual(preview["sections"]["docs"][1]["removed"], ["Old rule"])
        self.assertIn("[官方实锤]", preview["text"])
        self.assertIn("v2", preview["text"])
        self.assertNotIn("v1", preview["text"])
        self.assertEqual(self.state.read_bytes(), original_state)
        self.assertTrue(self.run_digest()["has_updates"])

        self.watcher = AntigravityIntelWatcher(self.home, fetch_fn=self.fetch)
        unchanged = self.run_digest()
        self.assertFalse(unchanged["has_updates"])
        self.assertEqual(len(unchanged["text"].splitlines()), 1)
        replay = self.run_digest(ignore_watermark=True, mark_seen=False)
        self.assertIn("v1", replay["text"])
        self.assertIn("New restricted rule", replay["text"])
        self.assertFalse(self.run_digest()["has_updates"])

    def test_partial_failure_keeps_prior_snapshot_and_retries_on_recovery(self):
        self.run_digest()
        self.responses[DOCS[0]] = TimeoutError("offline")
        self.responses[RELEASES[1]] = "{}"
        self.forum(dict(topic(9, "Malformed topic"), tags=7))
        self.responses[DOCS[1]] = "New index\n"
        degraded = self.run_digest()
        self.assertTrue(degraded["ok"])
        self.assertTrue(degraded["has_updates"])
        self.assertEqual(set(degraded["errors"]), {DOCS[0], RELEASES[1], LATEST})
        self.responses[DOCS[0]] = "New changelog\n"
        self.responses[RELEASES[1]] = []
        self.forum()
        recovered = self.run_digest()
        self.assertEqual(recovered["sections"]["docs"][0]["removed"], ["Old rule", "Unchanged"])
        self.assertFalse(recovered["errors"])

    def test_an_initial_total_failure_does_not_create_a_baseline(self):
        self.responses = dict.fromkeys(self.responses, TimeoutError("offline"))
        result = self.run_digest()
        self.assertFalse(result["ok"])
        self.assertFalse(result["is_baseline"])
        self.assertEqual(len(result["errors"]), 7)
        self.assertFalse(self.state.exists())

    def test_forum_identity_advancing_posts_and_detail_cap(self):
        self.run_digest()
        official = [
            topic(1, "Announcement", tags=[{"name": "announcement"}]),
            topic(2, "Googler thread", user_id=21),
            topic(3, "Admin thread", user_id=22),
            topic(4, "Moderator thread", user_id=23),
            topic(5, "Next announcement", tags=["announcement"]),
        ]
        users = [
            {"id": 21, "flair_name": "google"}, {"id": 22, "admin": True},
            {"id": 23, "moderator": True}, {"id": -1, "flair_name": "google", "admin": True},
        ]
        self.forum(*official, topic(6, "System user", user_id=-1), users=users)
        for topic_id in range(1, 6):
            self.detail(topic_id, ai_topic_gist={"gist": f"Gist {topic_id}"}, post_stream={"posts": [
                {"user_id": 21, "post_number": 1, "cooked": "<p>Official opening</p>"},
                {"user_id": -1, "post_number": 2, "cooked": "System post"},
            ]})
        self.calls.clear()
        first = self.run_digest()
        detail_calls = [url for url, _ in self.calls if "/t/" in url]
        self.assertEqual(len(detail_calls), 4)
        self.assertIn("Official opening", first["text"])
        self.assertIn("Gist", first["text"])
        self.assertNotIn("System post", first["text"])
        self.assertEqual(len(first["sections"]["official_forum"]), 4)
        self.calls.clear()
        second = self.run_digest()
        self.assertEqual(len(second["sections"]["official_forum"]), 1)
        self.assertEqual(len([url for url, _ in self.calls if "/t/" in url]), 1)
        self.assertFalse(self.run_digest()["has_updates"])

        official[1]["highest_post_number"] = 4
        self.detail(2, post_stream={"posts": [
            {"user_id": 21, "post_number": 1, "cooked": "Old reply"},
            {"user_id": 77, "post_number": 4, "flair_name": "google", "cooked": "New official reply"},
        ]})
        advanced = self.run_digest()
        self.assertIn("New official reply", advanced["text"])
        self.assertNotIn("Old reply", advanced["text"])

    def test_failed_topic_detail_does_not_advance_its_watermark(self):
        self.run_digest()
        self.forum(topic(1, "Official update", tags=["announcement"]))
        url = f"{FORUM}/t/1.json"
        self.responses[url] = TimeoutError("offline")
        self.assertIn(url, self.run_digest()["errors"])
        self.detail(1, ai_topic_gist="Recovered", post_stream={"posts": []})
        self.assertIn("Recovered", self.run_digest()["text"])

    def test_forum_tail_failure_and_partial_response_retry_unseen_posts(self):
        self.run_digest()
        self.forum(topic(1, "Official update", tags=["announcement"], posts=100))
        self.detail(1, post_stream={"posts": [{"post_number": 1}]})
        next_number = 2
        for response, seen, failed in (
            (TimeoutError("offline"), 1, True),
            ({"post_stream": {"posts": [None]}}, 1, True),
            ({"post_stream": {"posts": [{"post_number": True}, {"post_number": "100"}]}}, 1, False),
            ({"post_stream": {"posts": [{"post_number": 70}]}}, 70, False),
            ({"post_stream": {"posts": [{"post_number": 100, "user_id": 21,
                                        "flair_name": "GoOgLe", "raw": "Recovered reply"}]}}, 100, False),
        ):
            with self.subTest(seen=seen, response=response):
                tail = f"{FORUM}/t/1/{next_number}.json"
                if seen > 1:
                    response["post_stream"]["posts"][:0] = [{"post_number": n} for n in range(next_number, seen)]
                    self.responses[f"{FORUM}/t/1/{seen + 1}.json"] = {"post_stream": {"posts": []}}
                self.responses[tail] = response
                self.calls.clear()
                result = self.run_digest()
                self.assertIn((tail, 8.0), self.calls)
                self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["forum"]["official"]["1"], seen)
                self.assertEqual(tail in result["errors"], failed)
                if seen == 100:
                    self.assertIn("Recovered reply", result["text"])
                next_number = seen + 1
        self.assertFalse(self.run_digest()["has_updates"])

    def test_forum_tail_is_merged_once_and_preserves_gist(self):
        self.forum(topic(1, "Official update", tags=["announcement"], posts=100))
        opening = {"post_number": 1, "user_id": 21, "admin": True, "raw": "Opening"}
        self.detail(1, ai_topic_gist="First-page gist", post_stream={"posts": [opening]})
        tail = f"{FORUM}/t/1/100.json"
        self.responses[f"{FORUM}/t/1/2.json"] = {"post_stream": {"posts": [{"post_number": n} for n in range(2, 100)]}}
        self.responses[tail] = {"post_stream": {"posts": [
            opening, {"post_number": 100, "user_id": 21, "admin": True, "raw": "Latest reply"},
        ]}}
        result = self.run_digest()
        entry, = result["sections"]["official_forum"]
        self.assertEqual(entry["gist"], "First-page gist")
        self.assertEqual([reply["post_number"] for reply in entry["replies"]], [1, 100])
        self.assertIn("Latest reply", result["text"])
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["forum"]["official"]["1"], 100)
        self.assertEqual(self.calls.count((tail, 8.0)), 1)

    def test_forum_pages_cover_middle_and_resume_without_skipping(self):
        url = f"{FORUM}/t/1"
        def page(start, stop):
            return {"post_stream": {"posts": [
                {"post_number": n, "user_id": 21, "admin": True,
                 "raw": "Middle official reply" if n == 50 else ""}
                for n in range(start, stop + 1)]}}
        self.forum(topic(1, "Paged update", tags=["announcement"], posts=100))
        self.responses[f"{url}/2.json"] = page(2, 20)
        for mode in ("success", "failure", "budget", "tail", "deleted", "single_tail", "single_window", "centered"):
            with self.subTest(mode=mode):
                self.responses[f"{url}.json"] = page(1, 1 if mode.startswith("single_") else 20)
                self.watcher._write_state({"forum": {"official": {"1": 20}}})
                for start in (21, 41, 61, 81):
                    self.responses[f"{url}/{start}.json"] = page(start, start + 19)
                if mode == "failure":
                    self.responses[f"{url}/21.json"] = TimeoutError("middle offline")
                elif mode == "budget":
                    for n in range(21, 26):
                        self.responses[f"{url}/{n}.json"] = page(n, n)
                elif mode == "tail":
                    self.responses[f"{url}/21.json"] = page(81, 100)
                elif mode == "deleted":
                    self.responses[f"{url}/21.json"] = page(22, 40)
                elif mode == "centered":
                    self.responses[f"{url}/21.json"] = page(11, 30)
                    del self.responses[f"{url}/21.json"]["post_stream"]["posts"][10]
                    self.responses[f"{url}/31.json"] = page(31, 60)
                self.responses[f"{url}/100.json"] = page(100 if mode == "single_tail" else 81, 100)
                self.calls.clear()
                result = self.run_digest()
                self.assertIn((f"{url}/21.json", 8.0), self.calls)
                water = json.loads(self.state.read_text(encoding="utf-8"))["forum"]["official"]["1"]
                self.assertLessEqual(len([u for u, _ in self.calls if u.startswith(url + "/")]), 4)
                if mode in ("success", "deleted", "single_tail", "single_window", "centered"):
                    self.assertIn("Middle official reply", result["text"])
                    self.assertEqual(water, 100)
                    before = self.state.read_bytes()
                    self.assertIn("Middle official reply", self.run_digest(ignore_watermark=True, mark_seen=False)["text"])
                    self.assertEqual(self.state.read_bytes(), before)
                    self.assertFalse(self.run_digest()["has_updates"])
                else:
                    self.assertEqual(water, 24 if mode == "budget" else 20)
                    self.responses[f"{url}/{water + 1}.json"] = page(water + 1, 80)
                    self.assertIn("Middle official reply", self.run_digest()["text"])

    def test_community_filters_weak_topics_and_labels_resonance_and_heat(self):
        self.run_digest()
        weak = topic(1, "Credits draining")
        older = topic(2, "Weekly quota", created=NOW - timedelta(hours=25))
        unrelated = topic(3, "Editor colors", posts=10, likes=5)
        self.forum(weak, older, unrelated)
        self.assertFalse(self.run_digest()["has_updates"])

        second = topic(4, "Account changes", tags=[{"slug": "billing"}])
        hot = topic(5, "429 errors", likes=3, created=NOW - timedelta(hours=25))
        self.forum(weak, older, unrelated, second, hot)
        community = self.run_digest()["sections"]["community"]
        self.assertEqual({item["id"] for item in community}, {1, 4, 5})
        self.assertIn("[多帖共振·社区旁证]", community[0]["labels"])
        self.assertIn("[高热反馈·社区旁证]", community[-1]["labels"])
        self.assertFalse(self.run_digest()["has_updates"])

        second["highest_post_number"] += 4
        community = self.run_digest()["sections"]["community"]
        self.assertEqual([item["id"] for item in community], [4])
        self.assertIn("[高热反馈·社区旁证]", community[0]["labels"])

    def test_atomic_state_replacement_failure_leaves_previous_state(self):
        self.run_digest()
        original = self.state.read_bytes()
        self.responses[DOCS[0]] = "New changelog\n"
        with patch("shinobu_core.intel.antigravity_watch.os.replace", side_effect=OSError("locked")):
            failed = self.run_digest()
        self.assertFalse(failed["ok"])
        self.assertIn("state", failed["errors"])
        self.assertEqual(self.state.read_bytes(), original)
        self.assertEqual(list(self.state.parent.iterdir()), [self.state])
        self.assertTrue(self.run_digest()["has_updates"])

    def test_sensor_uses_local_date_and_does_no_io_before_due_or_after_first_run(self):
        self.assertEqual(IntelDigestSensor(self.watcher)(now=NOW), [])
        sensor = IntelDigestSensor(self.watcher, enabled=True, target_hour=9)
        self.assertEqual(sensor(now=NOW - timedelta(hours=1)), [])
        self.assertEqual(self.calls, [])
        self.assertFalse(self.state.exists())

        events = sensor(now=NOW + timedelta(hours=2))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, EventKind.BUBBLE)
        self.assertEqual(events[0].payload, {
            "source": "briefing", "label": "dev_intel_daily", "schedule_id": "dev_intel:2026-12-02",
            "date": "2026-12-02", "text": events[0].payload["text"],
        })
        self.calls.clear()
        self.assertEqual(sensor(now=NOW + timedelta(hours=3)), [])
        self.assertEqual(self.calls, [])
        self.assertEqual(len(sensor(now=NOW + timedelta(days=1))), 1)

    def test_quiet_empty_digest_suppresses_the_scheduled_bubble(self):
        self.run_digest()
        quiet = AntigravityIntelWatcher(self.home, fetch_fn=self.fetch, quiet_when_empty=True)
        sensor = IntelDigestSensor(quiet, enabled=True)
        self.assertEqual(sensor(now=NOW), [])
        self.calls.clear()
        self.assertEqual(sensor(now=NOW), [])
        self.assertEqual(self.calls, [])
