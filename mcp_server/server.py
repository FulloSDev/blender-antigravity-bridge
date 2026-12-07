"""Zero-dependency MCP (Model Context Protocol) stdio server for Antigravity <-> Blender."""

from __future__ import annotations

import json
import sys
import traceback
from typing import Any

from blender_client import BlenderConnectionError, send_command

SERVER_NAME = "blender-bridge"
SERVER_VERSION = "0.1.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "blender_ping",
        "description": (
            "Check connectivity to the live Blender session and return Blender version, "
            "active .blend file path, render engine, object count, and safety toggles."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_get_scene_info",
        "description": (
            "Inspect the active Blender scene: render settings, timeline, active camera, "
            "selected/active objects, collections hierarchy, materials, and object transforms/stats."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_objects": {
                    "type": "integer",
                    "description": "Maximum number of objects to return (default 200).",
                    "default": 200,
                },
                "include_collections": {
                    "type": "boolean",
                    "description": "Include the nested collection hierarchy (default true).",
                    "default": True,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_get_object_info",
        "description": (
            "Inspect a specific Blender object in detail: local/world transforms, bounding box, "
            "mesh topology stats, UVs, modifiers, constraints, materials, and custom properties."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Exact name of the Blender object.",
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_get_node_tree",
        "description": (
            "Inspect a Blender node graph (material Shader Nodes, Geometry Nodes group/object, "
            "or scene Compositor), returning nodes, unlinked input values, and links."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_type": {
                    "type": "string",
                    "enum": ["material", "geometry", "compositor"],
                    "description": "Kind of node tree to inspect.",
                    "default": "material",
                },
                "name": {
                    "type": "string",
                    "description": "Material name, Geometry Node group name, or object name (not needed for compositor).",
                },
            },
            "required": ["target_type"],
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_execute_python",
        "description": (
            "Execute Python (bpy/bmesh/mathutils) code on Blender's main thread. "
            "Pre-populated globals: bpy, bmesh, math, mathutils, and optional 'result' variable. "
            "Automatically refreshes the viewport and pushes an Undo checkpoint."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Python code to execute inside Blender.",
                },
                "undo_label": {
                    "type": "string",
                    "description": "Short label shown in Blender's Undo history and activity log.",
                    "default": "Antigravity: Execute Python",
                },
                "push_undo": {
                    "type": "boolean",
                    "description": "Create an Undo checkpoint before/after execution (default true).",
                    "default": True,
                },
            },
            "required": ["code"],
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_capture_viewport",
        "description": (
            "Capture a PNG screenshot of the Blender 3D viewport (fast OpenGL preview) or a "
            "camera render so you can visually inspect geometry, framing, lighting, and materials."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["viewport", "render"],
                    "description": "'viewport' for fast OpenGL preview (default), 'render' for full camera render.",
                    "default": "viewport",
                },
                "width": {
                    "type": "integer",
                    "description": "Image width in pixels (128-2048, default 1024).",
                    "default": 1024,
                },
                "height": {
                    "type": "integer",
                    "description": "Image height in pixels (128-2048, default 768).",
                    "default": 768,
                },
                "shading": {
                    "type": "string",
                    "enum": ["WIREFRAME", "SOLID", "MATERIAL", "RENDERED"],
                    "description": "Optional temporary viewport shading override (viewport mode only).",
                },
                "camera_view": {
                    "type": "boolean",
                    "description": "Temporarily switch viewport to active camera view before capturing.",
                    "default": False,
                },
                "output_path": {
                    "type": "string",
                    "description": "Optional absolute file path to save the PNG. Defaults to a temp file.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_create_primitive",
        "description": (
            "Quickly add a mesh primitive (CUBE, UV_SPHERE, ICO_SPHERE, CYLINDER, CONE, TORUS, "
            "PLANE, MONKEY, CIRCLE, GRID) with optional name, transform, and Principled BSDF color."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "primitive": {
                    "type": "string",
                    "enum": [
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
                    ],
                    "default": "CUBE",
                },
                "name": {"type": "string", "description": "Optional name for the created object."},
                "location": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 3,
                    "maxItems": 3,
                    "description": "[x, y, z] location in meters.",
                },
                "rotation_deg": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 3,
                    "maxItems": 3,
                    "description": "[rx, ry, rz] Euler rotation in degrees.",
                },
                "scale": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 3,
                    "maxItems": 3,
                    "description": "[sx, sy, sz] scale factors.",
                },
                "color": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 3,
                    "maxItems": 4,
                    "description": "Optional [r, g, b] or [r, g, b, a] linear color (0.0-1.0).",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_modify_object",
        "description": (
            "Modify or delete an existing Blender object: rename, move, rotate, scale, "
            "toggle viewport/render visibility, set parent, set smooth/flat shading, or delete."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Existing object name."},
                "new_name": {"type": "string", "description": "New name for the object."},
                "location": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 3,
                    "maxItems": 3,
                },
                "rotation_deg": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 3,
                    "maxItems": 3,
                },
                "scale": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 3,
                    "maxItems": 3,
                },
                "hide_viewport": {"type": "boolean"},
                "hide_render": {"type": "boolean"},
                "parent": {
                    "type": ["string", "null"],
                    "description": "Parent object name, or null/empty string to clear parent.",
                },
                "shading": {
                    "type": "string",
                    "enum": ["smooth", "flat"],
                    "description": "Mesh polygon shading mode.",
                },
                "delete": {
                    "type": "boolean",
                    "description": "If true, removes the object from the scene.",
                    "default": False,
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_undo",
        "description": "Undo the last action in Blender.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "blender_save_blend",
        "description": "Save the current Blender file, or save as a new .blend path.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filepath": {
                    "type": "string",
                    "description": "Optional target .blend path (required if the file has never been saved).",
                },
            },
            "additionalProperties": False,
        },
    },
]

