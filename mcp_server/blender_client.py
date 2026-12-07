"""TCP JSON-lines client for talking to the local Blender Antigravity Bridge add-on."""

from __future__ import annotations

import json
import os
import socket
from typing import Any

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876
DEFAULT_TIMEOUT = 125.0
MAX_RESPONSE_BYTES = 32 * 1024 * 1024  # 32 MiB (generous for PNG base64 screenshots)


class BlenderConnectionError(RuntimeError):
    """Raised when the Blender bridge cannot be reached or returns malformed data."""


def get_bridge_address() -> tuple[str, int]:
    host = os.environ.get("BLENDER_BRIDGE_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    port_raw = os.environ.get("BLENDER_BRIDGE_PORT", str(DEFAULT_PORT)).strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = DEFAULT_PORT
    return host, port


def send_command(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    host: str | None = None,
    port: int | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    default_host, default_port = get_bridge_address()
    target_host = host or default_host
    target_port = port if port is not None else default_port

    payload = json.dumps({"action": action, "params": params or {}}, ensure_ascii=False) + "\n"

    try:
        with socket.create_connection((target_host, target_port), timeout=5.0) as sock:
            sock.settimeout(timeout)
            sock.sendall(payload.encode("utf-8"))

            buf = bytearray()
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_RESPONSE_BYTES:
                    raise BlenderConnectionError("Blender bridge response exceeded 32 MiB limit.")
                if b"\n" in buf:
                    line_bytes, _, _ = buf.partition(b"\n")
                    line_str = line_bytes.decode("utf-8", errors="replace").strip()
                    if not line_str:
                        raise BlenderConnectionError("Blender bridge returned an empty response.")
                    try:
                        parsed = json.loads(line_str)
                    except json.JSONDecodeError as exc:
                        raise BlenderConnectionError(f"Invalid JSON from Blender bridge: {exc}") from exc
                    if not isinstance(parsed, dict):
                        raise BlenderConnectionError("Expected a JSON object response from Blender bridge.")
                    return parsed

            if buf:
                try:
                    parsed = json.loads(buf.decode("utf-8", errors="replace").strip())
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    pass
            raise BlenderConnectionError("Blender bridge closed the connection before sending a response.")
    except (ConnectionRefusedError, TimeoutError, socket.timeout, OSError) as exc:
        raise BlenderConnectionError(
            f"Could not connect to Blender Bridge at {target_host}:{target_port} ({exc}). "
            "Open Blender, enable the 'Antigravity Bridge' extension, and click 'Start Bridge' "
            "in View3D > Sidebar (N) > Antigravity."
        ) from exc
