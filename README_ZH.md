<p align="center">
  <img src="assets/banner.svg" alt="SHINOBU — 零依赖本地伴生微内核" width="100%" />
</p>

<h1 align="center">Shinobu（<code>shinobu-core</code>）</h1>

<p align="center">
  <strong>零第三方依赖微内核 AI 伴侣运行时 —— 一份同源底座，既可纯本地 3 分钟即玩，也可无缝升级 7×24 隐私隔离云端中枢。</strong>
</p>

<p align="center">
  <a href="https://github.com/zanex-dev/shinobu/actions/workflows/ci.yml"><img src="https://github.com/zanex-dev/shinobu/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/version-v1.6.0-be123c" alt="Version v1.6.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-e11d48.svg" alt="License: PolyForm Noncommercial 1.0.0" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.15%2B%20(0%20deps)-3776AB.svg" alt="Python 3.15+ (0 deps)" /></a>
  <img src="https://img.shields.io/badge/network-127.0.0.1%20%2F%20Tailscale-059669" alt="Loopback and Tailscale" />
  <img src="https://img.shields.io/badge/telegram-4--Lock%20Isolated-0284c7" alt="Telegram 四重隔离锁" />
</p>

<p align="center">
  <a href="README.md"><strong>English</strong></a> · <a href="README_ZH.md"><strong>简体中文</strong></a> · <a href="PROTOCOL_ZH.md">协议契约</a> · <a href="FRONTEND_GUIDE_ZH.md">前端换壳傻瓜指南</a> · <a href="FRONTEND_PROTOCOL_ZH.md">AI/开发者前端协议</a> · <a href="AGENTS.md">架构与模块导览</a> · <a href="deploy/gcp_setup.md">GCP 7×24 云端部署指南</a> · <a href="CHANGELOG_ZH.md">更新日志</a>
</p>

**用大白话来说**：Shinobu 是一个能真正帮你干活、换窗口或换设备也不失忆的**个人 AI 伴侣底座**——装在自己电脑上 3 分钟就能开聊，想 24 小时用手机随时找它，也能把同一套大脑直接搬到私有云端继续用。

- **换壳不换魂，外观随心换**：内置 Web 记忆本、透明悬浮桌宠、手机 Telegram，甚至壁纸/主题/Live2D/VRM 外壳都能自由更换，背后的灵魂与记忆始终同源。普通用户想换外观直接看[复制即用的换壳指南](FRONTEND_GUIDE_ZH.md)（`/ui` 永久保留为官方救场控制台）；编码 AI 与外壳作者看[完整 HTTP/SSE 前端协议](FRONTEND_PROTOCOL_ZH.md)。
- **不止陪聊，真能干活且跨窗不失忆**：自带本地 SQLite 记忆本、聊天随口定提醒与按需语音朗读，并能连接工具和本机工作区一起干活，告别每次开新窗口都要从头自我介绍。
- **纯本地 3 分钟上手，隐私自己掌控**：核心零第三方依赖、默认仅监听本机 `127.0.0.1`，安装后执行 `shinobu serve` 和 `shinobu ui` 就能开聊（详见下方**快速上手**），进阶随时可按 [GCP 7×24 云端部署指南](deploy/gcp_setup.md) 上云。

> 💡 **阅读提示**：分割线以上尽量用大白话讲清它能干嘛、怎么上手；分割线以下是偏深入的架构、插件与安全细节。如果看到任何没看懂的术语或机制，直接把本页或协议文件发给你的 AI 助手，让它用白话给你讲清楚就行。如果你是来接入或二开的 **AI 编程助手 / 外壳作者**，请直接阅读 [AGENTS.md](AGENTS.md)、[PROTOCOL_ZH.md](PROTOCOL_ZH.md) 与 [FRONTEND_PROTOCOL_ZH.md](FRONTEND_PROTOCOL_ZH.md)。

---

Shinobu 是异步个人助手 Harness，**原生支持外置前端插槽**。前端协议文档（`*PROTOCOL*.md`）与 `FRONTEND_PROTOCOL*.md` / `FRONTEND_GUIDE*.md` 中的内联极简前端 `manifest.json` 模板（`{"active": true}`）按 **MIT** 开放，其余指南正文与运行源码仍为 **PolyForm-Noncommercial-1.0.0**。