TOOL_TO_ACTION: dict[str, str] = {
    "blender_ping": "ping",
    "blender_get_scene_info": "get_scene_info",
    "blender_get_object_info": "get_object_info",
    "blender_get_node_tree": "get_node_tree",
    "blender_execute_python": "execute_python",
    "blender_capture_viewport": "capture_viewport",
    "blender_create_primitive": "create_primitive",
    "blender_modify_object": "modify_object",
    "blender_undo": "undo_last",
    "blender_save_blend": "save_blend",
}


def _log_stderr(msg: str) -> None:
    sys.stderr.write(f"[blender-bridge] {msg}\n")
    sys.stderr.flush()


def _write_message(payload: dict[str, Any]) -> None:
    raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()


def _handle_tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    action = TOOL_TO_ACTION.get(name)
    if action is None:
        return {
            "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
            "isError": True,
        }

    try:
        resp = send_command(action, arguments)
    except BlenderConnectionError as exc:
        return {
            "content": [{"type": "text", "text": str(exc)}],
            "isError": True,
        }

    if not resp.get("ok", False):
        error_payload: dict[str, Any] = {"error": resp.get("error", "Unknown Blender error")}
        if resp.get("data"):
            error_payload["details"] = resp["data"]
        return {
            "content": [
                {"type": "text", "text": json.dumps(error_payload, ensure_ascii=False, indent=2)}
            ],
            "isError": True,
        }

    data = resp.get("data") or {}
    if name == "blender_capture_viewport" and isinstance(data, dict) and data.get("image_base64"):
        image_b64 = data["image_base64"]
        mime_type = data.get("mime_type", "image/png")
        meta = {k: v for k, v in data.items() if k not in ("image_base64", "mime_type")}
        return {
            "content": [
                {"type": "text", "text": json.dumps(meta, ensure_ascii=False, indent=2)},
                {"type": "image", "data": image_b64, "mimeType": mime_type},
            ],
            "isError": False,
        }

    return {
        "content": [
            {"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}
        ],
        "isError": False,
    }


def handle_rpc_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    # Notifications have no 'id' and must not receive a response.
    is_notification = "id" not in msg

    if method == "initialize":
        requested_version = params.get("protocolVersion")
        protocol_version = (
            requested_version
            if requested_version in SUPPORTED_PROTOCOL_VERSIONS
            else SUPPORTED_PROTOCOL_VERSIONS[0]
        )
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": protocol_version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "notifications/initialized":
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOL_DEFINITIONS}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        result = _handle_tool_call(tool_name, arguments)
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"resources": []}}

    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"prompts": []}}

    if is_notification:
        return None

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    _log_stderr(f"Starting {SERVER_NAME} v{SERVER_VERSION} stdio MCP server")
    for raw_line in sys.stdin.buffer:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            _write_message(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
            )
            continue

        if not isinstance(msg, dict):
            continue

        try:
            response = handle_rpc_request(msg)
        except Exception as exc:
            _log_stderr(traceback.format_exc())
            if "id" in msg:
                response = {
                    "jsonrpc": "2.0",
                    "id": msg.get("id"),
                    "error": {"code": -32603, "message": f"Internal error: {exc}"},
                }
            else:
                response = None

        if response is not None:
            _write_message(response)


if __name__ == "__main__":
    main()
