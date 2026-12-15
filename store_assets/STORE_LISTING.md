# Store Listing Copy — FoS Bridge for Blender & Antigravity

Ready-to-paste product copy for **Gumroad**, **Superhive (Blender Market)**, **Itch.io**, and **GitHub Releases**.
100% branded **FoS** — zero personal information.

---

## ENGLISH VERSION (Gumroad / Superhive / Itch.io)

### Product Title
**FoS Bridge for Blender — Antigravity, MCP & Local AI (Strata / Qwen 4.0 / Ollama)**

### Short Tagline / Subtitle
Control Blender 4.2 – 5.3+ from Google Antigravity, Gemini CLI, Claude/Cursor (MCP) OR chat directly inside Blender with local AI models like Qwen 4.0 via Strata, Ollama & LM Studio — zero dependencies & auto Ctrl+Z.

### Pricing Suggestion
- **Gumroad (v0.2.0)**: Pay What You Want — **`$0+`** (Suggested price: **`$5`** or **`$7`**)
- **Superhive (optional paid tier)**: **`$9`** (bundled with 1-click setup & local AI panel)

### Tags / Keywords
`blender`, `blender 5`, `blender extension`, `antigravity`, `gemini`, `gemini cli`, `strata`, `qwen`, `qwen 4`, `ollama`, `lm studio`, `local ai`, `mcp`, `claude`, `cursor`, `ai`, `automation`, `python`, `bpy`, `3d modeling`, `archviz`

### Product Description (Markdown)

Connect **Blender (4.2 – 5.3+)** to **both external MCP AI agents** (Google Antigravity, Gemini CLI, Claude Desktop, Cursor, VS Code) **and 100% offline Local AI models directly inside Blender** (**Strata + Qwen 4.0**, **Ollama**, **LM Studio**, or any OpenAI-compatible server) — with zero external dependencies.

#### NEW in v0.2.0 — Built-in Local AI Panel (Strata / Qwen 4.0 / Ollama / LM Studio)
- **Chat directly inside Blender's `N` sidebar** — no external client required!
- **1-Click Backend Presets**: **Strata** (`127.0.0.1:8080/v1`), **Ollama** (`127.0.0.1:11434/v1`), **LM Studio** (`127.0.0.1:1234/v1`), or Custom OpenAI-compatible endpoint.
- **Auto Model Detection**: Click refresh to automatically detect your loaded model (e.g. `Qwen4-35B-A3B`) from `/v1/models`.
- **Full Tool-Calling Agent Loop + Auto Python Recovery**: Your local model inspects the scene, builds/modifies geometry, writes `bpy`/`bmesh` scripts, and automatically fixes tracebacks — safely on Blender's main thread with automatic **Ctrl+Z** undo checkpoints.

Instead of copying and pasting Python scripts back and forth, describe what you want in Antigravity and watch Blender inspect your scene, build geometry, edit materials and node trees, adjust lighting, and visually verify the result with automatic viewport captures.

#### Key Features
- **Live Real-Time Control**: Inspect your active scene, collections, meshes, modifiers, Shader Nodes, Geometry Nodes, and Compositor directly from Antigravity.
- **Visual Feedback Loop**: Built-in `blender_capture_viewport` sends live PNG viewport previews or renders straight back to Antigravity so the AI can *see* alignment, lighting, and framing and refine them automatically.
- **Zero External Dependencies**: The MCP server runs on pure Python 3 standard library — no `pip install`, no `uv`, no virtualenvs.
- **Safe & Undo-Friendly**:
  - Localhost-only TCP bridge (`127.0.0.1:9876`).
  - **Auto Undo Push**: every edit creates a clean Blender Undo checkpoint (`Ctrl+Z`).
  - **One-Click Read-Only Mode**: toggle *Allow Python Execution* off anytime in Blender's N-panel.