参见[异步工作流模式](docs/ASYNC_WORKFLOW_PATTERNS.md)与独立的 [opt-in 参考件](extras/)：只读账本提醒和无状态 HTTP 蒸馏。示例不进入核心包、默认不注册，各自 README 明确读写边界。

## 🔒 零信任安全自检（3 秒审完底座）

`shinobu-core` 从第一行代码起即贯彻物理隔离与可审计边界，任何人都能在 3 秒内完成源码体检：

1. **核心零第三方依赖（`dependencies = []`）**：守护进程、Web 记忆本、SQLite 记忆与提醒库、混动路由、边端节点与 Telegram 桥接 100% 基于 Python `>= 3.15` 标准库构建，零外部 `pip` 供应链风险；仅可选悬浮桌宠需要安装 `.[desktop]`（`PySide6>=6.6`）。
2. **`127.0.0.1` 回环守护与边端硬护栏**：
   - 本地与云端守护默认仅绑定 `127.0.0.1` 回环地址，绝不对公网裸露端口；
   - `EdgeNodeServer`（`shinobu node`）**硬拒绝 `0.0.0.0` 与任何公网 IP**，所有执行严格限定在 `--allowed-root` 白名单目录内，并彻底禁用 `shell=True`。
3. **护 KV L0 前缀冻结**：内置记忆与提醒工具（`build_memory_tools`）采用尾插式注册，绝不改写冻结的 L0 系统提示词前缀，守护长会话 Prompt KV 缓存命中率。
4. **Telegram 四重物理隔离锁**：
   - **禁入群**：拒绝一切群组、超级群组与频道消息；
   - **单人白名单**：仅放行配置的主人 Chat ID；
   - **禁转发**：拦截转发消息，防范间接提示词注入；
   - **主人直发媒体受控放行 + `/media [on|off]` 热开关**：仅放行白名单主人直发且受体积上限约束的媒体附件，支持随时用 `/media [on|off]` 热开关控制；群聊、非白名单与转发注入仍严禁放行。
5. **纯明文源码发布**：官方仅发布可直接审查的明文 Python 源码，不提供闭源二进制安装包。
6. **3 秒源码体检命令**：

```powershell
# PowerShell — 一键排查所有网络外联、子进程、监听地址与媒体下载边界：
Get-ChildItem .\shinobu_core -Recurse -Filter *.py | Select-String -Pattern "HTTPConnection|urlopen|subprocess|getFile|0\.0\.0\.0|shell=True"
```

```bash
# Linux / macOS
grep -rnE "HTTPConnection|urlopen|subprocess|getFile|0\.0\.0\.0|shell=True" ./shinobu_core
```

---

## ✨ 设计理念与核心优势：为什么它不只是一个“桌宠”？

市面上大多数桌面宠物或 AI 聊天前端停留在**“只能闲聊卖萌的静态人设卡”**——既缺乏真实的工程干活能力，换一个窗口或软件又立刻失忆。`shinobu-core` 的核心设计理念恰恰相反：把 **「原生工作能力」** 与 **「跨窗口长期工作记忆」** 沉进零依赖微内核，让桌宠、Web 记忆本与手机 Telegram 只是同一个“活体工作伴侣大脑”的不同入口：

- **原生工作能力（不止于闲聊）**：依托原生 Antigravity 驱动、双向 MCP 工具枢纽与受控白名单本机边端节点（`--allowed-root` + L0/L1/L2 分级审批护栏），它不仅能陪聊与提醒，更能真正调用工具、处理工作区任务，甚至在你离开电脑时通过手机远程审批并调度本机执行。
- **跨窗口长期工作记忆（告别换窗失忆）**：长期项目上下文、技术偏好、关键事实与日程经睡眠记忆蒸馏沉淀在本地 SQLite 记忆库中——不仅在桌宠、Web 记忆本、Telegram 和外部 `/v1` 前端之间实时互通，更能通过 `shinobu mcp-serve` / `POST /mcp` 反向注入任意 AI IDE 或新开会话窗口，彻底终结“开新窗就从头介绍”的上下文割裂。

