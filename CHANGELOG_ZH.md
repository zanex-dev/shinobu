# 更新日志 (Changelog)

[English](./CHANGELOG.md) | **简体中文**

本文件记录 `shinobu-core`（`shinobu-public`）的所有重要版本变更。

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

---

## [Unreleased]

### 新增与安全加固
- **头像安装器/Notebook 安全加固与可选异步工作流示例（`shinobu_core/ui/avatar_installer.py`、`notebooks/`、`extras/`、`docs/ASYNC_WORKFLOW_PATTERNS.md`）**：
  - 回移头像安装器与 Colab TTS Notebook 安全加固，并补齐专项单测（`tests/test_avatar_installer.py`）。
  - 新增两组默认不注册、完全独立的可选异步工作流示例（`extras/readonly-ledger-sensor/` 与 `extras/shadow-distill-example/`）及模式文档，保持核心零耦合。

### 文档与元数据
- 对齐 PolyForm NC 1.0 核心 + MIT 协议/模板边界声明与 PEP 639 包元数据，在双语 README 补充白话导读、AI 阅读指引及实时 GitHub Actions CI 徽章。

---

## [1.6.0] - 2026-12-08

新增原生外置前端插槽、尾部上下文预算控制与工具参数脱敏，并交付双语集成契约，保持核心零第三方依赖与 `L0` 前缀冻结。

### 原生外置前端
- **可替换前端插槽（`shinobu_core/ui/frontend_slot.py`, `server/daemon.py`, `server/cli.py`）**：
  - 新增前端选源、安全静态文件服务、HEAD 与单区间 Range 响应及兼容性元数据，保留内置 `/ui` 控制台。
  - 新增双语 `FRONTEND_PROTOCOL*.md` 接入契约与 `FRONTEND_GUIDE*.md` 配置指南。

### 运行时上下文与工具隐私
- **尾部预算控制与工具参数脱敏（`shinobu_core/runtime/orchestrator.py`）**：
  - 新增 `trailing_max_bytes`，按 UTF-8 字节预算整块接纳或丢弃尾部上下文，不改动冻结的 `L0` 前缀。
  - 对工具参数记录与事件中的凭据字段脱敏，工具处理函数仍接收原始参数。

### 集成契约与 CI
- 新增双语 `PROTOCOL.md` / `PROTOCOL_ZH.md` 集成契约，明确公共接口与已知限制。
- 新增 `workflow_dispatch` 手动触发 CI，保留既有 push 与 pull request 触发器。

---

## [1.5.0] - 2026-12-07 — Python 3.15+ 基线升级、真实异步取消、事务幂等睡眠整理与全栈加固

将 **`shinobu-core`（`shinobu-public`）** 升级至现代 **Python `>= 3.15` 零第三方依赖（`dependencies = []`）** 基线（同步升级 `Dockerfile` 与语法门禁），交付 `AgySdkEngine` 真实异步取消、事务幂等睡眠记忆整理与分类器公共支线契约重构，并彻底清零 MCP 管道死锁、并发状态竞态与 `ResourceWarning`（裸核与全插件双模 **`520/520` 项单测在 `-W error::ResourceWarning` 下全绿通过**）。

### 运行基线、容器与语法门禁
- **Python 3.15+ 原生基线（`pyproject.toml`, `Dockerfile`, `.github/workflows/ci.yml`, `tests/test_cli_and_gate.py`）**：
  - 将运行时、容器镜像、CI 工作流与语法兼容门禁（`test_gate_python315_runtime_syntax_compat`）统一对齐至 Python `3.15+`，严守核心零第三方依赖（`dependencies = []`）。

### 推理引擎、复杂度分类器与 MCP 韧性
- **真实异步取消与有界流式处理（`shinobu_core/engines/agy_engines.py`, `engines/openai_compat.py`）**：
  - 为 `AgySdkEngine` 实现真正的异步取消机制，对 `local_path` 附件读取实施体积上限约束，严格校验 SSE EOF 截断，并确保所有捕获的 `HTTPError` 响应流确定性关闭（清零 `ResourceWarning`）。
