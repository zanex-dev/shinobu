# Changelog

**English** | [简体中文](./CHANGELOG_ZH.md)

All notable changes to `shinobu-core` (`shinobu-public`) are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added & Security
- **Avatar/Notebook Hardening & Opt-In Async Workflow Examples (`shinobu_core/ui/avatar_installer.py`, `notebooks/`, `extras/`, `docs/ASYNC_WORKFLOW_PATTERNS.md`)**:
  - Backported avatar installer & Colab TTS notebook security hardening with dedicated unit test coverage (`tests/test_avatar_installer.py`).
  - Added two isolated, opt-in async workflow examples (`extras/readonly-ledger-sensor/` and `extras/shadow-distill-example/`) plus pattern documentation without registering anything in the core package by default.

### Documentation & Metadata
- Aligned PolyForm NC 1.0 core + MIT protocol/template boundary declarations with PEP 639 package metadata, added plain-language bilingual README intros and AI reading guides, and added live GitHub Actions CI badges.

---

## [1.6.0] - 2026-12-08

Adds a native external frontend slot, bounded trailing context and tool argument redaction, and bilingual integration contracts while preserving the zero-dependency core and frozen `L0` prefix.

### Native External Frontend
- **Replaceable Frontend Slot (`shinobu_core/ui/frontend_slot.py`, `server/daemon.py`, `server/cli.py`)**:
  - Added frontend selection, safe static file serving, HEAD and single-range responses, and compatibility metadata while retaining the built-in `/ui` console.
  - Added bilingual `FRONTEND_PROTOCOL*.md` contracts and `FRONTEND_GUIDE*.md` setup guides.

### Runtime Context & Tool Privacy
- **Trailing Budget Control & Tool Argument Redaction (`shinobu_core/runtime/orchestrator.py`)**:
  - Added `trailing_max_bytes` to admit or drop whole trailing context blocks within a UTF-8 byte budget without changing the frozen `L0` prefix.
  - Redacted credential fields in recorded tool arguments and events while passing original arguments to tool handlers.

### Integration Contracts & CI
- Added bilingual `PROTOCOL.md` / `PROTOCOL_ZH.md` integration contracts documenting public interfaces and limitations.
- Added manual CI runs via `workflow_dispatch` alongside the existing push and pull request triggers.

---

## [1.5.0] - 2026-12-07 — Python 3.15+ Baseline, Real Async Cancel, Transactional Consolidation & Full-Stack Hardening

Upgrades **`shinobu-core`** (`shinobu-public`) to a modern **Python `>= 3.15` zero-dependency (`dependencies = []`)** baseline (including Dockerfile and runtime syntax gate), delivers real async turn cancellation, transactional idempotent sleep consolidation, and public ephemeral/cancel classifier contracts, and closes all concurrency, MCP pipe, HTTP/SSE, and `ResourceWarning` edges (**`520/520` dual-mode tests passing with `-W error::ResourceWarning`**).

### Baseline, Container & Syntax Gate
- **Python 3.15+ Native Baseline (`pyproject.toml`, `Dockerfile`, `.github/workflows/ci.yml`, `tests/test_cli_and_gate.py`)**:
  - Upgraded runtime, container image, CI workflow, and syntax compatibility gate (`test_gate_python315_runtime_syntax_compat`) to Python `3.15+` while keeping core zero-dependency (`dependencies = []`).

### Engines, Classifier & MCP Resilience
- **Real Async Cancellation & Bounded I/O (`shinobu_core/engines/agy_engines.py`, `engines/openai_compat.py`)**:
  - Implemented true asynchronous cancellation for `AgySdkEngine`, bounded `local_path` attachment reads, strict SSE EOF truncation handling, and deterministic `HTTPError` stream closure (zero `ResourceWarning`).
