# 忍野忍前端 Harness 开放协议

<p align="center">
  <a href="FRONTEND_PROTOCOL.md">English</a> · <strong>简体中文</strong> · <a href="FRONTEND_GUIDE_ZH.md">零代码换壳指南</a> · <a href="PROTOCOL_ZH.md">底座协议</a> · <a href="README_ZH.md">README</a> · <a href="LICENSE">许可证</a>
</p>

> **契约基线**：`shinobu-core` **`v1.6.0`** · **作者**：[`琢玹 (zanex-dev)`](https://github.com/zanex-dev) · **源仓**：[`zanex-dev/shinobu`](https://github.com/zanex-dev/shinobu) · **运行环境**：Python `>=3.15`（`dependencies = []`）
> **双许可边界**：本仓公开协议规范文档（`*PROTOCOL*.md`）及 `FRONTEND_PROTOCOL*.md` / `FRONTEND_GUIDE*.md` 中的内联极简前端 `manifest.json` 模板（`{"active": true}`）按纯 [MIT](https://spdx.org/licenses/MIT.html) 条款开放，复制或再分发本协议规范、模板及其实质部分时须保留版权与许可声明。除上述白名单及自带声明的第三方材料外，其余全部文件均受 **`PolyForm-Noncommercial-1.0.0`** 非商业源码可见许可（[`LICENSE`](LICENSE)）约束；超出 Permitted Purpose 的使用须事先取得 zanex-dev 书面授权。
> **MIT 署名**：Copyright (c) 2026 zanex-dev。再分发时须保留版权与许可声明。

本文逐项对照 `server/daemon.py`、`server/cli.py`、`ui/frontend_slot.py`、`ui/avatar.py`、`cloud/tts_router.py`、`protocol/events.py`、`runtime/state_machine.py` 核验；这些路径均相对于 `shinobu_core/`。JSON 中的 ID、时间戳为示例值，不代表新增默认配置。

## 1. 一个助手 Harness，多种可替换舞台

忍野忍是**异步个人助手 Harness**。自由替换整个前端、换皮肤与动态壁纸、接 Live2D/VRM/差分立绘舞台是底座原生核心能力。浏览器、桌宠、Telegram 和社区前端共用同一套灵魂、剧集与记忆。

```text
浏览器 / Live2D / VRM / 2D 差分舞台 / 社区外壳
  输入、对话显示、动作表情、壁纸、按需语音
                  | Bearer HTTP + SSE
                  v
shinobu-core daemon（回环 HTTP + 原生外置前端插槽）
  编排器、取消、剧集、工具、终端审批
           |                |                |
      冻结 L0 灵魂      SQLite 记忆      EngineAdapter
      后端独占          日记与提醒       模型 / 云边节点
```

前端只负责交互与展示。**严禁**自行向助手提示词注入另一套本地向量记忆、动态世界书，修改冻结 L0，或重放一份与后端争夺事实来源的聊天历史。用户明确发起的灵魂/事实编辑通过下文的鉴权管理 API 完成。动态检索与工具结果仍在 L0 之后尾部追加。`/v1` 只提取最后一条用户消息，`system`/`developer` 消息不能覆盖 L0。

**Non-Goals**：伴侣舞台不强制堆叠复杂状态机调试器、遥测侧栏或运维面板。专业管理台应独立外挂，与伴侣壳解耦。换主题无需改引擎、记忆结构或编排器。

## 2. 原生外置前端宿主协议

### 2.1 选源优先级与 manifest

选源发生在 `DaemonServer` 构造时，改来源后需要重启守护进程。`shinobu ui` 优先复用已有端点，因此 `ui --start --frontend-dir` 只有在实际新启动 daemon 时才会使用该目录。

| 优先级 | 配置入口 | `source` |
|---|---|---|
| 1 | 非空 `--frontend-dir` / `select_frontend(explicit)` | `argument` |
| 2 | 非空 `SHINOBU_FRONTEND_DIR` | `environment` |
| 3 | 显式 `manifest_dir`，否则 `<home>/frontend`；其 `manifest.json` 包含字面量 `"active": true` | `manifest` |
| 4 | 外置配置缺省、未激活或无效 | 内置控制台 |

显式 `manifest_dir` 会替代 `<home>/frontend` 探测。高优先级目录无效时直接回退内置，不继续尝试低优先级来源。参数与环境变量来源无需 manifest，也不受其中 `active` 开关影响。`<home>` 默认取 `$SHINOBU_HOME` 或 `~/.shinobu`，可用全局参数 `shinobu --home <目录>` 覆盖。

最小前端模板（UTF-8 JSON 对象，MIT）：

```json
{"active": true}
```

宿主只读取 `active`。无需、也不解释入口文件名、资源列表、路由配置、版本号或 CDN 地址，入口始终为 `index.html`。`false`、缺少 active、`1`、`"true"` 都视为未激活。目录/manifest 不存在则未激活；读取、UTF-8、JSON 解析错误或顶层非对象时，以 `invalid manifest.json` 安全回退。

`select_frontend(explicit=None, *, home=None, manifest_dir=None)` 的返回结构如下：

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

选中候选的 `directory` 是展开并解析后的绝对路径。未激活或损坏 manifest 的返回值没有 `source`。选中目录缺少安全入口时保留 `source` 与 `directory`，便于诊断。所有 builtin 情形在 `/` 和 `/ui` 返回 `render_console_html()`。

下游 Python 宿主可直接复用 `ui.frontend_slot`。`DaemonServer` 新增可选关键字参数 `frontend_dir=None`、`frontend_manifest_dir=None`、`frontend=None`、`handler_cls=None`、`daemon_threads=True`。显式 `frontend` 被浅拷贝并优先于自动选源；调用方须提供合法选源字典。自定义 handler 继承 `_DaemonRequestHandler`，宿主实际采用该 handler，并设置 HTTP server 的 `daemon_threads`。这些扩展入口无需 monkey-patch，也不会放宽回环绑定限制。

### 2.2 保留路由与静态安全

| 永久保留路径 | 归属 |
|---|---|
| `/api/*` | 原生管理/伴侣 API，未知未来子路径也不能被静态文件遮蔽 |
| `/v1/*`、`/v1` | OpenAI 兼容命名空间 |
| `/health`、`/state`、`/events` | 鉴权健康、状态、事件流 |
| `/chat`、`/sleep`、`/mcp` | 鉴权 POST 入口 |
| `/ui` | **永远返回官方内置紧急控制台** |

保留检查会解码路径并归一化尾部斜杠，命名空间根也受保护。大小写敏感。同名静态文件不能接管这些路径；编码后的拼写并不是 API 路由别名。既有 API 分发去掉尾斜杠，query 不参与路由匹配。

external 模式下，非保留 GET 路径公开提供静态文件，无需 API token。`/` 映射 `index.html`，`/assets/a.js` 映射对应文件；不提供目录索引、子目录自动 index 或 SPA history fallback。缺失和不安全路径统一返回 **403**：

```json
{"error":"unsafe_or_missing_static_file"}
```

`static_file()` 先展开/解析根目录，再 `urlsplit` 与一次 `unquote`。拒绝 scheme/netloc、非 `/` 开头、`//` 开头、任意 `..` 路径段、反斜杠、冒号、NUL 和残留 `%`（因此双重编码穿越也被拒绝）。目标解析后必须仍在根目录内，且为已有普通文件；符号链接逃逸被拒绝。HTTP handler 校验原始请求目标，避免 Python HTTP 解析器先折叠 `//`。query 不参与文件定位。目录内所有文件包括 manifest 都可能公开访问，**不要放凭据、私密源码或个人数据**。

成功静态响应具有 `Accept-Ranges: bytes`、`Cache-Control: no-store`、`Connection: close`、准确的 `Content-Length` 和以下 MIME。GET 包括 Range 切片均按最多 64 KiB 分块读取，避免整个视频载入服务端内存。

| 扩展名 | Content-Type |
|---|---|
| `.html`、`.htm` | `text/html; charset=utf-8` |
| `.js`、`.mjs` | `application/javascript; charset=utf-8` |
| `.css` | `text/css; charset=utf-8` |
| `.json`、`.map` | `application/json; charset=utf-8` |
| `.svg` | `image/svg+xml; charset=utf-8` |
| `.png`、`.webp`、`.gif` | `image/png`、`image/webp`、`image/gif` |
| `.jpg`、`.jpeg`、`.ico` | `image/jpeg`、`image/jpeg`、`image/x-icon` |
| `.woff`、`.woff2`、`.ttf`、`.otf` | `font/woff`、`font/woff2`、`font/ttf`、`font/otf` |
| `.wasm` | `application/wasm` |
| `.vrm`、`.glb`、`.gltf` | `model/gltf-binary`、`model/gltf-binary`、`model/gltf+json` |
| `.mp3`、`.ogg`、`.wav` | `audio/mpeg`、`audio/ogg`、`audio/wav` |
| `.mp4`、`.webm` | `video/mp4`、`video/webm` |
| `.txt`、`.md` | `text/plain; charset=utf-8`、`text/markdown; charset=utf-8` |

扩展名大小写不敏感；显式映射优先于 Windows 注册表，确保 ES Module 不会被错判为 text/plain。其他类型才使用 `mimetypes.guess_type(name)[0]`，最后回落 `application/octet-stream`。

HEAD 支持外置静态文件与公开 `/`、`/ui`，只返回响应头，无 body。内置页面返回 200 text/html；API/其他保护路径即使携带 token，也直接返回 **405 空 body**。不要用 HEAD 探活或验证鉴权。

| Range 请求 | 响应 |
|---|---|
| 无 Range、空头、不支持/畸形头、多区间 | 200 完整文件 |
| 10 字节文件上 `bytes=0-3` | 206，`Content-Range: bytes 0-3/10`，长度 4 |
| `bytes=4-`、`bytes=-3`、`bytes=-30` | 同一文件分别取 `4-9`、`7-9`、`0-9` |
| end 超过 EOF | 截到末字节 |
| start >= size、start > end、后缀 `-0`、空文件上的有效区间 | 416，`Content-Range: bytes */<size>`，长度 0 |

结束下标为闭区间。`parse_single_byte_range()` 对忽略的头返回 None，对有效头返回 `(start,end)`，对不可满足区间抛 ValueError。HEAD 使用相同 Range 状态/头但不发字节。此 Range 契约只适用于外置静态文件，不适用于立绘/TTS API。

## 3. 浏览器鉴权与隐私

daemon 只绑定 `127.0.0.1`。CLI 默认端口是 **18790，不是 8765**；`--port 0` 使用系统分配端口。实际 URL 与 token 来自 `<home>/runtime/endpoint.json`，由可信本地命令 `shinobu ui`、`shinobu compat` 读取。随机 token 可能在重启后变化。远程反代应保留鉴权 HTTP/SSE，并让外壳与 API 同源。

前端必须读取 `#token=...`，保存至 `sessionStorage["shinobu_token"]`，立即通过 `history.replaceState` 只移除敏感 token 参数，保留其他非敏感 hash 参数。所有 API fetch 使用 `Authorization: Bearer <token>`。禁止写入 localStorage、普通 URL query、日志、分析平台或 CDN；脚本、字体、模型运行库、纹理和媒体全部本地打包，不加载外链 CDN 资源。

只有 **GET `/events?token=...`** 接受 query token，以兼容不能自定义 Header 的原生 EventSource；推荐用 §5.1 的 fetch 流式实现，全程 Bearer Header。`/api/avatar?token=...` 与 `/health?token=...` 都不能完成鉴权。图片/音频 URL 不得携带 token query。缺失或错误凭据返回 `401 {"error":"unauthorized"}`，附 `WWW-Authenticate: Bearer`。公开页面与静态响应不含私密运行状态。

模型输出、气泡、记忆与错误信息使用 `textContent` 展示，禁止直接拼进 HTML。持有 token 的前端具有管理 API 权限，因此只安装可信前端。

## 4. 完整 HTTP / SSE 线缆契约

下文所有端点除公开页/静态资源及指定 OPTIONS 外都需 Bearer。JSON 使用 UTF-8。常规 JSON/字节响应具有 no-store 与 Connection close。未知路由在鉴权成功后返回 `404 {"error":"not_found"}`。`/api/*` 没有通用跨域授权，请使用原生插槽或同源反代。

通用 JSON 规则：请求顶层必须是对象，并带 Content-Length（浏览器 fetch 自动处理）。普通请求上限 **1 MiB**，原生聊天上限 **224 MiB**，用于容纳 base64 附件。需要 body 时缺失/空 body -> `400 empty_body`；非法长度 -> `400 invalid_content_length`；负长度/超限 -> `413 body_too_large`；读取超时 -> `408 body_read_timeout`；非法 UTF-8/JSON -> `400 invalid_json`；数组/标量 -> `400 json_object_required`。下表错误标签默认表示 `{"error":"标签"}`，另有结构时单独说明。“可空 body”同时允许无 body 与 `{}`。

### 4.1 健康与 5 × 5 状态机

| 方法/路径 | 请求 | 成功响应 |
|---|---|---|
| GET `/health` | 无 | `{"status":"ok","pid":123,"episode_id":null,"heartbeat_running":true}` |
| GET `/state` | 无 | `{"state":"idle","mood":"calm","reason":"init","updated_at":"2026-12-08T00:00:00.000Z","idle_seconds":0.0,"episode_id":null}` |
| POST `/api/state` | 至少一个 `state`/`mood`，可选 reason | 更新后的同形快照 |

状态：`idle`、`donut`、`sleepy`、`thinking`、`speaking`。情绪：`calm`、`happy`、`smug`、`sleepy`、`annoyed`。25 种组合全部合法，任意合法状态之间都能转换，没有相邻状态限制。状态机对字符串 strip/lower；省略 mood 保留当前情绪，仅改 mood 保留当前状态。默认 reason 为 `api_update`。示例：`{"state":"donut","mood":"happy","reason":"user_action"}`。

400 错误包括 `state_or_mood_required`、`invalid_state`、`invalid_mood`、`invalid_reason`，或列出合法枚举的状态机错误消息。带 state 时发布 state_changed，仅 mood 时发布 mood_changed；即使值未变也可能发布 `changed:false`。

**LT-5 情绪漂移**：工具可发出 `warm`、`playful`、`curious`、`concerned`、`neutral` 等非规范值，宠物状态机会忽略。前端舞台可自行映射为 `happy`、`smug`、`calm`、`calm`、`calm`，或保留当前值。这是动画策略，不是服务端新增枚举。回写 `/api/state` 与 `/api/bubble` 时使用规范五值。

### 4.2 全局事件总线 GET `/events`

成功响应 200、`Content-Type: text/event-stream; charset=utf-8`、`Cache-Control: no-cache`、`Connection: close`、`X-Accel-Buffering: no`。初始注释为 `: connected\n\n`，空闲注释为 `: keepalive\n\n`，默认每 15 秒，构造参数最小 0.05 秒。注释不是消息。没有 id、重放游标或断线补发保证；默认订阅队列容量 256，满时可能丢掉旧事件。重连后按需重新读取 `/state` 与历史。

```text
event: token_delta
data: {"kind":"token_delta","payload":{"delta":"你好"},"ts":1796688000.25,"episode_id":"ep-example"}

```

Event 信封固定包含 `kind`、`payload`、`ts`、`episode_id`，episode_id 允许空字符串。未知扩展 kind 合法，前端应忽略或转交扩展处理，不得崩溃。

| kind | payload 与消费规则 |
|---|---|
| `state_changed` | 编排器可能只发 `from`,`to`；宠物转换包含 `from`,`to`,`prev_state`,`state`,`prev_mood`,`mood`,`reason`,`changed`,`updated_at`；快照通知也可能只有 `state`,`mood`,`episode_id` 加原因字段。按 `state ?? to ?? to_state ?? new_state` 取状态；没有状态字段不等于重置。 |
| `token_delta` | `delta` 为文本增量，每轮只从一个文本通道追加一次。 |
| `mood_changed` | 工具形式含 `mood`,`reason`；宠物形式含 `prev_mood`,`mood`,`state`,`reason`,`changed`,`updated_at`。应用 LT-5 映射。 |
| `bubble` | 主动气泡 text，常见 source/label，可带 mood/duration_sec/schedule_id/respect_quiet；不同生产者字段不同。与当前回复草稿分开显示。 |
| `tool_call` | 工具结果为 `id`,`name`,`arguments`,`result`,`ok`,`error`,`round`；审批通知采用下述另一种 payload。 |
| `error` | error 字符串。保留半截文本并解除失败轮输入锁；发出 SSE 200 后也可能发生错误。 |
| `done` | 正常完成字段为 `episode_id`,`user_message`,`text`,`prefix_sha256`,`tool_rounds`,`mood`；text 是最终完整文本，不是增量。 |
| `cancelled` | `{"cancelled":true,"remaining_turns":0}`，episode_id 在外层；即使没有 done 也必须终结该轮。 |

审批事件实际是 **`event: tool_call`**，不是新 kind。`payload.source == "approval_gate"`，phase 为 `approval_requested` 或 `approval_resolved`。请求阶段字段：`approval_id`,`action`,`target`,`detail`,`created_at`,`timeout_sec`,`expires_at`,`remaining_sec`,`status:"pending"`。决策阶段字段：`approval_id`,`approved`,`status`,`actor`,`reason`,`decided_at`，状态包括 approved/denied/timeout/cancelled。这些时间字段为 epoch 秒。审批只管云边终端命令，不介入推理引擎内部工具审批；伴侣舞台可将操作转交独立管理台。

**LT-1 时间戳兼容**：`Event.ts` 注解为 float，但编排器实发 ISO-8601 字符串。应按类型兼容 epoch 秒数值/数值字符串与 ISO 字符串，禁止把 ISO 直接 Number() 后视为有效时间。§5.1 完整 `timestampMs`、`readSSE` 实现还处理 UTF-8 分块、CRLF/LF/CR、多行 data、注释和 EOF 最后一帧。

重连采用指数退避，例如 1、2、4…30 秒。EventSource 不暴露 HTTP 状态，应在 error 后关闭，先带 Bearer 调用 **GET `/health`** 探活再重建。401 时停止自动重连，等待新凭据，避免无效 token 重连风暴。下面 fetch 参考实现无需 query token，并实现同一规则。

### 4.3 原生聊天、多模态附件与双通道取消

| 方法/路径 | 请求 | 成功 |
|---|---|---|
| POST `/chat`、POST `/api/chat` | text 或回退 message；stream 默认 true；allow_parallel 默认 true；可选 attachments | 规范 SSE Event，或非流式 JSON |
| POST `/api/chat/cancel` | 无需 body，作用于 daemon 全部活跃轮 | `{"ok":true,"cancelled":1}`，数字为发出取消信号的数量 |

text 缺省/null 时回退 message，否则 text 优先。有附件时允许空文本；非法 text 或无附件的空文本返回 `400 text_required`。非布尔 stream 按 true 处理，allow_parallel 使用 Python 真值，所以必须发送真正 JSON bool。allow_parallel:true 时主轮忙会创建 ephemeral 支线；false 时等待主聊天锁。单输入框前端应发送 false，并串行管理自身提交。

```json
{"text":"描述这张图","stream":true,"allow_parallel":false,"attachments":[{"kind":"image","mime_type":"image/png","filename":"sample.png","data_b64":"iVBORw0KGgo=","size_bytes":8}]}
```

上面的 base64 只演示线缆结构，真实图片须发送完整文件字节。每个附件的 kind/mime_type/filename 必须为非空字符串。data_b64/local_path 默认空字符串，size_bytes 默认 0，这三个字段 null 也会取默认。size_bytes 必须非负整数且不可为 bool。kind 没有固定枚举，服务端不验证 MIME 与实际内容一致，媒体能力取决于引擎。

`MAX_CHAT_ATTACHMENTS = 8`，`MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024`，后者是单附件解码后上限。服务器检查声明大小、剔除 base64 空白、严格验证 base64、检查解码长度，并以实际长度覆盖 size。没有 base64 时必须提供已有普通文件 local_path 且不超限。浏览器应从用户明确选择的文件读取 base64；浏览器本地路径不等于 daemon 本地路径。校验失败统一 `400 invalid_attachments`。

非流式成功示例：

```json
{"episode_id":"ep-example","text":"你好","events":[{"kind":"done","payload":{"text":"你好"},"ts":"2026-12-08T00:00:00Z","episode_id":"ep-example"}]}
```

此精简示例略去前序 events，真实响应包含该轮全部事件。非流式取消返回 `200 {"episode_id":"ep-example","text":"","cancelled":true,"events":[...]}`，半截文本需从已观察到的增量保留，不能用空 text 覆盖。异常非流式响应为 `500 chat_failed` 加 detail；流式异常发布 error，已开始的 SSE 不会改回 HTTP 500。无终态直接 EOF 是中断，不是成功。

**双通道 cancelled 收敛铁律**：同一轮事件会同时写入 POST 聊天响应流与全局 `/events`。无论哪个流先收到 cancelled，都须保留已生成半截文本、标记取消、解除输入锁，并让该轮动画回到 idle。不要等 done；取消没有成功 done。第二份取消必须幂等忽略。取消 HTTP 返回的计数只是请求确认，不是终态。remaining_turns >0 表示其他轮仍在进行，应刷新 `/state` 协调全局舞台，不能强制整个助手 idle。中止流式 fetch 也会设置该请求 stop event；全局取消请调用显式 API。

原生事件没有保证存在的 turn/request ID，episode_id 不是轮 ID。用各自请求流拥有自己的文本，禁止同时追加两路 token_delta；跨流取消按相同信封去重。全局总线由多客户端共享，真正并行客户端需自行处理关联边界。下面骨架适用于单个活跃本地输入，不承诺对任意并行客户端精确分轮。

### 4.4 剧集、历史与睡眠整理

整数字段 limit 会截到指定范围；非法整数返回 `400 invalid_limit`，空值用默认。

| 方法/路径 | 请求 | 200 响应与专项错误 |
|---|---|---|
| GET `/api/episodes?limit=8` | 默认 8，范围 1..50 | `{"active_episode":{"id":"ep-example","turn_count":2,"created_at":"..."},"recent_closed":[{"id":"ep-old","summary":"...","turn_count":4,"created_at":"...","closed_at":"..."}]}`；active 可为 null |
| GET `/api/turns?episode_id=ep-example&limit=50` | 默认当前剧集；limit 1..500 | `{"episode_id":"ep-example","turns":[{"id":1,"episode_id":"ep-example","role":"user","content":"你好","created_at":"..."}]}`；无活跃剧集则 null 与 [] |
| POST `/api/episodes/new` | 可空 body，summary 字符串，null 转空 | `{"ok":true,"status":"archived","closed_episode_id":"ep-example","turn_count":2}`；无活跃剧集为 status idle、closed_episode_id null、turn_count 0 |
| POST `/sleep`、POST `/api/sleep` | 可空 body，可选 date_str | `{"status":"consolidated","result":{...},"state":{...}}` |

new 不调用整理模型，快速归档并保留历史，下一条消息才打开新剧集。发布 reason episode_new 的 state_changed，含 archived_episode_id。summary 类型错误 -> `400 invalid_summary`；正在轮转或在途轮次无法排空 -> **409** error 消息，默认排空超时 5 秒；其他失败 -> `500 episode_reset_failed` 加 detail。失败时不能把 UI 当作已经清空。

sleep 的 date_str 可缺省/null/空，否则必须严格为真实日历日期 YYYY-MM-DD，非法 -> `400 invalid_date_str`。运行冲突或无活跃剧集 -> `409 {"error":"具体消息"}`；解析失败或未闭合 -> `409 {"status":"parse_failed"或"not_closed","result":{...}}`；其他异常 -> `500 sleep_failed` 加 detail。成功后状态/情绪均设 sleepy，并发布状态事件。result 包含 episode_id、summary、new_facts 列表、open_loops 列表、journal_path 字符串、parse_failed 布尔值；响应 state 是不额外带 episode_id 的宠物快照。

### 4.5 灵魂、日记、事实、搜索与提醒

| 方法/路径 | 请求/默认 | 成功 | 专项错误 |
|---|---|---|---|
| GET `/api/soul` | 无 | `{"files":{"SOUL.md":"...","STYLE.md":"...","USER.md":"...","MEMORY.md":"..."}}` | 文件缺失时内容为空串 |
| PUT `/api/soul/<name>` | name 必须是上述四个，body `{"content":"新内容"}` | `{"status":"saved","name":"STYLE.md","backup":"STYLE_v1.md","bytes":9}`，backup 可 null | 400 invalid_soul_file 加 allowed；invalid_content |
| GET `/api/journals` | 无 | `{"journals":[{"name":"2026-12-08.md","mtime":"...Z","content":"..."}]}`，按文件名/mtime 倒序 | 无日记时 [] |
| GET `/api/memory/facts?limit=100` | limit 1..500 | `{"facts":[fact]}` | 400 invalid_limit |
| POST `/api/memory/facts` | 非空 key/value，confidence 默认/null 0.8，可选 source_episode | `{"status":"saved","fact":fact}` | 400 invalid_key、invalid_value、invalid_confidence、invalid_source_episode 或存储校验消息 |
| DELETE `/api/memory/facts/<id>` | 正 ASCII 十进制 ID | `{"status":"deleted","id":1}` | 400 invalid_fact_id；404 fact_not_found |
| GET `/api/memory/search?q=donut&limit=20` | limit 1..100，q 空则 [] | `{"query":"donut","results":[result]}` | 400 invalid_limit |
| POST `/api/memory/compact` | 可空 body，dry_run 默认 true 预览，false 应用 | `{"status":"preview"或"applied"或"noop","result":{...}}` | 400 invalid_dry_run、compaction_engine_unavailable；409 memory_compact_conflict 加 detail；500 memory_compact_failed 加 detail |
| GET `/api/timemap?limit=100&include_done=true` | limit 1..500；include_done 为 1/true/yes 时启用，大小写不敏感 | `{"schedules":[schedule]}` | 400 invalid_limit |
| POST `/api/timemap` | 非空 trigger_at/label，payload 对象或 null | **201** `{"id":1,"trigger_at":"2026-12-09T09:00:00+08:00","label":"喝水","payload":{},"done":false}` | 400 invalid_trigger_at、invalid_label、invalid_payload 或存储校验消息 |
| DELETE `/api/timemap/<id>` | 正十进制 ID | `{"status":"deleted","id":1}` | 400 invalid_schedule_id；404 schedule_not_found |

**L0 按单剧集冻结**。保存灵魂文本会留版本备份并原子替换文件，不会改写活跃剧集前缀。用户需执行 `/api/episodes/new` 或成功 `/sleep` 关闭该剧集，下一轮才读取新文件；MEMORY.md 同样如此。不要在用户聊天时私自重置剧集。

fact 示例：

```json
{"id":1,"key":"favorite_snack","value":"donut","confidence":0.8,"source_episode":"ep-example","updated_at":"2026-12-08T00:00:00Z"}
```

按 key upsert。confidence 接受可转有限数值的输入，拒绝 bool，截到 [0,1]。source_episode 缺省取活跃剧集或空串；更新时显式空串会保留已有来源。事实按更新时间、ID 倒序。搜索含事实与历史轮次，标准字段有 source（fact/turn）、id、content、episode_id、timestamp、score、match_mode（fts5/like），另有事实 key/value/confidence 或轮次 role。插件可添加异构字段；归并按 ID 或去空白内容去重并给插件保留部分配额。不要强制每项都是 fact，也不要把分数当作跨来源概率。

compact result 字段：applied、dry_run、summary、before_chars、after_chars、backup_path（字符串/null）、updated_facts、removed_fact_ids、preview_memory_md。preview 会调用整理引擎但不应用；apply 是新请求，不是提交上一份预览的 token。并发修改可能返回 409，应重新预览再重试。成功应用发布 reason memory_compacted 的 state_changed，含前后长度和事实增删数量。

schedule 与 POST 响应同形。GET 按未完成优先，再按 trigger_at、ID 排序。应传带时区 ISO-8601；当前创建接口只严格验证非空字符串，不严格验证 ISO 格式。没有 PATCH 或标完成 HTTP 路由，前端不得编造。

### 4.6 立绘、按需语音与社区外壳

#### GET `/api/avatar?state=idle&mood=calm`

强制 Bearer Header，不支持 query token。state/mood 缺省或空时取当前快照；未知标签归一为 idle/calm，不返回 400。成功为 **200 图片字节**，不是 JSON；带 `X-Shinobu-Avatar-Pack`、`X-Shinobu-Avatar-State`、`X-Shinobu-Avatar-Mood`、正确 MIME 与 no-store。

解析优先级：显式 `AvatarResolver(avatar_dir=...)`、SHINOBU_AVATAR_DIR、`<home>/avatars/active.json`、内置 SVG。daemon 不传显式目录。包 manifest 包含 name 与 states 映射；依次查 `<state>_<mood>`、state、idle，最后使用 builtin_svg。路径相对包目录，拒绝穿越/符号链接逃逸，仅接受 .svg/.png/.webp/.gif。缺失、损坏、不安全或读取失败时回落 SVG。立绘 manifest 与前端 manifest 是两种独立配置。

```json
{"name":"custom","states":{"idle":"idle.png","speaking_happy":"speaking_happy.webp","sleepy":"sleepy.svg"}}
```

```text
<home>/avatars/active.json       {"active_pack":"custom"}
<home>/avatars/custom/manifest.json
<home>/avatars/custom/idle.png
```

导入命令：`shinobu avatar --source ./my_avatars --name custom`，支持 --json。直接运行 shinobu avatar 扫描默认来源；--force 允许带备份覆盖。此命令改立绘，不改前端外壳。浏览器必须 fetch 带 Header，再转 Blob/ObjectURL：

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

舞台需串行处理或取消过期的立绘请求，避免旧响应覆盖新表情。

#### POST `/api/tts`

请求 `{"text":"你好","mood":"calm","fmt":"ogg_opus"}`。text 非空，否则 `400 text_required`。mood 默认/null 为 calm，fmt 默认/null 为 ogg_opus。mood/fmt 非字符串返回 `400 invalid_mood`/`invalid_fmt`。支持 ogg_opus（别名 opus/ogg）、mp3（mpeg）、wav（wave/linear16/pcm），未知字符串格式回退 Ogg Opus。mood 是语音风格提示，不受规范五情绪枚举限制。

成功为 **200 原始音频**，Content-Type 通常为 audio/ogg、audio/mpeg、audio/wav，带 `X-Shinobu-TTS-Provider`。路由依次尝试在线 TTS worker（优先 role colab_gpu）、已配置 GCP TTS、已配置 OpenAI 兼容回落网关。provider 为 worker:<id>、gcp:<voice>、fallback。上游有效 Content-Type 可优先于请求 fmt，不要只按请求值判断音频格式。

无可用语音返回 **503 `{"error":"tts_unavailable"}`**，可能带 detail。此时静默保留文字，继续正常交互，禁止把输入框锁在“等语音”。其他错误：400 invalid_tts_request 加 detail；500 tts_failed 加 detail。语音按需请求，daemon 不会自动逐 token 播放。

只保留一个播放通道。新一句话/取消时中止旧 TTS 请求、停止旧音频、revoke 旧 ObjectURL。口型可把解码音频接入 Web Audio AnalyserNode，用 RMS 音量驱动嘴型；首次播放/恢复 AudioContext 由用户手势触发，结束、错误、取消时嘴型归零。

`shinobu tts-gateway` 启动独立可选网关，默认 `127.0.0.1:18791`，提供 `/v1/audio/speech`；**这不是 daemon 的路由**。安装既有 tts-edge 可选依赖可使用免费 Edge 语音回落。必须在启动 daemon **之前**设置 `SHINOBU_TTS_FALLBACK_URL=http://127.0.0.1:18791`，才能让 `/api/tts` 接入。--set-upstream URL、--clear-upstream、--show-upstream 操作 `<home>/tts/upstream.json` 后退出，之后需另行运行网关。GCP 凭据仅留后端，严禁塞进前端。

#### 社区兼容与主动气泡

| 方法/路径 | 契约 |
|---|---|
| GET `/api/compat` | 保留 openai_base_url、model:"shinobu"、api_key、events_url、bubble_url、mcp_config_exists、mcp_config_path、frontends；增量增加 avatar_url、tts_url、frontend 选源字典 |
| GET `/v1/models` | `{"object":"list","data":[{"id":"shinobu","object":"model","created":1796688000,"owned_by":"shinobu-core"}]}` |
| POST `/v1/chat/completions` | `{"model":"shinobu","messages":[{"role":"user","content":"你好"}],"stream":false}`，默认非流式 |
| POST `/api/bubble` | 非空 text，可选 mood/duration_sec/source/label/schedule_id/respect_quiet |

compat 包含实际 token（api_key）与配置文件路径，属于私密接口。frontends 复数保留 Project AIRI 与 Open-LLM-VTuber 两个推荐描述，字段 id/name/provider/url，ID 为 airi、open_llm_vtuber，provider 为 OpenAI Compatible；不是选中的外壳。frontend 单数才是原生插槽状态。

`/v1/chat/completions` 只提取最后一个精确 role user 的消息文本。content 可为字符串或字符串/文本片段列表，片段 type 为 text/input_text 并带 text。忽略图片、旧历史、system/developer 提示、工具与生成控制参数。model 仅为响应标签，不会热切引擎。附件用原生 /chat，热切模型用 /api/engine/model。

非流式成功：

```json
{"id":"chatcmpl-example","object":"chat.completion","created":1796688000,"model":"shinobu","choices":[{"index":0,"message":{"role":"assistant","content":"你好"},"finish_reason":"stop"}],"usage":{"prompt_tokens":0,"completion_tokens":0,"total_tokens":0}}
```

流式为 OpenAI SSE：`data: <JSON>\n\n`，没有 event 字段。先发 assistant role 与空 content，再发内容增量，最后空 delta、finish_reason stop，接 `data: [DONE]\n\n`。chunk 字段为 id、object:"chat.completion.chunk"、created、model、choices:[{index:0,delta,finish_reason}]，与原生 Event 信封不同。流式取消发送 `data: {"cancelled":true}` 再 [DONE]，非流式取消为 `200 {"cancelled":true}`；全局 /events 仍发布规范 cancelled。

无可用用户文本：`400 {"error":{"message":"messages must include a non-empty user message","type":"invalid_request_error","code":"messages_required"}}`。聊天异常 code chat_failed、type server_error，流式前用 500，开始后用 data 错误帧。鉴权和 body 解析错误仍用 daemon 通用错误结构。

`OPTIONS /v1` 与 `/v1/*` 是无鉴权 CORS 预检。允许 Origin 时 **204 空 body**，Access-Control-Allow-Origin 回显来源，Vary Origin，允许方法 GET, POST, OPTIONS，允许头 Authorization, Content-Type，Max-Age 600。允许 HTTP localhost/127.0.0.1（可带端口、路径空或 /）、字面量 null、非空 app:// 与 tauri:// 桌面来源。HTTP 来源不得含 userinfo、query、fragment、非根路径；HTTPS 与 IPv6 不在此白名单。拒绝 Origin 时 **403 origin_not_allowed**。实际 /v1/* 响应只对合法来源附跨域头，并仍需 Bearer。其他 OPTIONS 路径返回 404，CORS 不是鉴权。

气泡示例：

```json
{"text":"该喝水啦","mood":"happy","source":"external","label":"water","respect_quiet":true,"duration_sec":4}
```

source 默认 external，仅 external/task 合法。label/schedule_id 必须字符串，respect_quiet 必须 bool，duration_sec 必须有限数值 >0 且不为 bool。提供 mood 时须非空且能通过宠物情绪校验。成功返回 `{"ok":true,"event":<bubble Event>,"state":<带 episode_id 的快照>}`。400 错误为 text_required、invalid_source、invalid_label、invalid_schedule_id、invalid_respect_quiet、invalid_mood、invalid_duration_sec 或情绪校验消息。respect_quiet 等元数据交给消费者执行，不能假定 POST 本身已抑制显示或把气泡写入聊天历史。

`shinobu compat`（支持 --json）打印 OpenAI Base URL、模型、API Key、事件、气泡、MCP 配置及新增立绘/TTS URL；无健康 daemon 时退出 1。将其中 base URL/key/model 填进 Project AIRI、Open-LLM-VTuber 或 SillyTavern（傻酒馆）。`shinobu pet` 启动可选 PySide6 悬浮桌宠，同样消费 HTTP/SSE、立绘与 TTS。原生外置浏览器前端无需 PySide6，也不新增 Python 第三方依赖。

### 4.7 引擎热切

| 方法/路径 | 请求 | 成功与错误 |
|---|---|---|
| GET `/api/engine` | 无 | 下述能力与状态字段 |
| POST `/api/engine/model` | `{"model":"model-id"}`；空串将 model 设 None | `{"ok":true,"engine":"...","model":"model-id","previous_model":"..."}`；400 model_switch_unsupported、invalid_model |
| POST `/api/engine/route` | `{"mode":"auto"}` | `{"ok":true,"engine":"...","mode":"auto","previous_mode":"...","online_brain_workers":[]}`；400 route_switch_unsupported、invalid_route_mode，可能带 detail |
| POST `/api/engine/reasoning` | `{"reasoning_effort":"high"}` 或 effort 别名，前者存在则优先 | `{"ok":true,"engine":"...","reasoning_effort":"high","previous_reasoning_effort":"..."}`；400 reasoning_switch_unsupported、invalid_reasoning_effort，可能带 detail |

显示控制项前先读取能力。GET 固定字段：engine、model、supports_model_switch、route_mode、supports_route_switch、reasoning_effort、supports_reasoning_switch、last_route、cloud_fallback_engine、online_brain_workers。空值通常为 ""，last_route 可 null。有分类器时增添 reasoning_mode、effective_reasoning_effort、episode_reasoning_effort、classifier；classifier 含 enabled、backend、min_effort、max_effort、has_api_backend、has_agy_backend、api_model、ema_ms、last_classification。

route 由引擎决定，hybrid 规范值为 auto/local/cloud。reasoning 支持 minimal/low/medium/high/max，min/med 分别归一为 minimal/medium；null、空、auto/default/none/off 清除手动设置，字符串 strip/lower。具体引擎 setter 可拒绝值。route/reasoning 更新发布 reason engine_route_changed/engine_reasoning_changed 的状态通知；model 只直接返回 JSON。推理设置保存至 `<home>/runtime/reasoning_effort.json`。禁止只改前端标签却不调用后端。

### 4.8 MCP

| 方法/路径 | 请求 | 响应 |
|---|---|---|
| GET `/api/mcp` | 无 | config_path、config_exists、config_error、mounted_tools 列表、servers 列表 |
| POST `/api/mcp/probe` | 可空 body，内部不使用额外字段 | ok、elapsed_ms、config_error、servers 探测结果；连接失败仍可为 HTTP 200 |
| POST `/mcp` | HTTP JSON-RPC 2.0 对象 | 普通响应 200，通知 **204 空 body** |

配置位置 `<home>/mcp_servers.json`。配置 server 字段 name/command/args/disabled/timeout_sec；探测项字段 name/connected/disabled/tools（名称列表）/tool_count/error/elapsed_ms。禁用项不会连接；probe 创建并关闭自己的客户端，不会热挂载工具。前端须读 config_error 与各项 error，不能只看 HTTP 200。

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
```

```json
{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05","capabilities":{"tools":{}},"serverInfo":{"name":"shinobu","version":"0.1.0"}}}
```

支持 initialize、ping、tools/list、tools/call。先 tools/list 获取 schema，再用 `params:{"name":"...","arguments":{...}}` 调用。普通工具结果为 `result:{"content":[{"type":"text","text":"..."}],"isError":false}`，执行失败可能用 isError true。未知方法 RPC -32601，非法请求 -32600，非法参数/工具 -32602。HTTP 入口 jsonrpc 缺失/非 2.0 -> **400 RPC -32600**；body 失败使用通用 HTTP 错误。其他 RPC 业务错误通常在 HTTP 200 内，须检查两层。没有批量 JSON-RPC 入口或 GET /mcp 工具列表路由。

### 4.9 云边节点、审批与开发情报

| 方法/路径 | 请求 | 成功与错误 |
|---|---|---|
| GET `/api/workers?include_expired=true` | 默认 false；1/true/yes 启用 | `{"workers":[worker],"count":1}` |
| POST `/api/workers/register` | 非空 worker_id/role/base_url；可选 capabilities:[]、token:""、ttl_sec:45.0、meta:{} | `{"status":"registered","worker":worker}`；400 校验标签见下文 |
| POST `/api/workers/heartbeat` | worker_id 必填，可选对象 meta | `{"status":"ok","worker_id":"edge-1","worker":worker}`；400 worker_id_required、invalid_meta；404 worker_not_found 加 worker_id |
| DELETE `/api/workers/<id>` | 非空、不能带 / | `{"status":"unregistered","worker_id":"edge-1"}`；400 invalid_worker_id；404 worker_not_found 加 worker_id |
| GET `/api/approvals` | 无 | `{"pending":[request],"count":1}`，request 字段见 §4.2 |
| POST `/api/approvals/<id>/decide` | `{"approved":true,"actor":"web"}`，actor 缺省/null 为空 | `{"status":"decided","approval_id":"...","approved":true,"actor":"web"}`；400 invalid_approval_id、approved_bool_required、invalid_actor；404 approval_not_found 加 approval_id |
| GET `/api/intel` | 无 | `{"enabled":false,"target_hour":9,"last_date":null}`；无 sensor 时 **503 intel_unavailable** |
| POST `/api/intel/digest` | 可空 body，full/push 默认 false，必须 bool | 下述 digest；400 invalid_full/invalid_push；503 intel_unavailable；500 intel_digest_failed |

worker 注册示例：`{"worker_id":"edge-1","role":"edge","base_url":"http://127.0.0.1:9001","capabilities":["terminal"],"ttl_sec":45,"meta":{}}`。capability 必须字符串；null capabilities/meta/token 按空值。ttl_sec 可转有限数值且 >0，拒绝 bool。URL 必须 HTTP/HTTPS、含有效主机/端口。注册错误标签：worker_id_required、role_required、base_url_required、invalid_capabilities、invalid_token、invalid_ttl_sec、invalid_meta、invalid_worker（含 detail）。

worker 响应字段：worker_id、role、base_url、capabilities、has_token、ttl_sec、last_seen、age_sec、online、expired、meta，不返回 token。时间为 epoch 秒。在线状态按心跳 TTL 过期，注册 200 不代表永久在线。审批须用户明确决定，不能因动画事件自动提交 approved。approval_id 不可空或带斜杠。

digest 示例：`{"ok":true,"has_updates":false,"is_baseline":true,"date":"2026-12-08","text":"...","sections":{"docs":[],"releases":[],"official_forum":[],"community":[]},"errors":{}}`。full true 忽略水位且不标已读，false 推进成功来源水位。push true 且有文本时发布 source briefing、label dev_intel_manual 的气泡。每日采集默认关闭，SHINOBU_INTEL_ENABLED=1 开启，SHINOBU_INTEL_HOUR 默认 9。每日关闭不影响手动 digest；GET 快照不触发采集。

### 4.10 可选聚合路由优雅降级

`GET /api/suite/pulse` 是可选下游聚合接口示例，**不是裸核端点**。鉴权探测返回 404 时自动折叠对应视图，继续独立单核聊天；不得报错卡死、无限遮罩或反复轮询缺失接口。401 表示凭据问题，不代表扩展缺失。其他可选宿主接口遵循同样规则。

## 5. AI Agent 端到端构建与二改

### 5.1 模式 A：整壳替换

无需 npm 构建或 Python 前端包。创建：

```text
my-frontend/
  manifest.json
  index.html
  app.js
```

manifest.json 使用 §2.1 的 active 模板。完整 index.html：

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

完整 app.js（文本只取聊天响应，全局事件流负责舞台/气泡与取消；包含 LT-1 解析、SSE EOF flush、指数退避、401 停重连及双通道取消去重）：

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

启动 `shinobu serve --frontend-dir /path/to/my-frontend`，另开终端执行 `shinobu ui`；也可 `shinobu ui --start --frontend-dir /path/to/my-frontend`。保持运行 daemon 的终端开启。401 后重新 shinobu ui，或输入新 token 点 Connect。骨架管理单个本地活跃输入；完整聊天客户端还应在启动/重连时读取 `/api/turns`，并按用户需要提供明确可控的历史与灵魂管理入口。

### 5.2 模式 B：皮肤、布局与动态壁纸

通过本地 CSS 变量 --bg/--fg/--accent 换肤，调整布局时保持鉴权和终态处理。小体积本地视频放在静态目录，使用 `<video src="/media/wallpaper.mp4" muted loop playsinline autoplay>`；宿主 Range/206 支持拖动播放，不把整个视频塞进服务端内存。提供静态海报与减少动态选项；浏览器自动播放规则仍然有效。

大体积用户自选壁纸强烈建议 **浏览器 IndexedDB + ObjectURL**：把用户选择的 File/Blob 存入 IndexedDB，重载时取回并 createObjectURL，替换/卸载时 revoke 旧 URL。不要把大体积 base64 写进 localStorage，不要作为助手附件提交，也不要自动复制到 daemon 磁盘。壁纸是本地展示设置，不影响记忆或 L0。

### 5.3 模式 C：Live2D / VRM / 2D 差分舞台

所选模型运行库和素材本地打包，并遵守各自许可。state_changed 映射待机/思考/说话/甜甜圈/困倦动作，mood_changed 映射五情绪表情并应用 LT-5 别名；token_delta 可触发轻量说话动画；bubble 单独显示主动气泡，不伪造聊天轮次。用 Bearer fetch `/api/avatar` 再 Blob/ObjectURL 叠加差分图；按完整语句或有限句子调用 `/api/tts`，以 Web Audio 能量驱动口型，始终单通道播放。模型/TTS 失效仍能文字聊天。

cancelled 停止该轮口型/音频，保留半截文本、解锁输入、收敛舞台；其他在途轮按 `/state` 协调。卸载时释放 WebGL 资源、音频节点、fetch reader 与 ObjectURL。伴侣舞台可隐藏全部维护控制项，用 `/ui` 链接进入管理。

## 6. AI 交付自检清单（Acceptance Checklist）

1. 实测参数 > 环境变量 > 显式 manifest 目录 > home manifest > 内置优先级；损坏 manifest/入口安全回退。
2. /ui 恒定内置；/api/*、/v1/* 与全部精确保留路由不能被同名文件遮蔽。
3. 穿越、双编码、//、反斜杠、冒号、NUL、缺失文件和 resolve 逃逸均拒绝，绝不读取根目录外文件。
4. .js/.mjs、CSS、SVG、WASM、VRM MIME 正确；模块无需外链 CDN 即能运行。
5. 静态 GET/HEAD、206 精确切片、416 Content-Range 均通过；API HEAD 405；大文件分块读取。
6. fragment token 立即移到 sessionStorage 并从地址栏移除，保留其他 hash；API 全用 Bearer，无 localStorage/日志/普通 query 泄漏。
7. SSE 能处理 UTF-8 分块、LF/CRLF/CR、注释、EOF、未知事件与 LT-1 数值/ISO 时间；401 停止重连直到更新凭据。
8. 每个增量只追加一次；done/error/EOF 都收敛；任一路 cancelled 保留半截、解锁并忽略另一份取消。
9. 立绘带 Header 后转 Blob URL 并回收；TTS 503 仍可文字聊天；新播放/取消不叠音。
10. 可选聚合接口鉴权后 404 自动折叠；关闭插件仍可独立运行。执行任务要求的插槽、daemon、控制台、白帽门禁与裸核回归，并报告实际退出码。
