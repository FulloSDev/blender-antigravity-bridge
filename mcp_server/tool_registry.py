"""Single source of truth for version, tool schemas, permissions, and timeouts.

Shared between the Blender extension (handlers + Local AI) and the external MCP server.
"""

from __future__ import annotations

from typing import Any

BRIDGE_VERSION = "0.3.0"

# Permission categories:
#   - read: non-mutating scene/object/node inspection (allowed in Read-Only mode)
#   - mutate: modifies scene objects/transforms/undo stack
#   - destructive: deletes scene data
#   - write_file: writes files to disk (.blend or explicit output_path)
#   - execute_code: executes arbitrary Python (bpy/bmesh) inside Blender
OPERATION_CATEGORIES = ("read", "mutate", "destructive", "write_file", "execute_code")

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "mcp_name": "blender_ping",
        "action": "ping",
        "category": "read",
        "timeout_sec": 15.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "description": (
            "Check connectivity to the live Blender session and return Blender version, "
            "active .blend file path, render engine, object count, session ID, and safety toggles."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "mcp_name": "blender_get_scene_info",
        "action": "get_scene_info",
        "category": "read",
        "timeout_sec": 30.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "description": (
            "Inspect the active Blender scene: render settings, timeline, active camera, "
            "selected/active objects, collections hierarchy, materials, and object transforms/stats."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_objects": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 2000,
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
        "mcp_name": "blender_get_object_info",
        "action": "get_object_info",
        "category": "read",
        "timeout_sec": 20.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "description": (
            "Inspect a specific Blender object in detail: local/world transforms, bounding box, "
            "mesh topology stats, UVs, modifiers, constraints, materials, and custom properties."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Exact name of the Blender object.",
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "mcp_name": "blender_get_node_tree",
        "action": "get_node_tree",
        "category": "read",
        "timeout_sec": 25.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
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
        "mcp_name": "blender_execute_python",
        "action": "execute_python",
        "category": "execute_code",
        "timeout_sec": 180.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        "description": (
            "Execute Python (bpy/bmesh/mathutils) code on Blender's main thread. "
            "Pre-populated globals: bpy, bmesh, math, mathutils, and optional 'result' variable. "
            "Requires 'Allow Python Execution' enabled and Read-Only Mode off."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "minLength": 1,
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
        "mcp_name": "blender_capture_viewport",
        "action": "capture_viewport",
        "category": "read",
        "timeout_sec": 180.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "description": (
            "Capture a PNG screenshot of the Blender 3D viewport (fast OpenGL preview) or a "
            "camera render so you can visually inspect geometry, framing, lighting, and materials. "
            "Providing 'output_path' writes a file to disk (blocked in Read-Only Mode)."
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
                    "minimum": 128,
                    "maximum": 2048,
                    "description": "Image width in pixels (128-2048, default 1024).",
                    "default": 1024,
                },
                "height": {
                    "type": "integer",
                    "minimum": 128,
                    "maximum": 2048,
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
                    "description": "Optional absolute file path to save the PNG. Omitting keeps it read-only.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "mcp_name": "blender_create_primitive",
        "action": "create_primitive",
        "category": "mutate",
        "timeout_sec": 30.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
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
        "mcp_name": "blender_modify_object",
        "action": "modify_object",
        "category": "mutate",
        "timeout_sec": 30.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        "description": (
            "Atomically modify or delete an existing Blender object: rename, move, rotate, scale, "
            "toggle viewport/render visibility, set parent, set smooth/flat shading, or delete. "
            "All parameters are validated before any change is applied."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "minLength": 1, "description": "Existing object name."},
                "new_name": {"type": "string", "minLength": 1, "description": "New name for the object."},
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
        "mcp_name": "blender_undo",
        "action": "undo_last",
        "category": "mutate",
        "timeout_sec": 20.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        "description": "Undo the last action in Blender.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "mcp_name": "blender_save_blend",
        "action": "save_blend",
        "category": "write_file",
        "timeout_sec": 60.0,
        "expose_local_ai": True,
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "description": "Save the current Blender file, or save as a new .blend path.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filepath": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Optional target .blend path (required if the file has never been saved).",
                },
            },
            "additionalProperties": False,
        },
    },
]

_ACTION_SPECS: dict[str, dict[str, Any]] = {spec["action"]: spec for spec in TOOL_SPECS}
_MCP_SPECS: dict[str, dict[str, Any]] = {spec["mcp_name"]: spec for spec in TOOL_SPECS}


def get_mcp_tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "name": spec["mcp_name"],
            "description": spec["description"],
            "inputSchema": spec["inputSchema"],
            "annotations": spec["annotations"],
        }
        for spec in TOOL_SPECS
    ]


def get_tool_to_action_map() -> dict[str, str]:
    return {spec["mcp_name"]: spec["action"] for spec in TOOL_SPECS}


def get_tool_timeout(mcp_name: str, default: float = 125.0) -> float:
    spec = _MCP_SPECS.get(mcp_name)
    return float(spec["timeout_sec"]) if spec else default


def get_openai_tools() -> list[dict[str, Any]]:
    """Generate OpenAI/Strata/Ollama function-calling tool definitions from the single registry."""
    return [
        {
            "type": "function",
            "function": {
                "name": spec["action"],
                "description": spec["description"],
                "parameters": spec["inputSchema"],
            },
        }
        for spec in TOOL_SPECS
        if spec.get("expose_local_ai", True)
    ]


def get_action_category(action: str, params: dict[str, Any] | None = None) -> str:
    """Resolve the effective permission category for an action + params."""
    p = params or {}
    if action == "modify_object" and p.get("delete"):
        return "destructive"
    if action == "capture_viewport" and p.get("output_path"):
        return "write_file"
    spec = _ACTION_SPECS.get(action)
    return str(spec["category"]) if spec else "mutate"