- **Adaptive Classifier Public Contract (`shinobu_core/runtime/classifier.py`)**:
  - Refactored `ModelComplexityClassifier` onto the public `EngineAdapter` ephemeral/cancel contract with a single-slot concurrency cap and strict API wall-clock deadlines.
- **Deadlock-Free Stdio MCP Client (`shinobu_core/mcp/client.py`)**:
  - Eliminated write-pipe deadlocks on close/timeout, isolated reader thread generations across reconnects, and enforced bounded frame/header reads.

### Memory, Runtime, Cloud & Intel Hardening
- **Transactional Idempotent Consolidation (`shinobu_core/memory/consolidator.py`, `memory/store.py`)**:
  - Made sleep consolidation transactional and idempotent with strict date validation, crash recovery, concurrent compaction snapshot guards, stale-turn refresh, and unified reminder text keys.
- **Episode Lifecycle & Deadlock-Free Daemon (`shinobu_core/runtime/orchestrator.py`, `server/daemon.py`)**:
  - Synchronized episode lifecycle transitions, made idle transitions deadlock-free, prevented delayed `episode_new` idle clobbering, cancelled stale idle broadcasts, and hardened HTTP request input/drain bounds.
- **Cloud Security, TTS Auth & Contiguous Intel Watermarks (`shinobu_core/cloud/*`, `intel/*`)**:
  - Hardened `L0` executable identity resolution, required `admin_token` on non-loopback `tts_gateway` bindings, wired GCP TTS IAM/API-Key auth in CLI/router, and bounded/contiguously paginated forum watermarks without first-post tail bypass.

---

## [1.4.0] - 2026-11-29 — Owner-Direct Telegram Media Support, `/media` Toggle & Multimodal Cloud-Edge Pipeline

Introduces controlled multimodal attachment support end-to-end across the Telegram bridge, loopback HTTP/SSE daemon, cloud OpenAI-compatible engine, and hybrid cloud-to-edge node pipeline while strictly preserving Telegram's group, allowlist, and forward-injection isolation boundaries.

### Telegram Bridge & Runtime Hot Toggle
- **Owner-Direct Media Pardon (`shinobu_core/cloud/telegram_bridge.py`)**:
  - Added size-capped `getFile` intake strictly limited to direct messages from the configured allowlisted owner chat (photos, voice/audio, PDF/text/code documents, and video).
  - Group/channel chats, non-allowlisted senders, and forwarded messages remain hard-rejected to prevent indirect prompt injection.
- **`/media [on|off]` Runtime Toggle**:
  - Added the `/media [on|off]` Telegram command to inspect or toggle owner-direct media downloads on the fly without restarting the bridge.

### Multimodal Protocol, Cloud Engine & Edge Pipeline
- **Structured Attachment Protocol (`shinobu_core/protocol/engine.py`, `runtime/orchestrator.py`, `server/daemon.py`)**:
  - Extended `TurnRequest` and daemon `/chat` / `/chat/stream` endpoints with structured multimodal attachment payloads while keeping core zero-dependency (`dependencies = []`) and the `L0` system prompt prefix untouched.
- **Cloud Multimodal Assembly & Hybrid Cloud-Edge Forwarding (`shinobu_core/engines/openai_compat.py`, `cloud/hybrid_engine.py`, `cloud/edge_node.py`)**:
  - Updated `OpenAICompatEngine` to assemble multimodal `content` arrays (UTF-8 inline blocks for `text/*` and code files, `input_audio` for `audio/*`, and `image_url` data URIs for images, PDFs, and video).
  - Wired attachment serialization/deserialization across `HybridRouter` -> `EdgeNodeServer` dispatch.
- **Edge CLI/SDK Media Staging (`shinobu_core/engines/agy_engines.py`, `server/cli.py`)**:
  - Added `media_dir` / `SHINOBU_MEDIA_STAGING_DIR` staging with automatic 24-hour TTL cleanup, deduplicated `--add-dir` mounting, and `read_file` inspection hints while preserving the isolated `agy_workspace` working directory.

