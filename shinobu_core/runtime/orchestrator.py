# -*- coding: utf-8 -*-
"""
Core conversation orchestrator for Shinobu.

Connects `PrefixFreezer`, `MemoryStore`, append-only trailing memory tools,
`EngineAdapter`, `ShinobuKernel` / `HookBus`, and `Consolidator` while strictly
preserving per-episode L0 prefix immutability (Prefix KV Cache safety).
"""

from __future__ import annotations

import dataclasses
from contextlib import contextmanager
from datetime import UTC, datetime
import inspect
import json
import logging
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Iterator, Sequence
import uuid

from shinobu_core.core.kernel import ShinobuKernel, default_home
from shinobu_core.engines.openai_compat import normalize_reasoning_effort
from shinobu_core.memory.consolidator import ConsolidationResult, consolidate_episode
from shinobu_core.memory.store import MemoryStore
from shinobu_core.memory.tools import build_memory_tools
from shinobu_core.protocol.engine import (
    EngineAdapter,
    MediaAttachment,
    ToolSpec,
    TurnCancelledError,
    TurnRequest,
)


class _CombinedCancelEvent:
    """Read-only view that is set when either local or external cancel event is set."""

    __slots__ = ("_local", "_external")

    def __init__(self, local: threading.Event, external: Any = None) -> None:
        self._local = local
        self._external = external

    def is_set(self) -> bool:
        if self._local.is_set():
            return True
        ext = self._external
        if ext is None:
            return False
        fn = getattr(ext, "is_set", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:
                return False
        return bool(ext)
from shinobu_core.protocol.events import Event
from shinobu_core.runtime.classifier import EFFORT_RANK, ratchet_effort
from shinobu_core.soul.loader import ensure_soul_files, load_soul
from shinobu_core.soul.prefix_freezer import (
    FrozenPrefix,
    PrefixFreezer,
    freeze_prefix,
    verify_frozen,
)

logger = logging.getLogger(__name__)

_REDACTED_VALUE = "[REDACTED]"
_SENSITIVE_ARG_EXACT: frozenset[str] = frozenset(
    {
        "auth",
        "auth_token",
        "authorization",
        "bearer",
        "bearer_token",
        "access_token",
        "refresh_token",
        "id_token",
        "session_token",
        "csrf_token",
        "bot_token",
        "node_token",
        "token",
        "api_key",
        "apikey",
        "access_key",
        "private_key",
        "signing_key",
        "master_key",
        "session_key",
        "secret",
        "client_secret",
        "password",
        "passwd",
        "passphrase",
        "cookie",
        "set_cookie",
        "credential",
        "credentials",
    }
)
_NON_SECRET_TOKEN_KEYS: frozenset[str] = frozenset(
    {
        "tokens",
        "max_tokens",
        "token_count",
        "token_limit",
        "token_budget",
        "prompt_tokens",
        "completion_tokens",
        "input_tokens",
        "output_tokens",
        "saved_tokens",
        "cached_tokens",
    }
)
_SENSITIVE_ARG_SUFFIXES: tuple[str, ...] = (
    "_token",
    "_secret",
    "_password",
    "_passwd",
    "_passphrase",
    "_api_key",
    "_apikey",
    "_access_key",
    "_private_key",
    "_signing_key",
    "_master_key",
    "_session_key",
    "_credential",
    "_credentials",
    "_cookie",
    "_auth",
)
_SENSITIVE_ARG_SEGMENTS: frozenset[str] = frozenset(
    {
        "secret",
        "password",
        "passwd",
        "passphrase",
        "authorization",
        "credential",
        "credentials",
        "cookie",
        "apikey",
    }
)
_INLINE_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
        _REDACTED_VALUE,
    ),
    (
        re.compile(r"(?i)\b(Bearer\s+)[^\s\"',;\}]+"),
        r"\1" + _REDACTED_VALUE,
    ),
    (
        re.compile(
            r'(?i)(["\']?(?:auth_token|access_token|refresh_token|api_key|apikey|'
            r'client_secret|password|passwd|passphrase|secret|authorization)["\']?'
            r'\s*[:=]\s*)(?:"[^"]*"|\'[^\']*\'|[^\s,;\}\]]+)'
        ),
        r"\1" + _REDACTED_VALUE,
    ),
)


def _is_sensitive_arg_key(key: Any) -> bool:
    norm = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", str(key))
    norm = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", norm)
    norm = re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_")
    if not norm or norm in _NON_SECRET_TOKEN_KEYS or norm.endswith("_tokens"):
        return False
    if norm in _SENSITIVE_ARG_EXACT or norm.endswith(_SENSITIVE_ARG_SUFFIXES):
        return True
    return any(seg in _SENSITIVE_ARG_SEGMENTS for seg in norm.split("_"))


def _redact_tool_arguments(value: Any) -> Any:
    """Return a deep-copied argument structure with known credential fields redacted."""
    if isinstance(value, dict):
        redacted: dict[Any, Any] = {}
        for k, v in value.items():
            if _is_sensitive_arg_key(k):
                redacted[k] = v if (v is None or v == "") else _REDACTED_VALUE
            else:
                redacted[k] = _redact_tool_arguments(v)
        return redacted
    if isinstance(value, (list, tuple)):
        return [_redact_tool_arguments(item) for item in value]
    if isinstance(value, str):
        cleaned = value
        for pattern, replacement in _INLINE_SECRET_PATTERNS:
            cleaned = pattern.sub(replacement, cleaned)
        return cleaned
    return value


