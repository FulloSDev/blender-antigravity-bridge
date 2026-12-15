# FoS Bridge for Blender — Antigravity, MCP & Local AI (v0.3.0)

Live, zero-dependency **All-in-One** extension by **FoS** connecting **Blender 4.2 - 5.3+** to:
1. **Local AI directly inside Blender** — **Strata (Qwen 4.0 / MoE)**, **Ollama**, **LM Studio**, and any OpenAI-compatible `/v1` server (built-in chat panel in Blender's `N` sidebar with multi-step tool calling!).
2. **External MCP AI Agents** — **Google Antigravity**, **Gemini CLI**, **Claude Desktop**, **Cursor**, **Windsurf**, and **VS Code**.

> Independent community project by **FoS** (not affiliated with Google, Strata, or the Blender Foundation). License: `GPL-3.0-or-later`.

---

## Installation (Auto-Updates via Blender Remote Repository OR Single ZIP)

### Option 1 — Official FoS Remote Repository *(Recommended: 1-Click Install & Auto-Updates inside Blender!)*
1. Open **Blender** (4.2, 4.3, 4.4, 5.0, 5.1, 5.2, 5.3+).
2. Go to **Edit > Preferences > Get Extensions** -> click **Repositories** (top right) -> **`+`** -> **Add Remote Repository**.
3. Paste this URL:
   ```text
   https://fullosdev.github.io/blender-antigravity-bridge/index.json
   ```
4. Enable **Check for Updates on Startup**, click **Create**, then search **Antigravity Bridge (FoS)** and click **Install**!

### Option 2 — Direct Single-ZIP Install *(No Terminal, No External Python Needed!)*
1. Open **Blender** (4.2 – 5.3+) -> **Edit > Preferences > Get Extensions**.
2. Click the top-right dropdown (`v`) -> **Install from Disk...**.
3. Select **`FoS_Antigravity_Bridge-0.3.0.zip`** directly (do **not** unzip it!).
4. Press `N` in the 3D Viewport -> **Antigravity** tab.

### Mode A — Local AI Directly Inside Blender (Strata + Qwen 4.0 / Ollama / LM Studio)
1. Start your local AI server — e.g. **Strata** running **Qwen 4.0** (`http://127.0.0.1:8080/v1`), **Ollama** (`http://127.0.0.1:11434/v1`), or **LM Studio** (`http://127.0.0.1:1234/v1`).
2. In Blender's `N` sidebar -> **Local AI (Strata / Ollama)** panel:
   - Choose your **Backend** preset (**Strata**, **Ollama**, **LM Studio**, or **Custom**).
   - Click the **Refresh icon** next to *Model* to auto-detect your loaded model (e.g. `Qwen4-35B-A3B`).
   - Type any prompt and click **Send to Local AI**!
3. The local model automatically inspects the scene, calls Blender tools (`create_primitive`, `modify_object`, `execute_python`, `get_node_tree`, etc.), and self-corrects Python errors — all safely on Blender's main thread with automatic **Ctrl+Z** undo checkpoints.

### Mode B — Google Antigravity, Gemini CLI & MCP Clients
1. In the **Antigravity Bridge (FoS)** panel:
   - Click **Start Bridge** (`127.0.0.1:9876`).
   - **For Google Antigravity**: click **Install Antigravity Plugin (1-Click)** — done!
   - **For Gemini CLI / Claude Desktop / Cursor / VS Code**: click **Copy MCP JSON** and paste it into your client's MCP settings file.

---

## Key Features
- **One Universal `.zip`**: Works directly with Blender's `Install from Disk...`, `extensions.blender.org`, Gumroad, and Superhive.
- **Built-in Local AI Chat (NEW in v0.2.0)**: Talk to **Strata (Qwen 4.0)**, **Ollama**, or **LM Studio** directly inside Blender without any external client or `pip install`.
- **Zero External Dependencies**: Pure Python 3 standard library — automatically falls back to Blender's bundled Python.
- **Safe & Undo-Friendly (Hardened in v0.3.0)**:
  - **Per-session Token Authentication** (`Require Auth Token` on by default; local MCP clients authenticate automatically via a user-only discovery file).
  - **True Read-Only Mode**: blocks all mutations, deletions, undo, file writes, and Python execution across 5 permission categories (`read`, `mutate`, `destructive`, `write_file`, `execute_code`).
  - **Opt-In Python Execution**: `Allow Python Execution` defaults to `False` until you explicitly enable it in Blender's N-panel.
  - **Atomic Validation & Concurrent MCP**: all parameters validated before mutating scene objects; non-blocking concurrent MCP server with per-tool timeouts and `notifications/cancelled`.
  - **Streaming Local AI + Instant Stop**: SSE token streaming, real mid-request HTTP cancellation, and atomic tool-call history pruning.
- **10 Built-in Blender Tools**: `ping`, `get_scene_info`, `get_object_info`, `get_node_tree` (Shader / Geometry Nodes / Compositor), `create_primitive`, `modify_object`, `execute_python`, `capture_viewport` (live PNG screenshots for MCP), `undo_last`, `save_blend`.

---

## Compatibility
- **Blender**: 4.2 or newer (tested live on Blender 5.1; forward-compatible with 5.2 and 5.3+).
- **OS**: Windows, macOS, and Linux.
- **Local AI Engines**: Strata (`127.0.0.1:8080/v1`), Ollama (`127.0.0.1:11434/v1`), LM Studio (`127.0.0.1:1234/v1`), llama.cpp server, vLLM, or any OpenAI-compatible `/v1` API.
- **MCP Clients**: Google Antigravity, Gemini CLI (`~/.gemini/settings.json`), Claude Desktop, Cursor, Windsurf, VS Code / Cline.
- *Note: Cloud-only web/mobile chats (such as `gemini.google.com`) cannot connect to local MCP servers.*

---

## Support Development
This extension is free and open-source (`GPL-3.0-or-later`). If it saves you time, you can support ongoing development and future releases by **FoS** on [Gumroad (FoS)](https://fos3d.gumroad.com/).