- **Clean Blender 4.2 – 5.3+ Extension**: Official `blender_manifest.toml` extension format with a dedicated `View3D > N > Antigravity` panel and live command activity log.
- **One Universal All-in-One `.zip` — 1-Click Setup Inside Blender**: Install **`FoS_Antigravity_Bridge-0.1.0.zip`** directly in Blender (`Install from Disk...`) without unzipping, then click **Install Antigravity Plugin (1-Click)** or **Copy MCP JSON** right inside Blender's sidebar — works even if you don't have system Python installed (automatically uses Blender's bundled Python!).

#### Included 10 MCP Tools
1. `blender_ping` — Connectivity, Blender version, active file & render engines
2. `blender_get_scene_info` — Scene hierarchy, collections, objects, lights, camera & materials
3. `blender_get_object_info` — Transforms, world bounds, mesh topology, modifiers & UVs
4. `blender_get_node_tree` — Inspect Shader Nodes, Geometry Nodes & Compositor graphs
5. `blender_create_primitive` — Fast primitive creation with transform & Principled BSDF color
6. `blender_modify_object` — Rename, move, rotate, scale, parent, smooth/flat shade or delete
7. `blender_execute_python` — Run `bpy`/`bmesh`/`mathutils` on Blender's main thread safely
8. `blender_capture_viewport` — Fast OpenGL viewport capture or full render preview
9. `blender_undo` — Trigger Blender Undo remotely
10. `blender_save_blend` — Save or Save As `.blend`

#### What's Inside the Download
- **`FoS_Antigravity_Bridge-0.3.0.zip`** — Single universal Blender 4.2–5.3+ Extension package with built-in streaming Local AI chat panel (Strata / Qwen 4.0 / Ollama / LM Studio), token-authenticated concurrent MCP server, true Read-Only mode, 1-click installer button, and MCP JSON copier. Install directly in Blender via **Install from Disk...** OR add the official FoS remote repository URL (`https://fullosdev.github.io/blender-antigravity-bridge/index.json`) for automatic updates inside Blender!

#### Requirements & Supported Clients
- **Blender** 4.2 or newer (tested live on Blender 5.1; forward-compatible with 5.2 and 5.3+)
- **No external Python or packages required** (automatically uses system Python 3 or Blender's built-in Python)
- **Works with**:
  - **Google Antigravity** (IDE / Desktop App / CLI — 1-click installer included)
  - **Gemini CLI** (`~/.gemini/settings.json`)
  - **Any local MCP stdio client** (Claude Desktop, Cursor, Windsurf, VS Code / Cline)
- *Not compatible with cloud-only web/mobile chats like `gemini.google.com`.*

#### FAQ
- **Does it work with Gemini in general or other AI tools?**
  Yes! Because the included server follows the standard **Model Context Protocol (MCP)** over stdio, it works with **Google Antigravity**, **Gemini CLI**, and any local MCP-compatible client (Claude Desktop, Cursor, Windsurf, VS Code). Only browser/mobile cloud chats (like `gemini.google.com`) are unsupported since they cannot connect to localhost.
- **Does it send my `.blend` files to any third-party server?**
  No. The bridge listens strictly on `127.0.0.1` (localhost) and only communicates with your local Antigravity client.
- **Can I undo changes made by Antigravity?**
  Yes! *Auto Undo Push* is enabled by default so you can press `Ctrl+Z` in Blender after any command.
- **Does it work on macOS and Linux?**
  Yes, both the Blender extension and the pure-Python MCP server are cross-platform and include a shell installer (`install_macos_linux.sh`).

> *Independent community project by **FoS** ([fos3d.gumroad.com](https://fos3d.gumroad.com/)). Not affiliated with or endorsed by Google or the Blender Foundation. Released under `GPL-3.0-or-later`.*

---

## VERSIONE ITALIANA (Gumroad / Community / GitHub)

### Titolo Prodotto
**FoS Bridge per Blender & Antigravity / MCP (Estensione AI Live)**

### Sottotitolo
Controlla Blender (4.2 – 5.3+) in tempo reale da Google Antigravity, Gemini CLI o qualsiasi client MCP locale (Claude Desktop, Cursor, VS Code) — zero dipendenze esterne, Ctrl+Z automatico e anteprime live della viewport.

### Descrizione
Collega **Blender (4.2 – 5.3+)** a **Google Antigravity**, **Gemini CLI** e a tutti i principali **client MCP locali** (Claude Desktop, Cursor, Windsurf, VS Code) con un bridge locale velocissimo e privo di dipendenze esterne. *(Non compatibile con la chat web/mobile `gemini.google.com`, che gira solo in cloud).*

Descrivi in chat cosa vuoi creare o modificare — da strutture tecniche con misure reali al millimetro a scene d'interni complete di materiali e luci — e lascia che Antigravity operi direttamente nella tua scena aperta di Blender, verificando visivamente il risultato tramite screenshot automatici della viewport.

#### Punti di forza
- **Controllo live in tempo reale**: ispezione scena, collezioni, mesh, Shader Nodes, Geometry Nodes, Compositor ed esecuzione sicura di codice `bpy`/`bmesh` sul main thread di Blender.
- **Verifica visiva automatica**: Antigravity cattura screenshot della viewport o render di anteprima per controllare luci, inquadratura e proporzioni e rifinire la scena da solo.
- **Zero dipendenze Python**: funziona subito con Python 3 standard (niente `pip install` né `uv`).
- **Sicuro e reversibile**: connessione solo su `localhost` (`127.0.0.1`), **Auto Undo Push** (`Ctrl+Z` su ogni modifica) e modalità sola lettura attivabile con un clic dal pannello `N` di Blender.
- **Un solo `.zip` All-in-One, installazione in 1 clic dentro Blender**: installa `FoS_Antigravity_Bridge-0.1.0.zip` direttamente da *Edit > Preferences > Get Extensions > Install from Disk...* senza decomprimerlo, poi clicca **Install Antigravity Plugin (1-Click)** o **Copy MCP JSON** direttamente dalla barra laterale di Blender (funziona anche senza Python di sistema!).

> *Progetto indipendente realizzato da **FoS** (non affiliato a Google né a Blender Foundation). Licenza `GPL-3.0-or-later`.*
