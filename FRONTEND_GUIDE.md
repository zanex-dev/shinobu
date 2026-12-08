# Change Shinobu's look in 30 seconds

[English](FRONTEND_GUIDE.md) · [简体中文](FRONTEND_GUIDE_ZH.md) · [AI/developer protocol](FRONTEND_PROTOCOL.md) · [README](README.md)

Shinobu's frontend can be changed like a phone theme: a new layout, wallpaper, animated character, or desktop pet. Changing the look leaves the backend soul and memories in place. You can always return to the official page at **`/ui`**.

You need an installed `shinobu-core`, Python 3.15 or newer, and a frontend folder containing **`index.html`**. A frontend download may call the ready-to-use folder `dist`; use the folder that directly contains index.html. Do not open index.html by double-clicking it. Let Shinobu open it for you.

## 1. Pick one way to switch the shell

These examples use the default home `~/.shinobu`. If you use another home, put its path after `shinobu --home` and before the subcommand. Keep the terminal running the assistant open. If a daemon already runs, press Ctrl+C in **that daemon's terminal** before restarting with a new shell; `shinobu ui --start` otherwise reuses it.

### Option 1: keep this shell for future launches

Copy the contents of your frontend folder into `~/.shinobu/frontend/`. The result must be:

```text
~/.shinobu/frontend/
  index.html
  app.js          (if your shell uses it)
  manifest.json
```

Windows PowerShell (replace `D:\my-frontend` with your downloaded folder):

```powershell
New-Item -ItemType Directory -Force "$HOME/.shinobu/frontend"
Copy-Item -Path 'D:\my-frontend\*' -Destination "$HOME/.shinobu/frontend" -Recurse
notepad "$HOME/.shinobu/frontend/manifest.json"
```

macOS/Linux (replace `/path/to/my-frontend`):

```bash
mkdir -p "$HOME/.shinobu/frontend"
cp -R /path/to/my-frontend/. "$HOME/.shinobu/frontend/"
nano "$HOME/.shinobu/frontend/manifest.json"
```

Save this as the entire manifest.json, using UTF-8 plain text:

> **License Note**: Only the minimal inline `manifest.json` snippet (`{"active": true}`) below is licensed under MIT per the root [`LICENSE`](LICENSE) Dual-License Scope; the rest of this guide and all implementation examples remain under `PolyForm-Noncommercial-1.0.0`.

```json
{"active": true}
```

Then, on either platform:

```text
shinobu ui --start
```

The browser opens your shell. Future fresh daemon launches use it too. To disable this saved shell, change true to false and restart the daemon. No soul or memory files need editing.

### Option 2: try a folder for this launch

PowerShell:

```powershell
shinobu ui --start --frontend-dir 'D:\my-frontend'
```

macOS/Linux:

```bash
shinobu ui --start --frontend-dir /path/to/my-frontend
```

If you prefer to start the assistant and browser separately, run these in two terminals:

```text
shinobu serve --frontend-dir /path/to/my-frontend
```

```text
shinobu ui
```

On Windows use `'D:\my-frontend'` instead of `/path/to/my-frontend`. This option works even without manifest.json. It does not change the saved shell setting.

### Option 3: set a folder in this terminal

PowerShell:

```powershell
$env:SHINOBU_FRONTEND_DIR = 'D:\my-frontend'
shinobu ui --start
```

macOS/Linux:

```bash
SHINOBU_FRONTEND_DIR=/path/to/my-frontend shinobu ui --start
```

Priority is **command option > environment variable > saved manifest > official page**. A missing index.html safely selects the official page. Changing a file selection setting takes effect on a fresh daemon launch, not a browser refresh.

## 2. Copy a request to an AI; let it build the frontend

Send one of these to Codex, Claude, Antigravity, or Cursor while the AI can read this repository. Replace the bracketed wishes with your own. Do not send the AI your real access token. Ask the AI to create a separate frontend folder, then use Option 2 above.

### A brand-new look

```text
Read FRONTEND_PROTOCOL.md in this repository first. Build a complete replacement
Shinobu frontend in a separate folder ./my-frontend, with index.html, app.js,
and manifest.json containing {"active": true}.
My desired style: [cozy nighttime room, large character, simple chat drawer].
Make it usable on desktop and phone. Follow the protocol for token handling,
chat, events, and Stop. If either stream says cancelled, preserve the partial
answer and unlock input. Keep /ui available. Bundle all assets locally; no CDN.
Do not modify the backend, soul, memory, or frozen L0. Optional extension APIs
returning 404 must not break standalone chat. Show me the exact launch command
and verify the protocol acceptance checklist.
```