def _assemble_initial_user_text(
    user_text: str,
    recall_block: str,
    plugin_blocks: Sequence[str],
    max_trailing_bytes: int | None,
) -> str:
    """Assemble initial turn user text with optional UTF-8 byte cap for trailing blocks.

    Original `user_text` and frozen L0 `system_prefix` are always preserved verbatim.
    When `max_trailing_bytes` is set, trailing blocks (including separators and host
    auto-recall) are admitted whole in priority order and dropped whole if over budget.
    """
    if max_trailing_bytes is None:
        return "\n\n".join([user_text + recall_block, *plugin_blocks])
    budget = max(0, int(max_trailing_bytes))
    if budget == 0:
        return user_text
    used = 0
    head = user_text
    if recall_block:
        rb_bytes = len(recall_block.encode("utf-8"))
        if used + rb_bytes <= budget:
            head = user_text + recall_block
            used += rb_bytes
    kept: list[str] = [head]
    for piece in plugin_blocks:
        if not piece:
            continue
        chunk_bytes = len(("\n\n" + piece).encode("utf-8"))
        if used + chunk_bytes <= budget:
            kept.append(piece)
            used += chunk_bytes
    return "\n\n".join(kept)


def _parse_utc_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _classification_to_dict(result: Any) -> dict[str, Any] | None:
    if result is None:
        return None
    if isinstance(result, dict):
        return dict(result)
    if dataclasses.is_dataclass(result) and not isinstance(result, type):
        return dataclasses.asdict(result)
    effort = getattr(result, "effort", None)
    if isinstance(effort, str):
        return {
            "effort": effort,
            "backend": str(getattr(result, "backend", "") or ""),
            "elapsed_ms": int(getattr(result, "elapsed_ms", 0) or 0),
            "upgraded": bool(getattr(result, "upgraded", False)),
            "reason": str(getattr(result, "reason", "") or ""),
        }
    return None


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _generate_episode_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"ep-{stamp}-{uuid.uuid4().hex[:6]}"


def _invoke_tool(spec: ToolSpec, arguments: dict[str, Any]) -> str:
    """Invoke a ToolSpec handler cleanly and coerce its output to string."""
    args = dict(arguments) if isinstance(arguments, dict) else {}
    sig = inspect.signature(spec.handler)
    accepts_var_kw = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    )
    if accepts_var_kw:
        result = spec.handler(**args)
    else:
        filtered = {k: v for k, v in args.items() if k in sig.parameters}
        result = spec.handler(**filtered)
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False)


_RECALL_SMALLTALK: frozenset[str] = frozenset(
    {
        "嗯",
        "嗯嗯",
        "哦",
        "哦哦",
        "啊",
        "好",
        "好的",
        "好呀",
        "好吧",
        "行",
        "行吧",
        "可以",
        "收到",
        "明白",
        "知道",
        "知道了",
        "谢",
        "谢谢",
        "谢谢你",
        "感谢",
        "哈哈",
        "哈哈哈",
        "呵呵",
        "嘻嘻",
        "晚安",
        "早安",
        "早上好",
        "中午好",
        "晚上好",
        "你好",
        "您好",
        "在吗",
        "在不在",
        "没事",
        "拜拜",
        "再见",
        "hi",
        "hey",
        "hello",
        "ok",
        "okay",
        "yes",
        "no",
        "yeah",
        "yep",
        "nope",
        "lol",
        "haha",
        "thanks",
        "thx",
        "ty",
        "bye",
        "goodnight",
        "morning",
    }
)

_EN_RECALL_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "are", "but", "not", "you", "all", "can", "had",
        "her", "was", "one", "our", "out", "did", "get", "has", "him", "his",
        "how", "its", "let", "may", "now", "old", "see", "two", "way", "who",
        "she", "too", "use", "what", "when", "where", "which", "why", "with",
        "that", "this", "from", "have", "were", "been", "they", "them", "their",
        "will", "would", "could", "should", "about", "into", "just", "like",
        "then", "than", "very", "also", "still", "back", "well", "here", "there",
        "some", "more", "only", "your", "mine", "does", "dont", "didnt", "cant",
        "wont", "is", "am", "be", "to", "of", "in", "on", "at", "by", "it",
        "as", "or", "if", "my", "me", "we", "us", "he", "so", "up", "do", "go",
        "no", "ok", "hi", "hey", "hello", "please", "tell", "remember", "still",
    }
)

_RE_EDGE_PUNCT = re.compile(r"^[\s\W_]+|[\s\W_]+$", re.UNICODE)
_RE_LATIN_OR_CJK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,}|[\u4e00-\u9fff]+")
_RE_CJK_SPLIT = re.compile(
    r"(?:我们还|你们还|他们还|还记得|不记得|记不记得|是不是|有没有|能不能|可不可以|为什么|怎么样|"
    r"帮我查|帮我看|帮我|请问|关于|记得|之前|以前|上次|昨天|昨晚|今天|今晚|明天|明晚|最近|现在|目前|"
    r"刚刚|刚才|什么|怎么|哪里|哪个|哪些|多少|如何|怎样|来着|一下|一点|这个|那个|这些|那些|"
    r"可以|应该|需要|喜欢|想要|提到|说过|聊过|问过|我们|你们|他们|"
    r"[的了呢吗吧啊呀哦嘛呗么我你您他她它咱是在有没不很太真也都就还再又把被给让说问聊喝吃用做看去来到过着])+"
)


def _extract_recall_queries(user_text: str) -> list[str]:
    """
    Extract 1~3 meaningful Chinese phrases or English keywords for local recall.

    Filters out empty input and short small-talk greetings/acknowledgements.
    """
    text = str(user_text or "").strip()
    if not text:
        return []

    cleaned = _RE_EDGE_PUNCT.sub("", text)
    if len(cleaned) < 2:
        return []
    if cleaned.lower() in _RECALL_SMALLTALK:
        return []

    queries: list[str] = []
    seen: set[str] = set()

    def _add(candidate: str) -> None:
        item = candidate.strip()
        if not item:
            return
        key = item.lower()
        if key in seen or key in _RECALL_SMALLTALK:
            return
        seen.add(key)
        queries.append(item)

    for match in _RE_LATIN_OR_CJK.finditer(text):
        token = match.group(0)
        if "\u4e00" <= token[0] <= "\u9fff":
            for seg in _RE_CJK_SPLIT.split(token):
                seg = seg.strip()
                if len(seg) < 2:
                    continue
                _add(seg)
                if len(seg) >= 6 and len(queries) < 3:
                    _add(seg[:4])
                if len(queries) >= 3:
                    return queries[:3]
        else:
            norm = token.strip("._-")
            low = norm.lower()
            if len(norm) < 2 or low in _EN_RECALL_STOPWORDS:
                continue
            if norm.isdigit() and len(norm) < 3:
                continue
            _add(norm)
            if len(queries) >= 3:
                return queries[:3]

    return queries[:3]


