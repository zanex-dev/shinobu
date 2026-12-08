# Shinobu Frontend Harness Protocol

<p align="center">
  <strong>English</strong> · <a href="FRONTEND_PROTOCOL_ZH.md">简体中文</a> · <a href="FRONTEND_GUIDE.md">No-code guide</a> · <a href="PROTOCOL.md">Core protocol</a> · <a href="README.md">README</a> · <a href="LICENSE">License</a>
</p>

> **Contract Baseline**: `shinobu-core` **`v1.6.0`** · **Author**: [`zanex-dev`](https://github.com/zanex-dev) · **Repo**: [`zanex-dev/shinobu`](https://github.com/zanex-dev/shinobu) · **Runtime**: Python `>=3.15` (`dependencies = []`)
> **License Boundary**: Public protocol specifications (`*PROTOCOL*.md`) and the inline minimal frontend `manifest.json` template (`{"active": true}`) in `FRONTEND_PROTOCOL*.md` / `FRONTEND_GUIDE*.md` are licensed under [MIT](https://spdx.org/licenses/MIT.html); retain the copyright and permission notice when copying or redistributing this specification, its templates, or substantial portions thereof. Except for this whitelist and third-party materials with their own notices, all other files remain under the **`PolyForm-Noncommercial-1.0.0`** Noncommercial Source-Available license ([`LICENSE`](LICENSE)); uses outside its Permitted Purpose require prior written authorization from zanex-dev.
> **MIT Notice**: Copyright (c) 2026 zanex-dev. Retain the copyright and permission notice when redistributing.

Contracts below are checked against `server/daemon.py`, `server/cli.py`, `ui/frontend_slot.py`, `ui/avatar.py`, `cloud/tts_router.py`, `protocol/events.py`, and `runtime/state_machine.py`. Paths under those names are relative to `shinobu_core/`. JSON examples use illustrative IDs and timestamps; they are not additional defaults.

## 1. One assistant Harness, replaceable stages

Shinobu is an **asynchronous personal assistant Harness**. A replaceable frontend is a native core capability. The same backend can drive a browser shell, animated wallpaper, Live2D/VRM stage, desktop pet, Telegram channel, or community client.

```text
Browser / Live2D / VRM / 2D sprites / community shell
  input, transcript, animation, wallpaper, optional audio
             | Bearer HTTP + SSE
             v
shinobu-core daemon (loopback HTTP; native frontend slot)
  orchestrator + cancellation + episodes + tools + approvals
             |                 |                  |
       frozen L0 soul     SQLite memory       EngineAdapter
       backend-owned      journals/reminders  model / edge workers
```

The frontend owns interaction and presentation. It MUST NOT inject its own vector-memory database or dynamic worldbook into assistant prompts, rewrite frozen L0, or replay a second competing conversation history. Explicit user edits to soul/facts use the authenticated management APIs below. Backend memory retrieval and tool results remain append-only after L0. `/v1` deliberately uses only the last user message; `system`/`developer` messages do not override L0.

**Non-goals:** a companion stage does not need a complex state-machine debugger, monitoring sidebar, or operations dashboard. Keep professional telemetry/administration in an independently attached surface. A skin change does not require changing the engine, memory schema, or orchestrator.

## 2. Native external frontend host

### 2.1 Selection and manifest

Selection happens when constructing `DaemonServer`; restart the daemon to select a different source. `shinobu ui` reuses an existing endpoint, so `--frontend-dir` only takes effect when `ui --start` actually starts a daemon.

| Priority | Input | `source` |
|---|---|---|
| 1 | Nonempty `--frontend-dir` / `select_frontend(explicit)` | `argument` |
| 2 | Nonempty `SHINOBU_FRONTEND_DIR` | `environment` |
| 3 | `manifest_dir`, otherwise `<home>/frontend`, with `manifest.json` containing literal `"active": true` | `manifest` |
| 4 | Inactive/missing/invalid external configuration | built-in console |

An explicit `manifest_dir` replaces `<home>/frontend` probing. A bad higher-priority directory falls back to built-in; it does not try a lower-priority source. Argument/environment sources do not require a manifest and ignore its activation flag. `<home>` defaults to `$SHINOBU_HOME` or `~/.shinobu`; global `shinobu --home <directory>` overrides it.

Minimal frontend manifest (UTF-8 JSON object; MIT):

```json
{"active": true}
```

Only `active` is interpreted. No manifest entry filename, router, asset list, schema version, or CDN URL is required or consumed. Entry is always `index.html`. `false`, missing `active`, `1`, and `"true"` are inactive. Missing manifest/directory is inactive. Read/UTF-8/JSON errors or a non-object manifest safely select built-in with `invalid manifest.json`.

`select_frontend(explicit=None, *, home=None, manifest_dir=None)` returns exactly these shapes:

```json
{"mode":"external","source":"argument","directory":"/path/to/my-frontend","reason":null}
```

```json
{"mode":"builtin","reason":"external frontend inactive","directory":null}
```

```json
{"mode":"builtin","reason":"invalid manifest.json","directory":null}
```

```json
{"mode":"builtin","source":"manifest","directory":"/path/to/my-frontend","reason":"missing safe index.html"}
```

`directory` on a selected candidate is an expanded, resolved absolute path. `source` is absent for inactive/invalid manifests. A selected candidate without a safe, existing `index.html` retains `source` and `directory` for diagnosis. All built-in selections serve `render_console_html()` at `/` and `/ui`.

Downstream Python hosts reuse `ui.frontend_slot` directly. `DaemonServer` additionally accepts keyword-only `frontend_dir=None`, `frontend_manifest_dir=None`, `frontend=None`, `handler_cls=None`, `daemon_threads=True`. A provided `frontend` dictionary is shallow-copied and takes precedence over selection. A custom handler subclasses `_DaemonRequestHandler`; the server uses that handler and sets its HTTP server's `daemon_threads` from the argument. Supply a valid selection dictionary when bypassing selection. These arguments require no monkey-patch and do not relax loopback binding.

### 2.2 Reserved routes and static files

| Permanently reserved | Meaning |
|---|---|
| `/api/*` | Native management/companion APIs, including unknown future subpaths |
| `/v1/*`, `/v1` | OpenAI compatibility namespace |
| `/health`, `/state`, `/events` | Authenticated health, state, event stream |
| `/chat`, `/sleep`, `/mcp` | Authenticated POST endpoints |
| `/ui` | **Always the built-in emergency console**, even with an external shell |

Route checks decode the path and normalize trailing slashes; namespace roots are protected too. Reservations are case-sensitive. An external directory cannot shadow these routes, even with matching files. Encoded spellings are not aliases for API dispatch. The daemon's existing APIs normalize trailing slashes and ignore query parameters for routing.

In external mode, unreserved GET paths serve static files without API authentication. `/` maps to `index.html`; `/assets/a.js` maps to that file, without directory listing, automatic nested `index.html`, or SPA history fallback. Missing files and unsafe paths both return **403**:

```json
{"error":"unsafe_or_missing_static_file"}
```

`static_file()` expands/resolves the directory, uses `urlsplit` and one `unquote`, and rejects scheme/netloc, a path without leading `/`, leading `//`, any `..` segment, backslash, colon, NUL, and any remaining `%` (including double-encoded traversal). The resolved target must remain within the root and be a regular file; symlink escapes are rejected. The HTTP handler validates the original request target because Python's HTTP parser normalizes leading `//`. Queries do not participate in the filesystem path. Every file inside the selected directory is potentially public, including `manifest.json`; keep credentials, source secrets, and personal data out of that directory.

Successful static replies have `Accept-Ranges: bytes`, `Cache-Control: no-store`, `Connection: close`, a correct `Content-Length`, and the MIME below. GET reads in chunks of at most 64 KiB, including range slices.

| Extension(s) | Content-Type |
|---|---|
| `.html`, `.htm` | `text/html; charset=utf-8` |
| `.js`, `.mjs` | `application/javascript; charset=utf-8` |
| `.css` | `text/css; charset=utf-8` |
| `.json`, `.map` | `application/json; charset=utf-8` |
| `.svg` | `image/svg+xml; charset=utf-8` |
| `.png`, `.webp`, `.gif` | `image/png`, `image/webp`, `image/gif` |
| `.jpg`, `.jpeg`, `.ico` | `image/jpeg`, `image/jpeg`, `image/x-icon` |
| `.woff`, `.woff2`, `.ttf`, `.otf` | `font/woff`, `font/woff2`, `font/ttf`, `font/otf` |
| `.wasm` | `application/wasm` |
| `.vrm`, `.glb`, `.gltf` | `model/gltf-binary`, `model/gltf-binary`, `model/gltf+json` |
| `.mp3`, `.ogg`, `.wav` | `audio/mpeg`, `audio/ogg`, `audio/wav` |
| `.mp4`, `.webm` | `video/mp4`, `video/webm` |
| `.txt`, `.md` | `text/plain; charset=utf-8`, `text/markdown; charset=utf-8` |

Extensions are case-insensitive. These explicit mappings take precedence over Windows registry MIME values. Other types use `mimetypes.guess_type(name)[0]`, then `application/octet-stream`.

HEAD serves external files and public `/`/`/ui` headers without a body. Built-in responses are `200 text/html`; protected/other API paths return **405 with an empty body**, even with credentials. HEAD is not a health or authentication probe.

Single-range behavior (end offsets are inclusive):

| Request | Response |
|---|---|
| No Range; empty/unsupported/malformed/multi-range header | `200`, full file |
| `Range: bytes=0-3` on a 10-byte file | `206`, `Content-Range: bytes 0-3/10`, length 4 |
| `bytes=4-`, `bytes=-3`, `bytes=-30` on 10 bytes | ranges `4-9`, `7-9`, `0-9` |
| End beyond EOF | Clamp end to last byte |
| Start >= size, start > end, suffix `-0`, valid range on empty file | `416`, `Content-Range: bytes */<size>`, length 0 |

`parse_single_byte_range()` returns `None` for ignored headers, `(start,end)` for valid ranges, and raises `ValueError` for unsatisfiable ranges. HEAD applies the same range/status rules without sending bytes. Ranges apply to external static files, not to avatar/TTS API responses.

## 3. Browser authentication and privacy

The daemon binds only `127.0.0.1`. Default CLI port is **18790**, not 8765. Discover the actual URL and per-launch token from `<home>/runtime/endpoint.json` through trusted local tooling (`shinobu ui`, `shinobu compat`); port `0` requests an ephemeral port. Restart may rotate a generated token. A remote reverse proxy must preserve authenticated HTTP/SSE and publish the frontend on the same origin.

The shell MUST take `#token=...` from the URL fragment, save it as `sessionStorage["shinobu_token"]`, and immediately remove only the sensitive fragment parameter using `history.replaceState`. Preserve unrelated fragment parameters. Use `Authorization: Bearer <token>` for every API fetch. Never persist the token in `localStorage`, put it in ordinary URL queries, log it, or send it to analytics/CDNs. Bundle scripts, fonts, model runtimes, textures, and media locally; no external CDN resources in an authenticated shell.

Only **GET `/events?token=...`** accepts query authentication, for native `EventSource` clients that cannot set headers. Prefer `fetch` streaming with a Bearer header as in the complete example below. `/api/avatar?token=...` and `/health?token=...` do not authenticate. Never use a token query in an image/audio URL. Missing/incorrect credentials produce `401 {"error":"unauthorized"}` plus `WWW-Authenticate: Bearer`. Public HTML/static routes contain no private state.

Use `textContent`, not raw HTML, to render model text, bubbles, memory, and error strings. A frontend origin holding the token is trusted to call management APIs: install only trusted frontend files.

## 4. Complete HTTP and SSE wire reference

All following routes require Bearer authentication unless explicitly described as public above or as CORS OPTIONS. JSON is UTF-8. Ordinary JSON/byte replies use `Cache-Control: no-store`, `Connection: close`. Unknown authenticated routes return `404 {"error":"not_found"}`. No generic CORS is enabled for `/api/*`; host the shell in the native slot or on the same proxied origin.

Common JSON-body reader rules: send a JSON object with a `Content-Length` (browser `fetch` supplies it). Non-chat bodies are capped at **1 MiB**; native chat is capped at **224 MiB** to accommodate base64 attachments. Missing/zero body where required gives `400 empty_body`; bad length `400 invalid_content_length`; negative/oversize length `413 body_too_large`; timeout `408 body_read_timeout`; malformed UTF-8/JSON `400 invalid_json`; arrays/scalars `400 json_object_required`. Error labels in tables mean `{"error":"<label>"}` unless another shape is shown. Optional-empty-body endpoints accept no body or `{}`.

### 4.1 Health and the 5 × 5 companion state

| Method/path | Input | Success |
|---|---|---|
| GET `/health` | none | `{"status":"ok","pid":123,"episode_id":null,"heartbeat_running":true}` |
| GET `/state` | none | `{"state":"idle","mood":"calm","reason":"init","updated_at":"2026-12-08T00:00:00.000Z","idle_seconds":0.0,"episode_id":null}` |
| POST `/api/state` | at least one of `state`, `mood`; optional `reason` | updated snapshot, same fields as `/state` |

States: `idle`, `donut`, `sleepy`, `thinking`, `speaking`. Moods: `calm`, `happy`, `smug`, `sleepy`, `annoyed`. All 25 combinations and transitions from any valid state to any valid state are accepted; there is no adjacency transition restriction. Strings are stripped/lowercased by the state machine. Omitted mood preserves current mood; mood-only updates preserve state. Default reason is `api_update`. Example: `{"state":"donut","mood":"happy","reason":"user_action"}`.

Errors: `400 state_or_mood_required`, `invalid_state`, `invalid_mood`, `invalid_reason`, or a state-machine validation message listing allowed values. `/api/state` emits `state_changed` for a state change, or `mood_changed` for mood-only updates, even when `changed:false`.

**LT-5:** tools can emit additional mood labels (`warm`, `playful`, `curious`, `concerned`, `neutral`); the pet state machine ignores noncanonical labels. A stage may map those to `happy`, `smug`, `calm`, `calm`, `calm` respectively, or retain its current mood. This is a frontend animation policy, not extra server enum values. Canonical moods should be sent back to `/api/state` and `/api/bubble`.

### 4.2 Global event bus: GET `/events`

Success is `200 text/event-stream; charset=utf-8`, `Cache-Control: no-cache`, `Connection: close`, `X-Accel-Buffering: no`. Initial comment is `: connected\n\n`; idle comments are `: keepalive\n\n` (default 15 seconds; constructor minimum 0.05 seconds). Comments are not messages. Frames have no `id`, replay cursor, or guaranteed delivery after reconnect. A subscriber queue holds 256 events by default and may drop older entries when full. Refresh `/state` and histories after reconnect when needed.

```text
event: token_delta
data: {"kind":"token_delta","payload":{"delta":"Hello"},"ts":1796688000.25,"episode_id":"ep-example"}

```

`Event` always serializes `kind`, `payload`, `ts`, `episode_id`; empty episode IDs are possible. Unknown extension kinds are legal and must not crash the frontend.

| `kind` | Payload contract and UI action |
|---|---|
| `state_changed` | Orchestrator can send only `from`,`to`. Pet transitions include `from`,`to`,`prev_state`,`state`,`prev_mood`,`mood`,`reason`,`changed`,`updated_at`. Snapshot-style notices can instead contain `state`,`mood`,`episode_id` plus reason-specific fields. Resolve state from `state ?? to ?? to_state ?? new_state`; absent state is not a reset. |
| `token_delta` | `delta` is the incremental text. Append once, using only one text channel per turn. |
| `mood_changed` | Tool form includes `mood`,`reason`; pet form includes `prev_mood`,`mood`,`state`,`reason`,`changed`,`updated_at`. Apply LT-5 mapping. |
| `bubble` | Proactive `text`, commonly `source`,`label`, optional `mood`,`duration_sec`,`schedule_id`,`respect_quiet`; payload varies by producer. Display separately from the assistant draft. |
| `tool_call` | Turn tool result: `id`,`name`,`arguments`,`result`,`ok`,`error`,`round`. Approval notifications use the different shape below. |
| `error` | `error` string; preserve partial text and unlock a failed turn. Transport/handler failures can occur after SSE headers are already 200. |
| `done` | Native successful turn: `episode_id`,`user_message`,`text`,`prefix_sha256`,`tool_rounds`,`mood`. `text` is final text, not another delta. |
| `cancelled` | `{"cancelled":true,"remaining_turns":0}` plus envelope `episode_id`. Treat as terminal even without `done`. |

Approval events are **`event: tool_call`**, not new event kinds. `payload.source == "approval_gate"`, with `phase == "approval_requested"` or `"approval_resolved"`. Requested fields: `approval_id`,`action`,`target`,`detail`,`created_at`,`timeout_sec`,`expires_at`,`remaining_sec`,`status:"pending"`. Resolved fields: `approval_id`,`approved`,`status`,`actor`,`reason`,`decided_at`; statuses include `approved`,`denied`,`timeout`,`cancelled`. Timestamp fields here are epoch seconds. These approvals concern edge/cloud terminal commands, not engine-internal tool approvals. A stage may delegate approval UI to a separate operations surface.

**LT-1:** `Event.ts` is annotated float, but orchestrator events actually carry ISO-8601 strings. Parse epoch-second numbers/numeric strings and ISO strings by type; never require a single type or apply `Number()` blindly to ISO. The complete `timestampMs` and `readSSE` reference in §5.1 handles this, UTF-8 chunk boundaries, CRLF/LF/CR, multi-line `data:`, comments, and a final unterminated frame.

Reconnect with exponential backoff (for example 1, 2, 4…30 seconds). Native `EventSource` hides HTTP status: close it on error and probe **GET `/health` with Bearer Header** before creating another connection. On 401, stop automatic reconnection until credentials are refreshed. Do not repeatedly retry an invalid token. The fetch example implements that rule and does not need query tokens.

### 4.3 Native chat, attachments, and two-channel cancellation

| Method/path | Input | Success |
|---|---|---|
| POST `/chat`, POST `/api/chat` | `text` or fallback `message`; `stream` default true; `allow_parallel` default true; optional `attachments` | SSE canonical events, or JSON below |
| POST `/api/chat/cancel` | no body required; scope is all active daemon turns | `{"ok":true,"cancelled":1}` (count signalled) |

`text:null`/missing falls back to `message`; otherwise `text` wins. Blank/missing text is accepted with attachments. Invalid text or empty text without attachments: `400 text_required`. A non-bool `stream` is treated as true; `allow_parallel` uses Python truthiness, so send actual JSON booleans. With `allow_parallel:true`, a busy main turn causes an ephemeral side branch; with false, the request waits for the main chat lock. A minimal single-input shell should send false and serialize its own submissions.

```json
{"text":"Describe this image","stream":true,"allow_parallel":false,"attachments":[{"kind":"image","mime_type":"image/png","filename":"sample.png","data_b64":"iVBORw0KGgo=","size_bytes":8}]}
```

The base64 above illustrates wire structure only. Send complete file bytes for an actual image. Each attachment needs nonempty strings `kind`,`mime_type`,`filename`. Optional `data_b64` and `local_path` default to `""`; `size_bytes` defaults to 0 (null also becomes default). `size_bytes` must be a nonnegative integer, never bool. The protocol does not restrict `kind` to a fixed enum or verify declared MIME against bytes; engine capability determines usable media.

`MAX_CHAT_ATTACHMENTS = 8`, `MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024` decoded per file. The server checks declared size, strips base64 whitespace, validates base64, checks decoded length, and replaces size with actual length. Without base64 it requires an existing regular `local_path` within the size cap. Browser clients should send base64 from explicitly selected files; a browser path is not a daemon-local filesystem path. Attachment validation errors are `400 invalid_attachments`.

Nonstream success:

```json
{"episode_id":"ep-example","text":"Hello","events":[{"kind":"done","payload":{"text":"Hello"},"ts":"2026-12-08T00:00:00Z","episode_id":"ep-example"}]}
```

`events` in this compact illustration omits earlier frames; a real response includes every event for that turn. Nonstream cancellation is `200 {"episode_id":"ep-example","text":"","cancelled":true,"events":[...]}`; recover partial text from already observed deltas, not the empty final text. Unexpected nonstream failures return `500 chat_failed` with `detail`. A streaming failure emits an `error` event; an EOF without a terminal event is an interrupted response, not success.

**Two-channel terminal rule:** daemon turn events are delivered both on the POST chat response and the global `/events` bus. Whichever channel first delivers `cancelled` must preserve generated partial text, mark that draft cancelled, release the input lock, and return that turn's animation to `idle`. Do not wait for `done`; cancellation has no successful `done`. Process the second copy idempotently. The cancel HTTP count is an acknowledgement, not the terminal event. When `remaining_turns > 0`, other turns may still animate; refresh `/state` rather than forcing the whole assistant idle. Aborting an SSE fetch signals that request's stop event too; use the explicit cancel API for global cancellation.

No per-turn request ID is guaranteed in native events. `episode_id` is not a turn ID. Use the request stream to own that draft's text, never append deltas from both streams, and deduplicate matching cancellation envelopes across channels. Multi-client/parallel UIs must account for the global bus being shared. The example is for one active local input; it does not claim precise correlation of arbitrarily concurrent clients.

### 4.4 Episodes, history, sleep

Integer query limits are clamped to the given range; malformed values return `400 invalid_limit`. Empty values use the default.

| Method/path | Request | 200 response / specific errors |
|---|---|---|
| GET `/api/episodes?limit=8` | default 8, range 1..50 | `{"active_episode":{"id":"ep-example","turn_count":2,"created_at":"..."},"recent_closed":[{"id":"ep-old","summary":"...","turn_count":4,"created_at":"...","closed_at":"..."}]}`; active can be null |
| GET `/api/turns?episode_id=ep-example&limit=50` | episode defaults to active; limit 1..500 | `{"episode_id":"ep-example","turns":[{"id":1,"episode_id":"ep-example","role":"user","content":"Hello","created_at":"..."}]}`; no active -> null and [] |
| POST `/api/episodes/new` | optional-empty body; `summary` string, null -> `""` | `{"ok":true,"status":"archived","closed_episode_id":"ep-example","turn_count":2}`; no active -> `status:"idle",closed_episode_id:null,turn_count:0` |
| POST `/sleep`, POST `/api/sleep` | optional-empty body; optional `date_str` | `{"status":"consolidated","result":{...},"state":{...}}` |

New episode archives without a model consolidation, retains history, and opens a fresh episode on the next message. It publishes `state_changed` with `reason:"episode_new"` and `archived_episode_id`. Invalid summary gives `400 invalid_summary`; rotation/in-flight drain conflicts give **409** with an error message (drain timeout defaults to 5 seconds); unexpected reset failure gives `500 episode_reset_failed` + detail. Do not present a failed reset as a cleared conversation.

Sleep `date_str` may be absent/null/empty, otherwise it must be a real calendar date exactly `YYYY-MM-DD`; invalid -> `400 invalid_date_str`. Runtime conflicts/no active episode -> `409 {"error":"<message>"}`. Parse failure or an episode that did not close -> `409 {"status":"parse_failed"|"not_closed","result":{...}}`. Other failure -> `500 sleep_failed` + detail. A successful sleep sets pet state/mood to `sleepy` and publishes a state event. `result` fields are `episode_id`,`summary`,`new_facts` (list),`open_loops` (list),`journal_path` (string),`parse_failed` (bool). The response's `state` is the pet snapshot without added episode ID.

### 4.5 Soul, journal, facts, search, reminders

| Method/path | Request/defaults | Success | Specific errors |
|---|---|---|---|
| GET `/api/soul` | none | `{"files":{"SOUL.md":"...","STYLE.md":"...","USER.md":"...","MEMORY.md":"..."}}` | missing files have empty content |
| PUT `/api/soul/<name>` | `{"content":"new text"}`; name exactly one of those four | `{"status":"saved","name":"STYLE.md","backup":"STYLE_v1.md","bytes":8}`; backup can be null | 400 `invalid_soul_file` + `allowed`; `invalid_content` |
| GET `/api/journals` | none | `{"journals":[{"name":"2026-12-08.md","mtime":"...Z","content":"..."}]}`; newest filename/mtime first | empty list if none |
| GET `/api/memory/facts?limit=100` | limit 1..500 | `{"facts":[fact]}` | 400 `invalid_limit` |
| POST `/api/memory/facts` | nonblank `key`,`value`; `confidence` default/null 0.8; optional `source_episode` | `{"status":"saved","fact":fact}` | 400 `invalid_key`,`invalid_value`,`invalid_confidence`,`invalid_source_episode`, or store validation message |
| DELETE `/api/memory/facts/<id>` | positive ASCII decimal ID | `{"status":"deleted","id":1}` | 400 `invalid_fact_id`; 404 `fact_not_found` |
| GET `/api/memory/search?q=donut&limit=20` | limit 1..100; blank q -> [] | `{"query":"donut","results":[result]}` | 400 `invalid_limit` |
| POST `/api/memory/compact` | optional-empty; `{"dry_run":true}` default preview; false applies | `{"status":"preview"|"applied"|"noop","result":{...}}` | 400 `invalid_dry_run`,`compaction_engine_unavailable`; 409 `memory_compact_conflict` + detail; 500 `memory_compact_failed` + detail |
| GET `/api/timemap?limit=100&include_done=true` | limit 1..500; include_done true for `1/true/yes` case-insensitive | `{"schedules":[schedule]}` | 400 `invalid_limit` |
| POST `/api/timemap` | nonblank `trigger_at`,`label`; `payload` object or null | **201** `{"id":1,"trigger_at":"2026-12-09T09:00:00+08:00","label":"water","payload":{},"done":false}` | 400 `invalid_trigger_at`,`invalid_label`,`invalid_payload`, or store validation message |
| DELETE `/api/timemap/<id>` | positive decimal ID | `{"status":"deleted","id":1}` | 400 `invalid_schedule_id`; 404 `schedule_not_found` |

L0 is frozen **per episode**. Saving soul text writes a version backup and replaces the file atomically, but does not mutate an active episode's prefix. Use `/api/episodes/new` or successful `/sleep` to close that episode; the next turn loads edited files. The same rule applies to `MEMORY.md`. Do not silently issue an episode reset while a user is chatting.

Fact shape:

```json
{"id":1,"key":"favorite_snack","value":"donut","confidence":0.8,"source_episode":"ep-example","updated_at":"2026-12-08T00:00:00Z"}
```

Upsert is by key. Confidence accepts finite numeric/coercible values (not bool) and clamps to [0,1]. Missing source_episode uses active episode or `""`; blank explicit source preserves the store's existing source on an update. Facts sort by updated time descending, then ID. Search includes facts and historical turns; standard results include `source` (`fact`/`turn`), `id`,`content`,`episode_id`,`timestamp`,`score`,`match_mode` (`fts5`/`like`), with fact `key`,`value`,`confidence` or turn `role`. Plugins may add heterogeneous fields. The merger deduplicates IDs or trimmed content and reserves a portion for plugin results; do not require every result to be a fact or treat scores as cross-source probabilities.

Compaction result fields: `applied`,`dry_run`,`summary`,`before_chars`,`after_chars`,`backup_path` (string/null),`updated_facts`,`removed_fact_ids`,`preview_memory_md`. Preview invokes the compaction engine but does not apply changes; apply is a new request, not a commit token for a previous preview. A concurrent memory change can cause 409; re-preview before retrying. Applied compaction emits `state_changed` reason `memory_compacted` with sizes and fact counts.

Schedule shape is the POST response shown above. GET sorts unfinished first, then `trigger_at`, ID. Supply an ISO-8601 timestamp with timezone for reliable scheduling; current creation validates nonempty strings but does not strictly validate ISO format. No PATCH or mark-done HTTP route exists. Do not invent one.

### 4.6 Avatar, optional voice, and community shells

#### GET `/api/avatar?state=idle&mood=calm`

Bearer Header is mandatory; query token is unsupported. Missing/blank state or mood uses the current snapshot. Unknown labels normalize to idle/calm instead of a 400. Success is **200 image bytes**, not JSON, with `X-Shinobu-Avatar-Pack`, `X-Shinobu-Avatar-State`, `X-Shinobu-Avatar-Mood`, appropriate Content-Type, and no-store.

Avatar resolver priority: explicit `AvatarResolver(avatar_dir=...)`, `SHINOBU_AVATAR_DIR`, `<home>/avatars/active.json`, built-in SVG. The daemon constructs a resolver without an explicit directory. Packs use `manifest.json` containing `name` and `states` mappings; lookups try `<state>_<mood>`, `<state>`, `idle`, then built-in `builtin_svg`. Paths are relative to a pack and checked for traversal/symlink escape; only `.svg`, `.png`, `.webp`, `.gif` are accepted. Missing/bad/unsafe assets or read failure fall back to SVG. Avatar manifests are different from frontend manifests.

```json
{"name":"custom","states":{"idle":"idle.png","speaking_happy":"speaking_happy.webp","sleepy":"sleepy.svg"}}
```

```text
<home>/avatars/active.json       {"active_pack":"custom"}
<home>/avatars/custom/manifest.json
<home>/avatars/custom/idle.png
```

Import with `shinobu avatar --source ./my_avatars --name custom` (`--json` available). Bare `shinobu avatar` scans its default source; `--force` enables replacement with backup. This changes the avatar pack, not the frontend shell. Browser rendering:

```js
let avatarURL;
async function updateAvatar(img, state, mood, token) {
  const query = new URLSearchParams({state, mood});
  const response = await fetch(`/api/avatar?${query}`, {
    headers: {Authorization: `Bearer ${token}`}
  });
  if (!response.ok) throw new Error(`Avatar HTTP ${response.status}`);
  const next = URL.createObjectURL(await response.blob());
  const previous = avatarURL;
  avatarURL = next;
  img.src = next;
  if (previous) URL.revokeObjectURL(previous);
}
addEventListener("pagehide", () => {
  if (avatarURL) URL.revokeObjectURL(avatarURL);
});
```

Serialize or cancel superseded avatar requests in an animated stage so an old response cannot replace a newer expression.

#### POST `/api/tts`

Request: `{"text":"Hello","mood":"calm","fmt":"ogg_opus"}`. Nonblank text required; mood defaults/null to calm, fmt defaults/null to ogg_opus. Non-string mood/fmt -> `400 invalid_mood`/`invalid_fmt`; missing text -> `400 text_required`. Router accepts `ogg_opus` (aliases opus/ogg), `mp3` (mpeg), `wav` (wave/linear16/pcm); unknown format strings fall back to Ogg Opus. Mood is a voice style hint, not a strict five-value enum.

Success: **200 raw audio**, Content-Type normally `audio/ogg`, `audio/mpeg`, or `audio/wav`, with `X-Shinobu-TTS-Provider`. The router tries an online TTS worker (preferring `role:colab_gpu`), then configured GCP TTS, then configured OpenAI-compatible fallback HTTP gateway. Provider tags are `worker:<id>`, `gcp:<voice>`, `fallback`. Do not assume the actual audio format solely from the requested fmt: a provider's valid response Content-Type can take precedence.

Unavailable -> **503 `{"error":"tts_unavailable"}`**, sometimes with detail. Handle by silently preserving text and allowing normal interaction; never hold the input lock waiting for speech. Other failures: 400 `invalid_tts_request` + detail; 500 `tts_failed` + detail. TTS is on demand; the daemon does not automatically play audio on every token.

Use one playback channel. On a new utterance/cancel, abort pending TTS, stop old audio, and revoke the old ObjectURL. For lip sync, route decoded audio through a Web Audio `AnalyserNode` and map RMS amplitude to mouth openness. Start/resume audio after a user gesture to satisfy browser autoplay rules; return the mouth to rest on end/error/cancel.

`shinobu tts-gateway` runs a separate optional gateway at `127.0.0.1:18791`, exposing `/v1/audio/speech`; it is not a daemon `/v1/audio/speech` route. Install the existing `tts-edge` optional extra for free Edge voice fallback. Set `SHINOBU_TTS_FALLBACK_URL=http://127.0.0.1:18791` **before starting the daemon** to connect `/api/tts` to it. `--set-upstream URL`, `--clear-upstream`, `--show-upstream` configure `<home>/tts/upstream.json` and exit; run the gateway separately afterward. GCP credentials stay on the backend, never in the shell.

#### Community compatibility and bubbles

| Method/path | Contract |
|---|---|
| GET `/api/compat` | `openai_base_url`,`model:"shinobu"`,`api_key`,`events_url`,`bubble_url`,`mcp_config_exists`,`mcp_config_path`,`frontends` are preserved; adds `avatar_url`,`tts_url`,`frontend` selection dictionary |
| GET `/v1/models` | `{"object":"list","data":[{"id":"shinobu","object":"model","created":1796688000,"owned_by":"shinobu-core"}]}` |
| POST `/v1/chat/completions` | `{"model":"shinobu","messages":[{"role":"user","content":"Hello"}],"stream":false}`; default nonstream |
| POST `/api/bubble` | nonblank `text`; optional `mood`,`duration_sec`,`source`,`label`,`schedule_id`,`respect_quiet` |

`/api/compat` includes the actual token as `api_key` and filesystem configuration paths: it is private. `frontends` remains the two descriptors for Project AIRI and Open-LLM-VTuber (`id`,`name`,`provider`,`url`), not the selected shell. Example descriptor IDs are `airi`, `open_llm_vtuber`, provider `OpenAI Compatible`. `frontend` singular describes the native slot.

`/v1/chat/completions` extracts text only from the last exact `role:"user"` message. Content may be a string or a list of strings/text parts with `type:"text"|"input_text"` and `text`. It ignores images, older turns, system/developer prompts, tools, and generation controls. Model is a response label, not a model-switch operation. Use native `/chat` for attachments or `/api/engine/model` to switch a supported engine.

Nonstream success:

```json
{"id":"chatcmpl-example","object":"chat.completion","created":1796688000,"model":"shinobu","choices":[{"index":0,"message":{"role":"assistant","content":"Hello"},"finish_reason":"stop"}],"usage":{"prompt_tokens":0,"completion_tokens":0,"total_tokens":0}}
```

Streaming is OpenAI SSE (`data: <JSON>\n\n`, no `event:`), beginning with assistant role/content empty, followed by content deltas, a final empty delta with `finish_reason:"stop"`, then `data: [DONE]\n\n`. Each chunk has `id`,`object:"chat.completion.chunk"`,`created`,`model`,`choices:[{index:0,delta,finish_reason}]`. This is different from native Event envelopes. A cancellation sends `data: {"cancelled":true}` then `[DONE]`; nonstream cancellation is `200 {"cancelled":true}`. Native `/events` also receives the canonical cancellation. Missing usable user text -> `400 {"error":{"message":"messages must include a non-empty user message","type":"invalid_request_error","code":"messages_required"}}`. Chat failures use code `chat_failed`, type `server_error` (500 before streaming, data error frame afterward). Authentication and body-parser errors retain ordinary daemon error shapes.

`OPTIONS /v1` and `/v1/*` are unauthenticated CORS preflights: allowed Origin -> **204** empty, `Access-Control-Allow-Origin` echoes the origin, `Vary: Origin`, methods `GET, POST, OPTIONS`, headers `Authorization, Content-Type`, max-age `600`. Allowed origins are HTTP `localhost`/`127.0.0.1` with optional port and empty/root path, literal `null`, and nonempty `app://` / `tauri://` desktop origins. No userinfo, query, fragment, or non-root path for HTTP origins; HTTPS and IPv6 origins are not on this allowlist. Disallowed Origin -> **403 `origin_not_allowed`**. Actual `/v1/*` responses carry CORS headers only for allowed origins and still require Bearer; CORS is not authentication. Other OPTIONS paths -> 404.

Bubble example:

```json
{"text":"Time for water","mood":"happy","source":"external","label":"water","respect_quiet":true,"duration_sec":4}
```

`source` defaults to `external`, allowed only `external`/`task`; optional `label`,`schedule_id` are strings, `respect_quiet` must be bool, `duration_sec` finite numeric >0 and not bool. Mood, if supplied, must be a nonblank valid pet mood (case normalized by the state machine). Success is `{"ok":true,"event":<bubble Event>,"state":<snapshot with episode_id>}`. Errors are 400 `text_required`,`invalid_source`,`invalid_label`,`invalid_schedule_id`,`invalid_respect_quiet`,`invalid_mood`,`invalid_duration_sec`, or pet mood validation message. Metadata such as `respect_quiet` is forwarded to consumers; do not assume the POST itself suppresses display or persists a chat turn.

`shinobu compat` (or `--json`) prints OpenAI base URL, model, API key, events, bubble, MCP configuration, and added avatar/TTS URLs. It exits 1 without a healthy daemon. Connect Project AIRI, Open-LLM-VTuber, or SillyTavern with that base URL/key/model. `shinobu pet` starts the optional PySide6 floating companion; it consumes the same HTTP/SSE, avatar, and TTS surfaces. Native external shells do not require PySide6 or any third-party Python dependency.

### 4.7 Engine switching

| Method/path | Request | Success / errors |
|---|---|---|
| GET `/api/engine` | none | fields listed below |
| POST `/api/engine/model` | `{"model":"model-id"}`; empty string resets model to None | `{"ok":true,"engine":"...","model":"model-id","previous_model":"..."}`; 400 `model_switch_unsupported`,`invalid_model` |
| POST `/api/engine/route` | `{"mode":"auto"}` | `{"ok":true,"engine":"...","mode":"auto","previous_mode":"...","online_brain_workers":[]}`; 400 `route_switch_unsupported`,`invalid_route_mode` (+detail for invalid engine value) |
| POST `/api/engine/reasoning` | `{"reasoning_effort":"high"}` or `{"effort":"high"}`; first key wins | `{"ok":true,"engine":"...","reasoning_effort":"high","previous_reasoning_effort":"..."}`; 400 `reasoning_switch_unsupported`,`invalid_reasoning_effort` (may include detail) |

Read capabilities before showing controls. `/api/engine` always includes `engine`,`model`,`supports_model_switch`,`route_mode`,`supports_route_switch`,`reasoning_effort`,`supports_reasoning_switch`,`last_route`,`cloud_fallback_engine`,`online_brain_workers`. Empty unsupported values are `""`; `last_route` can be null. When a classifier exists, additional fields are `reasoning_mode`,`effective_reasoning_effort`,`episode_reasoning_effort`,`classifier` with `enabled`,`backend`,`min_effort`,`max_effort`,`has_api_backend`,`has_agy_backend`,`api_model`,`ema_ms`,`last_classification`.

Route values depend on the selected engine; hybrid supports `auto`,`local`,`cloud`. Reasoning accepts normalized `minimal`,`low`,`medium`,`high`,`max`; aliases `min`/`med` normalize to `minimal`/`medium`; null/empty/`auto`/`default`/`none`/`off` clear the manual setting. Values are stripped/lowercased. Engine-specific setters can reject values. Route/reasoning updates publish state notices with reasons `engine_route_changed`/`engine_reasoning_changed`; model switching returns its JSON directly. Reasoning persists under `<home>/runtime/reasoning_effort.json`. Do not invent frontend-only model changes that never call the backend.

### 4.8 MCP

| Method/path | Input | Result |
|---|---|---|
| GET `/api/mcp` | none | `config_path`,`config_exists`,`config_error`,`mounted_tools` list, `servers` list |
| POST `/api/mcp/probe` | optional-empty body, fields unused | `ok`,`elapsed_ms`,`config_error`,`servers` with probe results; connection failures are recorded in 200 JSON |
| POST `/mcp` | HTTP JSON-RPC 2.0 object | 200 response envelope; notification -> **204** empty |

MCP config uses `<home>/mcp_servers.json`. Config server fields: `name`,`command`,`args`,`disabled`,`timeout_sec`. Probe fields: `name`,`connected`,`disabled`,`tools` (names),`tool_count`,`error`,`elapsed_ms`. Disabled servers do not connect; probe connects/closes its own clients and does not hot-mount tools. A frontend should inspect `config_error` and per-server `error`, not only HTTP success.

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
```

```json
{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05","capabilities":{"tools":{}},"serverInfo":{"name":"shinobu","version":"0.1.0"}}}
```

`/mcp` supports `initialize`,`ping`,`tools/list`,`tools/call`; discover tool schemas with `tools/list`, then call with `params:{"name":"...","arguments":{...}}`. A normal tool result is `result:{"content":[{"type":"text","text":"..."}],"isError":false}`; backend execution errors may instead be `isError:true`. Unknown methods use RPC -32601, invalid request -32600, invalid params/tool -32602. Missing/wrong `jsonrpc` at HTTP entry -> **400** RPC -32600; malformed body uses common HTTP body errors. RPC application errors otherwise travel in **200**, so inspect both layers. No JSON-RPC batch endpoint or legacy GET `/mcp` listing exists.

### 4.9 Workers, approvals, and developer intelligence

| Method/path | Request | Success / errors |
|---|---|---|
| GET `/api/workers?include_expired=true` | include true for `1/true/yes`, default false | `{"workers":[worker],"count":1}` |
| POST `/api/workers/register` | required nonblank `worker_id`,`role`,`base_url`; optional `capabilities:[]`,`token:""`,`ttl_sec:45.0`,`meta:{}` | `{"status":"registered","worker":worker}`; 400 validation labels below |
| POST `/api/workers/heartbeat` | required `worker_id`; optional object `meta` | `{"status":"ok","worker_id":"edge-1","worker":worker}`; 400 `worker_id_required`,`invalid_meta`; 404 `worker_not_found` + worker_id |
| DELETE `/api/workers/<id>` | nonblank ID without slash | `{"status":"unregistered","worker_id":"edge-1"}`; 400 `invalid_worker_id`; 404 `worker_not_found` + worker_id |
| GET `/api/approvals` | none | `{"pending":[request],"count":1}`; request fields in §4.2 |
| POST `/api/approvals/<id>/decide` | `{"approved":true,"actor":"web"}`; actor optional/null -> empty | `{"status":"decided","approval_id":"...","approved":true,"actor":"web"}`; 400 `invalid_approval_id`,`approved_bool_required`,`invalid_actor`; 404 `approval_not_found` + approval_id |
| GET `/api/intel` | none | `{"enabled":false,"target_hour":9,"last_date":null}`; **503 `intel_unavailable`** when sensor absent |
| POST `/api/intel/digest` | optional-empty; `{"full":false,"push":false}`; both strict bool | digest result below; 400 `invalid_full`,`invalid_push`; 503 `intel_unavailable`; 500 `intel_digest_failed` |

Worker example input: `{"worker_id":"edge-1","role":"edge","base_url":"http://127.0.0.1:9001","capabilities":["terminal"],"ttl_sec":45,"meta":{}}`. Capability names are strings. Null capabilities/meta/token use empty defaults. TTL must be finite >0, not bool; numeric strings are accepted. URL must use HTTP/HTTPS with a valid host/port. Registration errors: `worker_id_required`,`role_required`,`base_url_required`,`invalid_capabilities`,`invalid_token`,`invalid_ttl_sec`,`invalid_meta`,`invalid_worker` (last includes detail).

Worker response fields are `worker_id`,`role`,`base_url`,`capabilities`,`has_token`,`ttl_sec`,`last_seen`,`age_sec`,`online`,`expired`,`meta`. Token is not returned. Times are epoch seconds. Workers expire by heartbeat TTL; HTTP 200 registration is not evidence of perpetual availability. Only explicitly approved decisions should be submitted; do not auto-approve on a stage animation event. Approval IDs must be nonblank and contain no slash.

Digest result: `{"ok":true,"has_updates":false,"is_baseline":true,"date":"2026-12-08","text":"...","sections":{"docs":[],"releases":[],"official_forum":[],"community":[]},"errors":{}}`. `full:true` ignores the watermark and does not mark seen; false marks successful sources seen. `push:true` emits a bubble with `source:"briefing",label:"dev_intel_manual"` when text exists. Daily collection is disabled by default (`SHINOBU_INTEL_ENABLED=1` enables it; `SHINOBU_INTEL_HOUR` default 9). Manual digest can run with daily collection disabled; GET snapshot does not collect.

### 4.10 Optional aggregate routes

`GET /api/suite/pulse` is an example optional downstream route, **not a core endpoint**. After authenticated capability probing, a 404 must hide the optional aggregate view and continue in standalone core mode. Do not block chat, show an endless error overlay, or repeatedly poll a missing route. A 401 means credentials must be refreshed, not that the extension is absent. Apply the same rule to other optional host APIs.

## 5. End-to-end frontend construction and modification

### 5.1 Mode A: replace the complete shell

Create this directory; no npm build or Python frontend package is needed:

```text
my-frontend/
  manifest.json
  index.html
  app.js
```

`manifest.json` is the active template from §2.1. `index.html`:

```html
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>My Shinobu</title>
<style>
  :root { --bg: #171523; --fg: #f8efff; --accent: #ffb8ce; }
  body { background: var(--bg); color: var(--fg); max-width: 48rem; margin: 2rem auto; padding: 1rem; }
  button { background: var(--accent); } pre { white-space: pre-wrap; }
</style>
<h1>My Shinobu</h1>
<label>Token <input id="token" type="password" autocomplete="off"></label>
<button id="connect">Connect</button>
<p id="status" role="status">Disconnected</p>
<p id="stage">idle / calm</p>
<p id="bubble" aria-live="polite"></p>
<pre id="log" aria-live="polite"></pre>
<form id="chat">
  <label>Message <input id="text" required autocomplete="off"></label>
  <button id="send" disabled>Send</button>
  <button id="stop" type="button" disabled>Stop</button>
</form>
<a href="/ui">Built-in emergency console</a>
<script type="module" src="/app.js"></script>
</html>
```

`app.js` (complete reference; text comes only from the chat response, while `/events` supplies stage/bubble updates and cancellation):

```js
const $ = id => document.getElementById(id);
const fragment = new URLSearchParams(location.hash.slice(1));
if (fragment.has("token")) {
  const value = fragment.get("token");
  if (value) sessionStorage.setItem("shinobu_token", value);
  fragment.delete("token");
  const rest = fragment.toString();
  history.replaceState(null, "", location.pathname + location.search + (rest ? `#${rest}` : ""));
}
let token = sessionStorage.getItem("shinobu_token") || "";
let authenticated = false, current = null, busController = null;
let state = "idle", mood = "calm";
const cancelledKeys = new Set();
function controls() {
  $("send").disabled = !authenticated || current !== null;
  $("stop").disabled = current === null;
  $("stage").textContent = `${state} / ${mood}`;
}
function timestampMs(value) {
  if (typeof value === "number") return Number.isFinite(value) ? value * 1000 : null;
  if (typeof value !== "string" || !value.trim()) return null;
  const numeric = Number(value);
  if (Number.isFinite(numeric)) return numeric * 1000;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}
async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options, headers: {...options.headers, Authorization: `Bearer ${token}`}
  });
  if (response.status === 401) {
    authenticated = false;
    busController?.abort();
    controls();
    $("status").textContent = "401: reopen with shinobu ui or enter a fresh token.";
  }
  if (!response.ok) throw new Error(`HTTP ${response.status} on ${path}`);
  return response;
}
async function jsonRequest(path, body) {
  return request(path, {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)});
}
async function readSSE(response, receive) {
  const reader = response.body.getReader(), decoder = new TextDecoder();
  let buffer = "", eventName = "", data = [];
  function emit() {
    if (data.length) {
      const event = JSON.parse(data.join("\n"));
      event.kind ||= eventName;
      event.ts_ms = timestampMs(event.ts);
      receive(event);
    }
    eventName = ""; data = [];
  }
  function line(value) {
    if (value === "") { emit(); return; }
    if (value.startsWith(":")) return;
    const colon = value.indexOf(":"), name = colon < 0 ? value : value.slice(0, colon);
    let text = colon < 0 ? "" : value.slice(colon + 1);
    if (text.startsWith(" ")) text = text.slice(1);
    if (name === "event") eventName = text;
    if (name === "data") data.push(text);
  }
  function drain(final) {
    let match;
    const separator = final ? /\r\n|\r|\n/ : /\r\n|\n|\r(?=.)/;
    while ((match = separator.exec(buffer))) {
      line(buffer.slice(0, match.index));
      buffer = buffer.slice(match.index + match[0].length);
    }
    if (final) { if (buffer) line(buffer); buffer = ""; emit(); }
  }
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true});
      drain(false);
    }
    buffer += decoder.decode(); drain(true);
  } finally {
    try { await reader.cancel(); } finally { reader.releaseLock(); }
  }
}
function finish(turn, label, abort = false) {
  if (!turn || turn.finished) return;
  turn.finished = true; // Keep the already rendered partial answer.
  if (current === turn) {
    current = null; state = "idle";
    $("status").textContent = label; controls();
  }
  if (abort) turn.controller.abort();
}
function receive(event, turn = null) {
  const p = event.payload || {};
  if (event.kind === "state_changed") state = p.state ?? p.to ?? p.to_state ?? p.new_state ?? state;
  if (p.mood) {
    const aliases = {warm:"happy", playful:"smug", curious:"calm", concerned:"calm", neutral:"calm"};
    const next = aliases[p.mood] || p.mood;
    if (["calm","happy","smug","sleepy","annoyed"].includes(next)) mood = next;
  }
  if (event.kind === "bubble") $("bubble").textContent = p.text || "";
  if (turn && !turn.finished) {
    turn.episode ||= event.episode_id;
    if (event.kind === "token_delta") turn.node.textContent += p.delta || p.text || "";
    if (event.kind === "done") {
      if (typeof p.text === "string") turn.node.textContent = p.text;
      finish(turn, "Done");
    }
    if (event.kind === "error") finish(turn, p.error || "Chat failed");
  }
  if (event.kind === "cancelled") {
    const key = JSON.stringify([event.episode_id, event.ts, event.payload]);
    if (!cancelledKeys.has(key)) {
      cancelledKeys.add(key);
      if (cancelledKeys.size > 128) cancelledKeys.delete(cancelledKeys.values().next().value);
      const target = turn || current;
      if (target && (!target.episode || !event.episode_id || target.episode === event.episode_id))
        finish(target, "Cancelled; partial answer kept", true);
    }
  }
  controls();
}
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function eventLoop(controller) {
  let backoff = 1000;
  while (!controller.signal.aborted && authenticated) {
    try {
      // This authenticated GET also prevents an invalid-token reconnect storm.
      const health = await request("/health", {signal: controller.signal});
      await health.json();
      const snapshot = await (await request("/state", {signal: controller.signal})).json();
      state = snapshot.state; mood = snapshot.mood; controls();
      const response = await request("/events", {signal: controller.signal});
      await readSSE(response, event => { backoff = 1000; receive(event); });
      if (!controller.signal.aborted) $("status").textContent = "Event stream disconnected; reconnecting.";
    } catch (error) {
      if (controller.signal.aborted || !authenticated) return;
      $("status").textContent = `Event connection: ${error.message}; retrying.`;
    }
    if (controller.signal.aborted || !authenticated) return;
    await delay(backoff);
    backoff = Math.min(backoff * 2, 30000);
  }
}
$("connect").onclick = () => {
  const entered = $("token").value.trim();
  if (entered) { token = entered; sessionStorage.setItem("shinobu_token", token); }
  $("token").value = "";
  if (!token) { $("status").textContent = "Open with shinobu ui or enter a token."; return; }
  busController?.abort();
  busController = new AbortController(); authenticated = true;
  controls(); void eventLoop(busController);
};
$("chat").onsubmit = async event => {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text || current || !authenticated) return;
  const node = document.createElement("div");
  const heading = document.createElement("div"); heading.textContent = `You: ${text}`;
  $("log").append(heading, node);
  const turn = {node, controller: new AbortController(), finished: false, episode: ""};
  current = turn; state = "thinking"; controls(); $("text").value = "";
  try {
    const response = await request("/chat", {method: "POST", signal: turn.controller.signal,
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({text, stream:true, allow_parallel:false})});
    await readSSE(response, value => receive(value, turn));
    if (!turn.finished) finish(turn, "Response interrupted; partial answer kept");
  } catch (error) {
    if (!turn.finished) finish(turn, `Chat: ${error.message}`);
  }
};
$("stop").onclick = async () => {
  try { await (await jsonRequest("/api/chat/cancel", {})).json(); }
  catch (error) { $("status").textContent = `Cancel: ${error.message}`; }
};
addEventListener("pagehide", () => { busController?.abort(); current?.controller.abort(); });
if (token) $("connect").click();
```

Start using `shinobu serve --frontend-dir /path/to/my-frontend`, then run `shinobu ui` in another terminal. Or use `shinobu ui --start --frontend-dir /path/to/my-frontend`. Keep the foreground daemon terminal running. On 401 reopen through `shinobu ui` or enter the current token and click Connect. The reference handles one active local input; a full chat client should also load `/api/turns` on startup/reconnect and expose explicit user-controlled history/soul management as needed.

### 5.2 Mode B: skins, layouts, and wallpaper

Change local CSS custom properties such as `--bg`, `--fg`, `--accent`; layout changes should leave authenticated API calls and terminal handling intact. Bundle a small wallpaper under the static directory and use `<video src="/media/wallpaper.mp4" muted loop playsinline autoplay>`; native Range/206 supports seeking without loading the entire file in server memory. Provide a static/poster and reduced-motion option; browser autoplay policies still apply.

For large user-selected video wallpapers, prefer **browser IndexedDB + ObjectURL**: save the selected File/Blob in IndexedDB, restore it on load, call `URL.createObjectURL(blob)`, assign the video source, and revoke the previous URL on replacement/unmount. Do not store large base64 strings in localStorage, put wallpaper in assistant attachments, or copy user media onto the daemon disk. User-selected local media stays a presentation setting; no memory/L0 changes are needed.

### 5.3 Mode C: Live2D, VRM, or differential 2D stage

Bundle the chosen browser model runtime and assets locally, with their own licenses. `state_changed` selects idle/thinking/speaking/donut/sleepy motion; `mood_changed` selects the five canonical expressions with LT-5 aliases; `token_delta` can drive a lightweight speaking animation; `bubble` creates a proactive speech balloon without a fake assistant turn. Fetch `/api/avatar` with Bearer and Blob/ObjectURL to overlay differential sprites. Fetch `/api/tts` once per utterance (or bounded sentence), route audio amplitude into mouth movement, and keep one playback channel. Text-only chat must remain usable when models or TTS fail.

`cancelled` must stop that turn's mouth/audio, retain its partial transcript, unlock input, and settle the stage; reconcile other in-flight work with `/state`. Dispose WebGL resources, audio nodes, fetch readers, and ObjectURLs on teardown. A companion stage may hide all maintenance controls and link `/ui` for administration.

## 6. AI delivery acceptance checklist

1. Selection tests prove argument > environment > explicit manifest directory > home manifest > built-in; invalid manifests/index files fall back safely.
2. `/ui` always returns built-in HTML; `/api/*`, `/v1/*` and all reserved exact routes cannot be shadowed.
3. Traversal, double encoding, `//`, backslash, colon, NUL, missing files, and resolved escapes produce 403; no file outside the frontend root is served.
4. `.js/.mjs`, CSS, SVG, WASM and VRM have explicit correct MIME; local modules load without CDN access.
5. Static GET/HEAD, 206 slices, and 416 Content-Range pass; API HEAD is 405; large files are chunked.
6. Fragment token is moved to sessionStorage and removed immediately while other hash parameters survive; Bearer authenticates every API; no token in localStorage/logs/ordinary query URLs.
7. The SSE parser survives fragmented UTF-8, LF/CRLF/CR, comments, EOF, unknown kinds, and LT-1 numeric/ISO timestamps; 401 stops reconnect until refreshed credentials.
8. A chat appends each delta once and handles done/error/EOF; cancellation arriving on either stream retains partial text, unlocks, and ignores the second copy.
9. Avatar uses authenticated Blob URLs with revocation; TTS 503 keeps text usable; audio cancellation/replacement never overlaps playback.
10. An authenticated 404 on an optional aggregate route hides that feature; standalone plugin-disabled core still works. Run the repository's required frontend/daemon/console/gate and bare-core regression commands and report real exit codes.
