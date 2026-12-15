"""TCP JSON-lines client with token discovery and cancellation support for Blender Bridge."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876
DEFAULT_TIMEOUT = 125.0
MAX_RESPONSE_BYTES = 32 * 1024 * 1024  # 32 MiB (generous for PNG base64 screenshots)
DISCOVERY_FILENAME = "antigravity_blender_bridge.json"


class BlenderConnectionError(RuntimeError):
    """Raised when the Blender bridge cannot be reached or returns malformed data."""


class BlenderRequestCancelled(RuntimeError):
    """Raised when an in-flight MCP request is cancelled before completion."""


def get_discovery_file_path() -> Path:
    env_override = os.environ.get("BLENDER_BRIDGE_DISCOVERY_FILE", "").strip()
    if env_override:
        return Path(env_override)
    return Path.home() / ".gemini" / DISCOVERY_FILENAME


def _read_discovery_info() -> dict[str, Any]:
    path = get_discovery_file_path()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def get_bridge_address() -> tuple[str, int]:
    host = os.environ.get("BLENDER_BRIDGE_HOST", "").strip()
    port_raw = os.environ.get("BLENDER_BRIDGE_PORT", "").strip()
    disc = _read_discovery_info() if (not host or not port_raw) else {}

    resolved_host = host or str(disc.get("host") or DEFAULT_HOST)
    if port_raw:
        try:
            resolved_port = int(port_raw)
        except ValueError:
            resolved_port = DEFAULT_PORT
    else:
        try:
            resolved_port = int(disc.get("port") or DEFAULT_PORT)
        except (TypeError, ValueError):
            resolved_port = DEFAULT_PORT
    return resolved_host, resolved_port


def resolve_auth_token(target_host: str, target_port: int, explicit_token: str | None = None) -> str:
    if explicit_token is not None:
        return explicit_token
    env_token = os.environ.get("BLENDER_BRIDGE_TOKEN", "").strip()
    if env_token:
        return env_token
    disc = _read_discovery_info()
    if disc and str(disc.get("host", DEFAULT_HOST)) == target_host and int(disc.get("port", -1)) == target_port:
        return str(disc.get("token") or "")
    return ""


def send_command(
    action: str,
    params: dict[str, Any] | None = None,
    *,
    host: str | None = None,
    port: int | None = None,
    token: str | None = None,
    request_id: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    default_host, default_port = get_bridge_address()
    target_host = host or default_host
    target_port = port if port is not None else default_port
    resolved_token = resolve_auth_token(target_host, target_port, explicit_token=token)

    req_obj: dict[str, Any] = {"action": action, "params": params or {}}
    if resolved_token:
        req_obj["token"] = resolved_token
    if request_id is not None:
        req_obj["request_id"] = str(request_id)

    payload = json.dumps(req_obj, ensure_ascii=False) + "\n"

    if cancel_event is not None and cancel_event.is_set():
        raise BlenderRequestCancelled("Request was cancelled before sending.")

    try:
        with socket.create_connection((target_host, target_port), timeout=5.0) as sock:
            sock.settimeout(0.25 if cancel_event is not None else timeout)
            sock.sendall(payload.encode("utf-8"))

            deadline = time.monotonic() + timeout
            buf = bytearray()
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise BlenderRequestCancelled("Request cancelled while awaiting Blender response.")
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Timed out after {timeout:.0f}s waiting for Blender response.")
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    if cancel_event is not None:
                        continue
                    raise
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
    except BlenderRequestCancelled:
        raise
    except (ConnectionRefusedError, TimeoutError, socket.timeout, OSError) as exc:
        raise BlenderConnectionError(
            f"Could not connect to Blender Bridge at {target_host}:{target_port} ({exc}). "
            "Open Blender, enable the 'Antigravity Bridge (FoS)' extension, and click 'Start Bridge' "
            "in View3D > Sidebar (N) > Antigravity."
        ) from exc


def send_cancel(
    request_id: str,
    *,
    host: str | None = None,
    port: int | None = None,
    token: str | None = None,
) -> None:
    """Best-effort out-of-band cancellation for a queued Blender request."""
    try:
        send_command(
            "cancel_request",
            {"request_id": str(request_id)},
            host=host,
            port=port,
            token=token,
            timeout=3.0,
        )
    except Exception:
        pass