def _normalize_recall_content(item: dict[str, Any], source: str) -> str:
    raw = item.get("content")
    if not raw and source == "fact":
        key = str(item.get("key") or "").strip()
        val = str(item.get("value") or "").strip()
        raw = f"{key}: {val}" if key and val else (val or key)
    return re.sub(r"\s+", " ", str(raw or "")).strip()


def _build_auto_recall_block(
    store: MemoryStore,
    user_text: str,
    *,
    active_episode_id: str,
    limit: int,
    max_chars: int,
) -> str:
    """
    Build a lightweight read-only memory recall hint block via local 0ms FTS5/LIKE search.

    - Skips turns belonging to `active_episode_id` (and tool audit turns).
    - Prioritizes `facts` and historical `episodes` summaries over past turns.
    - Truncates strictly within `max_chars` and returns `""` on no hits or errors.
    """
    if limit <= 0 or max_chars <= 0:
        return ""
    header = "\n\n[Auto Memory Recall (read-only hints)]"
    if max_chars <= len(header) + 5:
        return ""

    queries = _extract_recall_queries(user_text)
    if not queries:
        return ""

    per_query_limit = max(int(limit) * 2, 6)
    candidates: list[tuple[int, int, dict[str, Any]]] = []
    seen_ids: set[tuple[str, Any]] = set()
    seen_texts: set[str] = set()
    order_idx = 0

    for query in queries:
        try:
            hits = store.search(query, limit=per_query_limit)
        except Exception:
            continue
        if not hits:
            continue
        for item in hits:
            if not isinstance(item, dict):
                continue
            source = str(item.get("source") or "").strip().lower()
            ep_id = item.get("episode_id")
            if source == "turn":
                if active_episode_id and ep_id == active_episode_id:
                    continue
                if str(item.get("role") or "").strip().lower() == "tool":
                    continue

            content = _normalize_recall_content(item, source)
            if not content:
                continue

            item_id = item.get("id")
            if item_id is not None:
                dedup_id = (source, item_id)
                if dedup_id in seen_ids:
                    continue
                seen_ids.add(dedup_id)

            norm_key = content.lower()
            if norm_key in seen_texts:
                continue
            seen_texts.add(norm_key)

            if source == "fact":
                priority = 0
            elif source in {"episode", "episode_summary", "summary"}:
                priority = 1
            else:
                priority = 2

            candidates.append(
                (
                    priority,
                    order_idx,
                    {"source": source, "role": item.get("role"), "content": content},
                )
            )
            order_idx += 1

    if not candidates:
        return ""

    candidates.sort(key=lambda row: (row[0], row[1]))

    lines: list[str] = [header]
    used = len(header)
    added = 0
    for _, _, entry in candidates:
        if added >= limit:
            break
        source = entry["source"]
        content = entry["content"]
        if source == "fact":
            prefix = "- [fact] "
        elif source in {"episode", "episode_summary", "summary"}:
            prefix = "- [episode] "
        else:
            role = str(entry.get("role") or "past").strip() or "past"
            prefix = f"- [past {role}] "
        line = f"{prefix}{content}"

        remaining = max_chars - used - 1
        if remaining < len(prefix) + 4:
            break
        if len(line) > remaining:
            cut = remaining - 3
            if cut <= len(prefix):
                break
            line = line[:cut].rstrip() + "..."

        lines.append(line)
        used += 1 + len(line)
        added += 1

    if added == 0:
        return ""
    return "\n".join(lines)