---

## [1.3.0] - 2026-11-29 — Tri-System Cognitive Runtime Unification & Adversarial Security Hardening

Breaks down the runtime isolation wall between **`shinobu-core`**, **`reiji-maigo` (零时迷子)**, and **`rasen-fuukin` (螺旋风琴)** while preserving **zero hard cross-dependencies (`dependencies = []`)** and a **100% locked `L0` Prompt KV Cache**, alongside full-stack adversarial security and concurrency hardening.

### Tri-System Runtime Unification (`Shinobu × Reiji-Maigo × Rasen-Fuukin`)
- **Zero-`L0`-Pollution `before_turn` Tail Context Injection (`shinobu_core/runtime/orchestrator.py`)**:
  - Wired `before_turn` hook emission across synchronous and streaming turns so mounted cognitive plugins (`reiji-maigo` working-memory recall and `rasen-fuukin` contextual whispers) append transient context strictly at the **tail of the message sequence** without mutating the frozen `L0` system prompt prefix.
- **Plugin Tool Superseding, Curation Lifecycle Hooks & Clean Shutdown (`shinobu_core/core/kernel.py`, `memory/consolidator.py`, `server/daemon.py`)**:
  - Added deterministic tool-name deduplication and legacy built-in memory tool superseding when external cognitive wings mount via `entry_points("shinobu.plugins")`.
  - Emitted `episode_archived` alongside `episode_consolidated` to trigger background bitemporal memory curation and prospective intention sync automatically, and added `ShinobuKernel.close()` lifecycle teardown across daemon and CLI runtimes.

### Security, Sandbox & Concurrency Hardening
- **Cloud Approval Gate & Windows Root-Relative Sandbox Defense (`shinobu_core/cloud/approval.py`, `sandbox.py`, `edge_node.py`)**:
  - Downgraded `<` / `<(...)` / `>(...)` process-substitution and input-redirection constructs out of `L0`, blocked inline split-flag `rm` invocations targeting critical OS roots at `L2`, tightened `_is_win_root_relative_path` against parenthesized/spaced Windows root-relative path escapes while preserving regex word-boundary escapes, validated `math.isfinite()` on all execution/approval timeouts (`HTTP 400`), and caught invalid `reasoning_effort` values on `/node/turn` (`HTTP 400`).
- **Subprocess `CWD` Hijack Immunity, Bearer Redaction & MCP Client Resilience (`shinobu_core/mcp/client.py`, `mcp/community.py`)**:
  - Eliminated Windows/POSIX current-working-directory (`CWD`) binary hijacking via `_which_without_cwd` resolution, redacted `Authorization: Bearer ***` in `register_shinobu_onto_agy()` return payloads, switched `_atomic_write_json()` to same-directory `NamedTemporaryFile` + `os.replace()`, and hardened `McpStdioClient` with `is_alive` auto-reconnect, lock-serialized `stdin` close, and strict JSON-RPC ID validation.
- **Worker Monotonic TTL, Private-LAN TTS Guard & Streaming Tail Integrity (`cloud/registry.py`, `tts_router.py`, `tts_gateway.py`, `telegram_bridge.py`, `ui/web_console.py`, `ui/client.py`, `runtime/state_machine.py`)**:
  - Fixed `WorkerRecord` `http/https` scheme & `NaN/Inf` validation plus unified monotonic clock registration, enforced `http/https` checks in `tts_router.py` before forwarding credentials, aligned `EdgeTTSHandler` Host validation with configured private-LAN `bind_host` and atomic upstream config writes, hardened Telegram callback/command error isolation, restored `idle` state on `GeneratorExit` stream cancellation, and flushed trailing UTF-8 / SSE frames cleanly at EOF.
- **Verification**: Expanded dual-mode (`SHINOBU_DISABLE_PLUGINS=1` bare kernel and `=0` plugin-mounted) and clean-room gate suites to **`412/412` passing tests**.

