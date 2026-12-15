"""Main-thread Blender command handlers with strict validation, atomic mutations, and true read-only mode."""

from __future__ import annotations

import base64
import contextlib
import io
import math
import os
import tempfile
import traceback
from typing import Any

import bmesh
import bpy
import mathutils

from .tool_registry import BRIDGE_VERSION, get_action_category

SUPPORTED_PRIMITIVES = (
    "CUBE",
    "UV_SPHERE",
    "ICO_SPHERE",
    "CYLINDER",
    "CONE",
    "TORUS",
    "PLANE",
    "MONKEY",
    "CIRCLE",
    "GRID",
)
SUPPORTED_SHADING_MODES = ("WIREFRAME", "SOLID", "MATERIAL", "RENDERED")

# Optional runtime policy overrides (useful for headless tests where AddonPreferences is absent).
_POLICY_OVERRIDE: dict[str, bool] = {}


def set_runtime_policy_override(
    *,
    read_only_mode: bool | None = None,
    allow_python_execution: bool | None = None,
    auto_undo_push: bool | None = None,
) -> None:
    if read_only_mode is not None:
        _POLICY_OVERRIDE["read_only_mode"] = bool(read_only_mode)
    if allow_python_execution is not None:
        _POLICY_OVERRIDE["allow_python_execution"] = bool(allow_python_execution)
    if auto_undo_push is not None:
        _POLICY_OVERRIDE["auto_undo_push"] = bool(auto_undo_push)


def clear_runtime_policy_override() -> None:
    _POLICY_OVERRIDE.clear()


