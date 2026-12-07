"""Blender 3D Viewport N-Panel UI and operators for Antigravity Bridge (FoS)."""

from __future__ import annotations

import bpy

from . import get_prefs, get_server, installer


class ANTIGRAVITY_OT_start_bridge(bpy.types.Operator):
    bl_idname = "antigravity.start_bridge"
    bl_label = "Start Bridge"
    bl_description = "Start the localhost TCP bridge so Antigravity or MCP clients can connect"

    def execute(self, context: bpy.types.Context) -> set[str]:
        prefs = get_prefs(context)
        port = prefs.port if prefs else 9876
        ok, msg = get_server().start(port=port)
        self.report({"INFO" if ok else "ERROR"}, msg)
        return {"FINISHED"}


class ANTIGRAVITY_OT_stop_bridge(bpy.types.Operator):
    bl_idname = "antigravity.stop_bridge"
    bl_label = "Stop Bridge"
    bl_description = "Stop the localhost TCP bridge"

    def execute(self, context: bpy.types.Context) -> set[str]:
        get_server().stop()
        self.report({"INFO"}, "Antigravity Bridge stopped.")
        return {"FINISHED"}


class ANTIGRAVITY_OT_clear_log(bpy.types.Operator):
    bl_idname = "antigravity.clear_log"
    bl_label = "Clear Log"
    bl_description = "Clear recent bridge activity log entries"

    def execute(self, context: bpy.types.Context) -> set[str]:
        get_server().clear_logs()
        return {"FINISHED"}


class ANTIGRAVITY_OT_install_plugin(bpy.types.Operator):
    bl_idname = "antigravity.install_plugin"
    bl_label = "Install Antigravity Plugin"
    bl_description = (
        "One-click install/update of the FoS Blender Bridge plugin & MCP server "
        "into ~/.gemini/config/plugins/blender-bridge"
    )

    def execute(self, context: bpy.types.Context) -> set[str]:
        prefs = get_prefs(context)
        port = prefs.port if prefs else 9876
        ok, msg = installer.install_antigravity_plugin(port=port)
        self.report({"INFO" if ok else "ERROR"}, msg)
        return {"FINISHED"}


class ANTIGRAVITY_OT_copy_mcp_json(bpy.types.Operator):
    bl_idname = "antigravity.copy_mcp_json"
    bl_label = "Copy MCP JSON (Gemini / Claude / Cursor)"
    bl_description = (
        "Copy the ready-to-paste mcpServers JSON configuration to clipboard "
        "for Gemini CLI, Claude Desktop, Cursor, or VS Code"
    )

    def execute(self, context: bpy.types.Context) -> set[str]:
        prefs = get_prefs(context)
        port = prefs.port if prefs else 9876
        snippet = installer.build_mcp_json_snippet(port=port)
        context.window_manager.clipboard = snippet
        self.report({"INFO"}, "Copied MCP JSON config to clipboard!")
        return {"FINISHED"}


class ANTIGRAVITY_PT_main_panel(bpy.types.Panel):
    bl_label = "Antigravity Bridge (FoS)"
    bl_idname = "ANTIGRAVITY_PT_main_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Antigravity"

    def draw(self, context: bpy.types.Context) -> None:
        layout = self.layout
        server = get_server()
        prefs = get_prefs(context)

        # Status box
        status_box = layout.box()
        row = status_box.row(align=True)
        if server.is_running:
            row.label(text=f"Connected: {server.host}:{server.port}", icon="LINKED")
        else:
            row.label(text="Status: Stopped", icon="UNLINKED")

        if server.last_error:
            err_row = status_box.row()
            err_row.alert = True
            err_row.label(text=server.last_error[:64], icon="ERROR")

        ctrl_row = status_box.row(align=True)
        ctrl_row.scale_y = 1.3
        if server.is_running:
            ctrl_row.operator("antigravity.stop_bridge", text="Stop Bridge", icon="PAUSE")
        else:
            ctrl_row.operator("antigravity.start_bridge", text="Start Bridge", icon="PLAY")

        # One-Click AI Client Setup box
        setup_box = layout.box()
        setup_box.label(text="AI Client Setup", icon="PLUGIN")
        installed = installer.is_plugin_installed()
        status_row = setup_box.row()
        status_row.label(
            text="Antigravity Plugin: Installed" if installed else "Antigravity Plugin: Not Installed",
            icon="CHECKMARK" if installed else "INFO",
        )
        btn_install = setup_box.row()
        btn_install.scale_y = 1.15
        btn_install.operator(
            "antigravity.install_plugin",
            text="Reinstall / Update Plugin" if installed else "Install Antigravity Plugin (1-Click)",
            icon="IMPORT",
        )
        setup_box.operator(
            "antigravity.copy_mcp_json",
            text="Copy MCP JSON (Gemini/Claude/Cursor)",
            icon="COPYDOWN",
        )

        # Settings
        if prefs is not None:
            cfg_box = layout.box()
            cfg_box.label(text="Settings", icon="PREFERENCES")
            port_row = cfg_box.row()
            port_row.enabled = not server.is_running
            port_row.prop(prefs, "port")
            cfg_box.prop(prefs, "auto_start")
            cfg_box.prop(prefs, "allow_python_execution")
            cfg_box.prop(prefs, "auto_undo_push")

        # Activity Log
        log_box = layout.box()
        header = log_box.row(align=True)
        header.label(text="Recent Activity", icon="TEXT")
        header.operator("antigravity.clear_log", text="", icon="TRASH")

        entries = server.logs[:8]
        if not entries:
            log_box.label(text="No commands received yet.", icon="INFO")
        else:
            for entry in entries:
                icon = "CHECKMARK" if entry.ok else "ERROR"
                row = log_box.row(align=True)
                row.label(
                    text=f"[{entry.timestamp}] {entry.action} ({entry.duration_ms}ms)",
                    icon=icon,
                )


CLASSES = (
    ANTIGRAVITY_OT_start_bridge,
    ANTIGRAVITY_OT_stop_bridge,
    ANTIGRAVITY_OT_clear_log,
    ANTIGRAVITY_OT_install_plugin,
    ANTIGRAVITY_OT_copy_mcp_json,
    ANTIGRAVITY_PT_main_panel,
)


def register() -> None:
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