- **复杂度分类器公共契约重构（`shinobu_core/runtime/classifier.py`）**：
  - 全面改用 `EngineAdapter` 公开的 `ephemeral` / `cancel` 契约，引入单槽并发上限与严格的 API 挂钟超时截止控制。
- **零死锁 Stdio MCP 入站客户端（`shinobu_core/mcp/client.py`）**：
  - 消除关闭与超时时的写管道死锁，隔离重连后的 reader 线程代次，并对消息帧与帧头读取实施有界上限保护。

### 记忆整理、守护并发、云边安全与情报采集加固
- **事务幂等睡眠整理与崩溃恢复（`shinobu_core/memory/consolidator.py`, `memory/store.py`）**：
  - 重构记忆睡眠整理为事务幂等落盘，补齐严格日期校验、崩溃恢复、并发压缩快照防冲突保护、过期轮次刷新并统一提醒文本字段键名。
- **会话周期同步与无死锁空闲切换（`shinobu_core/runtime/orchestrator.py`, `server/daemon.py`）**：
  - 同步会话（episode）生命周期状态，消除空闲态转换死锁，修复延迟 `episode_new` 误覆盖空闲态与陈旧广播问题，并加固守护进程 HTTP 输入与排空上限。
- **云边安全、TTS 鉴权与连续情报水位（`shinobu_core/cloud/*`, `intel/*`）**：
  - 加固 `L0` 可执行文件身份解析，非回环 `tts_gateway` 强制要求 `admin_token`，贯通 GCP TTS 鉴权配置，并修复论坛情报水位有界连续分页与首帖尾部绕过边界。

---

## [1.4.0] - 2026-11-29 — 主人直发 Telegram 媒体受控放行、`/media` 热开关与云边多模态链路

在严守核心零第三方依赖（`dependencies = []`）与 Telegram 禁入群、单人白名单、禁转发注入隔离边界的前提下，全链路打通 Telegram 桥接、回环守护进程、云端多模态引擎与云边混动节点之间的附件处理能力。

### Telegram 主人直发媒体与热开关
- **主人直发媒体受控放行（`shinobu_core/cloud/telegram_bridge.py`）**：
  - 仅针对白名单主人直发消息开放受体积上限约束的媒体拉取（支持图片、语音/音频、PDF/文本/代码文档与视频）；
  - 群组/频道消息、非白名单发送者与任何转发消息依然硬拦截，守住间接提示词注入防线。
- **`/media [on|off]` 热开关指令**：
  - 新增 `/media [on|off]` 内置指令，支持无需重启桥接服务即可随时查询或启停主人直发媒体拉取。

### 多模态协议、云端拼装与云边转发链路
- **结构化附件协议贯通（`shinobu_core/protocol/engine.py`, `runtime/orchestrator.py`, `server/daemon.py`）**：
  - 为 `TurnRequest` 与守护进程 `/chat`、`/chat/stream` 接口补齐结构化多模态附件载体，保持 `L0` 系统提示词前缀冻结不受污染。
- **云端多模态拼装与云边节点透传（`shinobu_core/engines/openai_compat.py`, `cloud/hybrid_engine.py`, `cloud/edge_node.py`）**：
  - `OpenAICompatEngine` 支持按 MIME 自动拼装多模态 `content` 数组（文本/代码 UTF-8 内联、`audio/*` 走 `input_audio`、图片/PDF/视频走 `image_url` Data URI）；
  - `HybridRouter` 与 `EdgeNodeServer` 完整支持附件序列化与反序列化转发。
- **边端引擎媒体暂存区与自动清理（`shinobu_core/engines/agy_engines.py`, `server/cli.py`）**：
  - 为 `AgyCliEngine` / `AgySdkEngine` 新增 `media_dir`（支持 `SHINOBU_MEDIA_STAGING_DIR` 与节点白名单根目录自动拼接），内置 24 小时 TTL 清理、去重 `--add-dir` 挂载与 `read_file` 查阅引导，同时保持 `agy_workspace` 工作目录隔离不变。

