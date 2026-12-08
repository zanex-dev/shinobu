# Shinobu (`shinobu-core`) Protocol & Integration Contract

<p align="center">
  <strong>English</strong> · <a href="PROTOCOL_ZH.md">简体中文</a> · <a href="README.md">README</a> · <a href="FRONTEND_PROTOCOL.md">Frontend Harness Protocol</a> · <a href="FRONTEND_GUIDE.md">Frontend Guide</a> · <a href="AGENTS.md">Architecture &amp; Agent Map</a> · <a href="CHANGELOG.md">Changelog</a> · <a href="LICENSE">License</a>
</p>

> **Contract Baseline**: `shinobu-core` **`v1.6.0`** · **Author**: [`zanex-dev`](https://github.com/zanex-dev) · **Repo**: [`zanex-dev/shinobu`](https://github.com/zanex-dev/shinobu) · **Runtime**: Python `>=3.15` (`dependencies = []`) · **CLI**: `shinobu`
> **License Boundary**: Public protocol specifications (`*PROTOCOL*.md`) and the inline minimal frontend `manifest.json` template (`{"active": true}`) in `FRONTEND_PROTOCOL*.md` / `FRONTEND_GUIDE*.md` are licensed under [MIT](https://spdx.org/licenses/MIT.html); retain the copyright and permission notice when copying or redistributing this specification, its templates, or substantial portions thereof. Except for this whitelist and third-party materials with their own notices, all other files remain under the **`PolyForm-Noncommercial-1.0.0`** Noncommercial Source-Available license ([`LICENSE`](LICENSE)); uses outside its Permitted Purpose require prior written authorization from zanex-dev.
> **MIT Notice**: Copyright (c) 2026 zanex-dev. Retain the copyright and permission notice when redistributing.

This specification defines the runtime boundaries, wire/Python contracts, fault-isolation semantics, known V1 limitations, and V2 extension slots of `shinobu-core`. It is intended for plugin authors, engine integrators, MCP bridge builders, and downstream frontends.

---

## 1. Responsibilities, Boundaries & Unidirectional Dependency Direction

### 1.1 Package Baseline & Optional Extras

| Dimension | Specification (`pyproject.toml`) |
|---|---|
| Distribution / Package | `shinobu-core` (`shinobu_core`), version `1.6.0` |
| Python Runtime | `requires-python = ">=3.15"` |
| Core Dependencies | `dependencies = []` (100% Python standard library) |
| Optional Extras | `.[agy-sdk]` (`google-antigravity`), `.[desktop]` (`PySide6>=6.6`), `.[tts-edge]` (`edge-tts>=6.1`) |
| License | `PolyForm-Noncommercial-1.0.0` |
| CLI Script | `shinobu = "shinobu_core.server.cli:main"` |

### 1.2 What `shinobu-core` Owns vs. Does Not Own

| Owns (In-Scope) | Does Not Own (Out-of-Scope) |
|---|---|
| **Fault-Isolated Microkernel**: `ShinobuKernel` registry, `HookBus` publish/subscribe bus, `entry_points("shinobu.plugins")` discovery, and `close()` teardown. | **Personal Personas & External Extensions**: Private personas, proprietary sensors, personal scripts, or external cognitive wings (must live in separate packages). |
| **Per-Episode L0 Prefix Freeze**: Deterministic `SoulBundle` loading (`<home>/soul/`), `L0_HEADER` assembly, SHA-256 `PrefixFreezer`, and SQLite immutability triggers. | **Multi-Tenant / Public Gateway Hosting**: Multi-user auth, billing, credential pools, or exposing unauthenticated ports to the public internet. |
| **Append-Only Local Memory & Consolidation**: Single-file SQLite WAL + FTS5 trigram store (`MemoryStore`), 5 tail-appended built-in tools, transactional idempotent sleep consolidation (`consolidate_episode`), and compaction (`compact_memory`). | **Heavyweight Third-Party RAG / Vector DBs**: Core never mandates external embeddings, vector stores, or third-party agent frameworks. |
| **Streaming Orchestration & State Machine**: Multi-turn tool loops (`Orchestrator`), adaptive `ModelComplexityClassifier` monotonic effort ratchet, real async cancellation (`TurnCancelledError`), 0-token `PetStateMachine` & `HeartbeatLoop`. | **Traffic Spoofing / Reverse-Proxying**: Strictly zero reverse-proxying, traffic forgery, or credential scraping; built-in engines call official CLIs/SDKs or standard OpenAI-compatible APIs only. |
| **Bidirectional Stdlib MCP & Hardened Surfaces**: Outbound MCP stdio (`shinobu mcp-serve`) + HTTP `POST /mcp`, inbound `McpClientManager`, loopback-first HTTP/SSE/OpenAI `/v1` daemon, hardened Edge Node (`--allowed-root`, L0/L1/L2 approvals, no `shell=True`), 4-lock Telegram bridge, Web Console, TTS router/gateway, opt-in intel digest. | **V1 Semantic Context Denoising / Compression**: Complex retrieval reranking, cross-plugin token-budget arbitration, and tool-output scrubbing are deferred to V2 `Filter / Denoiser` slots (Section 2.3). |

### 1.3 Unidirectional Dependency Direction & Bare-Kernel Degradation

```text
  External Plugins / Cognitive Wings / Custom Engines
       │
       │  unidirectional mount via entry_points("shinobu.plugins")
       ▼
  shinobu-core (public microkernel, dependencies = [], zero reverse imports)
```

1. **Strict Unidirectional Dependency**: External packages may import `shinobu_core` contracts and register themselves via Python `entry_points("shinobu.plugins")`. `shinobu-core` **never** imports, hardcodes, or references any external plugin package.
2. **Environment Controls (`shinobu_core.core.kernel`)**:
   - `SHINOBU_HOME`: Overrides runtime state root (default `~/.shinobu`).
   - `SHINOBU_DISABLE_PLUGINS`: Set to `1`, `true`, `yes`, or `on` (case-insensitive) to skip **all** external plugin discovery.
   - `SHINOBU_DISABLED_PLUGINS`: Comma-separated list of lower-cased plugin entry-point names to selectively disable (e.g. `plugin_a,plugin_b`).
3. **Zero-Dependency Bare-Kernel Guarantee**: When `SHINOBU_DISABLE_PLUGINS=1` is set, `shinobu-core` degrades cleanly into a pure-stdlib runtime where all core CLI subcommands, SQLite memory/timemap, L0 freezing, orchestration, MCP server, and loopback daemon remain 100% operational.

---

## 2. Non-Goals, Known Long-Tail Issues & V2 `Filter / Denoiser` Slots

### 2.1 Explicit Non-Goals (V1)

- **Not a multi-tenant SaaS platform**: Designed for single-owner personal local or private-network (e.g., loopback / Tailscale) operation.
- **Not an async-first hook runtime**: `HookBus.emit()` is synchronous and sequential on the caller thread in V1.
- **Not a client-side prompt-mutation engine**: External `/v1` frontends must treat Shinobu as the single source of truth for L0 system prompts and memory, avoiding client-side lorebook/vector injection that busts Prefix KV Cache.
- **V2 filter registration remains reserved**: Section 2.3 does not introduce a filter registry. V1 already supports the optional `trailing_max_bytes` budget and redacts recorded tool arguments; retrieval denoising and tool-output filtering remain reserved.

### 2.2 Known Long-Tail Issues & Unfixed Backlog

The following limitations are verified against `v1.6.0` source code and documented transparently for integrators:

| ID / Symptom | Verified Root Cause | Current Workaround | Planned Target |
|---|---|---|---|
| **LT-1: `Event.ts` type split (`float` vs ISO-8601 `str`)** | `protocol/events.py` annotates `Event.ts: float` (default `time.time()`) and `Event.from_dict()` unconditionally calls `float(ts)`. `PetStateMachine` and `HeartbeatLoop` emit `float`, whereas `Orchestrator._make_event()` and `_transition_state()` pass ISO-8601 strings (`_utc_now_iso()`). Passing an `Orchestrator` event dict straight to `Event.from_dict()` raises `ValueError`. | External bridges and SSE/hook consumers must duck-type parse `ts` (accepting `int \| float \| ISO-8601 str`, matching `shinobu_core.ui.client._coerce_timestamp`) rather than calling `Event.from_dict()` directly on raw dicts. | V2 Event Envelope Unification |
| **LT-2: Synchronous serial `HookBus.emit` with no per-handler timeout** | `core/kernel.py::HookBus.emit()` runs subscribed listeners sequentially on the caller thread. While exceptions are caught and logged per handler, a slow listener (e.g., network I/O inside `before_turn` or `token_delta`) directly delays time-to-first-token (TTFT) or stalls the daemon request thread. | Keep synchronous listeners fast (`<100 ms`), enforce strict internal timeouts inside plugin code, and offload heavy background curation (`episode_consolidated` / `episode_archived`) onto plugin-managed worker threads. | V2 Budgeted / Async Hook Execution |
| **LT-3: Optional `before_turn` trailing byte budget (unbounded by default)** | Built-in `_build_auto_recall_block()` enforces `DEFAULT_AUTO_RECALL_MAX_CHARS = 480`; `Orchestrator` leaves aggregate trailing injection unbounded when `trailing_max_bytes=None` (default) for V1 backward compatibility, and supports an opt-in UTF-8 byte cap (`trailing_max_bytes: int \| None`, whole-block admission/drop preserving raw `user_text` and L0) plus `before_turn_consume: bool \| None` (defaults to `False` when `trailing_max_bytes` is set) so plugins like `rasen-fuukin` do not pre-consume whispers before arbitration. | Single-repo plugins should still self-bound text (`<= 500–1000` chars) and declare `superseded_builtin_tools = ("recall_memory",)` when replacing auto-recall; multi-kernel hosts should set `trailing_max_bytes` explicitly. | V2 Slot B (`TrailingBudgetGate`) |
| **LT-4: Heterogeneous `HookBus` payloads across events** | Emitted hook arguments are not wrapped in one uniform envelope: turn events pass `Event`, lifecycle/daemon hooks (`before_turn`, `episode_archived`, `fact_upserted`, `memory_search`, `schedule_created`) pass `dict`, and `episode_consolidated` passes a `ConsolidationResult` dataclass. | External subscribers must branch or duck-type per event name (`isinstance(payload, Event)` vs `dict` vs dataclass attributes) instead of assuming every hook receives an `Event`. | V2 Typed Hook Envelopes |
| **LT-5: `set_mood` tool labels vs. `PetStateMachine.VALID_MOODS` drift** | `memory/tools.py` accepts any non-empty mood string and lists `(calm, warm, playful, curious, concerned)` in its tool description (`mcp/server.py` also mentions `neutral`), whereas `PetStateMachine.VALID_MOODS` strictly validates `("calm", "happy", "smug", "sleepy", "annoyed")`. Non-canonical moods update `Orchestrator.mood` and emit `mood_changed`, but are silently ignored by `PetStateMachine.apply_event()`. | Instruct models/tools to use the 5 canonical moods (`calm`, `happy`, `smug`, `sleepy`, `annoyed`), or normalize alias labels in external UI shells. | V1.x / V2 Mood Schema Alignment |
| **LT-6: Environment-conditional optional tests** | Two optional checks in the test suite skip when optional host tooling is absent: external entry-point smoke test (`test_cli_and_gate.py`) when no third-party `shinobu.plugins` package is installed, and Web Console JS SSE harness (`test_round5_ui_sse.py`) when `node` is unavailable. | Expected behavior in clean zero-dependency environments; core Python 3.15 stdlib dual-mode tests and clean-room gates always execute in full. | N/A (By Design) |

### 2.3 V2 `Filter / Denoiser` Reserved Extension Slots & Existing V1 Controls

To support future noise reduction, context budgeting, and tool-output filtering without breaking V1 stability, `shinobu-core` reserves **three protocol-level slots**. V1 has no filter registry: retrieval candidates and tool outputs retain their existing behavior, while `_assemble_initial_user_text()` already enforces an optional UTF-8 trailing byte budget. Recorded tool arguments are separately redacted by `_redact_tool_arguments()`; this does not filter tool outputs.

```text
  ┌────────────────────────────────────────────────────────────────────────────┐
  │  Frozen L0 system_prefix (SHA-256 locked, SQLite trigger immutable)        │
  │  ═══════════════════════════ PHYSICAL BYPASS ═══════════════════════════╗  │
  └─────────────────────────────────────────────────────────────────────────║──┘
                                                                            ║
  User Input ──► store.search / _merge_memory_search_results                ║
                        │                                                   ║
                        ▼                                                   ║
                 ╔═══════════════════════════════╗                          ║
                 ║  [Slot A] Retrieval Denoiser  ║  V1: f(x) -> x           ║
                 ╚══════════════╤════════════════╝                          ║
                                ▼                                           ║
                 _collect_before_turn_blocks + working_history              ║
                                │                                           ║
                                ▼                                           ║
                 ╔═══════════════════════════════╗                          ║
                 ║  [Slot B] Trailing Budget Gate║  V1: optional byte cap   ║
                 ╚══════════════╤════════════════╝                          ║
                                ▼                                           ▼
                         ┌─────────────────────────────────────────────────────┐
                         │  TurnRequest(system_prefix, history, user_text...)  │
                         └─────────────────────────┬───────────────────────────┘
                                                   ▼
                                     EngineAdapter.stream_turn(req)
                                                   │ (if tool_calls)
                                                   ▼
                                      _invoke_tool(spec, parsed_args)
                                                   │
                                                   ▼
                                   ╔═══════════════════════════════╗
                                   ║  [Slot C] Tool Output Filter  ║  V1: f(x) -> x
                                   ╚══════════════╤════════════════╝
                                                  ▼
                                   working_history & pending_turns
```

| Slot | Insertion Point | V2 Target Signature | V1 Behavior |
|---|---|---|---|
| **Slot A — Retrieval Candidate Denoiser** | After `MemoryStore.search()` (in `_build_auto_recall_block`) and after `Daemon._merge_memory_search_results()` (in `/api/memory/search`). | `(query: str, candidates: list[dict[str, Any]], char_budget: int) -> list[dict[str, Any]]` | Identity pass-through `candidates -> candidates` (existing priority sort + 480-char / quota merge). |
| **Slot B — `before_turn` Trailing Budget Gate** | After `Orchestrator._collect_before_turn_blocks()` and before constructing `TurnRequest` (physically bypassing frozen `system_prefix`). | `(working_history: list[dict[str, Any]], trailing_blocks: list[str], token_budget: int) -> tuple[list[dict[str, Any]], list[str]]` | `trailing_max_bytes=None` preserves unbounded assembly; an explicit byte cap admits/drops whole recall/plugin blocks including separators, preserving raw user text, history and L0. No V2 callback is registered. |
| **Slot C — Tool Output Trimmer & Redactor** | After `_invoke_tool(spec, parsed_args)` returns and before appending to `working_history` / `pending_turns`. | `(tool_name: str, tool_output: str, max_chars: int) -> str` | Identity pass-through `tool_output -> tool_output`. |

**Three Mandatory Safety Invariants for V2 Slot Implementations**:
1. **L0 Immutability Invariant**: No filter or denoiser may ever mutate `FrozenPrefix.text` / `system_prefix` or alter its SHA-256 digest. All transformations operate exclusively on trailing context or retrieval candidates.
2. **Fail-Open Identity Fallback Invariant**: Any exception, timeout, or malformed return value from a slot implementation must fall back safely to V1 identity pass-through `f(x) -> x` (or safe length clamping) without aborting the turn or writing raw tracebacks into `turns`.
3. **Non-Destructive View Invariant**: Slots transform transient prompt/retrieval views (or explicitly redacted copies) without mutating persisted SQLite `episodes` or `facts` rows, and must never leak unredacted credentials across episodes.

---

## 3. Core Data, Events, State Machine & L0 Freeze / SemVer Contracts

### 3.1 Engine & Tool Protocol (`shinobu_core.protocol.engine`)

All engine backends implement the `@runtime_checkable` `EngineAdapter` protocol:

```python
@runtime_checkable
class EngineAdapter(Protocol):
    name: str
    def stream_turn(self, req: TurnRequest) -> Iterator[TurnChunk]: ...
    def complete_json(self, system: str, prompt: str) -> dict[str, Any]: ...
```

*(Optional duck-typed cancellation hook: `cancel_active_turns() -> int`, forwarded by `Orchestrator.cancel_active_turns()`.)*

| Type | Exact Fields & Defaults | Contract Notes |
|---|---|---|
| `TurnRequest` | `episode_id: str`, `system_prefix: str`, `history: list[dict[str, Any]] = []`, `user_text: str = ""`, `tools: list[ToolSpec] = []`, `reasoning_effort: str = ""`, `attachments: Sequence[MediaAttachment] = ()`, `ephemeral: bool = False`, `cancel_event: Any = None` | Normalized single-turn payload. Round `0` carries `initial_user_text` and `attachments`; tool continuation rounds (`>=1`) pass `user_text=""` and `attachments=()`. |
| `TurnChunk` | `delta: str = ""`, `tool_calls: Sequence[dict[str, Any]] = ()`, `usage: dict[str, Any] \| None = None`, `done: bool = False` | Incremental streaming frame. Each `tool_calls` entry normalizes to `{"id", "name", "arguments"}`. |
| `ToolSpec` | `name: str`, `description: str`, `parameters: dict[str, Any]`, `handler: Callable[..., str]` | `to_schema()` returns JSON-serializable declaration omitting `handler`. Non-empty `name` and callable `handler` enforced in `__post_init__`. |
| `MediaAttachment` | `kind: str`, `mime_type: str`, `filename: str`, `data_b64: str = ""`, `size_bytes: int = 0`, `local_path: str = ""` | Supports `to_dict()` and `from_mapping(raw)`. Rejects empty `kind`/`mime_type`/`filename` or negative/bool `size_bytes`. |
| `TurnCancelledError` | Subclass of `RuntimeError` | Raised on explicit turn cancellation. `Orchestrator.send_message()` attaches `.remaining_turns` and `.episode_id` in `finally` before re-raising. |

### 3.2 Canonical Event Envelope & Actual Emitted `HookBus` Events

`shinobu_core.protocol.events.Event` (`@dataclass(frozen=True, slots=True)`):
- Fields: `kind: str`, `payload: dict[str, Any] = {}`, `ts: float = time.time()`, `episode_id: str = ""` (see **LT-1** regarding ISO-8601 `str` emitted by `Orchestrator`).
- Helpers: `is_standard_kind`, `to_dict()`, `to_json()`, `from_dict(data)`.
- **8 Canonical `VALID_EVENT_KINDS` (`EventKind.ALL`)**:
  `state_changed`, `token_delta`, `mood_changed`, `bubble`, `tool_call`, `error`, `done`, `cancelled`.

*(Note: `bubble` is produced by `HeartbeatLoop` and `POST /api/bubble`; `cancelled` is published by `Daemon._publish_cancelled()` when catching `TurnCancelledError` — neither is emitted directly onto `HookBus` by `Orchestrator`.)*

**Complete Matrix of Actual `HookBus` Emitted Events**:

| Hook Event Name | Emitter | Payload Type & Shape | Return Value Semantics |
|---|---|---|---|
| `state_changed` | `Orchestrator._transition_state` | `Event(kind="state_changed", payload={"from", "to"}, ts=<ISO>, episode_id)` | Ignored |
| `token_delta` | `Orchestrator.send_message` | `Event(kind="token_delta", payload={"delta", "round"}, ts=<ISO>, episode_id)` | Ignored |
| `mood_changed` | `Orchestrator._collect_tools` (`set_mood`) | `Event(kind="mood_changed", payload={"mood", "reason"}, ts=<ISO>, episode_id)` | Ignored |
| `tool_call` | `Orchestrator.send_message` | `Event(kind="tool_call", payload={"id", "name", "arguments", "result", "ok", "error", "round"}, ts=<ISO>, episode_id)` — `arguments` is redacted (`auth_token`, `api_key`, `password`, `secret`, `Authorization`, etc.) identically for both `tool_call` and persisted SQLite `turns` while the tool handler still receives raw args. **Note**: inbound MCP errors returned as text strings still emit `ok=True`; joint flows must verify domain receipts rather than `tool_call.ok`. | Ignored |
| `error` | `Orchestrator.send_message` | `Event(kind="error", payload={"error"}, ts=<ISO>, episode_id)` | Ignored |
| `done` | `Orchestrator.send_message` | `Event(kind="done", payload={"episode_id", "user_message", "text", "prefix_sha256", "tool_rounds", "mood"}, ts=<ISO>, episode_id)` | Ignored |
| `before_turn` | `Orchestrator._collect_before_turn_blocks` | `dict`: `{"episode_id": str, "user_message": str, "messages": list[dict]}` (plus optional `"consume": bool` when `before_turn_consume` is set or `trailing_max_bytes` is enabled) | Consumed (`list` of tail items or `dict` with `whisper_message` / `messages`; see Section 4.2) |
| `episode_consolidated` | `Orchestrator.sleep_and_consolidate` | `ConsolidationResult(episode_id, summary, new_facts, open_loops, journal_path, parse_failed)` | Ignored |
| `episode_archived` | `Orchestrator.archive_and_reset` (also via idle auto-archive) | `dict`: `{"episode_id", "summary", "closed_episode_id", "turn_count"}` | Ignored |
| `fact_upserted` | `Daemon` (`POST /api/memory/facts`) | `dict`: `{"fact": dict, "episode_id": str}` | Ignored |
| `memory_search` | `Daemon` (`GET /api/memory/search`) | `dict`: `{"query": str, "limit": int}` | Consumed (`list[dict]` merged via `_merge_memory_search_results`) |
| `schedule_created` | `Daemon` (`POST /api/timemap`) | `dict`: `{"id", "trigger_at", "label", "payload"}` | Ignored |

### 3.3 Zero-Token Pet State Machine (`PetStateMachine`)

- **5 Canonical States (`VALID_STATES`)**: `idle`, `donut`, `sleepy`, `thinking`, `speaking`.
- **5 Canonical Moods (`VALID_MOODS`)**: `calm`, `happy`, `smug`, `sleepy`, `annoyed`.
- **Lifecycle**:
  - Active turn: `idle` → `thinking` → `speaking` (on first `token_delta`) → `thinking` (on tool loop) → `idle` (on `done` / `error` / `cancelled` with `remaining_turns == 0`).
  - Zero-token idle progression (`HeartbeatLoop`): `idle` → `donut` (`donut_after_sec = 180.0`) → `sleepy` with mood `sleepy` (`sleepy_after_sec = 900.0`), passing `touch_activity=False` so idle transitions never reset the inactivity timer.

### 3.4 L0 Prefix Freezing, Append-Only Memory & Orchestrator Constants

1. **L0 Marker & Deterministic Assembly (`shinobu_core.soul`)**:
   - Header constant: `L0_HEADER = "<!-- SHINOBU:L0_STATIC_PREFIX -->"`.
   - Section order: `## SOUL`, `## STYLE`, `## USER`, `## MEMORY`, plus optional `## YESTERDAY` (omitted when empty). Every section runs through `normalize_markdown()` (strip UTF-8 BOM, convert CRLF/CR → LF, trim trailing blank lines).
2. **Dual-Layer Immutability Lock**:
   - **Memory Layer**: Thread-safe `PrefixFreezer` locks one `FrozenPrefix(episode_id, text, sha256, created_at)` per episode and verifies digests with constant-time `hmac.compare_digest()`. Mid-episode edits to `<home>/soul/*.md` never affect the active episode.
   - **Database Layer**: SQLite trigger `episodes_immutable_prefix` (`BEFORE UPDATE OF prefix_text, prefix_sha256 ON episodes`) raises `ABORT` on any attempt to modify an episode's frozen prefix or hash.
3. **5 Built-In Trailing Memory Tools (`build_memory_tools`)**:
   `recall_memory`, `note_memory`, `set_mood`, `schedule_reminder`, `list_reminders` — always appended at the tail of `TurnRequest.tools` and `working_history`, never touching `system_prefix`.
4. **Core `Orchestrator` Defaults**:
   - `DEFAULT_MAX_TOOL_ROUNDS = 4`
   - `DEFAULT_AUTO_RECALL_LIMIT = 4`
   - `DEFAULT_AUTO_RECALL_MAX_CHARS = 480`
   - `history_limit = 50` (excludes persisted `role == "tool"` audit records when rehydrating `working_history`)
   - `inactivity_archive_sec = 0.0` in constructor (CLI/Daemon default `1800`s via `SHINOBU_EPISODE_IDLE_ARCHIVE_SEC`).

### 3.5 SemVer & Compatibility Contract

`shinobu-core` follows Semantic Versioning (`MAJOR.MINOR.PATCH`):
- **Frozen across `1.x`**: Top-level `shinobu_core` exports, `ShinobuPlugin` 5-hook protocol, `EngineAdapter`, `TurnRequest` / `TurnChunk` / `ToolSpec` / `MediaAttachment`, `Event` / `VALID_EVENT_KINDS`, `L0_HEADER` format, backwards-compatible SQLite migrations, and outbound MCP `2024-11-05` tool names.
- **Additive in `1.x` minor releases**: New optional dataclass fields with defaults, new optional hook events, new CLI flags, and V2 opt-in filter registration hooks that default to identity pass-through.
- **Deferred to `2.0.0`**: Breaking changes to `Event.ts` serialization enforcement, async `HookBus` signatures, or removal of legacy aliases.

---

## 4. Integration Mount Points & Fault-Degradation Matrix

### 4.1 `entry_points("shinobu.plugins")` Plugin Mount

External packages expose plugins in their `pyproject.toml`:

```toml
[project.entry-points."shinobu.plugins"]
my_extension = "my_pkg.plugin:create_plugin"
```

- **Group Constant**: `PLUGIN_GROUP = "shinobu.plugins"` (alias `PLUGIN_ENTRYPOINT_GROUP`).
- **Instantiation Rules**: Entry point may resolve to a module (used directly), a class (zero-arg instantiated), a zero-arg factory callable (called if it lacks plugin hooks), or an already-instantiated object.
- **5 Optional `ShinobuPlugin(Protocol)` Hooks** *(explicitly: there is **no** `register_providers` slot)*:
  1. `register_engines(kernel)` — calls `kernel.register_engine(...)` or returns `Mapping[str, EngineAdapter] | Iterable[EngineAdapter]`.
  2. `register_tools(kernel)` — calls `kernel.register_tool(...)` or returns `Mapping[str, ToolSpec] | Iterable[ToolSpec]`.
  3. `register_sensors(kernel)` — calls `kernel.register_sensor(name, sensor)` or returns `Mapping[str, Any] | Iterable[Any]` (items must expose `.name`).
  4. `register_cli(subparsers)` — stored by kernel and invoked lazily via `kernel.apply_cli(subparsers)`.
  5. `register_hooks(bus)` — subscribes callbacks on `HookBus` (`bus.on(event, handler, priority=100)`).
- **Optional Lifecycle & Tool-Superseding Attributes**:
  - `close()`: Invoked fault-isolated during `ShinobuKernel.close()`.
  - `superseded_builtin_tools: str | Iterable[str]`: Suppresses matching built-in trailing tools from `build_memory_tools()`.
    - **`set_mood` is hard-protected** (`superseded.discard("set_mood")`) and cannot be suppressed.
    - Suppressing `recall_memory` also automatically disables built-in `_build_auto_recall_block()`.
  - **Tool Deduplication Rule**: `Orchestrator._collect_tools()` adds non-superseded built-in tools first, then appends `kernel.tools` skipping duplicate names. Therefore, replacing a built-in memory tool requires declaring it in `superseded_builtin_tools`.
- **Audit Record**: Every load/attach produces an immutable `PluginLoadRecord(name, status, error, source)` where `status ∈ {"loaded", "disabled", "failed"}` and `source ∈ {"entry_point", "manual"}`.

### 4.2 `HookBus` & `before_turn` / `memory_search` Return Protocols

- **Ordering**: Listeners run in ascending `priority` (default `100`), FIFO within equal priority. `bus.on(...)` returns an idempotent `unsubscribe()` function.
- **`before_turn` Tail-Injection Return Shapes** (`Orchestrator._collect_before_turn_blocks`):
  - Input dict: `{"episode_id": ep_id, "user_message": user_text, "messages": list(base_msgs)}` (plus `"consume": bool` when `before_turn_consume` is set or `trailing_max_bytes` is enabled), where `base_msgs = [{"role": "system", "content": frozen_prefix}, *history, {"role": "user", "content": user_text}]`.
  - Returning a `dict` with `"whisper_message": {"content": "..."}`: extracts `whisper_message["content"]`.
  - Returning a `list` (or `dict` with `"messages": [...]`): extracts only elements **appended after `len(base_msgs)`** (`dict["content"]` or `str`).
  - Extracted non-empty stripped strings are deduplicated and assembled onto `initial_user_text` (applying whole-block UTF-8 byte budgeting including separators and `recall_block` when `trailing_max_bytes` is set) — **never** touching `system_prefix`. Because structured provenance (`name`/`metadata`) is flattened into plain text before reaching the model, downstream write/compile/approval decisions must read raw `done.user_message` or trusted call context rather than trusting text tags in `initial_user_text`.
- **`memory_search` Return Shape**: Return `list[dict]`. `Daemon._merge_memory_search_results()` reserves `k = min(len(hook_results), max(1, limit // 4))` slots for plugin hits, deduplicating by `id` and stripped `content`.

### 4.3 `EngineAdapter` Registry

Built-in factory `shinobu_core.engines.create_engine(name, **kwargs)` supports:
- `mock` (`MockEngine`)
- `openai_compat` / `openai` / `ollama` (`OpenAICompatEngine`)
- `agy_sdk` / `agy-sdk` (`AgySdkEngine`, optional `.[agy-sdk]`)
- `agy_cli` / `agy-cli` (`AgyCliEngine`)
- `hybrid` (`HybridRouterEngine`)

Plugins may register custom adapters via `kernel.register_engine(adapter, name=..., replace=True)`.

### 4.4 Bidirectional MCP Bridge (`MCP_PROTOCOL_VERSION = "2024-11-05"`)

| Direction | Entry Point & Transport | Protocol & Security Contract |
|---|---|---|
| **Outbound (Server)** | CLI `shinobu mcp-serve` (stdio) & Daemon `POST /mcp` (HTTP JSON-RPC 2.0 + Bearer auth) | Dual stdio framing auto-detected per frame: **NDJSON** and **`Content-Length`** headers (`MAX_FRAME_BYTES = 8 MiB`). Exposes 5 tools (`OUTBOUND_TOOLS`): `shinobu_bubble`, `shinobu_state`, `shinobu_recall`, `shinobu_chat`, `shinobu_remember` (**includes state-mutating write tools; not a read-only server**). `LoopbackDaemonBackend` enforces loopback URLs and disables HTTP proxies so Bearer tokens never leave loopback. |
| **Inbound (Client)** | `McpClientManager` / `McpStdioClient` reading `<home>/mcp_servers.json` | Spawns stdio servers strictly with `shell=False` (no `shell=True`) and `_which_without_cwd` binary resolution (prevents CWD binary hijacking). Adapts remote tools into `ToolSpec` named `mcp_<server>_<tool>` via `register_onto(kernel)`. Note: if a server omits `protocolVersion` during `initialize`, the client defaults it to `MCP_PROTOCOL_VERSION` and still sends `notifications/initialized`, so integrators should inspect `McpServerStatus.protocol_version` explicitly. |

### 4.5 CLI Extension Mount

Built-in parser (`shinobu_core.server.cli.build_parser`) registers 16 core subcommands (`init`, `chat`, `sleep`, `serve`, `ui`, `pet`, `compat`, `mcp`, `mcp-serve`, `telegram`, `node`, `status`, `doctor`, `tts-gateway`, `avatar`, `intel`), then invokes `kernel.apply_cli(subparsers)`. Each plugin CLI registrar runs inside an isolated `try/except`; failing registrars are logged and returned without affecting built-in commands.

### 4.6 Fault-Degradation Matrix

| Failure / Trigger Scenario | Isolation Boundary | Runtime Behavior & Fallback |
|---|---|---|
| Plugin import, instantiation, or hook raises exception | `ShinobuKernel.discover_plugins` / `attach_plugin` | Exception caught and logged; `PluginLoadRecord(status="failed", error=...)` recorded; remaining plugins and core kernel continue unaffected. |
| Plugin `close()` raises exception | `ShinobuKernel.close` | Logged and skipped per plugin; teardown continues for all other plugins. |
| `SHINOBU_DISABLE_PLUGINS=1` or `SHINOBU_DISABLED_PLUGINS` | `discover_plugins` / `is_plugin_disabled` | Discovery skipped (`[]`) or listed plugins marked `status="disabled"`; pure stdlib bare kernel stays fully operational. |
| `HookBus` listener raises exception | `HookBus.emit` | Logged via `logger.exception`; subsequent listeners and core turn flow proceed uninterrupted. |
| Plugin CLI registrar fails | `ShinobuKernel.apply_cli` | Logged and label appended to returned failure list; all built-in CLI subcommands remain usable. |
| Heartbeat sensor raises exception | `HeartbeatLoop.tick_once` | Logged and skipped per sensor; timemap reminders, other sensors, and idle transitions continue. |
| Tool handler raises exception or model requests unknown tool | `Orchestrator.send_message` | Returns `{"status": "error", ...}` JSON string to model + emits `tool_call` event (`ok=False`, `error=...`); turn continues cleanly. |
| Inbound MCP server fails, crashes, or times out | `McpClientManager` / `McpStdioClient` | Recorded in `McpServerStatus(connected=False, error=...)`; tool wrapper returns `"MCP tool '<name>' error: ..."` (or `"MCP tool error: ..."` on remote `isError`) as a plain string instead of raising (**so `Orchestrator` still emits `tool_call.ok=True`**). Bound tool closures keep referencing the original client instance and **do not auto-reconnect** after EOF; host must call `connect_all()` / re-register to recover. |
| `ModelComplexityClassifier` times out (`600ms`) or fails | `Orchestrator._resolve_turn_effort` | Fail-open to current episode effort tier; never blocks or fails the user turn. |
| Explicit turn cancellation (`cancel_event` / `POST /api/chat/cancel`) | `Orchestrator.send_message` + `Daemon` | Raises `TurnCancelledError`, skips partial SQLite turn commit, restores `idle` when `remaining_turns == 0`, and publishes `Event(kind="cancelled")`. |
| L0 prefix SHA-256 mismatch or SQLite prefix `UPDATE` | `PrefixFreezer.verify` & `episodes_immutable_prefix` | **Hard fail-closed** (`ValueError` / `sqlite3.IntegrityError` `ABORT`) to protect Prefix KV Cache and soul integrity. |
| TTS backend unconfigured or unreachable | `Daemon` (`POST /api/tts`) & `TTSRouter` | Returns HTTP `503 {"error": "tts_unavailable"}`; chat, memory, and UI surfaces continue without disruption. |

---

### 4.7 Native External Frontend Slot & Frontend Harness Protocol

Replaceable browser shells, skins, wallpapers, and Live2D/VRM stages are core capabilities of the asynchronous personal assistant Harness. `ui/frontend_slot.py` supplies standard-library selection, safe static paths, explicit MIME, and single-byte-range parsing. Source priority is `--frontend-dir` > `SHINOBU_FRONTEND_DIR` > active `<home>/frontend/manifest.json` > built-in console. A missing safe `index.html` or invalid manifest falls back to built-in; `/ui` always remains the emergency console. Reserved APIs cannot be shadowed. Static resources support GET/HEAD and streaming Range 206/416; protected API HEAD returns 405.

Frontends own interaction and display, while the backend owns frozen L0, retrieval, memory, tools, and turn orchestration. Preserve partial text and unlock input when `cancelled` arrives on either the chat stream or `/events`. Existing avatar, TTS, `/v1`, bubble, and desktop/community interfaces remain first-class surfaces. Optional downstream aggregate APIs returning 404 must collapse to standalone core mode.

The authoritative [Frontend Harness Protocol](FRONTEND_PROTOCOL.md) ([中文](FRONTEND_PROTOCOL_ZH.md)) documents every active daemon endpoint, authentication, LT-1/LT-5 handling, complete frontend examples, and acceptance criteria. It and its inline minimal `manifest.json` template use **MIT**, independently of the runtime's **PolyForm-Noncommercial-1.0.0** license. Users can follow the [no-code frontend guide](FRONTEND_GUIDE.md).

---

## 5. Minimal Runnable Integration Examples & Troubleshooting

Both examples below run offline with zero third-party dependencies (`python -B`).

### 5.1 Pure Bare-Kernel Standalone Assembly (`SHINOBU_DISABLE_PLUGINS=1`)

```python
import os
import tempfile
from pathlib import Path

os.environ["SHINOBU_DISABLE_PLUGINS"] = "1"

from shinobu_core.core.kernel import ShinobuKernel
from shinobu_core.engines.mock_engine import MockEngine
from shinobu_core.memory.store import MemoryStore
from shinobu_core.runtime.orchestrator import Orchestrator
from shinobu_core.soul.prefix_freezer import L0_HEADER, verify_frozen

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp) / "shinobu_home"
    kernel = ShinobuKernel(home=home)
    records = kernel.discover_plugins()
    assert records == [], f"Expected zero plugins in bare mode, got {records}"

    store = MemoryStore(home / "memory" / "shinobu.db")
    engine = MockEngine(
        scripted_replies=["Hello from the pure stdlib bare kernel!"],
        json_replies=[
            {
                "summary": "Completed bare-kernel greeting.",
                "new_facts": [{"key": "runtime.mode", "value": "bare", "confidence": 0.95}],
                "open_loops": [],
            }
        ],
    )
    try:
        orch = Orchestrator(home=home, store=store, engine=engine, kernel=kernel)
        events = list(orch.send_message("Hi Shinobu!"))

        assert orch.active_prefix is not None
        assert orch.active_prefix.text.startswith(L0_HEADER)
        assert verify_frozen(orch.active_prefix)

        done_ev = [e for e in events if e.kind == "done"][-1]
        assert done_ev.payload["text"] == "Hello from the pure stdlib bare kernel!"
        assert done_ev.payload["prefix_sha256"] == orch.active_prefix.sha256

        result = orch.sleep_and_consolidate()
        assert not result.parse_failed
        assert result.journal_path.exists()
        print("5.1 OK:", done_ev.payload["text"], "| journal:", result.journal_path.name)
    finally:
        store.close()
        kernel.close()
```

### 5.2 Custom Plugin Attachment, `EngineAdapter`, `ToolSpec` & `before_turn` Tail Injection

```python
import json
import tempfile
from pathlib import Path
from typing import Any, Iterator

from shinobu_core.core.kernel import HookBus, ShinobuKernel
from shinobu_core.memory.store import MemoryStore
from shinobu_core.protocol.engine import EngineAdapter, ToolSpec, TurnChunk, TurnRequest
from shinobu_core.runtime.orchestrator import Orchestrator
from shinobu_core.soul.prefix_freezer import L0_HEADER, compute_sha256


class DemoEngine:
    """Minimal EngineAdapter demonstrating tool round-trips and L0 immutability."""

    name = "demo_engine"

    def __init__(self) -> None:
        self.requests: list[TurnRequest] = []

    def stream_turn(self, req: TurnRequest) -> Iterator[TurnChunk]:
        self.requests.append(req)
        if not any(m.get("role") == "tool" for m in req.history):
            yield TurnChunk(
                tool_calls=[{"id": "call_1", "name": "ping_status", "arguments": {"tag": "v1.5"}}],
                done=True,
            )
            return
        tool_result = req.history[-1]["content"]
        yield TurnChunk(delta=f"Tool replied: {tool_result}")
        yield TurnChunk(done=True)

    def complete_json(self, system: str, prompt: str) -> dict[str, Any]:
        return {"summary": "Plugin run done.", "new_facts": [], "open_loops": []}


class DemoPlugin:
    name = "demo_plugin"
    # Suppress built-in recall_memory (also disables built-in auto-recall block).
    # Note: "set_mood" is protected and can never be suppressed.
    superseded_builtin_tools = ("recall_memory", "set_mood")

    def __init__(self) -> None:
        self.done_count = 0
        self.closed = False

    def register_engines(self, kernel: ShinobuKernel) -> None:
        kernel.register_engine(DemoEngine())

    def register_tools(self, kernel: ShinobuKernel) -> None:
        kernel.register_tool(
            ToolSpec(
                name="ping_status",
                description="Return a deterministic status payload.",
                parameters={
                    "type": "object",
                    "properties": {"tag": {"type": "string"}},
                    "required": ["tag"],
                },
                handler=lambda tag="ok": json.dumps({"ok": True, "tag": tag}),
            )
        )

    def register_hooks(self, bus: HookBus) -> None:
        def _before_turn(ctx: dict[str, Any]) -> dict[str, Any]:
            return {
                "whisper_message": {
                    "role": "user",  # Only 'content' is extracted onto user_text tail; use 'user' so it is never confused with L0.
                    "content": f"[Plugin Tail] ep={ctx['episode_id']}",
                }
            }

        def _on_done(payload: Any) -> None:
            kind = getattr(payload, "kind", None) or (
                payload.get("kind") if isinstance(payload, dict) else ""
            )
            if kind == "done":
                self.done_count += 1

        bus.on("before_turn", _before_turn, priority=50)
        bus.on("done", _on_done, priority=100)

    def close(self) -> None:
        self.closed = True


with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp) / "shinobu_home"
    kernel = ShinobuKernel(home=home)
    plugin = DemoPlugin()
    rec = kernel.attach_plugin("demo_plugin", plugin)
    assert rec.status == "loaded"

    engine = kernel.get_engine("demo_engine")
    assert engine is not None and isinstance(engine, EngineAdapter)

    store = MemoryStore(home / "memory" / "shinobu.db")
    try:
        orch = Orchestrator(home=home, store=store, engine=engine, kernel=kernel)
        events = list(orch.send_message("Check plugin status"))

        assert len(engine.requests) == 2
        req0, req1 = engine.requests
        # L0 prefix stayed byte-identical across rounds; tail block landed in user_text only.
        assert req0.system_prefix.startswith(L0_HEADER)
        assert compute_sha256(req0.system_prefix) == compute_sha256(req1.system_prefix)
        assert "[Plugin Tail]" in req0.user_text
        assert "[Plugin Tail]" not in req0.system_prefix

        # recall_memory was superseded; set_mood stayed protected; ping_status was added.
        tool_names = {t.name for t in req0.tools}
        assert "recall_memory" not in tool_names
        assert "set_mood" in tool_names
        assert "ping_status" in tool_names
        assert plugin.done_count == 1
        assert any(e.kind == "tool_call" and e.payload["ok"] for e in events)
        print("5.2 OK:", [e for e in events if e.kind == "done"][-1].payload["text"])
    finally:
        store.close()
        kernel.close()
        assert plugin.closed
```

### 5.3 Quick Troubleshooting & Integration Pitfalls Cheat Sheet

1. **`Event.from_dict()` raises `ValueError` on `Orchestrator` events**:
   `Orchestrator` emits ISO-8601 strings in `Event.ts`, while `Event.from_dict()` casts `float(ts)` (**LT-1**). Parse `ts` defensively with a helper supporting `int | float | ISO-8601 str` before hydrating `Event`.
2. **Custom plugin tool with a built-in name is silently ignored**:
   `Orchestrator._collect_tools()` loads non-superseded built-in tools before `kernel.tools` and skips duplicate names. To replace `recall_memory`, `note_memory`, `schedule_reminder`, or `list_reminders`, declare the tool name in `plugin.superseded_builtin_tools`. Remember `set_mood` is always protected and cannot be suppressed.
3. **`before_turn` hook output never appears in `TurnRequest.user_text`**:
   If your handler returns a `list` or `{"messages": [...]}`, `Orchestrator._collect_before_turn_blocks()` only reads items appended **beyond** `len(ctx["messages"])`. Returning a modified copy of the original length injects nothing — either append a new dict at the end or return `{"whisper_message": {"content": "..."}}`.
4. **Editing `<home>/soul/*.md` mid-conversation does not change the prompt**:
   Expected behavior — `PrefixFreezer` and the SQLite `episodes_immutable_prefix` trigger freeze L0 for the entire active episode to preserve Prefix KV Cache. Call `orch.archive_and_reset()` or `orch.sleep_and_consolidate()` (or `/new` / `/sleep`) so the next episode freezes the updated soul files.
5. **High TTFT or growing prompt size after mounting plugins**:
   `HookBus.emit()` is synchronous and serial without per-handler timeouts (**LT-2**), and `before_turn` is unbounded by default (**LT-3**). Profile listener latency, add internal timeouts, set `trailing_max_bytes` when needed, and cap injected context lengths inside each plugin.
6. **`set_mood` updates `Orchestrator.mood` but desktop pet mood does not change**:
   `PetStateMachine.apply_event()` only applies the 5 canonical moods (`calm`, `happy`, `smug`, `sleepy`, `annoyed`) and ignores unrecognized labels (**LT-5**). Map custom mood strings into those 5 canonical values.
