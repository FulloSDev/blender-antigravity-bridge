"""Antigravity Bridge (FoS) — Blender 4.2-5.3+ Extension (MCP + Local AI)."""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

from .bridge_server import BlenderBridgeServer
from .handlers import dispatch_command
from .local_ai import LocalAIAgent, PRESET_ENDPOINTS

_SERVER: BlenderBridgeServer | None = None
_LOCAL_AI: LocalAIAgent | None = None


def get_server() -> BlenderBridgeServer:
    global _SERVER
    if _SERVER is None:
        _SERVER = BlenderBridgeServer(dispatch_command)
    return _SERVER


def get_local_ai() -> LocalAIAgent:
    global _LOCAL_AI
    if _LOCAL_AI is None:
        srv = get_server()
        _LOCAL_AI = LocalAIAgent(
            srv.execute_on_main_thread,
            redraw_callback=srv.request_redraw,
            cancel_queued_callback=srv.cancel_queued,
        )
    return _LOCAL_AI


def get_prefs(context: bpy.types.Context | None = None) -> "AntigravityBridgePreferences | None":
    ctx = context or bpy.context
    addons = getattr(ctx.preferences, "addons", None)
    if addons is None:
        return None
    addon = addons.get(__package__)
    if addon is None:
        return None
    return addon.preferences


def _on_preset_update(self: "AntigravityBridgePreferences", _context: bpy.types.Context) -> None:
    preset = PRESET_ENDPOINTS.get(self.local_ai_preset)
    if preset and self.local_ai_preset != "CUSTOM":
        self.local_ai_base_url = preset["base_url"]
        if not self.local_ai_model:
            self.local_ai_model = preset["default_model"]


class AntigravityBridgePreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    # MCP Bridge & Security settings
    port: IntProperty(
        name="Port",
        description="Localhost TCP port for Antigravity / MCP server",
        default=9876,
        min=1024,
        max=65535,
    )

    auto_start: BoolProperty(
        name="Auto-Start on Blender Launch",
        description="Automatically start the localhost bridge when Blender loads (off by default for safety)",
        default=False,
    )

    require_auth_token: BoolProperty(
        name="Require Auth Token",
        description=(
            "Generate a per-session random authentication token (stored in a user-only discovery file "
            "read automatically by the MCP server) so unrelated local processes cannot send commands"
        ),
        default=True,
    )

    read_only_mode: BoolProperty(
        name="Read-Only Mode",
        description=(
            "Block ALL scene mutations, deletions, undo, file writes, and Python execution — "
            "allowing only non-destructive inspection"
        ),
        default=False,
    )

    allow_python_execution: BoolProperty(
        name="Allow Python Execution",
        description=(
            "Explicitly allow AI (MCP or Local AI) to execute arbitrary Python (bpy/bmesh) scripts. "
            "Off by default for safety; turn on when you want procedural scripting"
        ),
        default=False,
    )

    auto_undo_push: BoolProperty(
        name="Auto Undo Push",
        description="Automatically create undo checkpoints before and after AI edits",
        default=True,
    )

    # Local AI (Strata / Ollama / LM Studio / OpenAI-compatible) settings
    local_ai_preset: EnumProperty(
        name="Backend",
        description="Select a local AI inference backend preset",
        items=[
            ("STRATA", "Strata (Qwen 4.0 / MoE)", "Local Strata server on http://127.0.0.1:8080/v1"),
            ("OLLAMA", "Ollama", "Local Ollama server on http://127.0.0.1:11434/v1"),
            ("LMSTUDIO", "LM Studio", "Local LM Studio server on http://127.0.0.1:1234/v1"),
            ("CUSTOM", "Custom OpenAI-Compatible", "Any OpenAI-compatible /v1 endpoint"),
        ],
        default="STRATA",
        update=_on_preset_update,
    )

    local_ai_base_url: StringProperty(
        name="API URL",
        description="OpenAI-compatible base URL (e.g. http://127.0.0.1:8080/v1 for Strata)",
        default="http://127.0.0.1:8080/v1",
    )

    local_ai_model: StringProperty(
        name="Model",
        description="Model ID loaded in Strata/Ollama (leave blank to auto-detect from /v1/models)",
        default="",
    )

    local_ai_api_key: StringProperty(
        name="API Key",
        description="Optional Bearer token (not needed for local Strata/Ollama)",
        default="",
        subtype="PASSWORD",
    )

    local_ai_temperature: FloatProperty(
        name="Temperature",
        description="Sampling temperature (lower = more accurate bpy code)",
        default=0.2,
        min=0.0,
        max=1.5,
    )

    local_ai_include_scene: BoolProperty(
        name="Attach Scene Context",
        description="Automatically include a compact summary of the active scene in each prompt",
        default=True,
    )

    local_ai_auto_run_code: BoolProperty(
        name="Auto-Run Python Blocks",
        description="If a local model returns a ```python``` block instead of tool_calls, run it automatically",
        default=True,
    )

    def draw(self, context: bpy.types.Context) -> None:
        layout = self.layout
        layout.prop(self, "port")
        layout.prop(self, "auto_start")
        layout.prop(self, "require_auth_token")
        layout.prop(self, "read_only_mode")
        py_row = layout.row()
        py_row.enabled = not self.read_only_mode
        py_row.prop(self, "allow_python_execution")
        layout.prop(self, "auto_undo_push")

        box = layout.box()
        box.label(text="One-Click MCP Setup (Antigravity / Gemini CLI / Claude / Cursor)", icon="PLUGIN")
        row = box.row(align=True)
        row.scale_y = 1.25
        row.operator("antigravity.install_plugin", text="Install Antigravity Plugin (1-Click)", icon="IMPORT")
        row.operator("antigravity.copy_mcp_json", text="Copy MCP JSON", icon="COPYDOWN")

        ai_box = layout.box()
        ai_box.label(text="Local AI Defaults (Strata / Ollama / LM Studio)", icon="CONSOLE")
        ai_box.prop(self, "local_ai_preset")
        ai_box.prop(self, "local_ai_base_url")
        ai_box.prop(self, "local_ai_model")
        ai_box.prop(self, "local_ai_api_key")
        ai_box.prop(self, "local_ai_temperature")
        ai_box.prop(self, "local_ai_include_scene")
        ai_box.prop(self, "local_ai_auto_run_code")

        links_box = layout.box()
        links_row = links_box.row(align=True)
        op_gh = links_row.operator("wm.url_open", text="GitHub & Issues", icon="URL")
        op_gh.url = "https://github.com/FulloSDev/blender-antigravity-bridge"
        op_gum = links_row.operator("wm.url_open", text="Support FoS (Gumroad)", icon="FUND")
        op_gum.url = "https://fos3d.gumroad.com/"


def _delayed_auto_start() -> None:
    prefs = get_prefs()
    if prefs is not None and prefs.auto_start:
        get_server().start(port=prefs.port, require_auth=prefs.require_auth_token)
    return None


from . import ui  # noqa: E402


def register() -> None:
    bpy.utils.register_class(AntigravityBridgePreferences)
    bpy.types.WindowManager.antigravity_local_prompt = StringProperty(
        name="Prompt",
        description="Instruction to send directly to your local AI (Strata / Qwen 4.0 / Ollama / LM Studio)",
        default="",
    )
    ui.register()
    if not bpy.app.background:
        bpy.app.timers.register(_delayed_auto_start, first_interval=0.5, persistent=False)


def unregister() -> None:
    try:
        if bpy.app.timers.is_registered(_delayed_auto_start):
            bpy.app.timers.unregister(_delayed_auto_start)
    except Exception:
        pass
    get_local_ai().cancel()
    get_server().set_keep_timer_alive(False)
    get_server().stop()
    ui.unregister()
    if hasattr(bpy.types.WindowManager, "antigravity_local_prompt"):
        del bpy.types.WindowManager.antigravity_local_prompt
    bpy.utils.unregister_class(AntigravityBridgePreferences)
