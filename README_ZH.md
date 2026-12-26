<p align="center">
  <img src="assets/banner.svg" alt="Shinobu · 个人 AI 助手" width="100%" />
</p>

<h1 align="center">Shinobu（忍野忍）</h1>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong> · <a href="https://github.com/zanex-dev/shinobu/blob/465b9c3288f4a90343f90e1036e4f205c6986236/README_ZH.md"><strong>📖 阅读原文</strong></a> · <a href="#try">离线试用</a> · <a href="#models">接入模型</a> · <a href="FRONTEND_GUIDE_ZH.md">更换界面</a> · <a href="CHANGELOG_ZH.md">更新日志</a>
</p>

刚泡了杯茶，回了几条消息，再想起来，茶已经凉了。下次泡茶的时候，可以在 **Shinobu** 里给自己留个五分钟后的提醒。

Shinobu 是一个住在你电脑上的 AI 助手，能陪你聊天，也能帮你记事。你可以先在浏览器里试试。以后接上桌宠或 Telegram，之前记下的事也能在那边看到。

下面的小例子不用注册，也不用填密钥。想聊点别的，再给它接一个自己喜欢的模型就好。聊天、记忆和日程都存在运行 Shinobu 的电脑上。如果选了在线模型，相关的对话内容会发给模型服务商。

<p align="center">
  <a href="https://github.com/zanex-dev/shinobu/actions/workflows/ci.yml"><img src="https://github.com/zanex-dev/shinobu/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/version-v1.6.0-be123c" alt="Version v1.6.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-e11d48.svg" alt="License: PolyForm Noncommercial 1.0.0" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.15%2B%20(0%20deps)-3776AB.svg" alt="Python 3.15+ (0 deps)" /></a>
</p>

<a id="try"></a>

## 给自己留个喝茶的提醒