---

## [1.2.0] - 2026-11-26

Preserves the strict zero-dependency core (`dependencies = []`) while introducing the dual-backend adaptive thinking complexity classifier with per-episode monotonic ratchet, 30-minute zero-token idle auto-archiving, hardened `agy_cli` workspace/permission controls, and cloud-edge UX & CI refinements.

### Added & Changed
- **Adaptive Complexity Classifier & Per-Episode Monotonic Ratchet (`ModelComplexityClassifier`)**:
  - Added `shinobu_core/runtime/classifier.py` with `0ms` short-circuiting for casual greetings or max-effort ceilings, dynamic latency-EMA selection across OpenAI-compatible API and native `agy` backends, and `600ms` fail-open protection.
  - Enforced a monotonic upward-only effort ratchet within each conversation episode and reused first-turn effort across multi-step tool continuations to prevent Prompt KV-cache thrashing.
- **30-Minute Zero-Token Idle Auto-Archive & End-to-End `reasoning_effort` Propagation**:
  - Added automatic zero-token episode archiving after 30 minutes of inactivity (`SHINOBU_EPISODE_IDLE_ARCHIVE_SEC=1800`); opening a fresh episode or running `/think default` clears manual overrides and restores `auto` adaptive mode.
  - Propagated per-turn `reasoning_effort` end-to-end across `Orchestrator`, `HybridEngine`, `EdgeNodeClient`, `OpenAICompatEngine`, and `AgyCliEngine`/`AgySdkEngine`.
- **Native `agy_cli` Isolation, Permission Controls & Doctor Diagnostics**:
  - Extended `AgyCliEngine` with `--add-dir` workspace mounts, `--settings` isolated config injection, opt-in `--dangerously-skip-permissions`, and Windows `CREATE_NO_WINDOW` background subprocess spawning.
  - Expanded `shinobu doctor` to inspect native `agy` CLI availability, isolation flags, and complexity classifier health.
- **Cloud-Edge Hardening, Surface UX Polish & Cross-Platform CI Stability**:
  - Added honest startup state reporting and reconnect callbacks in `EdgeNodeClient`, grouped `/help` (`/commands`) menu and `/think default` support in Telegram, `default` auto-effort selector in the Web Console, and the repository module guide `AGENTS.md`.
  - Tightened classifier API timeout upper-bound clamping and deterministic cross-platform unit tests (307 tests + Gate 1 & Gate 2 clean-room audits passing across the 9-matrix CI).

---

## [1.1.0] - 2026-11-25

Preserves the strict zero-dependency core (`dependencies = []`) while adding an opt-in local TTS gateway, Colab GPU voice notebooks, Project AIRI integration kit, custom avatar pack installer, and cross-platform zero-dependency CI.

### Added
- **Optional Local OpenAI-Compatible TTS Gateway (`.[tts-edge]` / `shinobu tts-gateway`)**:
  - Added `shinobu_core/cloud/tts_gateway.py` and optional extra `tts-edge = ["edge-tts>=6.1"]` (lazily imported only during local fallback synthesis so core imports and remote GPU forwarding work with zero extras installed).
  - Added `shinobu tts-gateway` CLI command (`--host`/`--port`/`--voice`/`--upstream-config`/`--set-upstream`/`--upstream-key`/`--clear-upstream`/`--show-upstream`/`--json`) exposing `/v1/audio/speech`, `/v1/models`, and `/health`, with GPU-upstream-first routing, automatic Edge-TTS fallback, and `validate_bind_host` loopback enforcement.
