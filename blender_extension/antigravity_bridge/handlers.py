"""Main-thread Blender command handlers for Antigravity Bridge."""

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

BRIDGE_VERSION = "0.1.0"


def _get_prefs() -> Any | None:
    addons = getattr(bpy.context.preferences, "addons", None)
    if addons is None:
        return None
    addon = addons.get(__package__)
    if addon is None:
        return None
    return addon.preferences


def _allow_python_execution() -> bool:
    prefs = _get_prefs()
    if prefs is None:
        return True
    return bool(getattr(prefs, "allow_python_execution", True))


def _auto_undo_push_enabled() -> bool:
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
        # Background mode or certain contexts may not support undo_push.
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
    # Blender bpy_prop_array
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


def _handle_ping(_params: dict[str, Any]) -> dict[str, Any]:
    scene = bpy.context.scene
    render_engines = [
        item.identifier for item in scene.render.bl_rna.properties["engine"].enum_items
    ]
    return {
        "ok": True,
        "summary": f"Blender {bpy.app.version_string}",
        "data": {
            "bridge_version": BRIDGE_VERSION,
            "blender_version": list(bpy.app.version),
            "blender_version_string": bpy.app.version_string,
            "blend_filepath": bpy.data.filepath or None,
            "is_dirty": bool(bpy.data.is_dirty),
            "scene_name": scene.name,
            "object_count": len(scene.objects),
            "render_engine": scene.render.engine,
            "available_render_engines": render_engines,
            "allow_python_execution": _allow_python_execution(),
            "auto_undo_push": _auto_undo_push_enabled(),
            "background": bool(bpy.app.background),
        },
    }


def _handle_get_scene_info(params: dict[str, Any]) -> dict[str, Any]:
    scene = bpy.context.scene
    max_objects = int(params.get("max_objects", 200))
    include_collections = bool(params.get("include_collections", True))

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
    name = params.get("name")
    if not name or not isinstance(name, str):
        return {"ok": False, "error": "Parameter 'name' (object name) is required."}

    obj = bpy.data.objects.get(name)
    if obj is None:
        return {"ok": False, "error": f"Object '{name}' not found."}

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

    custom_props = {
        k: _serialize_value(obj[k])
        for k in obj.keys()
        if k != "_RNA_UI"
    }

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
    target_type = str(params.get("target_type", "material")).lower()
    name = params.get("name")

    if target_type == "material":
        if not name:
            return {"ok": False, "error": "Parameter 'name' (material name) is required."}
        mat = bpy.data.materials.get(name)
        if mat is None:
            return {"ok": False, "error": f"Material '{name}' not found."}
        if mat.node_tree is None:
            return {"ok": True, "summary": f"Material '{name}' has no node tree", "data": {"use_nodes": False}}
        return {
            "ok": True,
            "summary": f"Material '{name}' ({len(mat.node_tree.nodes)} nodes)",
            "data": _serialize_node_tree(mat.node_tree),
        }

    if target_type == "geometry":
        if not name:
            return {"ok": False, "error": "Parameter 'name' (node group or object name) is required."}
        group = bpy.data.node_groups.get(name)
        if group is None:
            obj = bpy.data.objects.get(name)
            if obj is not None:
                for mod in obj.modifiers:
                    if mod.type == "NODES" and getattr(mod, "node_group", None) is not None:
                        group = mod.node_group
                        break
        if group is None:
            return {"ok": False, "error": f"Geometry node group for '{name}' not found."}
        return {
            "ok": True,
            "summary": f"Geometry Nodes '{group.name}' ({len(group.nodes)} nodes)",
            "data": _serialize_node_tree(group),
        }

    if target_type == "compositor":
        scene = bpy.context.scene
        tree = getattr(scene, "compositing_node_group", None) or getattr(scene, "node_tree", None)
        if tree is None:
            return {"ok": True, "summary": "Compositor has no active node tree", "data": {"use_nodes": False}}
        return {
            "ok": True,
            "summary": f"Compositor ({len(tree.nodes)} nodes)",
            "data": _serialize_node_tree(tree),
        }

    return {"ok": False, "error": f"Unsupported target_type '{target_type}'. Use 'material', 'geometry', or 'compositor'."}