具体工程特性一览：

1. **原生非反代 Google Antigravity 官方驱动（`agy_cli` / `agy_sdk`）+ 多引擎自由切换**：绝不采用逆向反代、抓包伪造或窃取 Token 的高危灰产方案，直接基于官方 `agy` CLI（持久化 `stream-json` 常驻进程、`shinobu node` 默认引擎，支持 `--add-dir` / `--settings` / `--dangerously-skip-permissions` 与 Windows 无黑框静默驻留）与官方 `google-antigravity` Python SDK（懒加载可选 `.[agy-sdk]`，支持 `gemini` / `openai_local` / `litert` 模式）驱动；全部运行目录与会话映射物理隔离在 `$SHINOBU_HOME/runtime/`，绝不污染你的主 Antigravity 工作区，同时兼容任意标准 `openai_compat`（云端 API / 本地 Ollama / vLLM）与 `--engine hybrid` 混动路由。
2. **多端共享同一个“活体灵魂”，彻底告别静态人设卡**：一个持久运行的后台大脑 + 本地 SQLite 记忆库，同时驱动内置 Web 记忆本（`shinobu ui`）、透明悬浮桌宠（`shinobu pet`）、手机 Telegram（`shinobu telegram`）以及任何外部 OpenAI `/v1` 前端——无论在哪一端聊天，记忆、提醒与语音状态实时同源。
3. **护 KV 缓存 L0 灵魂冻结 + 自适应思考棘轮 + 空闲自动归档**：核心灵魂前缀经 SHA-256 冻结锁定，内置工具采用尾插式注册；内置 `ModelComplexityClassifier` 双通道自适应分类器（寒暄/上限 `0ms` 短路、`600ms` Fail-open、单窗只升不降棘轮与工具续轮档位复用），确保零 KV 缓存击穿；静默满 30 分钟（`SHINOBU_EPISODE_IDLE_ARCHIVE_SEC=1800`）零 Token 自动归档切新窗并恢复 `auto` 档，配合 `shinobu sleep` 将冗长对话蒸馏为结构化事实与剧集。
4. **一份零依赖同源底座，本地即玩 ↔ 云端 7×24 混动无缝升级**：核心 `dependencies = []` 纯 Python 标准库实现；纯本机 3 分钟即可跑全套，上云后开启 `--engine hybrid` 混动路由——个人电脑开机时自动借力本机原生 `agy_cli` 算力与边端触手（全链路透传单轮 `reasoning_effort`），关机或休眠时秒级切回云端大脑不掉线。
5. **原生双向 MCP 枢纽（既是客户端，也是服务端）**：既可通过 `shinobu mcp` 一键探测并无损安装零 Key 社区精选 MCP 工具集（支持与 `agy` 桥接），也可通过 `shinobu mcp-serve`（stdio）或云端 `POST /mcp` 将 Shinobu 的记忆与提醒反向暴露给外部 AI IDE / Agent 协作调用。
6. **主动心跳、自然语言定提醒与三端按需情感语音**：支持聊天中随口定时提醒（`schedule_reminder` / `list_reminders`）与 Telegram `/remind`；Web 记忆本、桌宠抽屉与 Telegram 语音条三端原生打通 `POST /api/tts` 按需语音合成，未配语音后端时优雅提示、零打扰。
7. **插件故障隔离与开箱自检**：外部私有扩展通过标准 `entry_points` 挂载，任何单个插件异常均被微内核隔离，绝不拖垮主进程；内置 `shinobu doctor` 一键诊断原生 `agy_sdk`/`agy_cli` 驱动、隔离目录、自适应分类器与插件健康并自动脱敏密钥。

---

## 🧭 架构总览：一份底座，本地与云端同源一体

同一份 `shinobu-core` 代码无需分叉：在个人电脑上即可独立运行完整记忆、语音播报与桌宠；部署到云端后摇身一变为 7×24 常驻大脑，并在本机开机时自动牵手边端触手：

