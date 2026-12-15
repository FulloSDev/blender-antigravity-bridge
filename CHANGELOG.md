# Changelog

All notable changes to **FoS Bridge for Blender & Antigravity / MCP** are documented here.

## [0.3.0] - 2026-12-15

### Security & Permissions
- **True Read-Only Mode**: Introduced 5 explicit operation categories (`read`, `mutate`, `destructive`, `write_file`, `execute_code`). Enabling **Read-Only Mode** blocks all scene edits, deletions, undo, `.blend` saves, Python execution, and file writes (including `capture_viewport` with `output_path`), leaving only non-destructive inspection.
- **Per-Session Bridge Auth Token**: Enabled by default (`Require Auth Token`). Generates a fresh random token and 8-character Session ID on every bridge start, written to a user-only discovery file (`~/.gemini/antigravity_blender_bridge.json`) that MCP clients read automatically.
- **Opt-In Python Execution**: `Allow Python Execution` now defaults to `False` for safer out-of-the-box defaults.

### Reliability & Architecture
- **Atomic Validation & Structured Errors**: All handlers validate types, ranges, enums, unknown keys, syntax (`compile()`), and parent cycles *before* mutating the scene. `modify_object` is now fully atomic on failure, and all errors return machine-readable `error_code` values.
- **Concurrent MCP Server**: Upgraded `mcp_server/server.py` to a `ThreadPoolExecutor` worker pool with thread-safe stdout locking, per-tool timeouts, and full `notifications/cancelled` propagation so `ping` and `tools/list` never block behind slow renders.
- **Local AI Upgrades**: Added SSE token streaming with live preview, instant mid-request HTTP socket cancellation, atomic tool-call group history pruning with a character budget, explicit `INVALID_TOOL_ARGUMENTS` error feedback on malformed JSON, and 100% main-thread UI redraws.
- **Single Source of Truth**: Unified version, schemas, categories, timeouts, and MCP annotations in `tool_registry.py` (now exposing `capture_viewport` to Local AI as well), with automated version consistency & SHA-256 payload parity checks in `scripts/build_and_install.py`.
- **Support Links**: Added `.github/FUNDING.yml` and discreet GitHub/Gumroad links in Blender Extension Preferences (`https://fos3d.gumroad.com/`).

### Testing
- Added `tests/test_unit_and_protocol.py` covering registry parity, atomic history pruning, MCP concurrency/cancellation, and Local AI HTTP cancellation/malformed JSON.
- Expanded `tests/test_e2e.py` to verify token auth, opt-in Python execution, true Read-Only enforcement, and atomic `modify_object` rollback against live Blender 5.1.

## [0.2.0] - 2026-12-13

- Added built-in **Local AI (Strata / Ollama / LM Studio)** chat panel inside Blender's `N` sidebar with 1-click presets, `/v1/models` auto-detection, native OpenAI tool calling, `<think>` tag cleanup, and fenced Python fallback with traceback self-correction.
- Added Blender Extensions compliance updates (`auto_start = False`, `website`, `copyright`, full GPL-3.0 `LICENSE`).

## [0.1.0] - 2026-12-03

- Initial release of the single All-in-One Blender 4.2–5.3+ Extension + zero-dependency MCP server + 1-click Antigravity plugin installer and MCP JSON copier.