- **Colab GPU Voice Notebooks & Project AIRI Integration Kit**:
  - Added sanitized notebooks `notebooks/shinobu_colab_tts_worker_v2.ipynb` (cloud worker mode), `notebooks/shinobu_colab_tts_local_l4.ipynb` (local L4/T4 direct mode), and `notebooks/README.md` with cleared cell outputs and zero personal paths.
  - Added `deploy/airi_tts_guide.md` and environment-parameterized launcher `deploy/launch_local_airi_tts.ps1` to connect `shinobu tts-gateway` with Project AIRI and other OpenAI-TTS-compatible frontends.
- **Generic Avatar Pack Installer (`shinobu avatar`) & Cross-Platform Zero-Dep CI**:
  - Added `shinobu_core/ui/avatar_installer.py` and `shinobu avatar [--source DIR] [--name custom] [--force] [--json]` to validate and install user-supplied multi-expression PNG/WebP avatar packs without bundling binary artwork in the repo.
  - Added `.github/workflows/ci.yml` running the full unit test and gate suite across Linux / Windows / macOS × Python 3.10 / 3.11 / 3.12 with zero third-party dependencies (`SHINOBU_DISABLE_PLUGINS=1`).
- **Bilingual Optional Ecosystem Menu**: Updated `README.md` and `README_ZH.md` with the 4-dimension "Default (Zero-Dep) vs. Recommended Opt-In" matrix, new CLI quick-reference entries, and Colab / AIRI documentation links.

---

## [1.0.0] - 2026-11-25

First stable open-source release of `shinobu-core`: one zero-dependency Python microkernel powering both pure-local play and 7×24 privacy-isolated cloud always-on hosting.

### Added
- **Unified Zero-Dependency Microkernel (`dependencies = []`)**: Core daemon (`shinobu serve`), plugin entry-point loader (`shinobu.plugins`), SQLite memory/timemap store, hybrid engine router, edge node (`shinobu node`), remote `POST /mcp`, and optional desktop pet (`.[desktop]` -> `PySide6>=6.6`).
- **Reminder Tools & Telegram `/remind` Command (T01)**:
  - Tail-appended `schedule_reminder` and `list_reminders` tools in `build_memory_tools` (5 tools total, preserving the frozen L0 KV-cache prefix).
  - Added `/remind` (and `/reminders`) command and `on_remind` callback in `TelegramBotBridge`, supporting `<N>m`, `<N>h`, local `HH:MM` (auto-rolling to next day if passed), and ISO-8601 timestamps bridged to `GET/POST /api/timemap`.
- **Desktop Web Console & Pet TTS Playback (T02)**:
  - Added `DaemonClient.synthesize_tts(text, *, mood="calm", fmt="wav", timeout=None) -> tuple[bytes, str]` calling `POST /api/tts`.
  - Added per-message `🔊 朗读` speak/stop buttons in the Web Memory Console (`mp3` playback via native browser `Audio`, single-instance management, graceful 503 toast).
  - Added `🔊 朗读` button to the desktop pet chat drawer with pure-Python `extract_last_assistant_text` and zero-extra-dep Windows `winsound.SND_MEMORY` WAV playback (with graceful fallback hints on non-Windows or unconfigured TTS).
- **Cloud Always-On Deployment Kit**: Added `deploy/gcp_setup.md`, systemd service templates, and GCS SQLite hot-backup scripts for zero-public-port Tailscale Serve hosting.
- **Bilingual Open-Source Release Suite (T03)**: Added `README.md`, `README_ZH.md`, `CHANGELOG.md`, `CHANGELOG_ZH.md`, MIT `LICENSE`, and hardened `.gitignore`.

### Security & Privacy
- Enforced `127.0.0.1` loopback-first daemon binding and strict `EdgeNodeServer` guardrails (hard-rejecting `0.0.0.0`/public IPs, forbidding `shell=True`, enforcing `--allowed-root`).
- Enforced Telegram 4-lock physical isolation (no groups, single owner allowlist, no forwards, zero media / never calling `getFile`).
- Completed full public-repository sanitization audit with zero personal paths, real hostnames, tokens, or private persona leaks.
