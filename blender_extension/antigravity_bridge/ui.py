"""Blender 3D Viewport N-Panel UI and operators for Antigravity Bridge (FoS)."""

from __future__ import annotations

import textwrap

import bpy

from . import get_local_ai, get_prefs, get_server, installer


class ANTIGRAVITY_OT_start_bridge(bpy.types.Operator):
    bl_idname = "antigravity.start_bridge"
    bl_label = "Start Bridge"
    bl_description = "Start the localhost TCP bridge so Antigravity or MCP clients can connect"

    def execute(self, context: bpy.types.Context) -> set[str]:
        prefs = get_prefs(context)
        port = prefs.port if prefs else 9876
        require_auth = prefs.require_auth_token if prefs else True
        ok, msg = get_server().start(port=port, require_auth=require_auth)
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


class ANTIGRAVITY_OT_local_ai_fetch_models(bpy.types.Operator):
    bl_idname = "antigravity.local_ai_fetch_models"
    bl_label = "Detect Model"
    bl_description = "Query /v1/models on Strata / Ollama / LM Studio and auto-fill the loaded model"

    def execute(self, context: bpy.types.Context) -> set[str]:
        prefs = get_prefs(context)
        if prefs is None:
            return {"CANCELLED"}
        srv = get_server()
        srv.ensure_pump_timer()
        agent = get_local_ai()

        def _apply_first_model(models: list[str]) -> None:
            if not models:
                return

            def _set_on_main() -> None:
                p = get_prefs()
                if p is not None:
                    p.local_ai_model = models[0]
                return None

            try:
                bpy.app.timers.register(_set_on_main, first_interval=0.01)
            except Exception:
                pass

        agent.refresh_models_async(
            prefs.local_ai_base_url,
            api_key=prefs.local_ai_api_key,
            on_found=_apply_first_model,
        )
        return {"FINISHED"}


class ANTIGRAVITY_OT_local_ai_send(bpy.types.Operator):
    bl_idname = "antigravity.local_ai_send"
    bl_label = "Send to Local AI"
    bl_description = "Send your prompt to Strata / Ollama / LM Studio and execute Blender tools safely"

    def execute(self, context: bpy.types.Context) -> set[str]:
        prefs = get_prefs(context)
        if prefs is None:
            self.report({"ERROR"}, "Extension preferences unavailable.")
            return {"CANCELLED"}

        prompt = getattr(context.window_manager, "antigravity_local_prompt", "").strip()
        if not prompt:
            self.report({"WARNING"}, "Enter a prompt first.")
            return {"CANCELLED"}

        srv = get_server()
        srv.set_keep_timer_alive(True)
        srv.ensure_pump_timer()

        agent = get_local_ai()
        ok, msg = agent.send_prompt(
            prompt,
            base_url=prefs.local_ai_base_url,
            model=prefs.local_ai_model,
            api_key=prefs.local_ai_api_key,
            temperature=prefs.local_ai_temperature,
            include_scene_context=prefs.local_ai_include_scene,
            auto_run_code_blocks=prefs.local_ai_auto_run_code,
            on_done=lambda: srv.set_keep_timer_alive(False),
        )
        if ok:
            context.window_manager.antigravity_local_prompt = ""
        else:
            srv.set_keep_timer_alive(False)
            self.report({"WARNING"}, msg)
        return {"FINISHED"}


class ANTIGRAVITY_OT_local_ai_cancel(bpy.types.Operator):
    bl_idname = "antigravity.local_ai_cancel"
    bl_label = "Stop"
    bl_description = "Immediately cancel the active Local AI HTTP stream or queued Blender call"

    def execute(self, context: bpy.types.Context) -> set[str]:
        get_local_ai().cancel()
        return {"FINISHED"}


