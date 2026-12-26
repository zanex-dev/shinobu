<p align="center">
  <img src="assets/banner.svg" alt="Shinobu · Personal AI assistant" width="100%" />
</p>

<h1 align="center">Shinobu</h1>

<p align="center">
  <strong>English</strong> · <a href="README_ZH.md">简体中文</a> · <a href="https://github.com/zanex-dev/shinobu/blob/465b9c3288f4a90343f90e1036e4f205c6986236/README.md"><strong>📖 Original README</strong></a> · <a href="#try">Try it offline</a> · <a href="#models">Connect a model</a> · <a href="FRONTEND_GUIDE.md">Change the interface</a> · <a href="CHANGELOG.md">Changelog</a>
</p>

You put the kettle on, make a cup of tea and answer a few messages. By the time you remember your tea, it’s cold. Next time, try setting a five-minute reminder in **Shinobu**.

Shinobu is a personal AI assistant that runs on your computer. You can chat, jot down notes and set reminders in your browser. If you add a desktop pet or a Telegram bot later, you can pick up where you left off.

The demo below works without an account or an API key. When you’re ready for a conversation, connect a model of your choice. Your chats, memories and reminders live on the computer running Shinobu. If you choose an online model, the provider receives the conversation context you send it.

<p align="center">
  <a href="https://github.com/zanex-dev/shinobu/actions/workflows/ci.yml"><img src="https://github.com/zanex-dev/shinobu/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/version-v1.6.0-be123c" alt="Version v1.6.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-e11d48.svg" alt="License: PolyForm Noncommercial 1.0.0" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.15%2B%20(0%20deps)-3776AB.svg" alt="Python 3.15+ (0 deps)" /></a>
</p>

<a id="try"></a>

## A little reminder about your tea

