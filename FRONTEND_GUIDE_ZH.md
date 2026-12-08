# 30 秒给忍野忍换个样子

[English](FRONTEND_GUIDE.md) · [简体中文](FRONTEND_GUIDE_ZH.md) · [AI/开发者完整协议](FRONTEND_PROTOCOL_ZH.md) · [README](README_ZH.md)

忍野忍的前端可以像手机主题一样换：换界面、换壁纸、换动态角色、换桌宠。换外观会保留后端的灵魂和记忆；任何时候访问 **`/ui`**，都能回到官方保底页面。

开始前只需安装好 `shinobu-core`，使用 Python 3.15 或更新版本，并准备一个含 **`index.html`** 的前端文件夹。下载包可能把可用文件夹叫作 dist，选直接放着 index.html 的那一层。不要双击打开 index.html，让忍野忍替你打开。

## 1. 三种换壳方法，任选一种

以下使用默认资料目录 `~/.shinobu`。如果你平时用了其他目录，在 shinobu 后、子命令前加 `--home 你的目录`。运行助手的终端要保持开启。已有助手运行时，先到**启动它的那个终端**按 Ctrl+C，再用新参数启动；否则 `shinobu ui --start` 会继续复用旧助手。

### 方法一：最省事，以后启动都用这个壳

把前端文件夹里的内容复制进 `~/.shinobu/frontend/`。最后应长这样：

```text
~/.shinobu/frontend/
  index.html
  app.js          （你的前端用到时才需要）
  manifest.json
```

Windows PowerShell（把 D:\my-frontend 换成你下载的文件夹）：

```powershell
New-Item -ItemType Directory -Force "$HOME/.shinobu/frontend"
Copy-Item -Path 'D:\my-frontend\*' -Destination "$HOME/.shinobu/frontend" -Recurse
notepad "$HOME/.shinobu/frontend/manifest.json"
```

macOS/Linux（替换 /path/to/my-frontend）：

```bash
mkdir -p "$HOME/.shinobu/frontend"
cp -R /path/to/my-frontend/. "$HOME/.shinobu/frontend/"
nano "$HOME/.shinobu/frontend/manifest.json"
```

把 manifest.json 保存成以下内容，使用 UTF-8 纯文本：

> **许可提示**：仅下方内联极简 `manifest.json` 模板（`{"active": true}`）按仓根 [`LICENSE`](LICENSE) 的 Dual-License Scope 采用 MIT 许可；本指南其余正文与全部实现代码均适用 `PolyForm-Noncommercial-1.0.0`。

```json
{"active": true}
```

然后两种系统都执行：

```text
shinobu ui --start
```

浏览器会打开你的新壳，以后重新启动助手也会继续使用。想停用，只需把 true 改成 false，再重启助手。无需修改任何灵魂或记忆文件。

### 方法二：临时试玩，不改长期设置

PowerShell：

```powershell
shinobu ui --start --frontend-dir 'D:\my-frontend'
```

macOS/Linux：

```bash
shinobu ui --start --frontend-dir /path/to/my-frontend
```

也可以分两个终端启动。终端一：

```text
shinobu serve --frontend-dir /path/to/my-frontend
```

终端二：

```text
shinobu ui
```

Windows 请将 /path/to/my-frontend 换成 `'D:\my-frontend'`。这种方法即使没有 manifest.json 也能使用，不会修改长期设置。

### 方法三：给当前终端指定一个文件夹

PowerShell：

```powershell
$env:SHINOBU_FRONTEND_DIR = 'D:\my-frontend'
shinobu ui --start
```

macOS/Linux：

```bash
SHINOBU_FRONTEND_DIR=/path/to/my-frontend shinobu ui --start
```

优先级很简单：**命令里指定的目录 > 环境变量 > 长期 manifest 设置 > 官方页面**。缺少 index.html 会安全回到官方页面。换来源后需要重新启动助手，单纯刷新浏览器不会重新选来源。

## 2. 不会写代码？直接把下面一段发给 AI

Codex、Claude、Antigravity、Cursor 都可以。让 AI 能读到这个仓库，把方括号里的愿望换成自己的即可。**不要把真实访问 token 发给 AI**。让 AI 在独立前端文件夹里交付，再用方法二试用。

### 我要全新风格换壳

```text
先阅读本仓库 FRONTEND_PROTOCOL_ZH.md，在独立目录 ./my-frontend 为忍野忍
制作完整替换前端，包含 index.html、app.js，以及 {"active": true} 的 manifest.json。
我的风格愿望：[温暖夜间房间，大角色，简单聊天抽屉]。
兼顾电脑与手机。严格按协议处理 token、聊天、事件和停止按钮。
任一路收到 cancelled 都要保留半截回答、解锁输入。保留 /ui 紧急入口。
所有资源本地打包，不用外链 CDN。不要改后端、灵魂、记忆或冻结 L0，
可选扩展接口返回 404 不能影响独立聊天。给我直接可用的启动命令，
并按协议末尾验收清单逐项验证。
```