```text
                       ┌─────────────────────────────────────────────┐
                       │         shinobu-core（核心 0 第三方依赖）    │
                       │   微内核 · SQLite 记忆/提醒 · 按需 TTS 路由  │
                       │   编排器（护 KV L0 前缀冻结） · 远程 MCP     │
                       └──────────────────────┬──────────────────────┘
                                              │
            ┌─────────────────────────────────┴─────────────────────────────────┐
            ▼                                                                   ▼
┌───────────────────────────────┐                               ┌───────────────────────────────┐
│   Level 1：纯本地 3 分钟体验   │                               │   Level 2：7×24 云端常驻中枢   │
│   （无需云端 / 无需公网域名）   │                               │  （Tailscale Serve 零公网端口）│
├───────────────────────────────┤                               ├───────────────────────────────┤
│ • shinobu serve (127.0.0.1)   │                               │ • shinobu serve --engine      │
│ • shinobu ui（Web 记忆本 +     │      可选本机边端触手          │   hybrid（混动旗舰路由）        │
│   聊天气泡 🔊 朗读）           │  ◄──── shinobu node ────────► │ • shinobu telegram（四锁隔离、  │
│ • shinobu pet（桌面悬浮桌宠 +  │  （私有 Tailscale 组网；       │   /remind、/voice、L1 审批）   │
│   抽屉朗读，PySide6 可选）     │   本机关机秒级无缝切回云端）    │ • POST /mcp 与 GCS 每日热备     │
└───────────────────────────────┘                               └───────────────────────────────┘
```

---

## ⚡ 快速上手 —— Level 1：纯本地 3 分钟体验

不需要云服务器、不需要 Telegram Bot，也不需要开放任何端口，在本机即可直接体验。

### 1. 安装 `shinobu-core`（零依赖）

```bash
git clone https://github.com/zanex-dev/shinobu.git
cd shinobu
pip install -e .
```

### 2. 启动回环守护进程与 Web 记忆本

```bash
# 可选：一键检查本机原生 Antigravity 驱动（agy_cli / agy_sdk）与隔离目录
shinobu doctor

# 终端 1 — 在 127.0.0.1:18790 启动本地守护进程
# 默认 mock 即可离线体验；接入真实大脑可直接指定原生非反代驱动或标准 OpenAI 兼容接口：
shinobu serve --engine agy_cli        # 官方 Antigravity CLI（零反代、独立沙盒工作区）
# 或: pip install -e ".[agy-sdk]" && shinobu serve --engine agy_sdk
# 或: shinobu serve --engine openai_compat

# 终端 2 — 打开内置 Web 记忆本控制台
shinobu ui
```

打开 Web 记忆本即可对话、管理记忆与提醒；每条伴侣回复气泡自带 **`🔊 朗读`** 按钮，直连 `POST /api/tts` 原生播放（未配置 TTS 后端时会给出友好提示，不影响文字聊天）。

### 3. 可选：启用桌面悬浮桌宠

仅当你需要桌面悬浮窗与聊天抽屉时，再按需安装 PySide6 可选依赖：

```bash
pip install -e ".[desktop]"
shinobu pet
```

桌宠聊天抽屉工具栏同样内置 **`🔊 朗读`** 按钮，一键朗读最新一条伴侣回复（Windows 端基于标准库 `winsound` 零额外依赖播放，其他平台或未配置 TTS 时优雅提示）。

---

## 🎛️ 默认推荐与可选自选清单

`shinobu-core` 保持 **核心零第三方依赖（`dependencies = []`）**；除默认开箱底座外，所有扩展能力均按需自选、互不绑架：