def _handle_execute_python(params: dict[str, Any]) -> dict[str, Any]:
    if not _allow_python_execution():
        return {
            "ok": False,
            "error": (
                "Python execution is currently disabled in Blender "
                "(enable 'Allow Python Execution' in View3D > Sidebar > Antigravity)."
            ),
        }

    code = params.get("code")
    if not isinstance(code, str) or not code.strip():
        return {"ok": False, "error": "Parameter 'code' must be a non-empty Python string."}

    undo_label = str(params.get("undo_label") or "Antigravity: Execute Python")
    push_undo = bool(params.get("push_undo", True))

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
            exec(compile(code, "<antigravity_python>", "exec"), namespace, namespace)
    except Exception:
        tb = traceback.format_exc()
        return {
            "ok": False,
            "error": "Python execution raised an exception.",
            "data": {
                "stdout": stdout_buf.getvalue(),
                "stderr": stderr_buf.getvalue(),
                "traceback": tb,
            },
        }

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
    scene = bpy.context.scene
    render = scene.render
    mode = str(params.get("mode", "viewport")).lower()
    width = max(128, min(2048, int(params.get("width", 1024))))
    height = max(128, min(2048, int(params.get("height", 768))))
    shading = params.get("shading")
    camera_view = bool(params.get("camera_view", False))
    include_base64 = bool(params.get("include_base64", True))

    output_path = params.get("output_path")
    if output_path and isinstance(output_path, str):
        target_path = os.path.abspath(output_path)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
    else:
        fd, target_path = tempfile.mkstemp(prefix="antigravity_blender_", suffix=".png")
        os.close(fd)

    # Save current render settings so we leave the user's scene untouched.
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
            if shading and isinstance(shading, str):
                shading_upper = shading.upper()
                if shading_upper in ("WIREFRAME", "SOLID", "MATERIAL", "RENDERED"):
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
                return {
                    "ok": False,
                    "error": (
                        "Cannot capture image: no 3D Viewport available (or render mode requested) "
                        "and the scene has no active camera."
                    ),
                }
            bpy.ops.render.render(write_still=True)

        if not os.path.exists(target_path) or os.path.getsize(target_path) == 0:
            return {"ok": False, "error": f"Capture did not produce an image at {target_path}."}

        data: dict[str, Any] = {
            "path": target_path,
            "mode": used_mode,
            "width": width,
            "height": height,
            "size_bytes": os.path.getsize(target_path),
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


def _handle_create_primitive(params: dict[str, Any]) -> dict[str, Any]:
    prim_type = str(params.get("primitive", "CUBE")).upper()
    name = params.get("name")
    location = params.get("location", [0.0, 0.0, 0.0])
    rotation_deg = params.get("rotation_deg", [0.0, 0.0, 0.0])
    scale = params.get("scale", [1.0, 1.0, 1.0])
    color = params.get("color")

    rot_rad = [math.radians(float(a)) for a in rotation_deg]
    loc_tuple = tuple(float(v) for v in location)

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
    creator = op_map.get(prim_type)
    if creator is None:
        return {
            "ok": False,
            "error": f"Unknown primitive '{prim_type}'. Supported: {', '.join(sorted(op_map))}.",
        }

    creator()
    obj = bpy.context.active_object
    if obj is None:
        return {"ok": False, "error": "Blender did not return an active object after creation."}

    obj.scale = tuple(float(v) for v in scale)
    if name and isinstance(name, str):
        obj.name = name

    if color and isinstance(color, (list, tuple)) and len(color) in (3, 4):
        rgba = [float(c) for c in color] + ([1.0] if len(color) == 3 else [])
        mat = bpy.data.materials.new(name=f"{obj.name}_Mat")
        if bpy.app.version < (5, 0, 0) and hasattr(mat, "use_nodes"):
            mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
        if bsdf is not None:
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
    name = params.get("name")
    if not name or not isinstance(name, str):
        return {"ok": False, "error": "Parameter 'name' is required."}

    obj = bpy.data.objects.get(name)
    if obj is None:
        return {"ok": False, "error": f"Object '{name}' not found."}

    _push_undo(f"Before: Modify {name}")

    if params.get("delete"):
        bpy.data.objects.remove(obj, do_unlink=True)
        _refresh_viewport()
        _push_undo(f"Antigravity: Delete {name}")
        return {"ok": True, "summary": f"Deleted '{name}'", "data": {"deleted": name}}

    if isinstance(params.get("new_name"), str) and params["new_name"].strip():
        obj.name = params["new_name"].strip()
    if isinstance(params.get("location"), list) and len(params["location"]) == 3:
        obj.location = tuple(float(v) for v in params["location"])
    if isinstance(params.get("rotation_deg"), list) and len(params["rotation_deg"]) == 3:
        obj.rotation_euler = tuple(math.radians(float(v)) for v in params["rotation_deg"])
    if isinstance(params.get("scale"), list) and len(params["scale"]) == 3:
        obj.scale = tuple(float(v) for v in params["scale"])
    if "hide_viewport" in params:
        obj.hide_viewport = bool(params["hide_viewport"])
    if "hide_render" in params:
        obj.hide_render = bool(params["hide_render"])
    if "parent" in params:
        parent_name = params["parent"]
        if parent_name is None or parent_name == "":
            obj.parent = None
        else:
            parent_obj = bpy.data.objects.get(str(parent_name))
            if parent_obj is None:
                return {"ok": False, "error": f"Parent object '{parent_name}' not found."}
            obj.parent = parent_obj
    if isinstance(params.get("shading"), str) and obj.type == "MESH" and obj.data is not None:
        shade_mode = params["shading"].lower()
        if shade_mode in ("smooth", "flat"):
            smooth = shade_mode == "smooth"
            for poly in obj.data.polygons:
                poly.use_smooth = smooth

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


def _handle_undo_last(_params: dict[str, Any]) -> dict[str, Any]:
    try:
        bpy.ops.ed.undo()
    except Exception as exc:
        return {"ok": False, "error": f"Undo failed: {exc}"}
    _refresh_viewport()
    return {"ok": True, "summary": "Undid last step", "data": {"undone": True}}


def _handle_save_blend(params: dict[str, Any]) -> dict[str, Any]:
    filepath = params.get("filepath")
    if filepath and isinstance(filepath, str):
        abs_path = os.path.abspath(filepath)
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=abs_path)
        saved_path = abs_path
    else:
        if not bpy.data.filepath:
            return {
                "ok": False,
                "error": "Current file has never been saved. Provide a 'filepath' parameter.",
            }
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
        return {
            "ok": False,
            "error": f"Unknown action '{action}'. Available: {', '.join(sorted(HANDLERS))}.",
        }
    return handler(params)