### Add wallpaper or a skin to an existing frontend

```text
Read FRONTEND_PROTOCOL.md first, then inspect my existing frontend folder
[./my-frontend]. Add [a still wallpaper / a user-selectable looping video] and
[my desired colors]. Keep chat, Stop, and token handling working.
Keep the controls simple. Add a still fallback and a reduced-motion option.
For large videos selected by the user, use browser IndexedDB and ObjectURL;
release old URLs. Do not upload the wallpaper or put it in assistant memory.
Keep scripts and assets local. Do not change the backend or soul. Tell me
which frontend files changed and how to launch and verify the result.
```

### Add a Live2D or differential-avatar stage

```text
Read FRONTEND_PROTOCOL.md first. In a separate frontend folder, create
[a Live2D stage / a VRM stage / a 2D differential-avatar stage] using assets I
am allowed to use. Map backend state/mood/events to motions and expressions.
Use authenticated /api/avatar images where appropriate. Optional /api/tts
must play one utterance at a time; a 503 leaves normal text chat usable.
Make Stop keep partial text, stop audio/mouth motion, and unlock input on
cancelled from either stream. Keep libraries and models local, release old
ObjectURLs and graphics/audio resources, and retain /ui as the rescue page.
Do not add another memory database, worldbook, or modify L0. List any assets
I need to supply, then provide the launch command and acceptance evidence.
```

## 3. Avatars, free voice, and community 2D/3D shells

These are optional additions to the same assistant.

**Custom pictures:** put permitted sprites in `./my_avatars`, then run on either platform:

```text
shinobu avatar --source ./my_avatars --name custom
```

Names such as `idle.png`, `thinking.png`, `speaking_happy.webp` tell the importer which expression to use. SVG, PNG, WebP, and GIF are supported. Missing expressions use a fallback. The full mapping is in the protocol.

**Free Edge voice:** install the existing optional voice extra, then leave the gateway running in one terminal. Voice needs network access and is optional.

```text
python -m pip install "shinobu-core[tts-edge]"
shinobu tts-gateway
```

Restart the assistant in another terminal with the gateway address. PowerShell:

```powershell
$env:SHINOBU_TTS_FALLBACK_URL = 'http://127.0.0.1:18791'
shinobu ui --start
```

macOS/Linux:

```bash
SHINOBU_TTS_FALLBACK_URL=http://127.0.0.1:18791 shinobu ui --start
```

The chosen frontend must offer voice playback. Click its voice/play control once so the browser allows sound. Merely starting the gateway does not make every frontend speak automatically.

**AIRI, Open-LLM-VTuber, or SillyTavern:** while the assistant is running:

```text
shinobu compat
```

Copy the printed OpenAI Base URL, Model, and API Key into the community app's OpenAI-compatible settings. Keep that key private. The same command shows image, voice, and event addresses. `shinobu pet` is also available for the optional PySide6 floating desktop companion; see [README](README.md) for its desktop extra.

## 4. Quick first aid

| Symptom | Likely cause | Quick fix |
|---|---|---|
| Page will not open | Assistant stopped, or wrong port | Run `shinobu ui --start`; keep that terminal open. |
| Still the old look | An old daemon was reused, index.html is missing, or another selection overrides the manifest | Stop that daemon with Ctrl+C, then use the exact `--frontend-dir` command from Option 2. |
| 401 | Token changed after restart or the shell did not save it correctly | Run `shinobu ui` again; do not add the token to a query URL. |
| 403 on an image/script/page | The file is missing or its path leaves the frontend folder | Put the asset inside the selected folder and ask the AI to fix its relative path; use `/ui` to recover immediately. |
| No sound | Browser needs a click, gateway is stopped, or the daemon lacks its voice address | Click Play/Voice; run the gateway and restart the daemon with the voice-address command above. Text chat continues normally. |

Official rescue page for the **default** port: **http://127.0.0.1:18790/ui**. Open it in the same tab to retain the saved token. If you deliberately started `--port 8765`, use **http://127.0.0.1:8765/ui** instead. For another port, use the URL shown by `shinobu ui` and change only the path to `/ui`.

To remove a terminal's frontend override before using the saved manifest, PowerShell:

```powershell
$env:SHINOBU_FRONTEND_DIR = $null
```

macOS/Linux:

```bash
unset SHINOBU_FRONTEND_DIR
```

Then restart the daemon. To return permanently to the official page, also set the saved manifest's active value to false and omit --frontend-dir. The emergency `/ui` page remains available throughout.