| 维度 | 默认（零依赖开箱） | 推荐自选 | 更多自选与指引 |
|---|---|---|---|
| **🧠 大脑引擎** | `mock`（离线即开即用） | 本地原生 `agy_cli`（`shinobu serve --engine agy_cli`，零反代） | `pip install -e ".[agy-sdk]"`（`agy_sdk`）、标准 `openai_compat`、云边混动 `hybrid` |
| **🖥️ 外壳躯体与立绘** | 内置 Web 记忆本（`shinobu ui`） | `.[desktop]` 透明悬浮桌宠（`shinobu pet`）+ `shinobu avatar` 自定义多情绪差分立绘 | 推荐高配社区 2D/3D 壳 **Project AIRI**（含一键联调脚本：[`deploy/airi_tts_guide.md`](deploy/airi_tts_guide.md)） |
| **🔊 语音 TTS 与 Colab** | 静默零打扰（未配置优雅提示，不阻断文字） | 日常免费零 Key：`pip install -e ".[tts-edge]"` + `shinobu tts-gateway` 本地 OpenAI 兼容网关 | 自选免本机显存的 Colab GPU 克隆语音 **IndexTTS-2.5**（[`notebooks/README.md`](notebooks/README.md)）或云端 GCP Chirp 3: HD |
| **🧩 工具与扩展插件** | 0 外部进程、0 外部依赖 | `shinobu mcp --presets` 无损安装零 Key 社区 MCP 预设 | 通过标准 Python `shinobu.plugins` entry points 物理隔离扩展自定义人设、传感器或私有钩子 |

```bash
# 可选语音：安装免费 Edge-TTS 回落并启动本地 OpenAI 兼容网关（127.0.0.1:18791）
pip install -e ".[tts-edge]"
shinobu tts-gateway
# 接入 Colab GPU 上游（自动优先转发 GPU，离线时无缝回落 Edge-TTS）：
# shinobu tts-gateway --set-upstream https://<your-colab-tunnel-url>

# 可选立绘：一键导入自定义 PNG/WebP 多情绪差分立绘包
shinobu avatar --source ./my_avatars --name custom
```

---

## ☁️ 进阶形态 —— Level 2：7×24 云端中枢 + 本机边端触手

当你希望手机随时能联系到常驻大脑，同时在电脑开机时自动借力本机算力与本地工作区：

1. **零公网入站端口**：在轻量云主机（例如 GCP `e2-small` 搭配 **Standard Tier**，享每月 200 GiB 免费出站）运行 `shinobu serve --engine hybrid`，通过 **Tailscale Serve** 仅在私有尾网内提供 HTTPS 接入。
2. **四重物理锁 Telegram 手机入口**：运行 `shinobu telegram`，在手机端直接聊天、开关语音条（`/voice on` / `/voice off`）、随口定提醒（`/remind 20m 起来喝水`）、查看在线节点（`/nodes`），并在触发 L1 命令时点击内联 `[✅ 批准]` / `[❌ 拒绝]` 完成远程审批。
3. **本机 PC 边端触手无缝衔接**：在本机运行 `shinobu node` 自动报到；本机在线时云端混动引擎优先调度本机原生引擎，本机关机或休眠时自动注销并秒级切回云端旗舰引擎。
4. **GCS SQLite 每日在线热备**：通过定时 `.backup` 快照自动备份记忆与提醒库。

👉 完整避坑部署手册请参阅：**[`deploy/gcp_setup.md`](deploy/gcp_setup.md)**。

---

## 📖 命令、Telegram 指令与 API 速查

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
| `shinobu tts-gateway` | 本地语音（可选） | 启动本地 OpenAI 兼容 `/v1/audio/speech` 语音网关，支持 Colab GPU 上游转发与 `.[tts-edge]` 免费回落。 |
| `shinobu compat` | 第三方前端 | 打印本机 OpenAI `/v1` 兼容端点与事件流连接信息（默认模型 ID：`shinobu`）。 |
| `shinobu mcp` | 工具生态 | 查看、探测、无损安装精选零 Key 社区 MCP 预设或管理 MCP 桥接。 |
| `shinobu mcp-serve` | 反向 MCP | 通过 `stdio` 将 Shinobu 暴露为标准 MCP 服务端，供外部 AI 客户端调用。 |
| `shinobu node` | 边端触手 | 将本机作为受控边端节点接入云端（`--cloud-url`、`--bind-host`、`--allowed-root`）。 |
| `shinobu telegram` | 云端 / 本地 | 启动四重物理锁隔离的 Telegram 长轮询桥接进程。 |
| `shinobu status` / `doctor` | 运维自检 | 查看运行状态与插件清单，或一键体检驱动、隔离边界与脱敏凭据健康。 |