def _error(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    resp: dict[str, Any] = {"ok": False, "error_code": code, "error": message}
    if details is not None:
        resp["data"] = details
    return resp


def _get_prefs() -> Any | None:
    addons = getattr(bpy.context.preferences, "addons", None)
    if addons is None:
        return None
    addon = addons.get(__package__)
    if addon is None:
        return None
    return addon.preferences


def _is_read_only_mode() -> bool:
    if "read_only_mode" in _POLICY_OVERRIDE:
        return _POLICY_OVERRIDE["read_only_mode"]
    prefs = _get_prefs()
    if prefs is None:
        return False
    return bool(getattr(prefs, "read_only_mode", False))


def _allow_python_execution() -> bool:
    if _is_read_only_mode():
        return False
    if "allow_python_execution" in _POLICY_OVERRIDE:
        return _POLICY_OVERRIDE["allow_python_execution"]
    prefs = _get_prefs()
    if prefs is None:
        return False
    return bool(getattr(prefs, "allow_python_execution", False))


def _auto_undo_push_enabled() -> bool:
    if "auto_undo_push" in _POLICY_OVERRIDE:
        return _POLICY_OVERRIDE["auto_undo_push"]
    prefs = _get_prefs()
    if prefs is None:
        return True
    return bool(getattr(prefs, "auto_undo_push", True))


def _push_undo(message: str) -> None:
    if not _auto_undo_push_enabled():
        return
    try:
        bpy.ops.ed.undo_push(message=message)
    except Exception:
        pass


def _refresh_viewport() -> None:
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        if window.screen is None:
            continue
        for area in window.screen.areas:
            area.tag_redraw()


def _vec_to_list(vec: Any, digits: int = 4) -> list[float]:
    return [round(float(v), digits) for v in vec]


def _serialize_value(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return repr(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (mathutils.Vector, mathutils.Euler, mathutils.Quaternion, mathutils.Color)):
        return [round(float(x), 4) for x in value]
    if isinstance(value, mathutils.Matrix):
        return [[round(float(c), 4) for c in row] for row in value]
    if isinstance(value, dict):
        return {str(k): _serialize_value(v, depth + 1) for k, v in list(value.items())[:100]}
    if isinstance(value, (list, tuple, set)):
        return [_serialize_value(v, depth + 1) for v in list(value)[:100]]
    if hasattr(value, "__len__") and hasattr(value, "__iter__") and not isinstance(value, (bytes, bytearray)):
        try:
            return [_serialize_value(v, depth + 1) for v in list(value)[:32]]
        except Exception:
            pass
    return repr(value)


def _collection_tree(coll: bpy.types.Collection) -> dict[str, Any]:
    return {
        "name": coll.name,
        "objects": [obj.name for obj in coll.objects],
        "children": [_collection_tree(child) for child in coll.children],
    }


# -------------------------------------------------------------------------
# Strict pre-mutation validators
# -------------------------------------------------------------------------
def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _validate_allowed_keys(params: dict[str, Any], allowed: set[str]) -> str | None:
    unknown = sorted(set(params.keys()) - allowed)
    if unknown:
        return f"Unexpected parameter(s): {', '.join(unknown)}."
    return None


def _validate_vec3(val: Any, field: str) -> tuple[tuple[float, float, float] | None, str | None]:
    if not isinstance(val, (list, tuple)) or len(val) != 3 or not all(_is_number(v) for v in val):
        return None, f"Parameter '{field}' must be an array of 3 finite numbers."
    return (float(val[0]), float(val[1]), float(val[2])), None


def _validate_color(val: Any) -> tuple[list[float] | None, str | None]:
    if not isinstance(val, (list, tuple)) or len(val) not in (3, 4) or not all(_is_number(v) for v in val):
        return None, "Parameter 'color' must be an array of 3 or 4 numbers in [0.0, 1.0]."
    nums = [float(v) for v in val]
    if any(c < 0.0 or c > 1.0 for c in nums):
        return None, "Parameter 'color' components must be between 0.0 and 1.0."
    if len(nums) == 3:
        nums.append(1.0)
    return nums, None


def _validate_bool(val: Any, field: str) -> tuple[bool | None, str | None]:
    if not isinstance(val, bool):
        return None, f"Parameter '{field}' must be a boolean."
    return val, None


def _validate_int_range(val: Any, field: str, lo: int, hi: int) -> tuple[int | None, str | None]:
    if isinstance(val, bool) or not isinstance(val, int):
        return None, f"Parameter '{field}' must be an integer."
    if val < lo or val > hi:
        return None, f"Parameter '{field}' must be between {lo} and {hi}."
    return val, None


def _validate_nonempty_str(val: Any, field: str) -> tuple[str | None, str | None]:
    if not isinstance(val, str) or not val.strip():
        return None, f"Parameter '{field}' must be a non-empty string."
    return val.strip(), None


def _would_create_parent_cycle(obj: Any, candidate_parent: Any) -> bool:
    cur = candidate_parent
    visited: set[int] = set()
    while cur is not None:
        if cur == obj:
            return True
        cid = id(cur)
        if cid in visited:
            break
        visited.add(cid)
        cur = getattr(cur, "parent", None)
    return False


# -------------------------------------------------------------------------
# Handlers
# -------------------------------------------------------------------------
def _handle_ping(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(params, set())
    if err:
        return _error("INVALID_PARAMS", err)

    scene = bpy.context.scene
    render_engines = [
        item.identifier for item in scene.render.bl_rna.properties["engine"].enum_items
    ]
    from . import get_server

    srv = get_server()
    return {
        "ok": True,
        "summary": f"Blender {bpy.app.version_string}",
        "data": {
            "bridge_version": BRIDGE_VERSION,
            "session_id": srv.session_id or None,
            "auth_required": srv.require_auth,
            "blender_version": list(bpy.app.version),
            "blender_version_string": bpy.app.version_string,
            "blend_filepath": bpy.data.filepath or None,
            "is_dirty": bool(bpy.data.is_dirty),
            "scene_name": scene.name,
            "object_count": len(scene.objects),
            "render_engine": scene.render.engine,
            "available_render_engines": render_engines,
            "read_only_mode": _is_read_only_mode(),
            "allow_python_execution": _allow_python_execution(),
            "auto_undo_push": _auto_undo_push_enabled(),
            "background": bool(bpy.app.background),
        },
    }


def _handle_get_scene_info(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(params, {"max_objects", "include_collections"})
    if err:
        return _error("INVALID_PARAMS", err)

    max_objects = 200
    if "max_objects" in params:
        val, err = _validate_int_range(params["max_objects"], "max_objects", 1, 2000)
        if err:
            return _error("INVALID_PARAMS", err)
        assert val is not None
        max_objects = val

    include_collections = True
    if "include_collections" in params:
        val, err = _validate_bool(params["include_collections"], "include_collections")
        if err:
            return _error("INVALID_PARAMS", err)
        assert val is not None
        include_collections = val

    scene = bpy.context.scene
    active_obj = getattr(bpy.context, "active_object", None)
    selected_names = [obj.name for obj in getattr(bpy.context, "selected_objects", [])]

    objects_info: list[dict[str, Any]] = []
    for obj in list(scene.objects)[:max_objects]:
        entry: dict[str, Any] = {
            "name": obj.name,
            "type": obj.type,
            "location": _vec_to_list(obj.location),
            "rotation_deg": [round(math.degrees(a), 2) for a in obj.rotation_euler],
            "scale": _vec_to_list(obj.scale),
            "dimensions": _vec_to_list(obj.dimensions),
            "visible_viewport": not obj.hide_viewport and obj.visible_get(),
            "visible_render": not obj.hide_render,
            "parent": obj.parent.name if obj.parent else None,
            "modifiers": [m.name for m in obj.modifiers],
            "materials": [slot.material.name for slot in obj.material_slots if slot.material],
        }
        if obj.type == "MESH" and obj.data is not None:
            entry["mesh_stats"] = {
                "vertices": len(obj.data.vertices),
                "edges": len(obj.data.edges),
                "polygons": len(obj.data.polygons),
            }
        elif obj.type == "LIGHT" and obj.data is not None:
            entry["light"] = {
                "type": obj.data.type,
                "energy": round(float(obj.data.energy), 3),
                "color": _vec_to_list(obj.data.color),
            }
        elif obj.type == "CAMERA" and obj.data is not None:
            entry["camera"] = {
                "lens": round(float(obj.data.lens), 2),
                "type": obj.data.type,
            }
        objects_info.append(entry)

    data: dict[str, Any] = {
        "scene_name": scene.name,
        "blend_filepath": bpy.data.filepath or None,
        "render": {
            "engine": scene.render.engine,
            "resolution_x": scene.render.resolution_x,
            "resolution_y": scene.render.resolution_y,
            "resolution_percentage": scene.render.resolution_percentage,
        },
        "timeline": {
            "frame_current": scene.frame_current,
            "frame_start": scene.frame_start,
            "frame_end": scene.frame_end,
            "fps": scene.render.fps,
        },
        "active_camera": scene.camera.name if scene.camera else None,
        "active_object": active_obj.name if active_obj else None,
        "selected_objects": selected_names,
        "total_objects": len(scene.objects),
        "objects_truncated": len(scene.objects) > max_objects,
        "objects": objects_info,
        "materials": [m.name for m in bpy.data.materials],
    }
    if include_collections:
        data["collections"] = _collection_tree(scene.collection)

    return {
        "ok": True,
        "summary": f"{len(scene.objects)} objects in '{scene.name}'",
        "data": data,
    }


def _handle_get_object_info(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(params, {"name"})
    if err:
        return _error("INVALID_PARAMS", err)

    name, err = _validate_nonempty_str(params.get("name"), "name")
    if err or name is None:
        return _error("INVALID_PARAMS", err or "Parameter 'name' is required.")

    obj = bpy.data.objects.get(name)
    if obj is None:
        return _error("OBJECT_NOT_FOUND", f"Object '{name}' not found.")

    world_bbox = [
        _vec_to_list(obj.matrix_world @ mathutils.Vector(corner))
        for corner in obj.bound_box
    ]
    xs = [p[0] for p in world_bbox]
    ys = [p[1] for p in world_bbox]
    zs = [p[2] for p in world_bbox]

    modifiers_info = []
    for mod in obj.modifiers:
        m_info: dict[str, Any] = {
            "name": mod.name,
            "type": mod.type,
            "show_viewport": mod.show_viewport,
            "show_render": mod.show_render,
        }
        if mod.type == "NODES" and getattr(mod, "node_group", None) is not None:
            m_info["node_group"] = mod.node_group.name
        modifiers_info.append(m_info)

    custom_props = {k: _serialize_value(obj[k]) for k in obj.keys() if k != "_RNA_UI"}

    data: dict[str, Any] = {
        "name": obj.name,
        "type": obj.type,
        "location": _vec_to_list(obj.location),
        "world_location": _vec_to_list(obj.matrix_world.translation),
        "rotation_euler_deg": [round(math.degrees(a), 3) for a in obj.rotation_euler],
        "rotation_mode": obj.rotation_mode,
        "scale": _vec_to_list(obj.scale),
        "dimensions": _vec_to_list(obj.dimensions),
        "world_bounds": {
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
        },
        "parent": obj.parent.name if obj.parent else None,
        "children": [c.name for c in obj.children],
        "collections": [c.name for c in obj.users_collection],
        "hide_viewport": obj.hide_viewport,
        "hide_render": obj.hide_render,
        "modifiers": modifiers_info,
        "constraints": [{"name": c.name, "type": c.type} for c in obj.constraints],
        "materials": [slot.material.name for slot in obj.material_slots if slot.material],
        "custom_properties": custom_props,
    }

    if obj.type == "MESH" and obj.data is not None:
        mesh = obj.data
        data["mesh"] = {
            "name": mesh.name,
            "vertices": len(mesh.vertices),
            "edges": len(mesh.edges),
            "polygons": len(mesh.polygons),
            "uv_layers": [uv.name for uv in mesh.uv_layers],
            "vertex_groups": [vg.name for vg in obj.vertex_groups],
            "shape_keys": [sk.name for sk in mesh.shape_keys.key_blocks] if mesh.shape_keys else [],
        }

    return {"ok": True, "summary": f"Inspected '{obj.name}' ({obj.type})", "data": data}


def _serialize_node_tree(node_tree: bpy.types.NodeTree) -> dict[str, Any]:
    nodes = []
    for node in node_tree.nodes:
        inputs = []
        for inp in node.inputs:
            inp_info: dict[str, Any] = {
                "name": inp.name,
                "type": inp.type,
                "is_linked": inp.is_linked,
            }
            if hasattr(inp, "default_value") and not inp.is_linked:
                inp_info["default_value"] = _serialize_value(inp.default_value)
            inputs.append(inp_info)
        nodes.append(
            {
                "name": node.name,
                "label": node.label,
                "type": node.type,
                "bl_idname": node.bl_idname,
                "location": _vec_to_list(node.location, 1),
                "inputs": inputs,
                "outputs": [out.name for out in node.outputs],
            }
        )

    links = [
        {
            "from_node": link.from_node.name,
            "from_socket": link.from_socket.name,
            "to_node": link.to_node.name,
            "to_socket": link.to_socket.name,
        }
        for link in node_tree.links
    ]
    return {"name": node_tree.name, "type": node_tree.type, "nodes": nodes, "links": links}


def _handle_get_node_tree(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(params, {"target_type", "name"})
    if err:
        return _error("INVALID_PARAMS", err)

    target_raw = params.get("target_type", "material")
    if not isinstance(target_raw, str):
        return _error("INVALID_PARAMS", "Parameter 'target_type' must be a string.")
    target_type = target_raw.lower()
    if target_type not in ("material", "geometry", "compositor"):
        return _error(
            "INVALID_PARAMS",
            f"Unsupported target_type '{target_type}'. Use 'material', 'geometry', or 'compositor'.",
        )

    name = params.get("name")
    if target_type == "material":
        name_clean, err = _validate_nonempty_str(name, "name")
        if err or name_clean is None:
            return _error("INVALID_PARAMS", "Parameter 'name' (material name) is required.")
        mat = bpy.data.materials.get(name_clean)
        if mat is None:
            return _error("MATERIAL_NOT_FOUND", f"Material '{name_clean}' not found.")
        if mat.node_tree is None:
            return {"ok": True, "summary": f"Material '{name_clean}' has no node tree", "data": {"use_nodes": False}}
        return {
            "ok": True,
            "summary": f"Material '{name_clean}' ({len(mat.node_tree.nodes)} nodes)",
            "data": _serialize_node_tree(mat.node_tree),
        }

    if target_type == "geometry":
        name_clean, err = _validate_nonempty_str(name, "name")
        if err or name_clean is None:
            return _error("INVALID_PARAMS", "Parameter 'name' (node group or object name) is required.")
        group = bpy.data.node_groups.get(name_clean)
        if group is None:
            obj = bpy.data.objects.get(name_clean)
            if obj is not None:
                for mod in obj.modifiers:
                    if mod.type == "NODES" and getattr(mod, "node_group", None) is not None:
                        group = mod.node_group
                        break
        if group is None:
            return _error("NODE_GROUP_NOT_FOUND", f"Geometry node group for '{name_clean}' not found.")
        return {
            "ok": True,
            "summary": f"Geometry Nodes '{group.name}' ({len(group.nodes)} nodes)",
            "data": _serialize_node_tree(group),
        }

    scene = bpy.context.scene
    tree = getattr(scene, "compositing_node_group", None) or getattr(scene, "node_tree", None)
    if tree is None:
        return {"ok": True, "summary": "Compositor has no active node tree", "data": {"use_nodes": False}}
    return {
        "ok": True,
        "summary": f"Compositor ({len(tree.nodes)} nodes)",
        "data": _serialize_node_tree(tree),
    }


def _handle_execute_python(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(params, {"code", "undo_label", "push_undo"})
    if err:
        return _error("INVALID_PARAMS", err)

    code, err = _validate_nonempty_str(params.get("code"), "code")
    if err or code is None:
        return _error("INVALID_PARAMS", err or "Parameter 'code' must be a non-empty Python string.")

    undo_label = "Antigravity: Execute Python"
    if "undo_label" in params and params["undo_label"] is not None:
        if not isinstance(params["undo_label"], str):
            return _error("INVALID_PARAMS", "Parameter 'undo_label' must be a string.")
        undo_label = params["undo_label"].strip() or undo_label

    push_undo = True
    if "push_undo" in params:
        val, err = _validate_bool(params["push_undo"], "push_undo")
        if err or val is None:
            return _error("INVALID_PARAMS", err or "Parameter 'push_undo' must be a boolean.")
        push_undo = val

    # Syntax pre-check before touching undo history or scene
    try:
        compiled = compile(code, "<antigravity_python>", "exec")
    except SyntaxError as exc:
        return _error(
            "SYNTAX_ERROR",
            f"Python syntax error on line {exc.lineno}: {exc.msg}",
            {"lineno": exc.lineno, "offset": exc.offset, "text": exc.text},
        )

    if push_undo:
        _push_undo(f"Before: {undo_label}")

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    namespace: dict[str, Any] = {
        "__name__": "__antigravity__",
        "bpy": bpy,
        "bmesh": bmesh,
        "math": math,
        "mathutils": mathutils,
        "result": None,
    }

    try:
        with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
            exec(compiled, namespace, namespace)
    except Exception:
        tb = traceback.format_exc()
        return _error(
            "EXECUTION_ERROR",
            "Python execution raised an exception.",
            {
                "stdout": stdout_buf.getvalue(),
                "stderr": stderr_buf.getvalue(),
                "traceback": tb,
            },
        )

    _refresh_viewport()
    if push_undo:
        _push_undo(undo_label)

    return {
        "ok": True,
        "summary": undo_label,
        "data": {
            "stdout": stdout_buf.getvalue(),
            "stderr": stderr_buf.getvalue(),
            "result": _serialize_value(namespace.get("result")),
        },
    }


def _find_view3d_context() -> tuple[Any, Any, Any, Any] | None:
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return None
    for window in wm.windows:
        if window.screen is None:
            continue
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                window_region = next((r for r in area.regions if r.type == "WINDOW"), None)
                space = area.spaces.active if area.spaces else None
                if window_region is not None and space is not None:
                    return window, area, window_region, space
    return None


def _handle_capture_viewport(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(
        params,
        {"mode", "width", "height", "shading", "camera_view", "output_path", "include_base64"},
    )
    if err:
        return _error("INVALID_PARAMS", err)

    mode_raw = params.get("mode", "viewport")
    if not isinstance(mode_raw, str) or mode_raw.lower() not in ("viewport", "render"):
        return _error("INVALID_PARAMS", "Parameter 'mode' must be 'viewport' or 'render'.")
    mode = mode_raw.lower()

    width, err = _validate_int_range(params.get("width", 1024), "width", 128, 2048)
    if err or width is None:
        return _error("INVALID_PARAMS", err or "Invalid 'width'.")

    height, err = _validate_int_range(params.get("height", 768), "height", 128, 2048)
    if err or height is None:
        return _error("INVALID_PARAMS", err or "Invalid 'height'.")

    shading = params.get("shading")
    shading_upper: str | None = None
    if shading is not None:
        if not isinstance(shading, str) or shading.upper() not in SUPPORTED_SHADING_MODES:
            return _error(
                "INVALID_PARAMS",
                f"Parameter 'shading' must be one of {', '.join(SUPPORTED_SHADING_MODES)}.",
            )
        shading_upper = shading.upper()

    camera_view, err = _validate_bool(params.get("camera_view", False), "camera_view")
    if err or camera_view is None:
        return _error("INVALID_PARAMS", err or "Invalid 'camera_view'.")

    include_base64, err = _validate_bool(params.get("include_base64", True), "include_base64")
    if err or include_base64 is None:
        return _error("INVALID_PARAMS", err or "Invalid 'include_base64'.")

    output_path = params.get("output_path")
    is_temp_file = False
    if output_path is not None:
        clean_out, err = _validate_nonempty_str(output_path, "output_path")
        if err or clean_out is None:
            return _error("INVALID_PARAMS", err or "Invalid 'output_path'.")
        target_path = os.path.abspath(clean_out)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
    else:
        fd, target_path = tempfile.mkstemp(prefix="antigravity_blender_", suffix=".png")
        os.close(fd)
        is_temp_file = True

    scene = bpy.context.scene
    render = scene.render
    orig_filepath = render.filepath
    orig_format = render.image_settings.file_format
    orig_res_x = render.resolution_x
    orig_res_y = render.resolution_y
    orig_res_pct = render.resolution_percentage

    view3d = _find_view3d_context()
    orig_shading_type = None
    orig_view_persp = None

    try:
        render.filepath = target_path
        render.image_settings.file_format = "PNG"
        render.resolution_x = width
        render.resolution_y = height
        render.resolution_percentage = 100

        used_mode = mode
        if mode == "viewport" and view3d is not None and not bpy.app.background:
            window, area, region, space = view3d
            if shading_upper is not None:
                orig_shading_type = space.shading.type
                space.shading.type = shading_upper
            if camera_view and scene.camera is not None and space.region_3d is not None:
                orig_view_persp = space.region_3d.view_perspective
                space.region_3d.view_perspective = "CAMERA"

            with bpy.context.temp_override(window=window, area=area, region=region):
                bpy.ops.render.opengl(write_still=True)
        else:
            used_mode = "render"
            if scene.camera is None:
                return _error(
                    "NO_ACTIVE_CAMERA",
                    "Cannot capture image: no 3D Viewport available (or render mode requested) "
                    "and the scene has no active camera.",
                )
            bpy.ops.render.render(write_still=True)

        if not os.path.exists(target_path) or os.path.getsize(target_path) == 0:
            return _error("RENDER_ERROR", f"Capture did not produce an image at {target_path}.")

        size_bytes = os.path.getsize(target_path)
        data: dict[str, Any] = {
            "path": None if (is_temp_file and _is_read_only_mode()) else target_path,
            "mode": used_mode,
            "width": width,
            "height": height,
            "size_bytes": size_bytes,
        }
        if include_base64:
            with open(target_path, "rb") as fh:
                data["image_base64"] = base64.b64encode(fh.read()).decode("ascii")
            data["mime_type"] = "image/png"

        return {
            "ok": True,
            "summary": f"Captured {used_mode} ({width}x{height})",
            "data": data,
        }
    finally:
        render.filepath = orig_filepath
        render.image_settings.file_format = orig_format
        render.resolution_x = orig_res_x
        render.resolution_y = orig_res_y
        render.resolution_percentage = orig_res_pct
        if view3d is not None:
            _w, _a, _r, space = view3d
            if orig_shading_type is not None:
                space.shading.type = orig_shading_type
            if orig_view_persp is not None and space.region_3d is not None:
                space.region_3d.view_perspective = orig_view_persp
        # In Read-Only mode, leave zero temporary files on disk after encoding base64.
        if is_temp_file and _is_read_only_mode():
            try:
                if os.path.exists(target_path):
                    os.remove(target_path)
            except OSError:
                pass


def _handle_create_primitive(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(params, {"primitive", "name", "location", "rotation_deg", "scale", "color"})
    if err:
        return _error("INVALID_PARAMS", err)

    prim_raw = params.get("primitive", "CUBE")
    if not isinstance(prim_raw, str) or prim_raw.upper() not in SUPPORTED_PRIMITIVES:
        return _error(
            "INVALID_PARAMS",
            f"Unknown primitive '{prim_raw}'. Supported: {', '.join(SUPPORTED_PRIMITIVES)}.",
        )
    prim_type = prim_raw.upper()

    name_clean: str | None = None
    if "name" in params and params["name"] is not None:
        name_clean, err = _validate_nonempty_str(params["name"], "name")
        if err:
            return _error("INVALID_PARAMS", err)

    loc_tuple, err = _validate_vec3(params.get("location", [0.0, 0.0, 0.0]), "location")
    if err or loc_tuple is None:
        return _error("INVALID_PARAMS", err or "Invalid 'location'.")

    rot_deg_tuple, err = _validate_vec3(params.get("rotation_deg", [0.0, 0.0, 0.0]), "rotation_deg")
    if err or rot_deg_tuple is None:
        return _error("INVALID_PARAMS", err or "Invalid 'rotation_deg'.")

    scale_tuple, err = _validate_vec3(params.get("scale", [1.0, 1.0, 1.0]), "scale")
    if err or scale_tuple is None:
        return _error("INVALID_PARAMS", err or "Invalid 'scale'.")

    rgba: list[float] | None = None
    if "color" in params and params["color"] is not None:
        rgba, err = _validate_color(params["color"])
        if err:
            return _error("INVALID_PARAMS", err)

    rot_rad = tuple(math.radians(a) for a in rot_deg_tuple)
    _push_undo(f"Before: Create {prim_type}")

    op_map = {
        "CUBE": lambda: bpy.ops.mesh.primitive_cube_add(location=loc_tuple, rotation=rot_rad),
        "UV_SPHERE": lambda: bpy.ops.mesh.primitive_uv_sphere_add(location=loc_tuple, rotation=rot_rad),
        "ICO_SPHERE": lambda: bpy.ops.mesh.primitive_ico_sphere_add(location=loc_tuple, rotation=rot_rad),
        "CYLINDER": lambda: bpy.ops.mesh.primitive_cylinder_add(location=loc_tuple, rotation=rot_rad),
        "CONE": lambda: bpy.ops.mesh.primitive_cone_add(location=loc_tuple, rotation=rot_rad),
        "TORUS": lambda: bpy.ops.mesh.primitive_torus_add(location=loc_tuple, rotation=rot_rad),
        "PLANE": lambda: bpy.ops.mesh.primitive_plane_add(location=loc_tuple, rotation=rot_rad),
        "MONKEY": lambda: bpy.ops.mesh.primitive_monkey_add(location=loc_tuple, rotation=rot_rad),
        "CIRCLE": lambda: bpy.ops.mesh.primitive_circle_add(location=loc_tuple, rotation=rot_rad),
        "GRID": lambda: bpy.ops.mesh.primitive_grid_add(location=loc_tuple, rotation=rot_rad),
    }

    op_map[prim_type]()
    obj = bpy.context.active_object
    if obj is None:
        return _error("INTERNAL_ERROR", "Blender did not return an active object after creation.")

    obj.scale = scale_tuple
    if name_clean is not None:
        obj.name = name_clean

    if rgba is not None:
        mat = bpy.data.materials.new(name=f"{obj.name}_Mat")
        if bpy.app.version < (5, 0, 0) and hasattr(mat, "use_nodes"):
            mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
        if bsdf is not None and "Base Color" in bsdf.inputs:
            bsdf.inputs["Base Color"].default_value = rgba
        obj.data.materials.append(mat)

    _refresh_viewport()
    _push_undo(f"Antigravity: Create {obj.name}")

    return {
        "ok": True,
        "summary": f"Created {prim_type} '{obj.name}'",
        "data": {
            "name": obj.name,
            "type": obj.type,
            "location": _vec_to_list(obj.location),
            "rotation_deg": [round(math.degrees(a), 2) for a in obj.rotation_euler],
            "scale": _vec_to_list(obj.scale),
        },
    }


def _handle_modify_object(params: dict[str, Any]) -> dict[str, Any]:
    """Validate EVERY parameter first, then apply mutations atomically."""
    allowed = {
        "name",
        "new_name",
        "location",
        "rotation_deg",
        "scale",
        "hide_viewport",
        "hide_render",
        "parent",
        "shading",
        "delete",
    }
    err = _validate_allowed_keys(params, allowed)
    if err:
        return _error("INVALID_PARAMS", err)

    name, err = _validate_nonempty_str(params.get("name"), "name")
    if err or name is None:
        return _error("INVALID_PARAMS", err or "Parameter 'name' is required.")

    obj = bpy.data.objects.get(name)
    if obj is None:
        return _error("OBJECT_NOT_FOUND", f"Object '{name}' not found.")

    # Phase 1: Validate ALL parameters before changing a single property on `obj`!
    delete_flag = False
    if "delete" in params:
        val, err = _validate_bool(params["delete"], "delete")
        if err or val is None:
            return _error("INVALID_PARAMS", err or "Invalid 'delete'.")
        delete_flag = val

    if delete_flag:
        _push_undo(f"Before: Delete {name}")
        bpy.data.objects.remove(obj, do_unlink=True)
        _refresh_viewport()
        _push_undo(f"Antigravity: Delete {name}")
        return {"ok": True, "summary": f"Deleted '{name}'", "data": {"deleted": name}}

    new_name: str | None = None
    if "new_name" in params:
        new_name, err = _validate_nonempty_str(params["new_name"], "new_name")
        if err:
            return _error("INVALID_PARAMS", err)

    new_loc: tuple[float, float, float] | None = None
    if "location" in params:
        new_loc, err = _validate_vec3(params["location"], "location")
        if err:
            return _error("INVALID_PARAMS", err)

    new_rot: tuple[float, float, float] | None = None
    if "rotation_deg" in params:
        rot_deg, err = _validate_vec3(params["rotation_deg"], "rotation_deg")
        if err or rot_deg is None:
            return _error("INVALID_PARAMS", err or "Invalid 'rotation_deg'.")
        new_rot = tuple(math.radians(a) for a in rot_deg)

    new_scale: tuple[float, float, float] | None = None
    if "scale" in params:
        new_scale, err = _validate_vec3(params["scale"], "scale")
        if err:
            return _error("INVALID_PARAMS", err)

    new_hide_vp: bool | None = None
    if "hide_viewport" in params:
        new_hide_vp, err = _validate_bool(params["hide_viewport"], "hide_viewport")
        if err:
            return _error("INVALID_PARAMS", err)

    new_hide_render: bool | None = None
    if "hide_render" in params:
        new_hide_render, err = _validate_bool(params["hide_render"], "hide_render")
        if err:
            return _error("INVALID_PARAMS", err)

    set_parent = False
    resolved_parent: Any = None
    if "parent" in params:
        set_parent = True
        parent_val = params["parent"]
        if parent_val is None or parent_val == "":
            resolved_parent = None
        elif isinstance(parent_val, str):
            parent_obj = bpy.data.objects.get(parent_val)
            if parent_obj is None:
                return _error("OBJECT_NOT_FOUND", f"Parent object '{parent_val}' not found.")
            if _would_create_parent_cycle(obj, parent_obj):
                return _error("INVALID_PARAMS", f"Setting parent to '{parent_val}' would create a parenting cycle.")
            resolved_parent = parent_obj
        else:
            return _error("INVALID_PARAMS", "Parameter 'parent' must be a string object name or null.")

    new_smooth: bool | None = None
    if "shading" in params:
        shade_raw = params["shading"]
        if not isinstance(shade_raw, str) or shade_raw.lower() not in ("smooth", "flat"):
            return _error("INVALID_PARAMS", "Parameter 'shading' must be 'smooth' or 'flat'.")
        if obj.type != "MESH" or obj.data is None:
            return _error("INVALID_PARAMS", f"Cannot set shading on non-mesh object '{name}' ({obj.type}).")
        new_smooth = shade_raw.lower() == "smooth"

    # Phase 2: All validations succeeded — apply mutations atomically!
    _push_undo(f"Before: Modify {name}")
    if new_name is not None:
        obj.name = new_name
    if new_loc is not None:
        obj.location = new_loc
    if new_rot is not None:
        obj.rotation_euler = new_rot
    if new_scale is not None:
        obj.scale = new_scale
    if new_hide_vp is not None:
        obj.hide_viewport = new_hide_vp
    if new_hide_render is not None:
        obj.hide_render = new_hide_render
    if set_parent:
        obj.parent = resolved_parent
    if new_smooth is not None:
        for poly in obj.data.polygons:
            poly.use_smooth = new_smooth

    _refresh_viewport()
    _push_undo(f"Antigravity: Modify {obj.name}")

    return {
        "ok": True,
        "summary": f"Modified '{obj.name}'",
        "data": {
            "name": obj.name,
            "location": _vec_to_list(obj.location),
            "rotation_deg": [round(math.degrees(a), 2) for a in obj.rotation_euler],
            "scale": _vec_to_list(obj.scale),
            "hide_viewport": obj.hide_viewport,
            "hide_render": obj.hide_render,
            "parent": obj.parent.name if obj.parent else None,
        },
    }


def _handle_undo_last(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(params, set())
    if err:
        return _error("INVALID_PARAMS", err)
    try:
        bpy.ops.ed.undo()
    except Exception as exc:
        return _error("EXECUTION_ERROR", f"Undo failed: {exc}")
    _refresh_viewport()
    return {"ok": True, "summary": "Undid last step", "data": {"undone": True}}


def _handle_save_blend(params: dict[str, Any]) -> dict[str, Any]:
    err = _validate_allowed_keys(params, {"filepath"})
    if err:
        return _error("INVALID_PARAMS", err)

    filepath = params.get("filepath")
    if filepath is not None:
        clean_fp, err = _validate_nonempty_str(filepath, "filepath")
        if err or clean_fp is None:
            return _error("INVALID_PARAMS", err or "Invalid 'filepath'.")
        abs_path = os.path.abspath(clean_fp)
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=abs_path)
        saved_path = abs_path
    else:
        if not bpy.data.filepath:
            return _error(
                "INVALID_PARAMS",
                "Current file has never been saved. Provide a 'filepath' parameter.",
            )
        bpy.ops.wm.save_mainfile()
        saved_path = bpy.data.filepath

    return {
        "ok": True,
        "summary": f"Saved {os.path.basename(saved_path)}",
        "data": {"filepath": saved_path},
    }


HANDLERS = {
    "ping": _handle_ping,
    "get_scene_info": _handle_get_scene_info,
    "get_object_info": _handle_get_object_info,
    "get_node_tree": _handle_get_node_tree,
    "execute_python": _handle_execute_python,
    "capture_viewport": _handle_capture_viewport,
    "create_primitive": _handle_create_primitive,
    "modify_object": _handle_modify_object,
    "undo_last": _handle_undo_last,
    "save_blend": _handle_save_blend,
}


def dispatch_command(action: str, params: dict[str, Any]) -> dict[str, Any]:
    handler = HANDLERS.get(action)
    if handler is None:
        return _error(
            "UNKNOWN_ACTION",
            f"Unknown action '{action}'. Available: {', '.join(sorted(HANDLERS))}.",
        )

    # Central permission enforcement by operation category!
    category = get_action_category(action, params)
    if _is_read_only_mode() and category != "read":
        return _error(
            "READ_ONLY_MODE",
            (
                f"Action '{action}' (category '{category}') is blocked because Read-Only Mode "
                "is enabled in View3D > Sidebar (N) > Antigravity."
            ),
            {"action": action, "category": category},
        )

    if category == "execute_code" and not _allow_python_execution():
        return _error(
            "PYTHON_EXECUTION_DISABLED",
            (
                "Python execution is currently disabled in Blender "
                "(enable 'Allow Python Execution' in View3D > Sidebar (N) > Antigravity)."
            ),
            {"action": action, "category": category},
        )

    return handler(params)
