# -*- coding: utf-8 -*-
"""Model engine & tool invocation protocol contracts for Shinobu."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Mapping, Protocol, Sequence, runtime_checkable


@dataclass(slots=True)
class MediaAttachment:
    """Zero-dependency media attachment carried on a `TurnRequest`."""

    kind: str
    mime_type: str
    filename: str
    data_b64: str = ""
    size_bytes: int = 0
    local_path: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise ValueError("MediaAttachment.kind must be a non-empty string")
        if not isinstance(self.mime_type, str) or not self.mime_type.strip():
            raise ValueError("MediaAttachment.mime_type must be a non-empty string")
        if not isinstance(self.filename, str) or not self.filename.strip():
            raise ValueError("MediaAttachment.filename must be a non-empty string")
        if not isinstance(self.data_b64, str):
            raise ValueError("MediaAttachment.data_b64 must be a string")
        if not isinstance(self.local_path, str):
            raise ValueError("MediaAttachment.local_path must be a string")
        if isinstance(self.size_bytes, bool) or not isinstance(self.size_bytes, int) or self.size_bytes < 0:
            raise ValueError("MediaAttachment.size_bytes must be a non-negative integer")
        self.kind = self.kind.strip()
        self.mime_type = self.mime_type.strip()
        self.filename = self.filename.strip()

    def to_dict(self) -> dict[str, Any]:
        """Serialize attachment metadata and payload to a plain dict."""
        return {
            "kind": self.kind,
            "mime_type": self.mime_type,
            "filename": self.filename,
            "data_b64": self.data_b64,
            "size_bytes": self.size_bytes,
            "local_path": self.local_path,
        }

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "MediaAttachment":
        """Validate and build a `MediaAttachment` from a mapping."""
        if not isinstance(raw, Mapping):
            raise ValueError("MediaAttachment payload must be a mapping")
        raw_kind = raw.get("kind")
        raw_mime = raw.get("mime_type")
        raw_filename = raw.get("filename")
        raw_data_b64 = raw.get("data_b64", "")
        raw_size = raw.get("size_bytes", 0)
        raw_local_path = raw.get("local_path", "")
        if raw_data_b64 is None:
            raw_data_b64 = ""
        if raw_size is None:
            raw_size = 0
        if raw_local_path is None:
            raw_local_path = ""
        return cls(
            kind=raw_kind,  # type: ignore[arg-type]
            mime_type=raw_mime,  # type: ignore[arg-type]
            filename=raw_filename,  # type: ignore[arg-type]
            data_b64=raw_data_b64,  # type: ignore[arg-type]
            size_bytes=raw_size,  # type: ignore[arg-type]
            local_path=raw_local_path,  # type: ignore[arg-type]
        )


@dataclass(slots=True)
class ToolSpec:
    """Declarative specification and executable handler for a runtime tool."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., str]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("ToolSpec.name must be a non-empty string")
        if not callable(self.handler):
            raise TypeError("ToolSpec.handler must be callable")

    def to_schema(self) -> dict[str, Any]:
        """Return a JSON-serializable declaration omitting the Python callable."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": dict(self.parameters),
        }


class TurnCancelledError(RuntimeError):
    """Raised when an in-flight engine turn is explicitly cancelled."""


@dataclass(slots=True)
class TurnRequest:
    """Normalized single-turn inference request sent to an `EngineAdapter`."""

    episode_id: str
    system_prefix: str
    history: list[dict[str, Any]] = field(default_factory=list)
    user_text: str = ""
    tools: list[ToolSpec] = field(default_factory=list)
    reasoning_effort: str = ""
    attachments: Sequence[MediaAttachment] = ()
    ephemeral: bool = False
    cancel_event: Any = None


@dataclass(slots=True)
class TurnChunk:
    """Incremental chunk yielded by `EngineAdapter.stream_turn`."""

    delta: str = ""
    tool_calls: Sequence[dict[str, Any]] = ()
    usage: dict[str, Any] | None = None
    done: bool = False


@runtime_checkable
class EngineAdapter(Protocol):
    """Neutral protocol implemented by LLM / runtime engine backends."""

    name: str

    def stream_turn(self, req: TurnRequest) -> Iterator[TurnChunk]: ...

    def complete_json(self, system: str, prompt: str) -> dict[str, Any]: ...


__all__ = [
    "EngineAdapter",
    "MediaAttachment",
    "ToolSpec",
    "TurnCancelledError",
    "TurnChunk",
    "TurnRequest",
]
