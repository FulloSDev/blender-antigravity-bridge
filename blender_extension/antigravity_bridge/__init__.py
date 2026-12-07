"""Antigravity Bridge — Blender 4.2+ Extension."""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, IntProperty

from .bridge_server import BlenderBridgeServer
from .handlers import dispatch_command

_SERVER: BlenderBridgeServer | None = None


def get_server() -> BlenderBridgeServer:
    global _SERVER
    if _SERVER is None:
        _SERVER = BlenderBridgeServer(dispatch_command)
    return _SERVER


def get_prefs(context: bpy.types.Context | None = None) -> "AntigravityBridgePreferences | None":
    ctx = context or bpy.context
    addons = getattr(ctx.preferences, "addons", None)
    if addons is None:
        return None
    addon = addons.get(__package__)
    if addon is None:
        return None
    return addon.preferences


class AntigravityBridgePreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    port: IntProperty(
        name="Port",
        description="Localhost TCP port for Antigravity MCP server",
        default=9876,
        min=1024,
        max=65535,
    )

    auto_start: BoolProperty(
        name="Auto-Start on Blender Launch",
        description="Automatically start the localhost bridge when Blender loads",
        default=True,
    )

    allow_python_execution: BoolProperty(
        name="Allow Python Execution",
        description="Allow Antigravity to run Python (bpy) scripts inside Blender (turn off for read-only inspection)",
        default=True,
    )

    auto_undo_push: BoolProperty(
        name="Auto Undo Push",
        description="Automatically create undo checkpoints before and after Antigravity edits",
        default=True,
    )

    def draw(self, context: bpy.types.Context) -> None:
        layout = self.layout
        layout.prop(self, "port")
        layout.prop(self, "auto_start")
        layout.prop(self, "allow_python_execution")
        layout.prop(self, "auto_undo_push")

        box = layout.box()
        box.label(text="One-Click AI Client Setup (Antigravity / Gemini CLI / MCP)", icon="PLUGIN")
        row = box.row(align=True)
        row.scale_y = 1.25
        row.operator("antigravity.install_plugin", text="Install Antigravity Plugin (1-Click)", icon="IMPORT")
        row.operator("antigravity.copy_mcp_json", text="Copy MCP JSON", icon="COPYDOWN")


def _delayed_auto_start() -> None:
    prefs = get_prefs()
    if prefs is not None and prefs.auto_start:
        get_server().start(port=prefs.port)
    return None


from . import ui  # noqa: E402


def register() -> None:
    bpy.utils.register_class(AntigravityBridgePreferences)
    ui.register()
    if not bpy.app.background:
        bpy.app.timers.register(_delayed_auto_start, first_interval=0.5, persistent=False)


def unregister() -> None:
    try:
        if bpy.app.timers.is_registered(_delayed_auto_start):
            bpy.app.timers.unregister(_delayed_auto_start)
    except Exception:
        pass
    get_server().stop()
    ui.unregister()
    bpy.utils.unregister_class(AntigravityBridgePreferences)
