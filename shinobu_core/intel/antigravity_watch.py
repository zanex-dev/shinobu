"""采集 Antigravity 官方文档、GitHub 发版与论坛信号。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from html import unescape
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any
from urllib.request import Request, urlopen

from shinobu_core.protocol.events import Event, EventKind

HttpFetchFn = Callable[[str, float], str]

_DOCS = (
    "https://antigravity.google/docs/changelog.md",
    "https://antigravity.google/llms.txt",
    "https://antigravity.google/docs/permissions.md",
    "https://antigravity.google/docs/sandbox.md",
)
_RELEASES = {
    name: f"https://api.github.com/repos/google-antigravity/{name}/releases"
    for name in ("antigravity-cli", "antigravity-sdk-python")
}
_FORUM = "https://discuss.ai.google.dev"
_LATEST = f"{_FORUM}/c/antigravity/64/l/latest.json"
_OFFICIAL = "[官方实锤]"
_COMMUNITY = "[社区旁证]"
_RESONANCE = "[多帖共振·社区旁证]"
_HOT = "[高热反馈·社区旁证]"
_BILLING_TERMS = re.compile(
    r"\b(?:quotas?|credits?|billing|limits?|5[- ]hour|weekly|multipliers?|drain\w*|"
    r"overages?|429|cache|suspend\w*|entitlements?|downgrad\w*|routing)\b",
    re.IGNORECASE,
)


def _http_fetch(url: str, timeout: float) -> str:
    request = Request(url, headers={"User-Agent": "shinobu-core-intel"})
    with urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8-sig")


def _document(text: str) -> str:
    if not text.strip():
        raise ValueError("文档响应为空")
    return text


def _release_key(release: dict[str, Any]) -> str:
    key = release.get("id") or release.get("tag_name") or release.get("html_url")
    if not key:
        raise ValueError("发版条目缺少标识")
    return str(key)


def _json_list(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
        raise ValueError("响应缺少对象列表")
    return data


def _release_list(text: str) -> list[dict[str, Any]]:
    releases = [release for release in _json_list(json.loads(text)) if not release.get("draft")]
    for release in releases:
        _release_key(release)
    return releases


def _number(value: Any) -> int:
    return value if type(value) is int and value > 0 else 0


def _is_googler(user: dict[str, Any], id_key: str) -> bool:
    return _number(user.get(id_key)) > 0 and (
        str(user.get("flair_name", "")).lower() == "google"
        or user.get("admin") is True
        or user.get("moderator") is True
    )


def _tags(topic: dict[str, Any]) -> set[str]:
    tags = set()
    for tag in topic.get("tags") or []:
        names = (tag.get("slug"), tag.get("name")) if isinstance(tag, dict) else (tag,)
        tags.update(name.strip().lower() for name in names if isinstance(name, str))
    return tags


def _forum_feed(text: str) -> tuple[list[dict[str, Any]], set[int]]:
    data = json.loads(text)
    topics = _json_list(data["topic_list"]["topics"])
    for topic in topics:
        if not _number(topic.get("id")):
            raise ValueError("论坛主题缺少正数 ID")
        if any(topic.get(key) is not None and not isinstance(topic[key], list) for key in ("tags", "posters")):
            raise ValueError("论坛主题的标签或发帖人列表无效")
    users = _json_list(data.get("users") or [])
    return topics, {user["id"] for user in users if _is_googler(user, "id")}


def _plain(text: Any) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", str(text or ""))).split())


def _topic_detail(text: str) -> tuple[list[dict[str, Any]], str]:
    data = json.loads(text)
    gist = data.get("ai_topic_gist")
    if isinstance(gist, dict):
        gist = gist.get("gist") or gist.get("text") or gist.get("summary")
    stream = data.get("post_stream")
    if stream is None and not gist:
        raise ValueError("论坛详情缺少帖子或摘要")
    return _json_list(stream["posts"]) if stream is not None else [], _plain(gist)


def _topic_activity(topic: dict[str, Any]) -> tuple[int, int, int]:
    posts = _number(topic.get("posts_count"))
    return max(posts, _number(topic.get("highest_post_number"))), posts, _number(topic.get("like_count"))


def _recent(topic: dict[str, Any], now: datetime) -> bool:
    timestamp = topic.get("created_at") or topic.get("bumped_at") or topic.get("last_posted_at")
    if not isinstance(timestamp, str):
        return False
    try:
        date = datetime.fromisoformat(timestamp)
    except ValueError:
        return False
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    return now - timedelta(hours=24) <= date <= now


def _doc_diff(previous: list[str], current: list[str]) -> tuple[list[str], list[str]]:
    added, removed = [], []
    if previous == current:
        return added, removed
    for action, old_start, old_end, new_start, new_end in SequenceMatcher(
        None, previous, current, autojunk=False,
    ).get_opcodes():
        if action in {"insert", "replace"}:
            added.extend(current[new_start:new_end])
        if action in {"delete", "replace"}:
            removed.extend(previous[old_start:old_end])
    return added, removed


def _topic_entry(topic: dict[str, Any], labels: list[str]) -> dict[str, Any]:
    topic_id = topic["id"]
    return {
        "id": topic_id, "title": _plain(topic.get("title")) or f"主题 {topic_id}",
        "url": f"{_FORUM}/t/{topic_id}", "labels": labels,
    }


class AntigravityIntelWatcher:
    """保存逐源水位，支持只读预览和重看当前快照。"""

    def __init__(
        self, home: Path, *, fetch_fn: HttpFetchFn | None = None,
        tz_offset_hours: float = 8.0, quiet_when_empty: bool = False,
    ) -> None:
        self._state_path = Path(home) / "intel" / "antigravity_state.json"
        self._fetch_fn = fetch_fn if fetch_fn is not None else _http_fetch
        self._timezone = timezone(timedelta(hours=tz_offset_hours))
        self._quiet_when_empty = quiet_when_empty
        self._lock = Lock()

    def _local_datetime(self, now: datetime | None) -> datetime:
        if now is None:
            return datetime.now(self._timezone)
        if now.tzinfo is None:
            return now.replace(tzinfo=self._timezone)
        return now.astimezone(self._timezone)

    def _read_source(self, url: str, decode: Callable[[str], Any], errors: dict[str, str]) -> Any:
        try:
            return decode(self._fetch_fn(url, 8.0))
        except Exception as exc:
            errors[url] = f"{type(exc).__name__}: {exc}"
            close_exc = getattr(exc, "close", None)
            if callable(close_exc):
                try:
                    close_exc()
                except Exception:
                    pass
            return None

    def _load_state(self, errors: dict[str, str]) -> dict[str, Any]:
        try:
            state = json.loads(self._state_path.read_text(encoding="utf-8"))
            if not isinstance(state, dict) or any(not isinstance(value, dict) for value in state.values()):
                raise ValueError("情报水位格式无效")
            forum = state.get("forum", {})
            if any(not isinstance(forum.get(key, {}), dict) for key in ("official", "community")):
                raise ValueError("论坛水位格式无效")
            return state
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            errors["state"] = f"读取水位失败：{exc}"
            return {}

    def _write_state(self, state: dict[str, Any]) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self._state_path.parent, delete=False,
            ) as stream:
                temporary_path = Path(stream.name)
                json.dump(state, stream, ensure_ascii=False, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, self._state_path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def run_digest(
        self, *, mark_seen: bool = True, ignore_watermark: bool = False, now: datetime | None = None,
    ) -> dict[str, Any]:
        """返回当日简报，只有成功读取的来源会推进水位。"""
        local_dt = self._local_datetime(now)
        date = local_dt.date().isoformat()
        errors: dict[str, str] = {}
        sections: dict[str, list[dict[str, Any]]] = {
            "docs": [], "releases": [], "official_forum": [], "community": [],
        }
        with self._lock:
            state = self._load_state(errors)
            has_baseline = any(state.get(key) for key in ("docs", "releases", "forum"))
            docs = state.setdefault("docs", {})
            releases = state.setdefault("releases", {})
            forum = state.setdefault("forum", {})
            successes = 0

            for url in _DOCS:
                document = self._read_source(url, _document, errors)
                if document is None:
                    continue
                successes += 1
                previous = docs.get(url)
                current = document.splitlines()
                docs[url] = document
                if ignore_watermark:
                    added, removed = current, []
                else:
                    added, removed = _doc_diff(previous.splitlines(), current) if isinstance(previous, str) else ([], [])
                    if has_baseline and not (added or removed):
                        continue
                sections["docs"].append({
                    "url": url, "label": _OFFICIAL, "line_count": len(current),
                    "added": added, "removed": removed,
                })

            for repo, url in _RELEASES.items():
                entries = self._read_source(url, _release_list, errors)
                if entries is None:
                    continue
                successes += 1
                known = releases.get(repo)
                seen = {key for key in known if isinstance(key, str)} if isinstance(known, list) else set()
                for release in entries:
                    key = _release_key(release)
                    if ignore_watermark or not has_baseline or (known is not None and key not in seen):
                        sections["releases"].append({
                            "repo": repo, "label": _OFFICIAL,
                            "title": _plain(release.get("name") or release.get("tag_name")) or key,
                            "tag": _plain(release.get("tag_name")),
                            "url": release.get("html_url") or f"https://github.com/google-antigravity/{repo}/releases",
                        })
                    seen.add(key)
                releases[repo] = sorted(seen)

            feed = self._read_source(_LATEST, _forum_feed, errors)
            if feed is not None:
                successes += 1
                topics, googlers = feed
                self._collect_forum(topics, googlers, local_dt, forum, sections, errors, ignore_watermark)

            ok = successes > 0
            is_baseline = ok and not has_baseline and not ignore_watermark
            has_updates = not is_baseline and any(sections.values())
            if mark_seen and ok:
                try:
                    self._write_state(state)
                except OSError as exc:
                    errors["state"] = f"写入水位失败：{exc}"
                    ok = False

        text = self._format_digest(date, sections, errors, is_baseline, has_updates, successes)
        return {"ok": ok, "has_updates": has_updates, "is_baseline": is_baseline, "date": date,
                "text": text, "sections": sections, "errors": errors}

    def _collect_forum(
        self, topics: list[dict[str, Any]], googlers: set[int], now: datetime,
        forum: dict[str, Any], sections: dict[str, list[dict[str, Any]]],
        errors: dict[str, str], replay: bool,
    ) -> None:
        official = forum.setdefault("official", {})
        community = forum.setdefault("community", {})
        candidates = []
        signals = []
        for topic in topics:
            tags = _tags(topic)
            is_official = "announcement" in tags or any(
                _number(poster.get("user_id")) in googlers or _is_googler(poster, "user_id")
                for poster in topic.get("posters") or [] if isinstance(poster, dict)
            )
            if is_official:
                topic_key = str(topic["id"])
                highest, _, _ = _topic_activity(topic)
                previous = _number(official.get(topic_key))
                if replay or highest > previous or topic_key not in official:
                    candidates.append((topic, highest, previous))
            elif "billing" in tags or _BILLING_TERMS.search(
                " ".join([_plain(topic.get("title")), _plain(topic.get("excerpt")), *tags])
            ):
                signals.append(topic)

        for topic, highest, previous in candidates[:4]:
            entry = _topic_entry(topic, [_OFFICIAL])
            detail = self._read_source(f"{entry['url']}.json", _topic_detail, errors)
            if detail is None:
                continue
            posts, gist = detail
            by_num = {_number(p.get("post_number")): p for p in posts if _number(p.get("post_number"))}
            contiguous = 0 if replay else previous
            for page in range(5):
                while contiguous + 1 in by_num:
                    contiguous += 1
                if contiguous >= highest or page == 4:
                    break
                next_target = contiguous + 1
                window = self._read_source(f"{entry['url']}/{next_target}.json", _topic_detail, errors)
                if window is None:
                    break
                window_posts, window_gist = window
                numbers = [_number(p.get("post_number")) for p in window_posts if _number(p.get("post_number"))]
                first_unread = min((n for n in numbers if n >= next_target), default=0)
                if (not numbers or numbers != sorted(set(numbers))
                        or max(numbers) <= contiguous or not first_unread or first_unread > next_target + 1):
                    break
                by_num.update((_number(p.get("post_number")), p) for p in window_posts if _number(p.get("post_number")))
                gist = window_gist or gist
                contiguous = max(numbers)
            replies = []
            for post in by_num.values():
                number = _number(post.get("post_number"))
                if not number or (not replay and number <= previous):
                    continue
                if _number(post.get("user_id")) in googlers or _is_googler(post, "user_id"):
                    reply = _plain(post.get("cooked") or post.get("raw") or post.get("excerpt"))
                    if reply:
                        replies.append({"post_number": number, "text": reply})
            entry.update({"gist": gist, "replies": replies})
            sections["official_forum"].append(entry)
            official[str(topic["id"])] = max(previous, contiguous)

        recent_ids = {topic["id"] for topic in signals if _recent(topic, now)}
        for topic in signals:
            topic_key = str(topic["id"])
            highest, posts, likes = _topic_activity(topic)
            previous = community.get(topic_key, {})
            if not isinstance(previous, dict):
                previous = {}
            old_highest = _number(previous.get("highest"))
            old_posts = _number(previous.get("posts"))
            old_likes = _number(previous.get("likes"))
            reported = previous.get("reported") is True
            resonance = topic["id"] in recent_ids and len(recent_ids) >= 2
            eligible = posts > 2 or likes > 0 or resonance
            new_replies = max(highest - old_highest, posts - old_posts, 0) if previous else 0
            if eligible and (replay or not reported or new_replies or old_likes < 3 <= likes):
                labels = []
                if resonance:
                    labels.append(_RESONANCE)
                if likes >= 3 or posts >= 5 or new_replies >= 4:
                    labels.append(_HOT)
                entry = _topic_entry(topic, labels or [_COMMUNITY])
                entry.update({"posts_count": posts, "like_count": likes, "new_replies": new_replies})
                sections["community"].append(entry)
                reported = True
            community[topic_key] = {"highest": max(highest, old_highest), "posts": max(posts, old_posts),
                                    "likes": max(likes, old_likes), "reported": reported}

    def _format_digest(
        self, date: str, sections: dict[str, list[dict[str, Any]]], errors: dict[str, str],
        baseline: bool, updated: bool, successes: int,
    ) -> str:
        status = f"，{len(errors)} 项异常" if errors else ""
        if not successes:
            return f"Antigravity 开发情报 {date}：采集失败{status}。"
        if not (baseline or updated):
            return "" if self._quiet_when_empty and not errors else f"Antigravity 开发情报 {date}：暂无新增{status}。"

        title = "基线速览" if baseline else "更新简报"
        lines = [f"Antigravity 开发情报 {date}｜{title}{status}"]
        for doc in sections["docs"]:
            lines.append(f"{doc['label']} {doc['url']}（{doc['line_count']} 行）")
            for symbol, changes in (("+", doc["added"]), ("-", doc["removed"])):
                lines.extend(f"  {symbol} {line}" for line in changes[:12])
                if len(changes) > 12:
                    lines.append(f"  {symbol} 另有 {len(changes) - 12} 行")
        for release in sections["releases"]:
            title = release["title"]
            if release["tag"] and release["tag"] not in title:
                title = f"{title}（{release['tag']}）"
            lines.append(f"{release['label']} {release['repo']} {title} {release['url']}")
        for entry in sections["official_forum"] + sections["community"]:
            labels = " ".join(entry["labels"])
            lines.append(f"{labels} {entry['title']} {entry['url']}")
            if entry.get("gist"):
                lines.append(f"  主题摘要：{entry['gist'][:300]}")
            for reply in entry.get("replies", [])[-4:]:
                lines.append(f"  官方回复 #{reply['post_number']}：{reply['text'][:300]}")
        return "\n".join(lines)


class IntelDigestSensor:
    """到达本地目标时段后，每天执行一次情报简报采集。"""

    def __init__(
        self, watcher: AntigravityIntelWatcher, *, enabled: bool = False, target_hour: int = 9,
    ) -> None:
        if not 0 <= target_hour <= 23:
            raise ValueError("target_hour 必须在 0 到 23 之间")
        self._watcher = watcher
        self._enabled = enabled
        self._target_hour = target_hour
        self._last_date: str | None = None
        self._lock = Lock()

    def snapshot(self) -> dict[str, Any]:
        """返回调度状态，不触发采集或推进水位。"""
        with self._lock:
            return {
                "enabled": self._enabled, "target_hour": self._target_hour,
                "last_date": self._last_date,
            }

    def run_digest(
        self, *, mark_seen: bool = True, ignore_watermark: bool = False,
    ) -> dict[str, Any]:
        """手动采集独立于每日开关与调度日期。"""
        return self._watcher.run_digest(mark_seen=mark_seen, ignore_watermark=ignore_watermark)

    def __call__(self, now: datetime | None = None) -> list[Event]:
        if not self._enabled:
            return []
        local_dt = self._watcher._local_datetime(now)
        if local_dt.hour < self._target_hour:
            return []
        date = local_dt.date().isoformat()
        with self._lock:
            if self._last_date is not None and date <= self._last_date:
                return []
            self._last_date = date
        result = self._watcher.run_digest(now=local_dt)
        if not result["text"]:
            return []
        return [Event(kind=EventKind.BUBBLE, payload={
            "source": "briefing", "label": "dev_intel_daily", "schedule_id": f"dev_intel:{date}",
            "date": date, "text": result["text"],
        })]