---

## [1.3.0] - 2026-11-29 — 三大微内核认知互通合体与红队对抗安全加固

在严守**核心零第三方依赖（`dependencies = []`）**、**仓间零硬耦合**与 **100% 锁定 `L0` Prompt KV 缓存前缀**的前提下，正式打通 **忍野忍（`shinobu-core`）× 零时迷子（`reiji-maigo`）× 螺旋风琴（`rasen-fuukin`）** 之间的运行时隔离墙，并完成全栈安全边界与并发一致性加固。

### 三大系统零耦合认知互通 (`Shinobu × Reiji-Maigo × Rasen-Fuukin`)
- **`before_turn` 尾部零污染上下文合流（`shinobu_core/runtime/orchestrator.py`）**：
  - 在同步与流式推理主循环打通 `before_turn` 钩子：零时迷子的双时态工作记忆召回与螺旋风琴的语境潜意识耳语统一在**消息序列尾部**按需注入，绝不触碰或击穿已冻结的 `L0` 系统提示词前缀。
- **插件工具自动接管去重、归档唤醒与生命周期收敛（`shinobu_core/core/kernel.py`, `memory/consolidator.py`, `server/daemon.py`）**：
  - 当外部认知双翼通过 `entry_points("shinobu.plugins")` 挂载时，自动对同名工具去重并平滑接管内置旧版记忆工具；
  - 补齐 `episode_archived` 与 `episode_consolidated` 生命周期事件以自动唤醒后台子夜记忆制卡与前瞻意图同步，并新增 `ShinobuKernel.close()` 确保守护进程与 CLI 退出时全栈句柄干净回收。

### 零信任沙箱、子进程与并发一致性加固
- **云边审批铁闸与 Windows 根相对路径逃逸防御（`shinobu_core/cloud/approval.py`, `sandbox.py`, `edge_node.py`）**：
  - 将 `<` / `<(...)` / `>(...)` 进程替换与输入重定向移出 `L0` 免审白名单，在 `L2` 硬拦截内联拆分参数 `rm` 与关键系统根目录破坏指令；收紧 `_is_win_root_relative_path` 阻断含括号/空格的 Windows 根相对路径逃逸（同时保留正则词边界转义兼容）；对全部超时与非法 `reasoning_effort` 参数实施 `math.isfinite()` 与 `HTTP 400` 强校验。
- **阻断 `CWD` 同名二进制劫持、Bearer 脱敏与 MCP 断线重连（`shinobu_core/mcp/client.py`, `mcp/community.py`）**：
  - 全面采用 `_which_without_cwd` 阻断 Windows/POSIX 当前工作目录同名二进制劫持；对 `register_shinobu_onto_agy()` 返回字典中的令牌脱敏为 `Authorization: Bearer ***`；配置落盘升级为同目录唯一临时文件 `os.replace` 原子替换；加固 `McpStdioClient` 断线自动重连、持锁关闭 `stdin` 与异常响应 ID 过滤。
- **节点单调时钟、私网 TTS 网关与 SSE 尾帧完整性（`cloud/registry.py`, `tts_router.py`, `tts_gateway.py`, `telegram_bridge.py`, `ui/web_console.py`, `ui/client.py`, `runtime/state_machine.py`）**：
  - 修复 `WorkerRecord` URL 协议与 `NaN/Inf` 校验及单调时钟统一注册防节点永生；`tts_router.py` 转发凭据前双重校验 `http/https`；`EdgeTTSHandler` 同步放行已绑定私网 `bind_host` 并改为原子写配置；加固 Telegram 回调容错、流式 `GeneratorExit` 状态机复归 `idle` 及 Web/客户端 SSE 正常 EOF 尾帧无损刷出。
- **双模验证**：裸核模式（`SHINOBU_DISABLE_PLUGINS=1`）与全插件挂载模式单测及双门禁扩容至 **`412/412` 全绿通过**。

---

## [1.2.0] - 2026-11-26