### 我要动态/静态壁纸和皮肤

```text
先阅读 FRONTEND_PROTOCOL_ZH.md，再检查我现有的前端目录 [./my-frontend]。
添加 [静态壁纸 / 用户自选循环视频] 和 [我想要的配色]，保持聊天、停止按钮
和 token 处理正常。界面要简单，保留静态海报和减少动态选项。
大视频请用浏览器 IndexedDB 保存，再用 ObjectURL 播放，替换时回收旧 URL。
不要上传壁纸、不要放进助手记忆，也不要复制到后端磁盘。
脚本和资源全部本地化，不改后端与灵魂。列出修改的前端文件，
给我直接可用的启动命令和验证结果。
```

### 我要 Live2D / VRM / 差分立绘舞台

```text
先阅读 FRONTEND_PROTOCOL_ZH.md，在独立前端目录搭建
[Live2D 舞台 / VRM 舞台 / 2D 差分立绘舞台]，使用我有权使用的素材。
把后端 state、mood 和事件映射到动作与表情，按需接入带鉴权的 /api/avatar。
可选 /api/tts 每次只播一句，返回 503 时继续正常文字聊天。
任一路 cancelled 都要保留半截回答、停声音与口型、解锁输入。
模型和库本地打包，回收旧 ObjectURL 和图形/音频资源，保留 /ui 救场入口。
不要新增另一套记忆库、动态世界书或改 L0。说明需要我提供哪些素材，
然后给我启动命令和验收证据。
```

## 3. 再搭配立绘、免费语音和社区 2D/3D 外壳

都是可选项，用的仍是同一个助手。

**换立绘：**把有权使用的差分图片放进 ./my_avatars，两种系统都运行：

```text
shinobu avatar --source ./my_avatars --name custom
```

idle.png、thinking.png、speaking_happy.webp 这类文件名用于识别动作表情。支持 SVG、PNG、WebP、GIF；缺少的表情会使用兜底。完整映射规则见协议。

**免费 Edge 语音：**先装已有的可选语音组件，再开一个终端让网关持续运行。语音需要联网，不是必需功能。

```text
python -m pip install "shinobu-core[tts-edge]"
shinobu tts-gateway
```

另开终端，带上语音地址重新启动助手。PowerShell：

```powershell
$env:SHINOBU_TTS_FALLBACK_URL = 'http://127.0.0.1:18791'
shinobu ui --start
```

macOS/Linux：

```bash
SHINOBU_TTS_FALLBACK_URL=http://127.0.0.1:18791 shinobu ui --start
```

前端本身需要提供语音播放功能。先点一次“语音/播放”，让浏览器允许出声；仅启动网关，不会让所有前端自动朗读。

**接 AIRI、Open-LLM-VTuber、SillyTavern（傻酒馆）：**助手运行时执行：

```text
shinobu compat
```

把打印出来的 OpenAI Base URL、Model、API Key 填入社区应用的 OpenAI 兼容设置。API Key 自己保管，不要分享。命令还会列出图片、语音、事件地址。可选的 `shinobu pet` 是 PySide6 悬浮桌宠，桌面组件安装方法见 [README](README_ZH.md)。

## 4. 傻瓜急救箱

| 症状 | 一句话原因 | 立即修复 |
|---|---|---|
| 页面打不开 | 助手没运行，或端口用错 | 执行 `shinobu ui --start`，保持终端开启。 |
| 还是旧界面 | 复用了旧助手、index.html 缺失，或其他设置覆盖了 manifest | 到旧助手终端按 Ctrl+C，再复制方法二的 `--frontend-dir` 命令。 |
| 401 | 重启后 token 变了，或外壳没正确保存 | 重新执行 `shinobu ui`；不要把 token 塞进 query 地址。 |
| 图片/脚本/页面报 403 | 文件缺失，或地址跑出了前端文件夹 | 把资源放进选中的文件夹，让 AI 修正相对路径；先用 `/ui` 救场。 |
| 没声音 | 浏览器没允许、网关没开，或助手没配置语音地址 | 点“播放/语音”，运行网关，并按上面的语音地址命令重启助手；文字聊天照常。 |

**默认端口官方保底页：http://127.0.0.1:18790/ui**。在当前标签页打开可保留已保存的 token。如果你明确用了 `--port 8765`，则访问 **http://127.0.0.1:8765/ui**。其他端口以 `shinobu ui` 显示的地址为准，只把路径换成 /ui。

想清掉当前终端的前端覆盖设置，再使用长期 manifest，PowerShell：

```powershell
$env:SHINOBU_FRONTEND_DIR = $null
```

macOS/Linux：

```bash
unset SHINOBU_FRONTEND_DIR
```

然后重启助手。想长期回到官方界面，再把 manifest 的 active 改为 false，并且启动时不带 --frontend-dir。整个过程中 `/ui` 始终可用。
