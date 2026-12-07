"""Pure-stdlib selection and safe static resources for replaceable frontends."""

from __future__ import annotations

import json
import mimetypes
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import unquote, urlsplit

FRONTEND_DIR_ENV = "SHINOBU_FRONTEND_DIR"
MANIFEST_FILENAME = "manifest.json"
DEFAULT_ENTRY_FILENAME = "index.html"
RESERVED_ROUTE_PREFIXES = ("/api/", "/v1/")
RESERVED_EXACT_ROUTES = frozenset({
    "/v1", "/health", "/state", "/events", "/chat", "/sleep", "/mcp", "/ui",
})

_STATIC_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8", ".map": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".ico": "image/x-icon",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
    ".wasm": "application/wasm", ".vrm": "model/gltf-binary", ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json", ".mp3": "audio/mpeg", ".ogg": "audio/ogg",
    ".wav": "audio/wav", ".mp4": "video/mp4", ".webm": "video/webm",
    ".txt": "text/plain; charset=utf-8", ".md": "text/markdown; charset=utf-8",
}


def is_reserved_route(path: str) -> bool:
    path = unquote(urlsplit(path).path).rstrip("/") or "/"
    return (path + "/").startswith(RESERVED_ROUTE_PREFIXES) or path in RESERVED_EXACT_ROUTES


def guess_static_content_type(path: Path) -> str:
    explicit = _STATIC_CONTENT_TYPES.get(path.suffix.lower())
    return explicit or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def static_file(directory: Path | str, request_path: str) -> Path | None:
    directory = Path(directory).expanduser().resolve()
    if not directory.is_dir():
        return None
    try:
        parsed = urlsplit(request_path)
    except ValueError:
        return None
    path = unquote(parsed.path)
    if (parsed.scheme or parsed.netloc or not path.startswith("/") or path.startswith("//")
            or ".." in path.split("/") or any(char in path for char in ("\\", ":", "\x00", "%"))):
        return None
    rel = path.lstrip("/") or DEFAULT_ENTRY_FILENAME
    target = (directory / rel).resolve()
    if not target.is_relative_to(directory) or not target.is_file():
        return None
    return target


def select_frontend(
    explicit: Path | str | None = None,
    *,
    home: Path | str | None = None,
    manifest_dir: Path | str | None = None,
) -> dict[str, Any]:
    inactive = {"mode": "builtin", "reason": "external frontend inactive", "directory": None}
    if explicit:
        directory, source = explicit, "argument"
    elif env_dir := os.environ.get(FRONTEND_DIR_ENV):
        directory, source = env_dir, "environment"
    else:
        directory = manifest_dir if manifest_dir is not None else Path(home) / "frontend" if home is not None else None
        if directory is None:
            return inactive
        manifest = Path(directory).expanduser() / MANIFEST_FILENAME
        if not manifest.exists():
            return inactive
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {"mode": "builtin", "reason": "invalid manifest.json", "directory": None}
        if not isinstance(data, dict):
            return {"mode": "builtin", "reason": "invalid manifest.json", "directory": None}
        if data.get("active") is not True:
            return inactive
        source = "manifest"
    resolved = Path(directory).expanduser().resolve()
    if static_file(resolved, "/") is None:
        return {"mode": "builtin", "source": source, "directory": str(resolved),
                "reason": "missing safe index.html"}
    return {"mode": "external", "source": source, "directory": str(resolved), "reason": None}


def parse_single_byte_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Ignore unsupported ranges; raise ValueError for unsatisfiable byte ranges."""
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", range_header.strip())
    if match is None or not any(match.groups()):
        return None
    first, last = match.groups()
    if file_size <= 0:
        raise ValueError("empty file")
    if not first:
        suffix = int(last)
        if suffix == 0:
            raise ValueError("zero suffix")
        return max(0, file_size - suffix), file_size - 1
    start = int(first)
    end = int(last) if last else file_size - 1
    if start >= file_size or start > end:
        raise ValueError("unsatisfiable range")
    return start, min(end, file_size - 1)
