# FoS Bridge for Blender & Antigravity / MCP (v0.1.0)

Live, zero-dependency **All-in-One** MCP extension by **FoS** connecting **Blender 4.2 - 5.3+** to **Google Antigravity**, **Gemini CLI**, and any local **MCP-compatible AI client** (Claude Desktop, Cursor, Windsurf, VS Code).

> Independent community project by **FoS** (not affiliated with Google or the Blender Foundation). License: `GPL-3.0-or-later`.

---

## Single-ZIP Installation (No Terminal, No External Python Needed!)

1. Open **Blender** (4.2, 4.3, 4.4, 5.0, 5.1, 5.2, 5.3+).
2. Go to **Edit > Preferences > Get Extensions**.
3. Click the top-right dropdown (`v`) -> **Install from Disk...**.
4. Select **`FoS_Antigravity_Bridge-0.1.0.zip`** directly (do **not** unzip it!).
5. Press `N` in the 3D Viewport -> **Antigravity** tab (or open the extension's Preferences):
   - **For Google Antigravity**: click **Install Antigravity Plugin (1-Click)** — done!
   - **For Gemini CLI / Claude Desktop / Cursor / VS Code**: click **Copy MCP JSON** and paste it into your client's MCP settings file.
6. Confirm the bridge shows `Connected: 127.0.0.1:9876` (or click **Start Bridge**).

---

## Key Features
- **One Universal `.zip`**: Works directly with Blender's `Install from Disk...`, `extensions.blender.org`, Gumroad, and Superhive.
- **Zero External Dependencies**: Pure Python 3 standard library — automatically falls back to Blender's own bundled Python if system Python is not installed.
- **Safe & Undo-Friendly**: Localhost-only (`127.0.0.1`), automatic **Ctrl+Z** undo checkpoints, and one-click Read-Only mode (*Allow Python Execution* toggle).
- **10 Built-in MCP Tools**: `blender_ping`, `blender_get_scene_info`, `blender_get_object_info`, `blender_get_node_tree` (Shader / Geometry Nodes / Compositor), `blender_create_primitive`, `blender_modify_object`, `blender_execute_python`, `blender_capture_viewport` (live PNG screenshots), `blender_undo`, `blender_save_blend`.

---

## Compatibility
- **Blender**: 4.2 or newer (tested live on Blender 5.1; forward-compatible with 5.2 and 5.3+).
- **OS**: Windows, macOS, and Linux.
- **AI Clients**: Google Antigravity, Gemini CLI (`~/.gemini/settings.json`), Claude Desktop, Cursor, Windsurf, VS Code / Cline.
- *Note: Cloud-only web/mobile chats (such as `gemini.google.com`) cannot connect to local MCP servers.*