class ANTIGRAVITY_OT_local_ai_clear(bpy.types.Operator):
    bl_idname = "antigravity.local_ai_clear"
    bl_label = "Clear Chat"
    bl_description = "Clear Local AI conversation history"

    def execute(self, context: bpy.types.Context) -> set[str]:
        get_local_ai().clear_chat()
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
            row.label(text=f"MCP: {server.host}:{server.port}", icon="LINKED")
            info_row = status_box.row(align=True)
            auth_txt = "Token" if server.require_auth else "Open"
            info_row.label(text=f"Session: {server.session_id}  ({auth_txt})", icon="LOCKED" if server.require_auth else "UNLOCKED")
        else:
            row.label(text="MCP Bridge: Stopped", icon="UNLINKED")

        if server.last_error:
            err_row = status_box.row()
            err_row.alert = True
            err_row.label(text=server.last_error[:64], icon="ERROR")

        ctrl_row = status_box.row(align=True)
        ctrl_row.scale_y = 1.25
        if server.is_running:
            ctrl_row.operator("antigravity.stop_bridge", text="Stop Bridge", icon="PAUSE")
        else:
            ctrl_row.operator("antigravity.start_bridge", text="Start Bridge", icon="PLAY")

        # One-Click AI Client Setup box
        setup_box = layout.box()
        setup_box.label(text="MCP Client Setup", icon="PLUGIN")
        installed = installer.is_plugin_installed()
        status_row = setup_box.row()
        status_row.label(
            text="Antigravity Plugin: Installed" if installed else "Antigravity Plugin: Not Installed",
            icon="CHECKMARK" if installed else "INFO",
        )
        btn_install = setup_box.row()
        btn_install.scale_y = 1.1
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

        # Safety & Settings
        if prefs is not None:
            cfg_box = layout.box()
            cfg_box.label(text="Safety & Settings", icon="PREFERENCES")
            port_row = cfg_box.row()
            port_row.enabled = not server.is_running
            port_row.prop(prefs, "port")
            auth_row = cfg_box.row()
            auth_row.enabled = not server.is_running
            auth_row.prop(prefs, "require_auth_token")
            cfg_box.prop(prefs, "auto_start")
            cfg_box.prop(prefs, "read_only_mode")
            py_row = cfg_box.row()
            py_row.enabled = not prefs.read_only_mode
            py_row.prop(prefs, "allow_python_execution")
            cfg_box.prop(prefs, "auto_undo_push")

        # Activity Log
        log_box = layout.box()
        header = log_box.row(align=True)
        header.label(text="Recent Activity", icon="TEXT")
        header.operator("antigravity.clear_log", text="", icon="TRASH")

        entries = server.logs[:6]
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


class ANTIGRAVITY_PT_local_ai_panel(bpy.types.Panel):
    bl_label = "Local AI (Strata / Ollama)"
    bl_idname = "ANTIGRAVITY_PT_local_ai_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Antigravity"

    def draw(self, context: bpy.types.Context) -> None:
        layout = self.layout
        prefs = get_prefs(context)
        agent = get_local_ai()

        if prefs is None:
            layout.label(text="Preferences unavailable.", icon="ERROR")
            return

        # Connection settings
        conn_box = layout.box()
        conn_box.prop(prefs, "local_ai_preset", text="Backend")
        conn_box.prop(prefs, "local_ai_base_url", text="URL")
        model_row = conn_box.row(align=True)
        model_row.prop(prefs, "local_ai_model", text="Model")
        model_row.operator("antigravity.local_ai_fetch_models", text="", icon="FILE_REFRESH")

        # Prompt input + Send / Stop
        prompt_box = layout.box()
        prompt_box.prop(context.window_manager, "antigravity_local_prompt", text="")
        act_row = prompt_box.row(align=True)
        act_row.scale_y = 1.25
        if agent.is_busy:
            act_row.operator("antigravity.local_ai_cancel", text="Stop", icon="CANCEL")
        else:
            act_row.operator("antigravity.local_ai_send", text="Send to Local AI", icon="PLAY")
        act_row.operator("antigravity.local_ai_clear", text="", icon="TRASH")

        # Status, live streaming preview & errors
        st_row = prompt_box.row()
        st_row.label(text=agent.status[:54], icon="TIME" if agent.is_busy else "INFO")
        if agent.is_busy and agent.streaming_preview:
            for sline in textwrap.wrap(agent.streaming_preview, width=38)[:2]:
                prompt_box.label(text=sline)
        if agent.last_error:
            err_row = prompt_box.row()
            err_row.alert = True
            err_row.label(text=agent.last_error[:54], icon="ERROR")

        # Chat history
        history = agent.history[-5:]
        if history:
            hist_box = layout.box()
            hist_box.label(text="Conversation", icon="OUTLINER_OB_FONT")
            for msg in history:
                col = hist_box.column(align=True)
                if msg.role == "user":
                    prefix, icon = "You", "USER"
                elif msg.role == "tool":
                    prefix, icon = "Tool", "TOOL_SETTINGS"
                elif msg.role == "error":
                    prefix, icon = "Error", "ERROR"
                else:
                    prefix, icon = "AI", "LIGHT"

                wrapped = textwrap.wrap(msg.text, width=38) or [""]
                first_row = col.row()
                if msg.role == "error":
                    first_row.alert = True
                first_row.label(text=f"{prefix}: {wrapped[0]}", icon=icon)
                for line in wrapped[1:4]:
                    col.label(text=f"   {line}")
                if len(wrapped) > 4:
                    col.label(text="   ...")


CLASSES = (
    ANTIGRAVITY_OT_start_bridge,
    ANTIGRAVITY_OT_stop_bridge,
    ANTIGRAVITY_OT_clear_log,
    ANTIGRAVITY_OT_install_plugin,
    ANTIGRAVITY_OT_copy_mcp_json,
    ANTIGRAVITY_OT_local_ai_fetch_models,
    ANTIGRAVITY_OT_local_ai_send,
    ANTIGRAVITY_OT_local_ai_cancel,
    ANTIGRAVITY_OT_local_ai_clear,
    ANTIGRAVITY_PT_main_panel,
    ANTIGRAVITY_PT_local_ai_panel,
)


def register() -> None:
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister() -> None:
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
