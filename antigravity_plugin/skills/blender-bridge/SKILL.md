---
name: blender-bridge
description: >-
  Control and inspect a live Blender (4.2-5.3+) session via the FoS Antigravity
  Bridge MCP server. Use whenever the user asks to inspect, create, edit, shade,
  light, animate, script, or visually review a Blender scene through the live bridge.
---

# Blender Bridge Workflow

You have live MCP tools prefixed with `blender_` connected to the user's open Blender session via `Antigravity Bridge (FoS)`.

## Recommended Workflow

1. **Check connectivity first**: Call `blender_ping` once at the start of a task to confirm Blender is connected and note the exact `blender_version` and `available_render_engines`.
2. **Inspect before editing**: Call `blender_get_scene_info` (and `blender_get_object_info` / `blender_get_node_tree` as needed) before modifying or deleting anything so you respect existing objects, collections, scale, and naming.
3. **Prefer small, undo-friendly steps**:
   - Use `blender_create_primitive` and `blender_modify_object` for quick object edits.
   - Use `blender_execute_python` for procedural modeling (`bmesh`), materials, modifiers, Geometry Nodes, animation, lighting, or camera setup. Always pass a clear `undo_label` (e.g., `"Antigravity: Add studio lights"`) so the user can press `Ctrl+Z` cleanly in Blender.
4. **Visually verify your work**: After building or adjusting geometry, lighting, framing, or materials, call `blender_capture_viewport` (e.g. `mode="viewport"`, `shading="MATERIAL"` or `"SOLID"`) to inspect the result and fix alignment, clipping, scale, or lighting issues before finishing.

## Blender 4.2 - 5.3+ Compatibility Notes

- **Render engine identifiers**: Do not hardcode `BLENDER_EEVEE_NEXT` blindly — Blender 4.2–4.4 uses `BLENDER_EEVEE_NEXT`, while Blender 5.0–5.3+ uses `BLENDER_EEVEE`. Always use uppercase identifiers and check `available_render_engines` from `blender_ping` first.
- **`use_nodes` deprecation (Blender 5.0+)**: In Blender 5.0–5.3+, `material.use_nodes` is deprecated (materials always use node trees). Only set `mat.use_nodes = True` when `bpy.app.version < (5, 0, 0)`, and check `mat.node_tree is not None` directly.
- **Compositor node tree (Blender 5.0+)**: Prefer `getattr(scene, "compositing_node_group", None)` before falling back to `getattr(scene, "node_tree", None)`.
- **Principled BSDF sockets**: In Blender 4.0+, `Subsurface Weight`, `Specular IOR Level`, `Transmission Weight`, `Coat Weight`, and `Emission Strength` replaced older 3.x socket names. Always check `if "Socket Name" in bsdf.inputs:` when setting values.
- **Smooth shading**: Prefer setting `poly.use_smooth = True` on `mesh.polygons` (or `mesh.shade_smooth()` if available) rather than deprecated `use_auto_smooth` (removed in Blender 4.1+).
- **Avoid modal/UI-blocking ops**: Never call blocking file dialogs or modal operators inside `blender_execute_python`.
- **Return structured info**: Assign a JSON-serializable dict/list to `result` inside `blender_execute_python` when you want structured output back without parsing stdout.

## If Connection Fails

If `blender_ping` reports a connection error, guide the user to:
1. Open Blender and ensure **Antigravity Bridge** is enabled (`Edit > Preferences > Get Extensions`).
2. Open the 3D Viewport sidebar (`N`), go to the **Antigravity** tab, and click **Start Bridge** (default port `9876`).
