# Shinobu（`shinobu-core`）协议与集成契约

<p align="center">
  <a href="PROTOCOL.md">English</a> · <strong>简体中文</strong> · <a href="README_ZH.md">README</a> · <a href="FRONTEND_PROTOCOL_ZH.md">前端 Harness 协议</a> · <a href="FRONTEND_GUIDE_ZH.md">换壳傻瓜指南</a> · <a href="AGENTS.md">架构与模块导览</a> · <a href="CHANGELOG_ZH.md">更新日志</a> · <a href="LICENSE">许可证</a>
</p>

> **契约基线**：`shinobu-core` **`v1.6.0`** · **作者**：[`琢玹 (zanex-dev)`](https://github.com/zanex-dev) · **源仓**：[`zanex-dev/shinobu`](https://github.com/zanex-dev/shinobu) · **运行环境**：Python `>=3.15`（`dependencies = []`） · **CLI**：`shinobu`
> **双许可边界**：本仓公开协议规范文档（`*PROTOCOL*.md`）及 `FRONTEND_PROTOCOL*.md` / `FRONTEND_GUIDE*.md` 中的内联极简前端 `manifest.json` 模板（`{"active": true}`）按纯 [MIT](https://spdx.org/licenses/MIT.html) 条款开放，复制或再分发本协议规范、模板及其实质部分时须保留版权与许可声明。除上述白名单及自带声明的第三方材料外，其余全部文件均受 **`PolyForm-Noncommercial-1.0.0`** 非商业源码可见许可（[`LICENSE`](LICENSE)）约束；超出 Permitted Purpose 的使用须事先取得 zanex-dev 书面授权。
> **MIT 署名**：Copyright (c) 2026 zanex-dev。再分发时须保留版权与许可声明。

本文档定义 `shinobu-core` 微内核的运行时职责边界、Python/线缆协议契约、故障隔离语义、V1 已知长尾限制以及 V2 扩展预留槽位，面向插件开发者、引擎适配方、MCP 桥接开发者与下游前端集成方。

---

## 1. 职责边界与单向依赖方向

### 1.1 包基线与可选扩展

| 维度 | 规范定义（`pyproject.toml`） |
|---|---|
| 分发包 / 导入包 | `shinobu-core`（`shinobu_core`），版本 `1.6.0` |
| Python 运行时 | `requires-python = ">=3.15"` |
| 核心依赖 | `dependencies = []`（100% Python 标准库） |
| 可选 Extras | `.[agy-sdk]`（`google-antigravity`）、`.[desktop]`（`PySide6>=6.6`）、`.[tts-edge]`（`edge-tts>=6.1`） |
| 非商业源码可见许可 | `PolyForm-Noncommercial-1.0.0` |
| CLI 入口 | `shinobu = "shinobu_core.server.cli:main"` |

### 1.2 `shinobu-core` 管什么 / 不管什么

| 管什么（职责范围内） | 不管什么（职责范围外） |
|---|---|
| **故障隔离微内核**：`ShinobuKernel` 注册表、`HookBus` 发布/订阅总线、`entry_points("shinobu.plugins")` 插件发现与 `close()` 清理。 | **个人人设与外部私有扩展**：个人专属人设、私有传感器、私有脚本或外部认知外挂（须封装在独立外部包中）。 |
| **单剧集 L0 前缀冻结**：`<home>/soul/` 确定性加载（`SoulBundle`）、`L0_HEADER` 拼装、SHA-256 `PrefixFreezer` 及 SQLite 不可变触发器。 | **多租户与公网商业网关**：多用户鉴权、计费账本、密钥池调度或面向公网裸露无鉴权端口。 |
| **尾部追加式本地记忆与睡眠蒸馏**：单文件 SQLite WAL + FTS5 trigram 存储（`MemoryStore`）、5 个尾插式内置工具、事务幂等睡眠整理（`consolidate_episode`）与记忆压缩（`compact_memory`）。 | **重型第三方 RAG / 向量库**：核心底座绝不强制引入外部向量库、Embedding 模型或第三方 Agent 框架。 |
| **流式会话编排与状态机**：多轮工具循环（`Orchestrator`）、自适应 `ModelComplexityClassifier` 单调档位棘轮、真异步取消（`TurnCancelledError`）、零 Token `PetStateMachine` 与 `HeartbeatLoop`。 | **流量伪造与逆向反代**：严禁逆向反代、抓包伪造或窃取凭据；内置引擎仅调用官方 CLI/SDK 或标准 OpenAI 兼容接口。 |
| **双向纯标准库 MCP 与加固运行面**：出站 stdio（`shinobu mcp-serve`）+ HTTP `POST /mcp`、入站 `McpClientManager`、回环优先 HTTP/SSE/OpenAI `/v1` 守护进程、加固边端节点（`--allowed-root`、L0/L1/L2 审批、禁 `shell=True`）、Telegram 四锁桥接、Web 控制台、按需 TTS 路由/网关及可选情报简报。 | **V1 语义上下文去噪与压缩**：复杂检索重排、跨插件 Token 预算仲裁及工具输出脱敏裁剪留归 V2 `Filter / Denoiser` 预留槽位（见第 2.3 节）。 |

### 1.3 单向依赖方向与裸核降级（`SHINOBU_DISABLE_PLUGINS=1`）

```text
  外部插件 / 认知外挂 / 自定义推理引擎
       │
       │  经由 entry_points("shinobu.plugins") 单向挂载
       ▼
  shinobu-core（白帽公共微内核，dependencies = []，零反向引用）
```

1. **严格单向依赖**：外部扩展包可导入 `shinobu_core` 契约并通过 Python `entry_points("shinobu.plugins")` 单向注入微内核；`shinobu-core` **绝不**反向导入、硬编码或引用任何外部扩展包。
2. **环境变量开关（`shinobu_core.core.kernel`）**：
   - `SHINOBU_HOME`：覆写运行时数据目录（默认 `~/.shinobu`）。
   - `SHINOBU_DISABLE_PLUGINS`：设为 `1`、`true`、`yes` 或 `on`（不区分大小写）时跳过**全部**外部插件发现。
   - `SHINOBU_DISABLED_PLUGINS`：逗号分隔的小写插件入口名列表，用于按名选择性禁用（如 `plugin_a,plugin_b`）。
3. **零依赖裸核保障**：设置 `SHINOBU_DISABLE_PLUGINS=1` 后，`shinobu-core` 干净退化为纯 Python 标准库零依赖裸核，所有核心 CLI 子命令、SQLite 记忆/提醒、L0 前缀冻结、多轮编排、MCP 服务与本地回环守护进程均保持 100% 独立可用。

---

## 2. 适用边界（Non-Goals）、已知长尾与二代 `Filter / Denoiser` 预留接入位

### 2.1 显式适用边界（Non-Goals）

- **非多租户 SaaS 平台**：面向单人自用场景的本机回环（`127.0.0.1`）或私有组网（如 Tailscale）运行。
- **非异步协程事件总线**：V1 版本的 `HookBus.emit()` 在调用线程上同步串行执行。
- **非前端篡改提示词引擎**：外部 `/v1` 客户端须将 Shinobu 视为 L0 系统前缀与记忆的唯一真相源，关闭前端侧向量记忆/动态世界书注入，避免击穿 Prompt KV Cache。
- **二代过滤器注册入口仍为预留**：第 2.3 节未引入过滤器注册表。V1 已支持可选 `trailing_max_bytes` 预算与工具参数记录脱敏；检索去噪和工具输出过滤仍为协议预留。

### 2.2 已知长尾与暂未修复清单

以下限制均基于 `v1.6.0` 源码逐项实证核验，如实向集成方披露：

| 现象（ID） | 核实根因 | 当前规避方式 | 计划归属 |
|---|---|---|---|
| **LT-1：`Event.ts` 类型分裂（`float` vs ISO-8601 `str`）** | `protocol/events.py` 定义 `Event.ts: float`（默认 `time.time()`），且 `Event.from_dict()` 强制执行 `float(ts)`；`PetStateMachine` 与 `HeartbeatLoop` 发出 `float`，但 `Orchestrator._make_event()` 与 `_transition_state()` 实发 ISO-8601 字符串（`_utc_now_iso()`）。对 `Orchestrator` 事件字典直接调用 `Event.from_dict()` 会抛出 `ValueError`。 | 外部桥接与 SSE/Hook 消费端须对 `ts` 做鸭子类型解析（兼容 `int \| float \| ISO-8601 str`，参考 `shinobu_core.ui.client._coerce_timestamp`），勿将原始字典直接送入 `Event.from_dict()`。 | V2 事件信封统一 |
| **LT-2：`HookBus.emit` 同步串行且无单处理器超时** | `core/kernel.py::HookBus.emit()` 在调用线程按优先级顺序逐个执行监听器；虽对每个处理器做 `try/except` 异常隔离，但缺少单处理器超时或异步卸载。慢插件（如在 `before_turn` 或 `token_delta` 中做阻塞网络 I/O）会直接拖累首字延迟（TTFT）或卡住守护进程请求线程。 | 同步监听器保持轻快（`<100 ms`），在插件内部自建超时保护；耗时较重的后台整理（如监听 `episode_consolidated` / `episode_archived`）应由插件投递至自有后台线程异步执行。 | V2 预算化/异步 Hook 执行 |
| **LT-3：`before_turn` 尾部字节预算（默认不限，可按需开启硬顶）** | 内置 `_build_auto_recall_block()` 限制上限为 `DEFAULT_AUTO_RECALL_MAX_CHARS = 480`；为保持 V1 向后兼容，`Orchestrator` 默认 `trailing_max_bytes=None`（不限总长），同时支持可选 UTF-8 字节硬预算（`trailing_max_bytes: int \| None`，按整块准入/舍弃，保全原始 `user_text` 与 L0）以及 `before_turn_consume: bool \| None`（启用预算时默认向 `before_turn` 传 `"consume": False`，避免 `rasen-fuukin` 在预算裁决前预消费耳语）。 | 单仓插件仍应自限长度（建议 `<= 500–1000` 字符）并在替代内置召回时声明 `superseded_builtin_tools = ("recall_memory",)`；多核合体宿主须显式设置 `trailing_max_bytes`。 | V2 Slot B（尾部预算闸门） |
| **LT-4：`HookBus` 跨事件载荷类型异构** | 总线上不同事件的分发载荷未统一封装：会话流式事件传 `Event` 对象，生命周期与守护进程事件（`before_turn`、`episode_archived`、`fact_upserted`、`memory_search`、`schedule_created`）传 `dict`，而 `episode_consolidated` 传 `ConsolidationResult` dataclass。 | 外部订阅方须按事件名做防御性解包（判断 `isinstance(payload, Event)` / `dict` 或属性鸭子探测），不可假设所有事件统一为 `Event`。 | V2 强类型 Hook 信封 |
| **LT-5：`set_mood` 工具示例标签与 `PetStateMachine.VALID_MOODS` 存在偏差** | `memory/tools.py` 接受任意非空情绪字符串并在 schema 描述中列举 `(calm, warm, playful, curious, concerned)`（`mcp/server.py` 亦提及 `neutral`），而 `PetStateMachine.VALID_MOODS` 仅严格放行 `("calm", "happy", "smug", "sleepy", "annoyed")`。非标准值虽会更新 `Orchestrator.mood` 并发出 `mood_changed`，但会被 `PetStateMachine.apply_event()` 静默忽略。 | 提示词与自定义工具应约束使用 5 个规范情绪值（`calm`、`happy`、`smug`、`sleepy`、`annoyed`），或在外部 UI 壳层自行映射别名。 | V1.x / V2 情绪契约对齐 |
| **LT-6：依赖可选宿主环境的测试条件跳过** | 测试套件中有两处非核心路径会在宿主缺少可选工具时自动 skip：未安装第三方 `shinobu.plugins` 扩展包时的入口点冒烟测试（`test_cli_and_gate.py`），以及本机无 `node` 运行时时的 Web 控制台 JS SSE 测试（`test_round5_ui_sse.py`）。 | 属零依赖洁净环境的预期行为；Python 3.15 标准库双模式单测与白帽洁净室门禁均全量运行不受影响。 | N/A（按设计跳过） |

### 2.3 二代 `Filter / Denoiser` 预留接入位与 V1 既有控制

为在不破坏 V1 稳定性的前提下演进检索去噪、尾部上下文预算与工具输出过滤，`shinobu-core` 在协议层预留 **3 个标准插槽**。V1 尚无过滤器注册表：检索候选与工具输出沿用既有行为，`_assemble_initial_user_text()` 则已实现可选 UTF-8 尾部字节预算。工具参数记录另由 `_redact_tool_arguments()` 脱敏，不等于过滤工具输出。

```text
  ┌────────────────────────────────────────────────────────────────────────────┐
  │  冻结 L0 system_prefix（SHA-256 锁定 + SQLite 触发器物理防篡改）             │
  │  ═══════════════════════════ 物理旁路直通 ══════════════════════════════╗  │
  └─────────────────────────────────────────────────────────────────────────║──┘
                                                                            ║
  用户输入 ──► store.search / _merge_memory_search_results                   ║
                        │                                                   ║
                        ▼                                                   ║
                 ╔═══════════════════════════════╗                          ║
                 ║  [Slot A] 检索候选去噪器       ║  V1: f(x) -> x           ║
                 ╚══════════════╤════════════════╝                          ║
                                ▼                                           ║
                 _collect_before_turn_blocks + working_history              ║
                                │                                           ║
                                ▼                                           ║
                 ╔═══════════════════════════════╗                          ║
                 ║  [Slot B] before_turn 预算闸门 ║  V1: 可选字节硬顶       ║
                 ╚══════════════╤════════════════╝                          ║
                                ▼                                           ▼
                         ┌─────────────────────────────────────────────────────┐
                         │  TurnRequest(system_prefix, history, user_text...)  │
                         └─────────────────────────┬───────────────────────────┘
                                                   ▼
                                     EngineAdapter.stream_turn(req)
                                                   │（若触发 tool_calls）
                                                   ▼
                                      _invoke_tool(spec, parsed_args)
                                                   │
                                                   ▼
                                   ╔═══════════════════════════════╗
                                   ║  [Slot C] 工具输出裁剪脱敏器   ║  V1: f(x) -> x
                                   ╚══════════════╤════════════════╝
                                                  ▼
                                   working_history 与 pending_turns
```

| 预留插槽 | 精确接入点 | V2 目标契约签名 | V1 默认行为 |
|---|---|---|---|
| **Slot A — 检索候选去噪器** | `MemoryStore.search()` 之后（`_build_auto_recall_block` 内）以及 `Daemon._merge_memory_search_results()` 之后（`/api/memory/search`）。 | `(query: str, candidates: list[dict[str, Any]], char_budget: int) -> list[dict[str, Any]]` | 恒等透传 `candidates -> candidates`（沿用既有优先级排序与 480 字/配额归并）。 |
| **Slot B — `before_turn` 尾部预算闸门** | `Orchestrator._collect_before_turn_blocks()` 之后、构造 `TurnRequest` 之前（物理旁路冻结的 `system_prefix`）。 | `(working_history: list[dict[str, Any]], trailing_blocks: list[str], token_budget: int) -> tuple[list[dict[str, Any]], list[str]]` | `trailing_max_bytes=None` 保持不限总长；显式字节硬顶对召回/插件块连同分隔符整块准入或舍弃，保全原始用户文本、历史与 L0，未注册二代回调。 |
| **Slot C — 工具输出裁剪脱敏器** | `_invoke_tool(spec, parsed_args)` 返回之后、写入 `working_history` / `pending_turns` 之前。 | `(tool_name: str, tool_output: str, max_chars: int) -> str` | 恒等透传 `tool_output -> tool_output`。 |

**二代插槽必须遵守的三条安全不变量**：
1. **L0 绝对不可变不变量**：任何 Filter/Denoiser 严禁读取并改写 `FrozenPrefix.text` / `system_prefix` 或变更其 SHA-256 摘要；所有变换严格限定在尾部上下文或检索候选集内。
2. **Fail-Open 恒等兜底不变量**：任意插槽实现抛出异常、超时或返回非法结构时，必须无损降级为 V1 恒等透传 `f(x) -> x`（或安全长度截断），绝不中断对话或将原始堆栈写入 `turns`。
3. **非破坏性视图不变量**：插槽仅对瞬态提示词/检索视图（或显式脱敏副本）做变换，严禁原地篡改 SQLite 中已持久化的 `episodes` / `facts` 记录，且不得跨剧集泄漏未脱敏凭据。

---

## 3. 核心数据、事件、状态机与 L0 冻结 / SemVer 契约

### 3.1 引擎与工具协议（`shinobu_core.protocol.engine`）

所有推理后端均须满足 `@runtime_checkable` 协议 `EngineAdapter`：

```python
@runtime_checkable
class EngineAdapter(Protocol):
    name: str
    def stream_turn(self, req: TurnRequest) -> Iterator[TurnChunk]: ...
    def complete_json(self, system: str, prompt: str) -> dict[str, Any]: ...
```

*（可选鸭子类型取消钩子：`cancel_active_turns() -> int`，由 `Orchestrator.cancel_active_turns()` 转发调用。）*

| 数据类型 | 精确字段与默认值 | 契约说明 |
|---|---|---|
| `TurnRequest` | `episode_id: str`, `system_prefix: str`, `history: list[dict[str, Any]] = []`, `user_text: str = ""`, `tools: list[ToolSpec] = []`, `reasoning_effort: str = ""`, `attachments: Sequence[MediaAttachment] = ()`, `ephemeral: bool = False`, `cancel_event: Any = None` | 标准化单轮推理请求。第 `0` 轮携带 `initial_user_text` 与 `attachments`；工具续轮（`>=1`）传入 `user_text=""` 与 `attachments=()`。 |
| `TurnChunk` | `delta: str = ""`, `tool_calls: Sequence[dict[str, Any]] = ()`, `usage: dict[str, Any] \| None = None`, `done: bool = False` | 流式增量帧。每条 `tool_calls` 规范化为 `{"id", "name", "arguments"}`。 |
| `ToolSpec` | `name: str`, `description: str`, `parameters: dict[str, Any]`, `handler: Callable[..., str]` | `to_schema()` 返回不含 `handler` 的可 JSON 序列化声明；`__post_init__` 强校验非空 `name` 与可调用 `handler`。 |
| `MediaAttachment` | `kind: str`, `mime_type: str`, `filename: str`, `data_b64: str = ""`, `size_bytes: int = 0`, `local_path: str = ""` | 提供 `to_dict()` 与 `from_mapping(raw)`；拒绝空的 `kind`/`mime_type`/`filename` 以及负数或布尔型 `size_bytes`。 |
| `TurnCancelledError` | 继承自 `RuntimeError` | 在途轮次被显式取消时抛出；`Orchestrator.send_message()` 会在 `finally` 块附加 `.remaining_turns` 与 `.episode_id` 后重新抛出。 |

### 3.2 规范事件信封与 `HookBus` 实发事件全景

`shinobu_core.protocol.events.Event`（`@dataclass(frozen=True, slots=True)`）：
- 字段：`kind: str`、`payload: dict[str, Any] = {}`、`ts: float = time.time()`、`episode_id: str = ""`（`Orchestrator` 实发 ISO-8601 字符串问题详见 **LT-1**）。
- 辅助接口：`is_standard_kind`、`to_dict()`、`to_json()`、`from_dict(data)`。
- **8 种规范 `VALID_EVENT_KINDS`（`EventKind.ALL`）**：
  `state_changed`、`token_delta`、`mood_changed`、`bubble`、`tool_call`、`error`、`done`、`cancelled`。

*（说明：`bubble` 由 `HeartbeatLoop` 与 `POST /api/bubble` 产生；`cancelled` 由 `Daemon._publish_cancelled()` 捕获 `TurnCancelledError` 后发布——二者不由 `Orchestrator` 直接向 `HookBus` 发射。）*

**`HookBus` 实发事件完整对照表**：

| Hook 事件名 | 发射源 | 载荷类型与结构 | 返回值语义 |
|---|---|---|---|
| `state_changed` | `Orchestrator._transition_state` | `Event(kind="state_changed", payload={"from", "to"}, ts=<ISO>, episode_id)` | 忽略 |
| `token_delta` | `Orchestrator.send_message` | `Event(kind="token_delta", payload={"delta", "round"}, ts=<ISO>, episode_id)` | 忽略 |
| `mood_changed` | `Orchestrator._collect_tools`（`set_mood`） | `Event(kind="mood_changed", payload={"mood", "reason"}, ts=<ISO>, episode_id)` | 忽略 |
| `tool_call` | `Orchestrator.send_message` | `Event(kind="tool_call", payload={"id", "name", "arguments", "result", "ok", "error", "round"}, ts=<ISO>, episode_id)` — `arguments` 在事件发布与 SQLite `turns` 落库前共用同一份 `_redact_tool_arguments()` 脱敏副本（脱敏 `auth_token`/`api_key`/`password`/`secret`/`Authorization` 等凭据，实际调用工具仍传原值）。**注意**：入站 MCP 报错转为文本返回时 `ok` 仍为 `True`，联合流程须以领域回执而非 `tool_call.ok` 判成败。 | 忽略 |
| `error` | `Orchestrator.send_message` | `Event(kind="error", payload={"error"}, ts=<ISO>, episode_id)` | 忽略 |
| `done` | `Orchestrator.send_message` | `Event(kind="done", payload={"episode_id", "user_message", "text", "prefix_sha256", "tool_rounds", "mood"}, ts=<ISO>, episode_id)` | 忽略 |
| `before_turn` | `Orchestrator._collect_before_turn_blocks` | `dict`：`{"episode_id": str, "user_message": str, "messages": list[dict]}`（当显式设置 `before_turn_consume` 或启用 `trailing_max_bytes` 时附带可选 `"consume": bool`） | 消费（`list` 尾部追加项或含 `whisper_message` / `messages` 的 `dict`，见第 4.2 节） |
| `episode_consolidated` | `Orchestrator.sleep_and_consolidate` | `ConsolidationResult(episode_id, summary, new_facts, open_loops, journal_path, parse_failed)` | 忽略 |
| `episode_archived` | `Orchestrator.archive_and_reset`（含空闲自动归档） | `dict`：`{"episode_id", "summary", "closed_episode_id", "turn_count"}` | 忽略 |
| `fact_upserted` | `Daemon`（`POST /api/memory/facts`） | `dict`：`{"fact": dict, "episode_id": str}` | 忽略 |
| `memory_search` | `Daemon`（`GET /api/memory/search`） | `dict`：`{"query": str, "limit": int}` | 消费（返回 `list[dict]`，经 `_merge_memory_search_results` 配额去重合并） |
| `schedule_created` | `Daemon`（`POST /api/timemap`） | `dict`：`{"id", "trigger_at", "label", "payload"}` | 忽略 |

### 3.3 零 Token 伴侣状态机（`PetStateMachine`）

- **5 种规范状态（`VALID_STATES`）**：`idle`、`donut`、`sleepy`、`thinking`、`speaking`。
- **5 种规范情绪（`VALID_MOODS`）**：`calm`、`happy`、`smug`、`sleepy`、`annoyed`。
- **流转路径**：
  - 活跃对话：`idle` → `thinking` → `speaking`（首个 `token_delta`）→ `thinking`（工具续轮）→ `idle`（`done` / `error` / 剩余轮次归零的 `cancelled`）。
  - 零 Token 空闲演进（`HeartbeatLoop`）：`idle` → `donut`（`donut_after_sec = 180.0`）→ `sleepy` 且情绪置为 `sleepy`（`sleepy_after_sec = 900.0`），内部传 `touch_activity=False` 以免重置空闲计时。

### 3.4 L0 前缀冻结、尾插记忆工具与编排器常量

1. **L0 标记与确定性拼装（`shinobu_core.soul`）**：
   - 头标记常量：`L0_HEADER = "<!-- SHINOBU:L0_STATIC_PREFIX -->"`。
   - 段落顺序：`## SOUL`、`## STYLE`、`## USER`、`## MEMORY`，以及非空时追加的 `## YESTERDAY`；各段经 `normalize_markdown()` 统一去除 UTF-8 BOM、CRLF/CR → LF 并裁剪尾部空行。
2. **双层不可变物理锁**：
   - **内存层**：线程安全 `PrefixFreezer` 为每个剧集锁定唯一 `FrozenPrefix(episode_id, text, sha256, created_at)`，使用恒定时间 `hmac.compare_digest()` 校验 UTF-8 SHA-256；剧集进行中修改磁盘 `<home>/soul/*.md` 绝不改变当前前缀。
   - **数据库层**：SQLite 触发器 `episodes_immutable_prefix`（`BEFORE UPDATE OF prefix_text, prefix_sha256 ON episodes`）对任何篡改已落库前缀或哈希的更新直接 `RAISE(ABORT, ...)`。
3. **5 个内置尾插式记忆工具（`build_memory_tools`）**：
   `recall_memory`、`note_memory`、`set_mood`、`schedule_reminder`、`list_reminders` —— 严格挂在 `TurnRequest.tools` 与 `working_history` 尾部，绝不修改 `system_prefix`。
4. **`Orchestrator` 核心默认常量**：
   - `DEFAULT_MAX_TOOL_ROUNDS = 4`
   - `DEFAULT_AUTO_RECALL_LIMIT = 4`
   - `DEFAULT_AUTO_RECALL_MAX_CHARS = 480`
   - `history_limit = 50`（回放 `working_history` 时自动过滤落库的 `role == "tool"` 审计记录）
   - 构造函数默认 `inactivity_archive_sec = 0.0`（CLI/Daemon 默认由 `SHINOBU_EPISODE_IDLE_ARCHIVE_SEC` 设为 `1800` 秒）。

### 3.5 SemVer 与兼容性承诺

`shinobu-core` 遵循语义化版本（`MAJOR.MINOR.PATCH`）：
- **`1.x` 冻结稳定面**：`shinobu_core` 顶层导出、`ShinobuPlugin` 5 注册槽、`EngineAdapter`、`TurnRequest` / `TurnChunk` / `ToolSpec` / `MediaAttachment`、`Event` / `VALID_EVENT_KINDS`、`L0_HEADER` 格式、向后兼容的 SQLite schema 演进、以及出站 MCP `2024-11-05` 工具名。
- **`1.x` 次版本增量演进**：带默认值的可选 dataclass 字段、新增可选 Hook 事件、新 CLI 参数，以及默认恒等透传的 V2 Filter 注册入口。
- **`2.0.0` 破坏性变更窗口**：`Event.ts` 严格序列化统一、异步 `HookBus` 签名变更或旧别名移除。

---

## 4. 嵌合挂载点与异常降级矩阵

### 4.1 `entry_points("shinobu.plugins")` 插件挂载

外部扩展包在其 `pyproject.toml` 中声明入口点：

```toml
[project.entry-points."shinobu.plugins"]
my_extension = "my_pkg.plugin:create_plugin"
```

- **入口组常量**：`PLUGIN_GROUP = "shinobu.plugins"`（别名 `PLUGIN_ENTRYPOINT_GROUP`）。
- **实例化规则**：入口目标可以是模块（直接使用）、类（零参实例化）、无插件方法属性的可调用工厂函数（零参调用）或已实例化对象。
- **`ShinobuPlugin(Protocol)` 5 个可选注册槽** *（明确说明：**不存在** `register_providers` 槽位）*：
  1. `register_engines(kernel)` —— 直接调用 `kernel.register_engine(...)` 或返回 `Mapping[str, EngineAdapter] | Iterable[EngineAdapter]`。
  2. `register_tools(kernel)` —— 直接调用 `kernel.register_tool(...)` 或返回 `Mapping[str, ToolSpec] | Iterable[ToolSpec]`。
  3. `register_sensors(kernel)` —— 直接调用 `kernel.register_sensor(name, sensor)` 或返回 `Mapping[str, Any] | Iterable[Any]`（元素须具备 `.name` 属性）。
  4. `register_cli(subparsers)` —— 由内核暂存，并在解析 CLI 时经 `kernel.apply_cli(subparsers)` 延迟调用。
  5. `register_hooks(bus)` —— 在 `HookBus` 上订阅回调（`bus.on(event, handler, priority=100)`）。
- **可选生命周期与内置工具屏蔽属性**：
  - `close()`：`ShinobuKernel.close()` 时逐插件故障隔离调用。
  - `superseded_builtin_tools: str | Iterable[str]`：屏蔽同名的 `build_memory_tools()` 内置尾插工具。
    - **`set_mood` 不可屏蔽**（源码强制执行 `superseded.discard("set_mood")`）。
    - 屏蔽 `recall_memory` 时，会同步关闭内置 `_build_auto_recall_block()` 自动召回块。
  - **工具去重优先级**：`Orchestrator._collect_tools()` 先加载未被屏蔽的内置工具，再追加 `kernel.tools` 中不重名的工具；因此插件若要替换内置记忆工具，必须显式声明 `superseded_builtin_tools`。
- **审计记录**：每次发现/挂载均产出不可变 `PluginLoadRecord(name, status, error, source)`，其中 `status ∈ {"loaded", "disabled", "failed"}`、`source ∈ {"entry_point", "manual"}`。

### 4.2 `HookBus` 与 `before_turn` / `memory_search` 返回协议

- **触发顺序**：按 `priority` 升序（默认 `100`）、同优先级按注册 FIFO 顺序执行；`bus.on(...)` 返回幂等 `unsubscribe()` 退订回调。
- **`before_turn` 尾部注入返回结构**（`Orchestrator._collect_before_turn_blocks`）：
  - 入参字典：`{"episode_id": ep_id, "user_message": user_text, "messages": list(base_msgs)}`（启用 `trailing_max_bytes` 或显式设置 `before_turn_consume` 时附带 `"consume": bool`），其中 `base_msgs = [{"role": "system", "content": frozen_prefix}, *history, {"role": "user", "content": user_text}]`。
  - 返回 `dict` 含 `"whisper_message": {"content": "..."}`：提取 `whisper_message["content"]`。
  - 返回 `list`（或 `dict` 含 `"messages": [...]`）：**仅提取索引在 `len(base_msgs)` 之后新增的尾部元素**（支持含 `"content"` 的 `dict` 或 `str`）。
  - 提取出的非空去首尾空白文本经精确去重后拼装至 `initial_user_text`（若设置了 `trailing_max_bytes`，则连同分隔符与 `recall_block` 按 UTF-8 字节整块裁决），**绝不触碰** `system_prefix`。由于结构化来源（`name`/`metadata`）在进入模型前已扁平化为纯文本，下游写入、自编译与审批必须以原始 `done.user_message` 或可信调用上下文为准，严禁以拼接文本中的标签授予写权限。
- **`memory_search` 返回结构**：返回 `list[dict]` 候选条目列表；`Daemon._merge_memory_search_results()` 为插件命中保留 `k = min(len(hook_results), max(1, limit // 4))` 配额槽位，并按 `id` 与去空白 `content` 去重。

### 4.3 `EngineAdapter` 引擎注册表

内置工厂 `shinobu_core.engines.create_engine(name, **kwargs)` 支持：
- `mock`（`MockEngine`）
- `openai_compat` / `openai` / `ollama`（`OpenAICompatEngine`）
- `agy_sdk` / `agy-sdk`（`AgySdkEngine`，需可选扩展 `.[agy-sdk]`）
- `agy_cli` / `agy-cli`（`AgyCliEngine`）
- `hybrid`（`HybridRouterEngine`）

插件可通过 `kernel.register_engine(adapter, name=..., replace=True)` 注册自定义引擎适配器。

### 4.4 双向 MCP 桥接（`MCP_PROTOCOL_VERSION = "2024-11-05"`）

| 方向 | 入口与传输方式 | 协议与安全契约 |
|---|---|---|
| **出站（服务端）** | CLI `shinobu mcp-serve`（stdio）与 Daemon `POST /mcp`（HTTP JSON-RPC 2.0 + Bearer 鉴权） | stdio 支持 **NDJSON** 与 **`Content-Length`** 双帧自动识别（单帧上限 `MAX_FRAME_BYTES = 8 MiB`）。暴露 5 个工具（`OUTBOUND_TOOLS`）：`shinobu_bubble`、`shinobu_state`、`shinobu_recall`、`shinobu_chat`、`shinobu_remember`（**含写记忆工具，非纯只读服务**）。`LoopbackDaemonBackend` 强制校验回环地址并禁用 HTTP 代理，确保 Bearer Token 绝不离开本机回环。 |
| **入站（客户端）** | `McpClientManager` / `McpStdioClient` 读取 `<home>/mcp_servers.json` | 严格以 `shell=False` 启动子进程（绝不使用 `shell=True`），通过 `_which_without_cwd` 解析可执行文件以免疫当前工作目录（CWD）二进制劫持；经 `register_onto(kernel)` 将远端工具适配为 `mcp_<server>_<tool>` 格式的 `ToolSpec`。注：若远端 `initialize` 响应缺少 `protocolVersion`，客户端会以本地常量兜底并继续发送 `notifications/initialized`，集成方须显式检查 `McpServerStatus.protocol_version`。 |

### 4.5 CLI 扩展挂载

内置解析器（`shinobu_core.server.cli.build_parser`）注册 16 个核心子命令（`init`、`chat`、`sleep`、`serve`、`ui`、`pet`、`compat`、`mcp`、`mcp-serve`、`telegram`、`node`、`status`、`doctor`、`tts-gateway`、`avatar`、`intel`），随后调用 `kernel.apply_cli(subparsers)`。每个插件 CLI 注册函数都在独立 `try/except` 边界内执行，单个失败仅记日志并返回失败标签，绝不影响内置命令。

### 4.6 异常降级矩阵

| 故障 / 触发场景 | 隔离边界 | 运行时行为与降级策略 |
|---|---|---|
| 插件导入、实例化或 5 槽钩子抛异常 | `ShinobuKernel.discover_plugins` / `attach_plugin` | 捕获并记录日志，生成 `PluginLoadRecord(status="failed", error=...)`，其余健康插件与内核不受影响。 |
| 插件 `close()` 抛异常 | `ShinobuKernel.close` | 逐插件捕获并记录日志，继续清理其余插件。 |
| 设置 `SHINOBU_DISABLE_PLUGINS=1` 或 `SHINOBU_DISABLED_PLUGINS` | `discover_plugins` / `is_plugin_disabled` | 跳过发现（返回 `[]`）或将指定插件标为 `status="disabled"`，纯标准库裸核全功能运行。 |
| `HookBus` 监听器抛异常 | `HookBus.emit` | 通过 `logger.exception` 记录并跳过，后续监听器与核心会话流继续执行。 |
| 插件 CLI 注册函数抛异常 | `ShinobuKernel.apply_cli` | 记日志并将标签加入返回失败列表，所有内置 CLI 子命令保持正常。 |
| 心跳传感器抛异常 | `HeartbeatLoop.tick_once` | 按传感器粒度记录警告并跳过，不影响 Timemap 提醒、其他传感器及空闲状态演进。 |
| 工具执行抛异常或模型调用未知工具 | `Orchestrator.send_message` | 将错误封装为 `{"status": "error", ...}` JSON 字符串回传模型，同时发出 `tool_call` 事件（`ok=False`, `error=...`），对话不崩溃。 |
| 入站 MCP 服务启动失败、崩溃或超时 | `McpClientManager` / `McpStdioClient` | 记录至 `McpServerStatus(connected=False, error=...)`；工具包装器将远端 `isError` 或调用异常转为 `"MCP tool '<name>' error: ..."` / `"MCP tool error: ..."` 纯文本返回而非抛异常（**因此 `Orchestrator` 仍记 `tool_call.ok=True`**）。已注册闭包固定绑定原客户端实例，遇 EOF 后**不会自动重连**，须由宿主重新 `connect_all()` 并重新注册工具。 |
| `ModelComplexityClassifier` 超时（`600ms`）或报错 | `Orchestrator._resolve_turn_effort` | Fail-open 保持当前剧集思考档位，绝不阻塞或打断用户对话。 |
| 主动取消在途轮次（`cancel_event` / `POST /api/chat/cancel`） | `Orchestrator.send_message` + `Daemon` | 抛出 `TurnCancelledError`，跳过未完成轮次的 SQLite 落库，在 `remaining_turns == 0` 时恢复 `idle`，并发布 `Event(kind="cancelled")`。 |
| L0 前缀 SHA-256 不匹配或尝试 `UPDATE` 数据库前缀 | `PrefixFreezer.verify` 与 `episodes_immutable_prefix` | **严格 Fail-Closed**（抛 `ValueError` / SQLite `ABORT`），坚决守护 Prompt KV Cache 与灵魂完整性。 |
| 未配置 TTS 后端或上游不可达 | `Daemon`（`POST /api/tts`）与 `TTSRouter` | 返回 HTTP `503 {"error": "tts_unavailable"}`，对话、记忆与界面交互零中断。 |

---

### 4.7 原生外置前端插槽与前端 Harness 协议总览

浏览器整壳替换、皮肤、壁纸与 Live2D/VRM 舞台均是异步个人助手 Harness 的核心能力。`ui/frontend_slot.py` 提供纯标准库选源、安全静态路径、显式 MIME 和单字节区间解析。优先级为 `--frontend-dir` > `SHINOBU_FRONTEND_DIR` > 已激活 `<home>/frontend/manifest.json` > 内置控制台；manifest 损坏或无安全 index.html 时回退内置，`/ui` 永久保留为紧急入口。保留 API 不被静态文件遮蔽；静态资源支持 GET/HEAD 和分块 Range 206/416，保护 API 的 HEAD 返回 405。

前端负责交互与舞台，后端独占冻结 L0、检索、记忆、工具和轮次编排。任意聊天流或 `/events` 先到 cancelled，都应保留半截文本并解锁输入。既有立绘、TTS、`/v1`、主动气泡与桌宠/社区兼容口完整承接。可选下游聚合 API 返回 404 时，折叠为独立单核模式。

权威详尽的[前端 Harness 协议](FRONTEND_PROTOCOL_ZH.md)（[English](FRONTEND_PROTOCOL.md)）覆盖 daemon 全部现役端点、鉴权、LT-1/LT-5、完整前端代码与验收标准。协议文档及内联极简 `manifest.json` 模板按 **MIT** 开放，与运行源码 **PolyForm-Noncommercial-1.0.0** 分离。普通用户直接使用[前端换壳傻瓜指南](FRONTEND_GUIDE_ZH.md)。

---

## 5. 最小可跑拼装范例与排障速查

以下两段代码均零第三方依赖、完全离线可运行（`python -B`）。

### 5.1 纯裸核单用范例（`SHINOBU_DISABLE_PLUGINS=1`）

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

### 5.2 外部自定义插件挂载、`EngineAdapter`、`ToolSpec` 与 `before_turn` 尾部注入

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
    """最小 EngineAdapter：演示工具闭环与 L0 前缀绝对不可变。"""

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
    # 屏蔽内置 recall_memory（同步关闭内置自动召回块）；
    # 注意："set_mood" 受微内核硬保护，无法被屏蔽。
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
                    "role": "user",  # 仅提取 content 拼至 user_text 尾部；用 'user' 避免被误解为修改 L0。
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
        # L0 前缀跨轮字节一致；插件尾部块仅落在 user_text，绝不污染 system_prefix。
        assert req0.system_prefix.startswith(L0_HEADER)
        assert compute_sha256(req0.system_prefix) == compute_sha256(req1.system_prefix)
        assert "[Plugin Tail]" in req0.user_text
        assert "[Plugin Tail]" not in req0.system_prefix

        # recall_memory 已被屏蔽；set_mood 仍受保护保留；自定义 ping_status 已注册生效。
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

### 5.3 快速排障与集成避坑速查

1. **对 `Orchestrator` 事件调用 `Event.from_dict()` 报 `ValueError`**：
   `Orchestrator` 在 `Event.ts` 中写入 ISO-8601 字符串，而 `Event.from_dict()` 强制执行 `float(ts)`（见 **LT-1**）。反序列化前请用鸭子解析函数兼容 `int | float | ISO-8601 str`。
2. **自定义插件工具与内置记忆工具同名但未生效**：
   `Orchestrator._collect_tools()` 先加载未被屏蔽的内置工具，再按名跳过 `kernel.tools` 中的重复项。替换 `recall_memory`、`note_memory`、`schedule_reminder` 或 `list_reminders` 时，必须在插件上声明 `superseded_builtin_tools`；注意 `set_mood` 永久受保护不可屏蔽。
3. **`before_turn` 回调返回值未注入到 `TurnRequest.user_text`**：
   若返回 `list` 或 `{"messages": [...]}`, `Orchestrator._collect_before_turn_blocks()` 仅提取索引在 `len(ctx["messages"])` **之后**新增的尾部项。只修改原数组元素而不追加新元素不会产生注入——请向末尾追加新消息对象，或直接返回 `{"whisper_message": {"content": "..."}}`。
4. **对话中途编辑 `<home>/soul/*.md` 后提示词未变化**：
   属预期护 KV 行为——`PrefixFreezer` 与 SQLite `episodes_immutable_prefix` 触发器在单剧集内锁死 L0 前缀。请调用 `orch.archive_and_reset()` 或 `orch.sleep_and_consolidate()`（或 `/new` / `/sleep`）开启新剧集，新文件即自动冻结生效。
5. **挂载插件后首字延迟升高或提示词持续膨胀**：
   `HookBus.emit()` 为同步串行且无单处理器超时（**LT-2**），且 `before_turn` 默认不限尾部总长（**LT-3**）。请排查慢监听器、为插件内部网络调用加超时，并按需设置 `trailing_max_bytes`，在插件侧自限注入长度。
6. **模型调用 `set_mood` 更新了 `Orchestrator.mood`，但桌宠情绪未切换**：
   `PetStateMachine.apply_event()` 仅应用 5 个规范情绪值（`calm`、`happy`、`smug`、`sleepy`、`annoyed`），其余标签会被静默忽略（**LT-5**）。请将自定义情绪名收敛或映射至上述 5 个规范值。