在保持核心零第三方依赖（`dependencies = []`）的前提下，引入双通道自适应思考深度分类器与窗口单向棘轮、30 分钟无活跃零 Token 自动归档、原生 `agy_cli` 隔离与权限增强，以及云边协同与跨平台 CI 稳定性打磨。

### 新增与增强
- **自适应思考深度分类器与窗口单向棘轮（`ModelComplexityClassifier`）**：
  - 新增 `shinobu_core/runtime/classifier.py`：日常寒暄与单窗口已达高档上限时 `0ms` 直接短路；支持 OpenAI 兼容 API 与原生 `agy` 双后端延迟 EMA 动态择优及 `600ms` 超时 Fail-open 兜底。
  - 引入单对话剧集（Episode）思考档位单向棘轮（只升不降）与工具调用续轮首轮档位复用机制，消除同窗频繁切档导致的 Prompt KV 缓存击穿。
- **30 分钟空闲零 Token 自动归档与全链路单轮 `reasoning_effort` 透传**：
  - 新增空闲归档水位（`SHINOBU_EPISODE_IDLE_ARCHIVE_SEC=1800`），超过 30 分钟无活跃交互时零 Token 自动归档旧剧集并开启新窗；切新窗或执行 `/think default` 自动清除手动锁定并恢复 `auto` 自适应模式。
  - 打通 `Orchestrator`、`HybridEngine`、`EdgeNodeClient`、`OpenAICompatEngine` 与 `AgyCliEngine`/`AgySdkEngine` 全链路单轮 `reasoning_effort` 透传。
- **原生 `agy_cli` 运行隔离、权限控制与自检增强**：
  - `AgyCliEngine` 新增受控 `--add-dir` 额外目录挂载、`--settings` 独立配置注入、`--dangerously-skip-permissions` 免交互开关，以及 Windows `CREATE_NO_WINDOW` 子进程静默防黑框支持。
  - `shinobu doctor` 新增原生 `agy` CLI 可用性、隔离参数与自适应分类器健康状态诊断项。
- **云边协同打磨、多端交互升级与跨平台 CI 加固**：
  - `EdgeNodeClient` 补齐诚实启动连接状态上报与断线重连回调；Telegram 新增分组 `/help`（`/commands`）指令速查菜单并支持 `/think default`；Web 记忆本补齐 `default` 自动思考档位按钮；新增仓库架构与模块导览 `AGENTS.md`。
  - 加固分类器 API 超时上界夹紧及跨平台单测确定性（消除 `Path` mock 平台耦合与 `sleep` 时序抖动），307 项单测与双门禁在 9 矩阵 CI 全绿通过。

---

## [1.1.0] - 2026-11-25

在严守核心零第三方依赖（`dependencies = []`）的前提下，补齐语音网关、Colab GPU 语音工坊、社区前端联调、自定义差分立绘安装器与跨平台零依赖 CI。

### 新增功能
- **可选本地 OpenAI 兼容 TTS 网关（`.[tts-edge]` / `shinobu tts-gateway`）**：
  - 新增 `shinobu_core/cloud/tts_gateway.py` 与可选依赖 `tts-edge = ["edge-tts>=6.1"]`（仅在本地回落合成时懒加载，未安装不影响核心导入或 GPU 上游转发）。
  - 注册 `shinobu tts-gateway` CLI 子命令（`--host`/`--port`/`--voice`/`--upstream-config`/`--set-upstream`/`--upstream-key`/`--clear-upstream`/`--show-upstream`/`--json`），提供 `/v1/audio/speech`、`/v1/models`、`/health`，支持远程 Colab GPU 优先转发与本地免费 Edge-TTS 自动回落，并经 `validate_bind_host` 校验回环绑定。
- **Colab GPU 语音工坊与 Project AIRI 联调套件**：
  - 新增 `notebooks/shinobu_colab_tts_worker_v2.ipynb`（云端回传模式）、`notebooks/shinobu_colab_tts_local_l4.ipynb`（本机 L4/T4 直连模式）与 `notebooks/README.md`（均清空代码单元输出、零个人路径）。
  - 新增 `deploy/airi_tts_guide.md` 与全环境变量参数化启动脚本 `deploy/launch_local_airi_tts.ps1`，支持一键将本地 `shinobu tts-gateway` 接入 Project AIRI 等兼容 OpenAI TTS 协议的前端壳。