准备 **Python 3.15 或更新版本**。[下载源码 ZIP](https://github.com/zanex-dev/shinobu/archive/refs/heads/main.zip)，解压后在包含 `pyproject.toml` 的文件夹打开终端，运行下面这条命令。也可以用 `git clone https://github.com/zanex-dev/shinobu.git` 下载后进入 `shinobu` 目录。

```bash
python -B -m shinobu_core --home .shinobu_local ui --start --engine mock --port 0
```

1. 浏览器会打开 **Companion Studio**。在「对聊与气泡」里发送 `你好`，看到 `[mock] 你好` 就说明界面和服务已连通。演示引擎只会复述输入。
2. 打开「定时与状态」，点击 **+5m**，在「提醒标签」里填入 `茶泡好了，趁热喝吧`，点击「添加日程」。在「当前日程队列」里就能看到它了。刷新一下页面，它也还在。
3. 等待提醒时请保持服务运行。试完在启动它的终端按 **Ctrl+C**。记录保留在 `.shinobu_local` 中，用同一目录再启动就能接着用。

`--port 0` 会自动选择可用的本机端口。浏览器没打开时，复制终端里 `Shinobu Web Console` 后的完整地址到浏览器。地址中带有访问令牌，请勿分享或截图公开。

<details>
<summary>只想在终端里试一句</summary>

```bash
python -B -m shinobu_core --home .shinobu_local chat --engine mock --once "你好"
```

终端应打印 `[mock] 你好` 并退出。第一条消息会创建本地数据库 `.shinobu_local/memory/shinobu.db`。

</details>

<a id="models"></a>

## 接入自己的模型

如果演示服务还在运行，先按 **Ctrl+C** 停掉它。`ui --start` 会复用同一数据目录下已有的服务，切换模型时需重新启动。以下命令都在源码目录执行。

| 已经有什么 | 准备工作 | 启动网页 |
| --- | --- | --- |
| Antigravity 命令行 | 先确认本机 `agy` 已安装、登录并能正常对话 | `python -m shinobu_core ui --start --engine agy_cli` |
| 本地或云端的 OpenAI 兼容服务 | 在当前终端设置 `SHINOBU_BASE_URL`（通常以 `/v1` 结尾）和 `SHINOBU_MODEL`，服务需要密钥时再设置 `SHINOBU_API_KEY` | `python -m shinobu_core ui --start --engine openai_compat` |
| Antigravity Python SDK | 用 `python -m pip install -e ".[agy-sdk]"` 安装，按所选模式配置凭据或本地模型 | `python -m shinobu_core ui --start --engine agy_sdk` |

这些命令默认使用 `~/.shinobu`，也可用 `SHINOBU_HOME` 指定数据目录。要沿用演示记录，请在 `ui` 前加 `--home .shinobu_local`。默认端口 `18790` 被占用时，在命令末尾加 `--port 0`。可用 `python -m shinobu_core doctor` 检查引擎配置。

## 从网页扩展到其他入口

在当前 Python 环境里运行 `python -m pip install -e .` 后，可以用简写命令 `shinobu` 代替 `python -m shinobu_core`。桌宠、语音和手机端都可单独选装。

| 想做什么 | 从这里开始 |
| --- | --- |
| 在桌面上聊天 | 运行 `python -m pip install -e ".[desktop]"` 安装 PySide6，再运行 `shinobu pet`。用 `shinobu avatar --source ./my_avatars --name custom` 导入多表情立绘。 |
| 给助手换个界面 | 看[更换界面指南](FRONTEND_GUIDE_ZH.md)。`shinobu compat` 会显示第三方客户端所需的地址、模型名和令牌，令牌请保密。内置控制台始终可从 `/ui` 打开。 |
| 让助手朗读回答 | 先配置语音服务。可选 `python -m pip install -e ".[tts-edge]"` 和 `shinobu tts-gateway`，也可参考 [Project AIRI 接入](deploy/airi_tts_guide.md) 和 [Colab 语音示例](notebooks/README.md)。在线合成会发送待朗读的文字。 |
| 在手机上收到提醒 | 配置 Telegram Bot、允许的聊天 ID 和运行中的 Shinobu 服务，再启动 `shinobu telegram`。例如发送 `/remind 5m 记得喝茶`。 |
| 给编程助手接入记忆和工具 | `shinobu mcp --presets` 列出可选工具。`shinobu mcp-serve` 让支持 MCP 的客户端调用运行中的 Shinobu。想把独立记忆、条件提醒和软件操作一起接进来，可看 [Mystes](https://github.com/zanex-dev/mystes/blob/main/README_ZH.md)。 |

## 数据、权限和部署

- **本机运行**　服务监听 `127.0.0.1`。核心只依赖 Python 标准库，模型、语音、Telegram 和外部工具各有自己的访问范围与联网要求。运行 `shinobu serve` 可单独启动服务，再从另一个终端用 `shinobu ui` 连接。
- **手机访问**　Telegram 只接受指定用户的私聊，拒绝群组和转发消息。用 `/media on` 或 `/media off` 控制是否接收本人直接发送、且符合大小限制的附件。
- **电脑关机后仍要接收消息**　可把服务部署到常开的主机，用私有网络连接。在混合模式下，`shinobu serve --engine hybrid` 可调用在线的本机节点，也可回退到已配置的云端模型。[部署指南](deploy/gcp_setup.md) 介绍了 Tailscale、Telegram 和数据库备份。
- **远程执行**　`shinobu node` 用 `--allowed-root` 指定工作目录，按命令级别执行审批。节点命令的审批与沙箱只约束这条执行路径。模型自带工具的权限由各自的引擎管理。

<details>
<summary>开发者文档、插件和运行机制</summary>

[核心协议](PROTOCOL_ZH.md) · [前端协议](FRONTEND_PROTOCOL_ZH.md) · [源码导览](AGENTS.md) · [异步工作流](docs/ASYNC_WORKFLOW_PATTERNS.md) · [独立示例](extras/)

`shinobu-core` 在一段对话中保持系统提示词前缀（L0）稳定，把动态记忆和工具结果追加在末尾。自适应分类器可以调整推理强度。默认空闲 30 分钟后会归档当前对话，间隔由 `SHINOBU_EPISODE_IDLE_ARCHIVE_SEC` 控制。`shinobu sleep` 可主动整理记忆并归档。

自定义人设、传感器和钩子可放在单独的 Python 包里，通过以下入口注册。设置 `SHINOBU_DISABLE_PLUGINS=1` 可关闭外部插件发现。`extras/` 中的示例默认不注册。

```toml
[project.entry-points."shinobu.plugins"]
my_extension = "my_pkg.plugin:create_plugin"
```

</details>

<details>
<summary>命令、Telegram 指令和接口速查</summary>

### CLI 子命令（`shinobu`）

| 命令 | 场景 | 说明 |
|---|---|---|
| `shinobu init` | 初始化 | 初始化灵魂模板与本地 SQLite 记忆库。 |
| `shinobu chat` | 本地终端 | 在终端直接与 Shinobu 单轮或交互式对话。 |
| `shinobu sleep` | 记忆蒸馏 | 对当前活跃剧集执行睡眠记忆提炼、合并归档并平滑收口。 |
| `shinobu serve` | 本地 / 云端 | 启动 `127.0.0.1` 回环 HTTP/SSE/MCP 守护进程（支持 `--engine hybrid` 等）。 |
| `shinobu ui` | 本地 | 打开由守护进程托管的零依赖内置 Web 记忆本页面。 |
| `shinobu serve --frontend-dir <目录>` | 本地 / 云端 | 托管外置前端；优先级：参数 > `SHINOBU_FRONTEND_DIR` > `<home>/frontend/manifest.json` > 内置。 |
| `shinobu ui --start --frontend-dir <目录>` | 本地 | 无运行中助手时以外置壳启动，已有助手则复用；`/ui` 恒定内置。 |
| `shinobu pet` | 本地（可选） | 启动透明桌面悬浮桌宠与聊天抽屉（需先安装 `.[desktop]`）。 |
| `shinobu avatar` | 本地（可选） | 校验并导入自定义多情绪 PNG/WebP 差分立绘包（`--source`、`--name`、`--force`）。 |
| `shinobu tts-gateway` | 本地语音（可选） | 启动本地 OpenAI 兼容 `/v1/audio/speech` 语音网关，支持 Colab GPU 上游转发与 `.[tts-edge]` 备用服务。 |
| `shinobu compat` | 第三方前端 | 打印本机 OpenAI `/v1` 兼容端点与事件流连接信息（默认模型 ID：`shinobu`）。 |
| `shinobu mcp` | 工具生态 | 查看可用的 MCP 工具预设，按需检查或安装。 |
| `shinobu mcp-serve` | 反向 MCP | 通过 `stdio` 将 Shinobu 暴露为标准 MCP 服务端，供外部 AI 客户端调用。 |
| `shinobu node` | 本机节点 | 将本机作为受控边端节点接入云端（`--cloud-url`、`--bind-host`、`--allowed-root`）。 |
| `shinobu telegram` | 云端 / 本地 | 启动 Telegram 长轮询服务，连接指定私聊。 |
| `shinobu status` / `doctor` | 运维自检 | 查看运行状态与插件清单，或检查驱动、目录和凭据配置。 |

### Telegram 内置指令

| 指令 | 说明 |
|---|---|
| `/session` / `/sessions` / `/archive` | 打开对话管理与归档面板（查看、切换或归档对话）。 |
| `/new` | 开启新对话（快速归档旧对话）。 |
| `/sleep` | 整理记忆并归档当前对话。 |
| `/brain [cloud\|hybrid\|local]` / `/mode` | 查看或切换推理引擎（云端 / 混合 / 本地）。 |
| `/think [default\|off\|low\|medium\|high]` / `/effort` | 查看或调整思考深度（`default` 恢复自动自适应棘轮，或手动锁定关闭 / 低 / 中 / 高）。 |
| `/status` | 查看云端运行状态、活跃引擎与待审批数量。 |
| `/nodes` | 查看当前在线的本机 PC / Colab GPU 节点。 |
| `/voice [on\|off]` | 查看或按需开关语音条回复。 |
| `/media [on\|off]` | 查看或热开关主人直发媒体附件接收（支持图片、语音/音频、文档与视频；群聊、非白名单与转发仍严禁放行）。 |
| `/remind` / `/reminders` | 查看 SQLite `timemap` 中的待触发提醒列表。 |
| `/remind <10m\|2h\|HH:MM\|ISO> <内容>` | 新建提醒（支持相对时长、本地 `HH:MM` 自动顺延次日、或 ISO-8601）。 |
| `/help` / `/commands` | 分组查看全部可用指令、别名、参数用法及当前语音开关状态。 |

### 核心 HTTP / MCP 与工具契约

| 接口 / 工具 | 说明 |
|---|---|
| `GET /v1/models` & `POST /v1/chat/completions` | OpenAI `/v1` 兼容对话接口（带本地回环白名单 CORS 保护，默认模型 `shinobu`）。 |
| `POST /api/tts` | 按需语音合成（入参 `{"text", "mood", "fmt": "ogg_opus"\|"mp3"\|"wav"}`），成功返回音频字节，未配置返回 `503 {"error": "tts_unavailable"}`。 |
| `GET` / `POST /api/timemap` | 读写 SQLite `timemap` 提醒/日程表。 |
| `POST /mcp` | 远程 MCP 协议入口（需 Bearer 令牌）。 |
| `build_memory_tools`（5 工具） | 记忆读写 + 尾插式 `schedule_reminder` / `list_reminders`（严守 L0 前缀冻结）。 |

</details>

## ⚠️ 免责声明与许可

- 本项目为非商业源码可见技术框架，适用于个人非商业 AI 运行时编排、本地/云端自动化实验等 Permitted Purpose 场景。请使用者自行妥善保管 API 密钥、配置云端预算告警与防火墙策略，并遵守所用第三方平台的服务条款。
- 严禁将任何真实密钥、Bearer Token、个人路径或私有 Tailscale 域名提交至公开仓库。
- 除 MIT 白名单及自带声明的第三方材料外，全仓其余文件适用 [PolyForm Noncommercial License 1.0.0](LICENSE)（`PolyForm-Noncommercial-1.0.0`，非商业源码可见许可）。非商业用途按其条款开放；超出 Permitted Purpose 的使用须事先取得 zanex-dev 书面授权。
- 公开协议规范（`*PROTOCOL*.md`）及 `FRONTEND_PROTOCOL*.md` / `FRONTEND_GUIDE*.md` 中的内联极简前端 `manifest.json` 模板（`{"active": true}`）按纯 [MIT](https://spdx.org/licenses/MIT.html) 条款开放，复制或再分发本协议规范、模板及其实质部分时须保留版权与许可声明。Copyright (c) 2026 zanex-dev。

- `Required Notice: Copyright (c) 2026 zanex-dev (https://github.com/zanex-dev) | Source: https://github.com/zanex-dev/shinobu. Licensed under PolyForm Noncommercial License 1.0.0. For PolyForm Noncommercial License 1.0.0 materials only, uses outside its Permitted Purpose require prior written authorization from zanex-dev. MIT materials in Dual-License Scope are excluded.`
- **外部贡献**：欢迎通过 Issue 交流与反馈；在未事先签署允许 `zanex-dev` 进行商业双许可的书面贡献者授权协议前，本仓库暂不合并外部代码 PR，也不直接采纳通过 Issue、Discussion 或其他渠道提交的外部可版权代码/文档补丁（无书面协议时仅可基于事实性问题反馈独立实现）。
