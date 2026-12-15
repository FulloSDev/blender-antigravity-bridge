"""Zero-dependency concurrent MCP (Model Context Protocol) stdio server for FoS Blender Bridge.

Features:
- Shared single-source tool registry (`tool_registry.py`) and version.
- Non-blocking control loop: `ping`, `tools/list`, and `notifications/cancelled` never block behind slow renders.
- Bounded worker pool (`ThreadPoolExecutor`) with thread-safe stdout JSON-RPC framing.
- Per-tool timeouts and `notifications/cancelled` propagation to Blender.
"""

from __future__ import annotations

import concurrent.futures
import json
import sys
import threading
import traceback
from typing import Any

from blender_client import BlenderConnectionError, BlenderRequestCancelled, send_cancel, send_command
from tool_registry import (
    BRIDGE_VERSION,
    get_mcp_tool_definitions,
    get_tool_timeout,
    get_tool_to_action_map,
)

SERVER_NAME = "blender-bridge"
SERVER_VERSION = BRIDGE_VERSION
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_WORKERS = 4

TOOL_DEFINITIONS = get_mcp_tool_definitions()
TOOL_TO_ACTION = get_tool_to_action_map()

_STDOUT_LOCK = threading.Lock()
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT: dict[str, threading.Event] = {}


def _log_stderr(msg: str) -> None:
    sys.stderr.write(f"[blender-bridge] {msg}\n")
    sys.stderr.flush()


def _write_message(payload: dict[str, Any]) -> None:
    raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    with _STDOUT_LOCK:
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()


def _execute_tool_call(
    name: str,
    arguments: dict[str, Any],
    *,
    request_id: Any = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    action = TOOL_TO_ACTION.get(name)
    if action is None:
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(
                        {"error_code": "UNKNOWN_TOOL", "error": f"Unknown tool: {name}"},
                        ensure_ascii=False,
                    ),
                }
            ],
            "isError": True,
        }

    timeout = get_tool_timeout(name)
    try:
        resp = send_command(
            action,
            arguments,
            request_id=str(request_id) if request_id is not None else None,
            timeout=timeout,
            cancel_event=cancel_event,
        )
    except BlenderRequestCancelled:
        raise
    except BlenderConnectionError as exc:
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(
                        {"error_code": "CONNECTION_ERROR", "error": str(exc)},
                        ensure_ascii=False,
                        indent=2,
                    ),
                }
            ],
            "isError": True,
        }

    if not resp.get("ok", False):
        error_payload: dict[str, Any] = {
            "error_code": resp.get("error_code", "BLENDER_ERROR"),
            "error": resp.get("error", "Unknown Blender error"),
        }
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


def handle_control_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Handle fast non-blocking MCP control requests & notifications immediately."""
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}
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

    if method == "notifications/cancelled":
        req_id = params.get("requestId")
        if req_id is not None:
            key = str(req_id)
            with _INFLIGHT_LOCK:
                ev = _INFLIGHT.get(key)
            if ev is not None:
                ev.set()
            threading.Thread(
                target=send_cancel,
                args=(key,),
                name="McpCancelForwarder",
                daemon=True,
            ).start()
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOL_DEFINITIONS}}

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


def _run_tool_worker(msg_id: Any, params: dict[str, Any], cancel_event: threading.Event) -> None:
    key = str(msg_id)
    try:
        tool_name = params.get("name", "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        result = _execute_tool_call(
            tool_name,
            arguments,
            request_id=msg_id,
            cancel_event=cancel_event,
        )
        if not cancel_event.is_set():
            _write_message({"jsonrpc": "2.0", "id": msg_id, "result": result})
    except BlenderRequestCancelled:
        # Per MCP spec, do not emit a normal result for a cancelled request.
        _log_stderr(f"Request {key} cancelled.")
    except Exception as exc:
        _log_stderr(traceback.format_exc())
        if not cancel_event.is_set():
            _write_message(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32603, "message": f"Internal error: {exc}"},
                }
            )
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT.pop(key, None)


def main() -> None:
    _log_stderr(f"Starting {SERVER_NAME} v{SERVER_VERSION} concurrent stdio MCP server")
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="mcp_tool")
    try:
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

            if msg.get("method") == "tools/call":
                msg_id = msg.get("id")
                params = msg.get("params") or {}
                cancel_ev = threading.Event()
                if msg_id is not None:
                    with _INFLIGHT_LOCK:
                        _INFLIGHT[str(msg_id)] = cancel_ev
                executor.submit(_run_tool_worker, msg_id, params, cancel_ev)
                continue

            try:
                response = handle_control_request(msg)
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
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


if __name__ == "__main__":
    main()