- **通用差分立绘包安装器（`shinobu avatar`）与跨平台零依赖 CI**：
  - 新增 `shinobu_core/ui/avatar_installer.py` 与 `shinobu avatar [--source DIR] [--name custom] [--force] [--json]`，支持校验并一键导入自定义多情绪 PNG/WebP 差分立绘包（仓库不含任何二进制立绘素材）。
  - 新增 `.github/workflows/ci.yml`，在 Linux / Windows / macOS × Python 3.10 / 3.11 / 3.12 矩阵上以零第三方依赖（`SHINOBU_DISABLE_PLUGINS=1`）运行全量单测与门禁校验。
- **双语自选清单文档**：在 `README.md` 与 `README_ZH.md` 补充「默认零依赖 vs 推荐自选」四维矩阵表、新增 CLI 速查项与 Colab / AIRI 指引链接。

---

## [1.0.0] - 2026-11-25

`shinobu-core` 首个正式开源稳定版：零第三方依赖的同源微内核底座，兼顾纯本地 3 分钟体验与 7×24 隐私隔离云端常驻。

### 新增功能
- **同源一体零依赖微内核（`dependencies = []`）**：内置守护进程（`shinobu serve`）、`shinobu.plugins` 插件扩展入口、SQLite 记忆与提醒存储、混动引擎路由、本机边端节点（`shinobu node`）、远程 `POST /mcp` 与可选桌面桌宠（`.[desktop]` -> `PySide6>=6.6`）。
- **提醒工具与 Telegram `/remind` 指令（T01）**：
  - 在 `build_memory_tools` 中尾插新增 `schedule_reminder` 与 `list_reminders`（共 5 个工具），严守 L0 前缀冻结不伤 KV 缓存。
  - 在 `TelegramBotBridge` 与 CLI 中接入 `/remind`（含 `/reminders`）指令及 `on_remind` 回调，支持 `<N>m`、`<N>h`、本地 `HH:MM`（已过自动顺延次日）与 ISO-8601，直接桥接 `GET/POST /api/timemap`。
- **电脑端 Web 记忆本与桌宠 `/api/tts` 语音播报（T02）**：
  - 在 `DaemonClient` 新增 `synthesize_tts(text, *, mood="calm", fmt="wav", timeout=None) -> tuple[bytes, str]` 对接 `POST /api/tts`。
  - Web 记忆本每条伴侣回复气泡新增 `🔊 朗读` 按钮（原生 `Audio` 单实例播放/停止，503 友好 toast 降级）。
  - 桌宠聊天抽屉新增 `🔊 朗读` 按钮及纯 Python `extract_last_assistant_text` / `play_audio_bytes` 辅助（Windows 标准库 `winsound.SND_MEMORY` 零新增依赖播报，非 Windows 或未配置 TTS 时优雅气泡提示）。
- **7×24 云端常驻部署套件**：提供 `deploy/gcp_setup.md`、systemd 服务模板与 GCS SQLite 每日在线热备脚本，支持 Tailscale Serve 零公网入站端口部署。
- **双语开源门面与首发收口（T03）**：补齐中英双语 `README`、`CHANGELOG`、MIT `LICENSE` 与防泄漏 `.gitignore`，版本升至 `1.0.0`。

### 安全与隐私
- 守护进程默认 `127.0.0.1` 回环绑定，`EdgeNodeServer` 硬拒绝 `0.0.0.0` 及公网 IP、禁用 `shell=True` 并强制限定 `--allowed-root`。
- Telegram 桥接内置四重物理隔离锁（禁入群、单人白名单、禁转发、零媒体永不 `getFile`）。
- 完成公开仓全量隐私脱敏体检，确保零个人路径、零真实私有域名、零密钥/Token 与零私有扩展泄漏。