### Telegram 内置指令

| 指令 | 说明 |
|---|---|
| `/session` / `/sessions` / `/archive` | 打开对话管理与归档面板（查看、切换或归档对话）。 |
| `/new` | 秒开新对话（快速归档旧对话）。 |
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
| `POST /mcp` | 远程 MCP 协议入口（经 Tailscale + Bearer Token 鉴权）。 |
| `build_memory_tools`（5 工具） | 记忆读写 + 尾插式 `schedule_reminder` / `list_reminders`（严守 L0 前缀冻结）。 |

### 🔌 接入第三方前端（SillyTavern / Open WebUI / VTuber 壳）

`shinobu-core` 默认完全独立运行，不依赖任何第三方前端；如果你仍希望在 **SillyTavern（傻酒馆）**、Cherry Studio、Open WebUI 或本机 VTuber/桌宠壳（如 [Project AIRI](deploy/airi_tts_guide.md)、Open-LLM-VTuber、VPetLLM）中直接复用同一套灵魂与记忆，运行 `shinobu compat` 获取本机 `/v1` 地址与 Bearer Token 填入客户端即可无缝迁入。

> **对接避坑提示**：接入第三方客户端时，请将其视为**纯粹的对话皮肤**——建议关闭前端侧的**向量记忆 / 自动摘要 / 动态世界书注入、前端状态栏宏以及客户端内置 TTS 插件**，将记忆蒸馏、语音合成与护 KV L0 前缀冻结全权交由 Shinobu 后端托管，避免双头记忆冲突或频繁改写系统提示词击穿 Prompt KV 缓存。

---

## 🧩 插件扩展与私有隔离边界

`shinobu-public`（`shinobu-core`）仅包含纯白帽通用微内核底座；个人人设、私有传感器、定制钩子或个人笔记均通过标准 Python `entry_points` 物理隔离在外部私有扩展包中加载：

```toml
[project.entry-points."shinobu.plugins"]
my_extension = "my_pkg.plugin:create_plugin"
```

---

## ⚠️ 免责声明与许可

- 本项目为非商业源码可见技术框架，适用于个人非商业 AI 运行时编排、本地/云端自动化实验等 Permitted Purpose 场景。请使用者自行妥善保管 API 密钥、配置云端预算告警与防火墙策略，并遵守所用第三方平台的服务条款。
- 严禁将任何真实密钥、Bearer Token、个人路径或私有 Tailscale 域名提交至公开仓库。
- 除 MIT 白名单及自带声明的第三方材料外，全仓其余文件适用 [PolyForm Noncommercial License 1.0.0](LICENSE)（`PolyForm-Noncommercial-1.0.0`，非商业源码可见许可）。非商业用途按其条款开放；超出 Permitted Purpose 的使用须事先取得 zanex-dev 书面授权。
- 公开协议规范（`*PROTOCOL*.md`）及 `FRONTEND_PROTOCOL*.md` / `FRONTEND_GUIDE*.md` 中的内联极简前端 `manifest.json` 模板（`{"active": true}`）按纯 [MIT](https://spdx.org/licenses/MIT.html) 条款开放，复制或再分发本协议规范、模板及其实质部分时须保留版权与许可声明。Copyright (c) 2026 zanex-dev。

- `Required Notice: Copyright (c) 2026 zanex-dev (https://github.com/zanex-dev) | Source: https://github.com/zanex-dev/shinobu. Licensed under PolyForm Noncommercial License 1.0.0. For PolyForm Noncommercial License 1.0.0 materials only, uses outside its Permitted Purpose require prior written authorization from zanex-dev. MIT materials in Dual-License Scope are excluded.`
- **外部贡献**：欢迎通过 Issue 交流与反馈；在未事先签署允许 `zanex-dev` 进行商业双许可的书面贡献者授权协议前，本仓库暂不合并外部代码 PR，也不直接采纳通过 Issue、Discussion 或其他渠道提交的外部可版权代码/文档补丁（无书面协议时仅可基于事实性问题反馈独立实现）。