Use **Python 3.15 or later**. [Download the source ZIP](https://github.com/zanex-dev/shinobu/archive/refs/heads/main.zip), extract it and open a terminal in the folder containing `pyproject.toml`. If you use Git, run `git clone https://github.com/zanex-dev/shinobu.git` and enter the `shinobu` folder.

```bash
python -B -m shinobu_core --home .shinobu_local ui --start --engine mock --port 0
```

1. **Companion Studio** opens in your browser. Its controls are in Chinese. Send `hello` in the first tab, **对聊与气泡**. The demo engine echoes `[mock] hello` so you can check that the page is connected.
2. Select **定时与状态** (Schedule and status), click **+5m**, type `Your tea is ready` in the **提醒标签** field, then click **添加日程** (Add). Look for your reminder in the list below. You can refresh the page to check that it was saved.
3. Keep the service running while you wait for the reminder. When you're done, press **Ctrl+C** in the terminal that started it. Your records stay in `.shinobu_local` for the next run.

`--port 0` picks a free local port. If the page doesn't open, copy the full address printed after `Shinobu Web Console` into your browser. Keep that URL private. It includes an access token.

<details>
<summary>Try a single message in the terminal</summary>

```bash
python -B -m shinobu_core --home .shinobu_local chat --engine mock --once "hello"
```

The command prints `[mock] hello` and exits. The first message creates the local database at `.shinobu_local/memory/shinobu.db`.

</details>

<a id="models"></a>

## Connect your model

Stop the demo with **Ctrl+C** if it's still running. `ui --start` reuses a service already running in the same data directory, so restart it when changing engines. Run the commands below from the source folder.

| If you have | What to prepare | Open the web console |
| --- | --- | --- |
| Antigravity CLI | Check that `agy` is installed, signed in and can answer a message | `python -m shinobu_core ui --start --engine agy_cli` |
| A local or hosted OpenAI-compatible service | Set `SHINOBU_BASE_URL` (usually ending in `/v1`) and `SHINOBU_MODEL` in your terminal. Set `SHINOBU_API_KEY` if the service requires it. | `python -m shinobu_core ui --start --engine openai_compat` |
| Antigravity Python SDK | Run `python -m pip install -e ".[agy-sdk]"` and configure credentials or a local model for your chosen mode | `python -m shinobu_core ui --start --engine agy_sdk` |

These commands use `~/.shinobu` by default. Set `SHINOBU_HOME` to choose another directory, or add `--home .shinobu_local` before `ui` to keep the demo records. If the default port `18790` is busy, append `--port 0`. Run `python -m shinobu_core doctor` to check the engine configuration.

## Add another way to use Shinobu

Run `python -m pip install -e .` in your current Python environment to get the shorter `shinobu` command in place of `python -m shinobu_core`. All the options below are independent.

| Goal | Where to start |
| --- | --- |
| Chat with a desktop pet | Install PySide6 with `python -m pip install -e ".[desktop]"` and run `shinobu pet`. Import a set of expressions with `shinobu avatar --source ./my_avatars --name custom`. |
| Use another interface | Follow the [frontend guide](FRONTEND_GUIDE.md). `shinobu compat` prints the URL, model name and access token for a third-party client. Keep the token private. The built-in console stays available at `/ui`. |
| Hear replies aloud | Configure a speech service. Options include `python -m pip install -e ".[tts-edge]"` with `shinobu tts-gateway`, the [Project AIRI setup](deploy/airi_tts_guide.md) and the [Colab example](notebooks/README.md). An online speech service receives the text it reads. |
| Receive reminders on your phone | Configure a Telegram bot and allowed chat ID, start the Shinobu service and run `shinobu telegram`. Try `/remind 5m Enjoy your tea`. |
| Connect a coding assistant | `shinobu mcp --presets` lists available tools. `shinobu mcp-serve` lets MCP clients use a running Shinobu service. For separate memory, conditional reminders and software controls in one setup, see [Mystes](https://github.com/zanex-dev/mystes). |

## Data, permissions and hosting

- **On your computer** the service listens on `127.0.0.1`. The core uses only the Python standard library. Models, speech services, Telegram and external tools have their own permissions and network requirements. You can run `shinobu serve` separately and connect with `shinobu ui` in another terminal.
- **On Telegram** the bot accepts private messages from the configured user and rejects group messages and forwards. Use `/media on` or `/media off` to control direct attachments within the size limit.
- **For access while your computer is off**, run the service on an always-on machine over a private network. With `shinobu serve --engine hybrid`, the service can use a connected local node or fall back to a configured cloud model. The [deployment guide](deploy/gcp_setup.md) covers Tailscale, Telegram and database backups.
- **For remote commands**, `shinobu node` limits working directories with `--allowed-root` and applies approval rules by command category. These checks apply to the node's terminal. Each model engine manages its own built-in tools separately.

<details>
<summary>Developer guides, plugins and runtime details</summary>

[Core protocol](PROTOCOL.md) · [Frontend protocol](FRONTEND_PROTOCOL.md) · [Source map](AGENTS.md) · [Asynchronous workflows](docs/ASYNC_WORKFLOW_PATTERNS.md) · [Optional examples](extras/)

`shinobu-core` keeps the system prompt prefix (L0) stable within each conversation and appends dynamic memory and tool results at the end. An adaptive classifier can adjust reasoning effort. By default, the service archives an idle conversation after 30 minutes. Set `SHINOBU_EPISODE_IDLE_ARCHIVE_SEC` to adjust the interval or run `shinobu sleep` to consolidate memories and archive manually.

Register custom personas, sensors and hooks in a separate Python package using the entry point below. Set `SHINOBU_DISABLE_PLUGINS=1` to turn off external plugin discovery. The examples under `extras/` are inactive by default.

```toml
[project.entry-points."shinobu.plugins"]
my_extension = "my_pkg.plugin:create_plugin"
```

</details>

<details>
<summary>CLI, Telegram and API reference</summary>

### CLI Commands (`shinobu`)

| Command | Mode | Description |
|---|---|---|
| `shinobu init` | Setup | Initialize soul templates and the local SQLite memory store. |
| `shinobu chat` | Local CLI | Chat directly with Shinobu in single-turn or interactive terminal mode. |
| `shinobu sleep` | Consolidation | Distill, consolidate, and cleanly close the active conversation episode. |
| `shinobu serve` | Local / Cloud | Start the `127.0.0.1` loopback HTTP/SSE/MCP daemon (supports `--engine hybrid`, etc.). |
| `shinobu ui` | Local | Open the zero-dependency Web Memory Console hosted by the running daemon. |
| `shinobu serve --frontend-dir <directory>` | Local / Cloud | Serve an external frontend; priority: argument > `SHINOBU_FRONTEND_DIR` > `<home>/frontend/manifest.json` > built-in. |
| `shinobu ui --start --frontend-dir <directory>` | Local | Start with an external shell if no daemon runs; an existing daemon is reused. `/ui` remains built-in. |
| `shinobu pet` | Local (Optional) | Launch the transparent floating desktop pet & chat drawer (requires `.[desktop]`). |
| `shinobu avatar` | Local (Optional) | Validate and import a custom multi-expression PNG/WebP avatar pack (`--source`, `--name`, `--force`). |
| `shinobu tts-gateway` | Voice (Optional) | Start the local OpenAI-compatible `/v1/audio/speech` TTS gateway (Colab GPU upstream + `.[tts-edge]` fallback). |
| `shinobu compat` | External UIs | Print local OpenAI `/v1` compatible endpoint and event stream details (model ID: `shinobu`). |
| `shinobu mcp` | MCP Client | List, check or install MCP tool presets. |
| `shinobu mcp-serve` | MCP Server | Expose Shinobu as an outbound stdio MCP server for external AI clients and IDEs. |
| `shinobu node` | Local node | Register this PC over Tailscale/private network (`--cloud-url`, `--bind-host`, `--allowed-root`). |
| `shinobu telegram` | Cloud / Local | Connect a Telegram bot to the configured private chat. |
| `shinobu status` / `doctor` | Diagnostics | Inspect home/plugins/daemon state or run driver, isolation, and redacted credential health checks. |

### Telegram Built-in Commands

| Command | Description |
|---|---|
| `/session` / `/sessions` / `/archive` | Open the conversation management and archive panel. |
| `/new` | Start a new conversation immediately (quickly archives the current one). |
| `/sleep` | Consolidate memories and archive the current conversation. |
| `/brain [cloud\|hybrid\|local]` / `/mode` | Inspect or switch the reasoning engine (`cloud`, `hybrid`, or `local`). |
| `/think [default\|off\|low\|medium\|high]` / `/effort` | Inspect or adjust thinking effort (`default` restores automatic adaptive ratchet, or lock `off`, `low`, `medium`, or `high`). |
| `/status` | Inspect runtime health, active engine, and pending approval count. |
| `/nodes` | List currently online local PC / Colab GPU edge nodes. |
| `/voice [on\|off]` | Check or toggle on-demand voice note replies. |
| `/media [on\|off]` | Check or toggle owner-direct Telegram media intake (photos, voice/audio, documents, and video; groups, non-allowlisted users, and forwards stay blocked). |
| `/remind` / `/reminders` | List pending reminders from the SQLite `timemap` schedule table. |
| `/remind <10m\|2h\|HH:MM\|ISO> <text>` | Schedule a new reminder (relative duration, local `HH:MM`, or ISO-8601). |
| `/help` / `/commands` | Show the grouped command quick reference, aliases, usage examples, and current voice toggle state. |

### Core HTTP / MCP & Agent Tool Contracts

| Interface | Purpose |
|---|---|
| `GET /v1/models` & `POST /v1/chat/completions` | OpenAI `/v1` compatible chat endpoint with strict loopback-origin CORS policy (default model `shinobu`). |
| `POST /api/tts` | Synthesize speech (`{"text", "mood", "fmt": "ogg_opus"\|"mp3"\|"wav"}`); returns audio or `503 {"error": "tts_unavailable"}`. |
| `GET` / `POST /api/timemap` | Query and create scheduled reminders stored in SQLite `timemap`. |
| `POST /mcp` | Remote Model Context Protocol (MCP) JSON-RPC endpoint (requires a bearer token). |
| `build_memory_tools` (5 tools) | Memory read/write plus tail-appended `schedule_reminder` and `list_reminders` (zero L0 prefix mutation). |

</details>

## ⚠️ Disclaimer & License

- This project is a Noncommercial Source-Available technical framework for personal AI runtime orchestration and local/cloud automation. Users are solely responsible for configuring their own API credentials, cloud budgets, firewall rules, and compliance with third-party platform terms of service.
- Never commit real API keys, bearer tokens, private Tailscale hostnames, or personal data into public forks.
- Except for MIT-exempt materials and third-party materials with their own notices, all other repository files use the [PolyForm Noncommercial License 1.0.0](LICENSE) (`PolyForm-Noncommercial-1.0.0`, Noncommercial Source-Available). Noncommercial use is permitted under its terms; uses outside its Permitted Purpose require prior written authorization from zanex-dev.
- Public protocol specifications (`*PROTOCOL*.md`) and the inline minimal frontend `manifest.json` template (`{"active": true}`) in `FRONTEND_PROTOCOL*.md` / `FRONTEND_GUIDE*.md` are licensed under [MIT](https://spdx.org/licenses/MIT.html); retain the copyright and permission notice when copying or redistributing the specification, templates, or substantial portions thereof. Copyright (c) 2026 zanex-dev.

- `Required Notice: Copyright (c) 2026 zanex-dev (https://github.com/zanex-dev) | Source: https://github.com/zanex-dev/shinobu. Licensed under PolyForm Noncommercial License 1.0.0. For PolyForm Noncommercial License 1.0.0 materials only, uses outside its Permitted Purpose require prior written authorization from zanex-dev. MIT materials in Dual-License Scope are excluded.`
- **Contributions**: Issues and discussions are welcome; without a prior written contributor license agreement granting `zanex-dev` commercial dual-licensing rights, external code pull requests are not merged and external copyrightable patches or contributions submitted via Issues, Discussions, or other channels are not incorporated (factual feedback may be independently re-implemented).