class Orchestrator:
    """
    Streaming multi-turn conversation orchestrator with L0 prefix freezing,
    append-only trailing tool loops (up to 4 rounds), and sleep consolidation.
    """

    DEFAULT_MAX_TOOL_ROUNDS = 4
    DEFAULT_AUTO_RECALL_LIMIT = 4
    DEFAULT_AUTO_RECALL_MAX_CHARS = 480

    def __init__(
        self,
        home: Path | str | None,
        store: MemoryStore,
        engine: EngineAdapter,
        kernel: ShinobuKernel | None = None,
        consolidator_engine: EngineAdapter | None = None,
        *,
        history_limit: int = 50,
        max_tool_rounds: int = DEFAULT_MAX_TOOL_ROUNDS,
        auto_recall_limit: int = DEFAULT_AUTO_RECALL_LIMIT,
        auto_recall_max_chars: int = DEFAULT_AUTO_RECALL_MAX_CHARS,
        classifier: Any | None = None,
        inactivity_archive_sec: float = 0.0,
        on_episode_reset: Callable[[dict[str, Any]], Any] | None = None,
        clock: Callable[[], float] | None = None,
        trailing_max_bytes: int | None = None,
        before_turn_consume: bool | None = None,
    ) -> None:
        self.home: Path = Path(home) if home is not None else default_home()
        self.store: MemoryStore = store
        self.engine: EngineAdapter = engine
        self.kernel: ShinobuKernel | None = kernel
        self.consolidator_engine: EngineAdapter = consolidator_engine or engine
        self.history_limit: int = max(1, int(history_limit))
        self.max_tool_rounds: int = max(1, int(max_tool_rounds))
        self.auto_recall_limit: int = max(0, int(auto_recall_limit))
        self.auto_recall_max_chars: int = max(0, int(auto_recall_max_chars))
        self.trailing_max_bytes: int | None = (
            None if trailing_max_bytes is None else max(0, int(trailing_max_bytes))
        )
        self.before_turn_consume: bool | None = (
            None if before_turn_consume is None else bool(before_turn_consume)
        )
        self.classifier: Any | None = classifier
        self.inactivity_archive_sec: float = max(0.0, float(inactivity_archive_sec))
        self._on_episode_reset: Callable[[dict[str, Any]], Any] | None = on_episode_reset
        self._has_custom_clock: bool = clock is not None
        self._clock: Callable[[], float] = clock or time.monotonic

        self._freezer: PrefixFreezer = PrefixFreezer()
        self._active_prefix: FrozenPrefix | None = None
        self._meta_lock = threading.Condition()
        self._episode_gen = 0
        self._in_flight_by_ep: dict[str, int] = {}
        self._rotating = False
        self._in_flight_turns: int = 0
        self._active_cancels: set[threading.Event] = set()
        self._state: str = "idle"
        self._mood: str = "calm"

        min_eff = self._resolve_classifier_bound("min_effort", "low")
        max_eff = self._resolve_classifier_bound("max_effort", "high")
        if EFFORT_RANK[min_eff] > EFFORT_RANK[max_eff]:
            min_eff, max_eff = "low", "high"
        self._min_effort: str = min_eff
        self._max_effort: str = max_eff
        self._episode_effort: str = self._min_effort
        self._manual_effort: str = ""
        self._last_classification: dict[str, Any] | None = None
        self._last_activity_mono: float | None = None
        self._last_activity_episode_id: str | None = None

        ensure_soul_files(self.home)

    def _resolve_classifier_bound(self, attr: str, default: str) -> str:
        raw = getattr(self.classifier, attr, None) if self.classifier is not None else None
        if isinstance(raw, str) and raw.strip():
            try:
                norm = normalize_reasoning_effort(raw)
                if norm in EFFORT_RANK:
                    return norm
            except ValueError:
                pass
        return default

    def _touch_activity(self, episode_id: str) -> None:
        self._last_activity_mono = float(self._clock())
        self._last_activity_episode_id = episode_id

    def set_manual_reasoning_effort(self, effort: str | None) -> str:
        """Lock reasoning effort to a specific tier, or clear lock back to auto/default."""
        raw = "" if effort is None else str(effort).strip().lower()
        if raw in ("", "default", "auto"):
            self._manual_effort = ""
            return ""
        norm = normalize_reasoning_effort(raw)
        if not norm or norm not in EFFORT_RANK:
            raise ValueError(f"Unsupported reasoning effort: {effort!r}")
        self._manual_effort = norm
        return self._manual_effort

    def reasoning_snapshot(self) -> dict[str, Any]:
        """Return a JSON-serializable snapshot of current reasoning effort state."""
        if self._manual_effort:
            mode = "manual"
            effective_effort = self._manual_effort
        elif self.classifier is not None:
            mode = "auto"
            effective_effort = self._episode_effort
        else:
            mode = "default"
            effective_effort = ""
        return {
            "mode": mode,
            "effective_effort": effective_effort,
            "episode_effort": self._episode_effort,
            "manual_effort": self._manual_effort,
            "last_classification": (
                dict(self._last_classification)
                if self._last_classification is not None
                else None
            ),
        }

    def _reset_episode_reasoning(
        self,
        *,
        reason: str,
        closed_episode_id: str | None = None,
        new_episode_id: str | None = None,
    ) -> None:
        prev_episode_effort = self._episode_effort
        prev_manual_effort = self._manual_effort
        self._manual_effort = ""
        self._episode_effort = self._min_effort
        self._last_classification = None
        if self._on_episode_reset is not None:
            payload = {
                "reason": reason,
                "closed_episode_id": closed_episode_id,
                "episode_id": new_episode_id,
                "previous_episode_effort": prev_episode_effort,
                "previous_manual_effort": prev_manual_effort,
                "episode_effort": self._episode_effort,
                "manual_effort": self._manual_effort,
                "mode": "auto" if self.classifier is not None else "default",
            }
            try:
                self._on_episode_reset(payload)
            except Exception as exc:
                logger.warning("Orchestrator on_episode_reset callback failed: %s", exc)

    def _invoke_classifier(
        self,
        user_text: str,
        current_effort: str,
        recent_history: list[dict[str, Any]],
    ) -> Any:
        classify_fn = getattr(self.classifier, "classify", None)
        if not callable(classify_fn):
            if callable(self.classifier):
                classify_fn = self.classifier
            else:
                raise TypeError("classifier must expose a callable classify() method")

        sig = inspect.signature(classify_fn)
        params = sig.parameters
        accepts_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        kwargs: dict[str, Any] = {}
        if "current_effort" in params or accepts_var_kw:
            kwargs["current_effort"] = current_effort
        if "recent_context" in params:
            ann = str(params["recent_context"].annotation or "")
            recent_slice = recent_history[-4:]
            if any(tok in ann for tok in ("list", "List", "Sequence", "Iterable")):
                kwargs["recent_context"] = list(recent_slice)
            else:
                formatted = "\n".join(
                    f"{m.get('role', '')}: {str(m.get('content', ''))[:120]}"
                    for m in recent_slice
                ).strip()
                kwargs["recent_context"] = formatted[:360]
        return classify_fn(user_text, **kwargs)

    def _resolve_turn_effort(
        self,
        user_text: str,
        recent_history: list[dict[str, Any]],
    ) -> str:
        """Resolve effective reasoning effort once per user turn (round_idx == 0)."""
        if self._manual_effort:
            return self._manual_effort
        if self.classifier is None:
            return ""

        current = self._episode_effort or self._min_effort
        try:
            raw_result = self._invoke_classifier(user_text, current, recent_history)
            cls_dict = _classification_to_dict(raw_result)
            if cls_dict is not None:
                candidate = str(cls_dict.get("effort") or current)
            elif isinstance(raw_result, str) and raw_result.strip():
                candidate = raw_result.strip()
                cls_dict = {
                    "effort": candidate,
                    "backend": "custom",
                    "elapsed_ms": 0,
                    "upgraded": False,
                    "reason": "",
                }
            else:
                candidate = current
                cls_dict = {
                    "effort": current,
                    "backend": "fallback",
                    "elapsed_ms": 0,
                    "upgraded": False,
                    "reason": "unrecognized_classifier_result",
                }
            new_effort = ratchet_effort(
                current,
                candidate,
                min_effort=self._min_effort,
                max_effort=self._max_effort,
            )
            upgraded = EFFORT_RANK[new_effort] > EFFORT_RANK[current]
            self._episode_effort = new_effort
            cls_dict["effort"] = new_effort
            cls_dict["upgraded"] = upgraded
            self._last_classification = cls_dict
        except Exception as exc:
            logger.warning(
                "Complexity classifier failed; retaining effort %s: %s", current, exc
            )
            self._episode_effort = current
            self._last_classification = {
                "effort": current,
                "backend": "fallback",
                "elapsed_ms": 0,
                "upgraded": False,
                "reason": f"error: {exc}",
            }
        return self._episode_effort

    def check_and_archive_inactive(self) -> dict[str, Any] | None:
        """Zero-token lazy archive if the active episode has >=1 turn and exceeded inactivity TTL."""
        if self.inactivity_archive_sec <= 0 or self._in_flight_turns or self._rotating:
            return None

        ep_id: str | None = (
            self._active_prefix.episode_id if self._active_prefix is not None else None
        )
        if ep_id is not None:
            existing = self.store.get_episode(ep_id)
            if existing is None or existing["status"] != "active":
                ep_id = None
        if ep_id is None:
            active_ep = self.store.get_active_episode()
            if active_ep is not None:
                ep_id = str(active_ep["id"])
        if ep_id is None:
            return None

        latest_turns = self.store.get_turns(ep_id, limit=1)
        if not latest_turns:
            return None

        mono_elapsed: float | None = None
        if (
            self._last_activity_mono is not None
            and self._last_activity_episode_id == ep_id
        ):
            mono_elapsed = max(0.0, float(self._clock()) - self._last_activity_mono)

        db_elapsed: float | None = None
        if mono_elapsed is None or not self._has_custom_clock:
            turn_dt = _parse_utc_timestamp(latest_turns[-1].get("created_at"))
            if turn_dt is not None:
                db_elapsed = max(
                    0.0, (datetime.now(UTC) - turn_dt).total_seconds()
                )

        elapsed_candidates = [v for v in (mono_elapsed, db_elapsed) if v is not None]
        if not elapsed_candidates:
            return None

        if max(elapsed_candidates) >= self.inactivity_archive_sec:
            return self.archive_and_reset(summary="(超时无活跃自动归档)")
        return None

    @property
    def active_episode_id(self) -> str | None:
        return self._active_prefix.episode_id if self._active_prefix is not None else None

    @property
    def active_prefix(self) -> FrozenPrefix | None:
        return self._active_prefix

    @property
    def state(self) -> str:
        return self._state

    @property
    def mood(self) -> str:
        return self._mood

    # ------------------------------------------------------------------
    # Internal helpers (HookBus & Kernel tools)
    # ------------------------------------------------------------------

    def _get_hook_bus(self) -> Any:
        if self.kernel is None:
            return None
        for attr in ("hooks", "hook_bus", "bus"):
            bus = getattr(self.kernel, attr, None)
            if bus is not None and callable(getattr(bus, "emit", None)):
                return bus
        return None

    def _emit_hook(self, event_name: str, payload: Any) -> None:
        bus = self._get_hook_bus()
        if bus is None:
            return
        bus.emit(event_name, payload)

    def _make_event(
        self,
        kind: str,
        payload: dict[str, Any],
        episode_id: str,
    ) -> Event:
        event = Event(
            kind=kind,
            payload=payload,
            ts=_utc_now_iso(),
            episode_id=episode_id,
        )
        self._emit_hook(kind, event)
        return event

    def _transition_state(self, new_state: str, episode_id: str) -> Event | None:
        with self._meta_lock:
            if self._state == new_state or (new_state == "idle" and self._in_flight_turns > 1):
                return None
            prev = self._state
            self._state = new_state
            event = Event(
                "state_changed", {"from": prev, "to": new_state}, ts=_utc_now_iso(), episode_id=episode_id,
            )
        self._emit_hook(event.kind, event)
        return event

    def cancel_active_turns(self) -> int:
        """Signal all in-flight turns to cancel and forward cancellation to the engine."""
        with self._meta_lock:
            events = list(self._active_cancels)
        cancelled = 0
        for ev in events:
            if not ev.is_set():
                ev.set()
                cancelled += 1
        engine_cancel = getattr(self.engine, "cancel_active_turns", None)
        if callable(engine_cancel):
            try:
                cancelled = max(cancelled, int(engine_cancel() or 0))
            except Exception:
                pass
        return cancelled

    def _collect_superseded_builtin_tools(self) -> set[str]:
        superseded: set[str] = set()
        if self.kernel is None:
            return superseded
        plugins = getattr(self.kernel, "plugins", None)
        if isinstance(plugins, dict):
            plugin_iter = plugins.values()
        elif isinstance(plugins, (list, tuple, set)):
            plugin_iter = plugins
        else:
            plugin_iter = ()
        for plugin in plugin_iter:
            raw = getattr(plugin, "superseded_builtin_tools", ())
            if isinstance(raw, str):
                name = raw.strip()
                if name:
                    superseded.add(name)
            elif isinstance(raw, (list, tuple, set, frozenset)):
                for item in raw:
                    if isinstance(item, str):
                        name = item.strip()
                        if name:
                            superseded.add(name)
        superseded.discard("set_mood")
        return superseded

    def _collect_before_turn_blocks(
        self,
        ep_id: str,
        user_text: str,
        frozen_prefix: str,
        history: list[dict[str, Any]],
    ) -> list[str]:
        bus = self._get_hook_bus()
        if bus is None:
            return []
        base_msgs: list[dict[str, Any]] = [
            {"role": "system", "content": frozen_prefix},
            *history,
            {"role": "user", "content": user_text},
        ]
        base_len = len(base_msgs)
        payload: dict[str, Any] = {
            "episode_id": ep_id,
            "user_message": user_text,
            "messages": list(base_msgs),
        }
        effective_consume = (
            self.before_turn_consume
            if self.before_turn_consume is not None
            else (False if self.trailing_max_bytes is not None else None)
        )
        if effective_consume is not None:
            payload["consume"] = effective_consume
        results = bus.emit("before_turn", payload)
        if not results:
            return []

        blocks: list[str] = []
        seen: set[str] = set()

        def _append_piece(raw_content: Any) -> None:
            if not isinstance(raw_content, str):
                return
            piece = raw_content.strip()
            if piece and piece not in seen:
                seen.add(piece)
                blocks.append(piece)

        def _extract_tail_messages(msgs: list[Any]) -> None:
            if len(msgs) <= base_len:
                return
            for item in msgs[base_len:]:
                if isinstance(item, dict):
                    _append_piece(item.get("content"))
                elif isinstance(item, str):
                    _append_piece(item)

        for res in results:
            if isinstance(res, list):
                _extract_tail_messages(res)
            elif isinstance(res, dict):
                whisper_msg = res.get("whisper_message")
                if isinstance(whisper_msg, dict):
                    _append_piece(whisper_msg.get("content"))
                res_msgs = res.get("messages")
                if isinstance(res_msgs, list):
                    _extract_tail_messages(res_msgs)

        return blocks

    def _collect_tools(
        self,
        episode_id: str,
        mood_queue: list[Event],
    ) -> list[ToolSpec]:
        def _on_mood(mood_value: str, reason: str) -> None:
            self._mood = mood_value
            mood_queue.append(
                self._make_event(
                    "mood_changed",
                    {"mood": mood_value, "reason": reason},
                    episode_id,
                )
            )

        superseded = self._collect_superseded_builtin_tools()
        tools: list[ToolSpec] = [
            t
            for t in build_memory_tools(self.store, episode_id, on_mood=_on_mood)
            if t.name not in superseded
        ]
        seen_names = {t.name for t in tools}

        if self.kernel is not None:
            raw_tools: Any = None
            if callable(getattr(self.kernel, "list_tools", None)):
                raw_tools = self.kernel.list_tools()
            elif hasattr(self.kernel, "tools"):
                raw_tools = getattr(self.kernel, "tools")

            extra_iter: list[Any] = []
            if isinstance(raw_tools, dict):
                extra_iter = list(raw_tools.values())
            elif isinstance(raw_tools, (list, tuple, set)):
                extra_iter = list(raw_tools)

            for item in extra_iter:
                if isinstance(item, ToolSpec) and item.name not in seen_names:
                    tools.append(item)
                    seen_names.add(item.name)

        return tools

    # ------------------------------------------------------------------
    # Episode lifecycle & L0 prefix freezing
    # ------------------------------------------------------------------

    def ensure_episode(self, episode_id: str | None = None) -> FrozenPrefix:
        """
        Ensure an active episode exists and return its immutable `FrozenPrefix`.

        - If an active episode is already frozen and matches `episode_id` (or
          `episode_id` is None), reuse the exact frozen prefix without re-reading
          disk files or recomputing the hash.
        - If resuming an active episode already stored in SQLite, restore its
          stored `prefix_text` and verify its SHA-256 integrity.
        - For a brand new episode, read `store.latest_closed_summary()`, assemble
          and freeze L0 via `load_soul` + `freeze_prefix`, and persist it.
        """
        with self._meta_lock:
            self._meta_lock.wait_for(lambda: not self._rotating)
            requested_id = episode_id.strip() if isinstance(episode_id, str) and episode_id.strip() else None
            prev_episode_id = self.active_episode_id

            if self._active_prefix is not None and requested_id in (None, self._active_prefix.episode_id):
                existing = self.store.get_episode(self._active_prefix.episode_id)
                if existing is not None and existing["status"] == "active":
                    return self._active_prefix
                # Active episode was closed externally; drop cached handle.
                self._active_prefix = None

            existing_row = self.store.get_episode(requested_id) if requested_id else self.store.get_active_episode()
            target_id = requested_id or (str(existing_row["id"]) if existing_row else _generate_episode_id())
            if existing_row is None:
                frozen = self._freezer.freeze(target_id, load_soul(self.home, yesterday_summary=self.store.latest_closed_summary()))
                if not verify_frozen(frozen):
                    raise RuntimeError(f"Prefix verification failed for new episode {target_id!r}")
                existing_row = self.store.create_or_get_active_episode(target_id, frozen.text, frozen.sha256)
            if existing_row["status"] != "active":
                raise ValueError(f"Episode {target_id!r} is already {existing_row['status']}")
            restored = FrozenPrefix(
                episode_id=existing_row["id"],
                text=existing_row["prefix_text"],
                sha256=existing_row["prefix_sha256"],
                created_at=existing_row["created_at"],
            )
            if not verify_frozen(restored):
                raise ValueError(f"Stored prefix SHA-256 mismatch for episode {target_id!r}")
            self._episode_gen += 1
            self._active_prefix = restored
            if prev_episode_id is not None and restored.episode_id != prev_episode_id:
                self._last_activity_mono = None
                self._last_activity_episode_id = None
                self._reset_episode_reasoning(
                    reason="episode_switch",
                    closed_episode_id=prev_episode_id,
                    new_episode_id=restored.episode_id,
                )
            return restored

    # ------------------------------------------------------------------
    # Streaming conversation + append-only trailing tool loop
    # ------------------------------------------------------------------

    def send_message(
        self,
        user_text: str = "",
        *,
        attachments: Sequence[MediaAttachment] = (),
        ephemeral: bool = False,
        cancel_event: Any = None,
    ) -> Iterator[Event]:
        """
        Send a user message in the active episode and yield streaming `Event`s.

        Supports up to `max_tool_rounds` (default 4) append-only trailing tool
        execution rounds while keeping the episode's `system_prefix` untouched.
        """
        normalized_attachments = tuple(attachments or ())
        for att in normalized_attachments:
            if not isinstance(att, MediaAttachment):
                raise TypeError("attachments must contain MediaAttachment instances")

        text = str(user_text or "").strip()
        if not text and not normalized_attachments:
            raise ValueError("user_text must be a non-empty string")
        if not text:
            text = "[User sent media attachment(s)]"

        if normalized_attachments:
            attachment_summary = "\n".join(
                f"[Attachment: {att.filename} ({att.mime_type}, {att.size_bytes}B)]"
                for att in normalized_attachments
            )
            stored_user_text = f"{text}\n{attachment_summary}"
        else:
            stored_user_text = text

        local_cancel = threading.Event()
        combined_cancel = _CombinedCancelEvent(local_cancel, cancel_event)
        with self._meta_lock:
            self._meta_lock.wait_for(lambda: not self._rotating)
            self.check_and_archive_inactive()
            frozen = self.ensure_episode()
            ep_id, ep_gen = frozen.episode_id, self._episode_gen
            self._in_flight_turns += 1
            self._in_flight_by_ep[ep_id] = self._in_flight_by_ep.get(ep_id, 0) + 1
            self._active_cancels.add(local_cancel)
        mood_queue: list[Event] = []
        assistant_parts: list[str] = []
        tool_rounds = 0
        user_pushed_to_history = False
        cancelled_error = None
        try:
            frozen_prefix_text, frozen_sha256 = frozen.text, frozen.sha256
            working_history: list[dict[str, Any]] = [
                {"role": row["role"], "content": row["content"]}
                for row in self.store.get_turns(ep_id, limit=self.history_limit) if row["role"] != "tool"
            ]
            pending_turns: list[tuple[str, str]] = [("user", stored_user_text)]
            self._touch_activity(ep_id)
            recall_block = "" if "recall_memory" in self._collect_superseded_builtin_tools() else _build_auto_recall_block(
                self.store, text, active_episode_id=ep_id,
                limit=self.auto_recall_limit, max_chars=self.auto_recall_max_chars)
            plugin_blocks = self._collect_before_turn_blocks(
                ep_id, text, frozen_prefix_text, working_history
            )
            initial_user_text = _assemble_initial_user_text(
                text, recall_block, plugin_blocks, self.trailing_max_bytes
            )
            tools = self._collect_tools(ep_id, mood_queue)
            tool_map: dict[str, ToolSpec] = {t.name: t for t in tools}
            if combined_cancel.is_set():
                raise TurnCancelledError("turn cancelled before start")

            ev = self._transition_state("thinking", ep_id)
            if ev is not None:
                yield ev

            for round_idx in range(self.max_tool_rounds + 1):
                if combined_cancel.is_set():
                    raise TurnCancelledError("turn cancelled")
                if round_idx == 0:
                    effective_effort = self._resolve_turn_effort(text, working_history)
                req_user_text = initial_user_text if round_idx == 0 else ""
                req_attachments = normalized_attachments if round_idx == 0 else ()
                req = TurnRequest(
                    episode_id=ep_id,
                    system_prefix=frozen_prefix_text,
                    history=list(working_history),
                    user_text=req_user_text,
                    tools=tools,
                    reasoning_effort=effective_effort,
                    attachments=req_attachments,
                    ephemeral=bool(ephemeral),
                    cancel_event=combined_cancel,
                )

                round_text_parts: list[str] = []
                round_tool_calls: list[dict[str, Any]] = []

                for chunk in self.engine.stream_turn(req):
                    if combined_cancel.is_set():
                        raise TurnCancelledError("turn cancelled")
                    if chunk.delta:
                        speaking_ev = self._transition_state("speaking", ep_id)
                        if speaking_ev is not None:
                            yield speaking_ev
                        round_text_parts.append(chunk.delta)
                        assistant_parts.append(chunk.delta)
                        yield self._make_event(
                            "token_delta",
                            {"delta": chunk.delta, "round": round_idx},
                            ep_id,
                        )
                    if chunk.tool_calls:
                        round_tool_calls.extend(chunk.tool_calls)

                round_text = "".join(round_text_parts)

                if not round_tool_calls:
                    break

                if round_idx >= self.max_tool_rounds:
                    break

                tool_rounds += 1
                if not user_pushed_to_history:
                    working_history.append({"role": "user", "content": stored_user_text})
                    user_pushed_to_history = True

                normalized_calls: list[dict[str, Any]] = []
                for call_idx, raw_call in enumerate(round_tool_calls):
                    call_copy = dict(raw_call)
                    fallback_id = (
                        f"call_{round_idx + 1}_{call_idx}"
                        if len(round_tool_calls) > 1
                        else f"call_{round_idx + 1}"
                    )
                    call_copy["id"] = str(call_copy.get("id") or fallback_id)
                    normalized_calls.append(call_copy)

                working_history.append(
                    {
                        "role": "assistant",
                        "content": round_text,
                        "tool_calls": normalized_calls,
                    }
                )

                tool_state_ev = self._transition_state("thinking", ep_id)
                if tool_state_ev is not None:
                    yield tool_state_ev

                for call in normalized_calls:
                    if combined_cancel.is_set():
                        raise TurnCancelledError("turn cancelled during tool execution")
                    call_id = str(call["id"])
                    tool_name = str(call.get("name") or "").strip()
                    raw_args = call.get("arguments", {})
                    if isinstance(raw_args, str):
                        try:
                            parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                        except json.JSONDecodeError:
                            parsed_args = {"_raw": raw_args}
                    elif isinstance(raw_args, dict):
                        parsed_args = dict(raw_args)
                    else:
                        parsed_args = {}

                    recorded_args = _redact_tool_arguments(parsed_args)
                    spec = tool_map.get(tool_name)
                    ok = True
                    error_msg: str | None = None
                    if spec is None:
                        ok = False
                        error_msg = f"Unknown tool: {tool_name}"
                        tool_output = json.dumps(
                            {"status": "error", "error": error_msg},
                            ensure_ascii=False,
                        )
                    else:
                        try:
                            tool_output = _invoke_tool(spec, parsed_args)
                        except Exception as exc:  # pragma: no cover - defensive tool isolation
                            ok = False
                            error_msg = str(exc)
                            tool_output = json.dumps(
                                {"status": "error", "tool": tool_name, "error": error_msg},
                                ensure_ascii=False,
                            )

                    # Buffer trailing role="tool" message for atomic commit on completion.
                    tool_record = json.dumps(
                        {
                            "tool_call_id": call_id,
                            "name": tool_name,
                            "arguments": recorded_args,
                            "result": tool_output,
                        },
                        ensure_ascii=False,
                    )
                    pending_turns.append(("tool", tool_record))
                    working_history.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "name": tool_name,
                            "content": tool_output,
                        }
                    )

                    yield self._make_event(
                        "tool_call",
                        {
                            "id": call_id,
                            "name": tool_name,
                            "arguments": recorded_args,
                            "result": tool_output,
                            "ok": ok,
                            "error": error_msg,
                            "round": tool_rounds,
                        },
                        ep_id,
                    )

                    # Flush any mood_changed events emitted by `set_mood`.
                    while mood_queue:
                        yield mood_queue.pop(0)

            if combined_cancel.is_set():
                raise TurnCancelledError("turn cancelled before commit")

            final_text = "".join(assistant_parts)
            if final_text:
                pending_turns.append(("assistant", final_text))
            with self._meta_lock, self.store._lock:
                if combined_cancel.is_set():
                    raise TurnCancelledError("turn cancelled before commit")
                row = self.store.get_episode(ep_id)
                if (self.active_episode_id != ep_id or self._episode_gen != ep_gen
                        or row is None or row["status"] != "active"):
                    raise RuntimeError("episode changed or closed before turn commit")
                self.store.append_turn_batch(ep_id, pending_turns)
                self._touch_activity(ep_id)

            idle_ev = self._transition_state("idle", ep_id)
            if idle_ev is not None:
                yield idle_ev

            yield self._make_event(
                "done",
                {
                    "episode_id": ep_id,
                    "user_message": text,
                    "text": final_text,
                    "prefix_sha256": frozen_sha256,
                    "tool_rounds": tool_rounds,
                    "mood": self._mood,
                },
                ep_id,
            )
        except TurnCancelledError as exc:
            cancelled_error = exc
            raise
        except Exception as exc:
            yield self._make_event("error", {"error": str(exc)}, ep_id)
            idle_ev = self._transition_state("idle", ep_id)
            if idle_ev is not None:
                yield idle_ev
            raise
        finally:
            with self._meta_lock:
                self._active_cancels.discard(local_cancel)
                self._in_flight_turns -= 1
                self._in_flight_by_ep[ep_id] -= 1
                if not self._in_flight_by_ep[ep_id]:
                    del self._in_flight_by_ep[ep_id]
                    self._meta_lock.notify_all()
                if self._in_flight_turns == 0 and self._state != "idle":
                    self._state = "idle"
                    self._touch_activity(ep_id)
                if cancelled_error is not None:
                    cancelled_error.remaining_turns, cancelled_error.episode_id = self._in_flight_turns, ep_id

    # ------------------------------------------------------------------
    # Sleep-time consolidation & episode rotation
    # ------------------------------------------------------------------

    def _release_episode(self, ep_id: str, reason: str) -> None:
        with self._meta_lock:
            self._active_prefix = self._last_activity_mono = self._last_activity_episode_id = None
            self._freezer.release(ep_id)
        self._reset_episode_reasoning(reason=reason, closed_episode_id=ep_id)

    @contextmanager
    def _drain_episode(self, drain_timeout_sec: float) -> Iterator[str | None]:
        deadline = time.monotonic() + max(0.0, float(drain_timeout_sec))
        with self._meta_lock:
            if not self._meta_lock.wait_for(lambda: not self._rotating, timeout=deadline - time.monotonic()):
                raise RuntimeError("episode is rotating")
            ep_id = self.active_episode_id or (self.store.get_active_episode() or {}).get("id")
            self._rotating = True
        try:
            with self._meta_lock:
                if not self._meta_lock.wait_for(lambda: not self._in_flight_by_ep.get(ep_id), deadline - time.monotonic()):
                    raise RuntimeError("episode has active turns in flight")
            yield ep_id
        finally:
            with self._meta_lock:
                self._rotating = False
                self._meta_lock.notify_all()

    def sleep_and_consolidate(
        self,
        *,
        date_str: str | None = None,
        drain_timeout_sec: float = 5.0,
    ) -> ConsolidationResult:
        """
        Close and consolidate the currently active episode into journals,
        facts, timemap, and version-backed MEMORY.md; next turn opens a new episode.
        """
        with self._drain_episode(drain_timeout_sec) as ep_id:
            if ep_id is None:
                raise RuntimeError("No active episode to consolidate")

            result = consolidate_episode(
                self.home, self.store, self.consolidator_engine, ep_id, date_str=date_str, close_episode=True)

            row = self.store.get_episode(ep_id)
            if result.parse_failed or row is None or row["status"] == "active":
                return result

            self._release_episode(ep_id, "sleep_and_consolidate")
        self._emit_hook("episode_consolidated", result)
        return result

    def archive_and_reset(self, *, summary: str = "", drain_timeout_sec: float = 5.0) -> dict[str, Any]:
        """
        Fast-archive the active episode without invoking any LLM consolidator,
        preserving all turns in SQLite so the next message starts a clean episode.
        """
        with self._drain_episode(drain_timeout_sec) as ep_id:
            if ep_id is None:
                return {"status": "idle", "closed_episode_id": None, "turn_count": 0}

            turn_count = self.store.count_turns(ep_id)
            final_summary = summary.strip() or "(手动快速归档)"
            self.store.close_episode(ep_id, final_summary)

            self._release_episode(ep_id, "archive_and_reset")
            result = {"closed_episode_id": ep_id, "turn_count": turn_count}
        self._emit_hook(
            "episode_archived",
            {"episode_id": ep_id, "summary": final_summary, **result},
        )
        return {"status": "archived", **result}


__all__ = ["Orchestrator"]
