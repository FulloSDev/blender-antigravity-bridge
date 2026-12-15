"""Thread-safe localhost JSON-lines TCP server, token auth, cancellation, and main-thread dispatcher."""

from __future__ import annotations

import hmac
import json
import os
import queue
import secrets
import socket
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import bpy

MAX_MESSAGE_BYTES = 16 * 1024 * 1024  # 16 MiB safety cap
SOCKET_READ_TIMEOUT = 15.0
MAIN_THREAD_TIMEOUT = 180.0
TIMER_INTERVAL_SEC = 0.05
MAX_LOG_ENTRIES = 30
DISCOVERY_FILENAME = "antigravity_blender_bridge.json"


def get_discovery_file_path() -> Path:
    env_override = os.environ.get("BLENDER_BRIDGE_DISCOVERY_FILE", "").strip()
    if env_override:
        return Path(env_override)
    return Path.home() / ".gemini" / DISCOVERY_FILENAME


@dataclass
class ActivityEntry:
    timestamp: str
    action: str
    ok: bool
    duration_ms: int
    summary: str


class BlenderBridgeServer:
    """Listens on 127.0.0.1:<port> and executes handlers safely on Blender's main thread."""

    def __init__(self, dispatcher: Callable[[str, dict[str, Any]], dict[str, Any]]) -> None:
        self._dispatcher = dispatcher
        self._host = "127.0.0.1"
        self._port = 9876
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._request_queue: queue.Queue[tuple[dict[str, Any], queue.Queue[dict[str, Any]]]] = queue.Queue()
        self._timer_registered = False
        self._keep_timer_alive = False
        self._redraw_pending = False
        self._lock = threading.Lock()
        self._logs: list[ActivityEntry] = []
        self._last_error: str = ""

        # Session & optional token authentication
        self._require_auth: bool = False
        self._auth_token: str = ""
        self._session_id: str = ""

        # Queued request cancellation registry
        self._cancelled_ids: set[str] = set()

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def auth_token(self) -> str:
        return self._auth_token

    @property
    def require_auth(self) -> bool:
        return self._require_auth

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def logs(self) -> list[ActivityEntry]:
        with self._lock:
            return list(self._logs)

    def clear_logs(self) -> None:
        with self._lock:
            self._logs.clear()
        self.request_redraw()

    def request_redraw(self) -> None:
        """Thread-safe signal asking Blender's main-thread timer to redraw UI panels."""
        with self._lock:
            self._redraw_pending = True

    def _record_log(self, action: str, ok: bool, duration_ms: int, summary: str) -> None:
        entry = ActivityEntry(
            timestamp=time.strftime("%H:%M:%S"),
            action=action,
            ok=ok,
            duration_ms=duration_ms,
            summary=summary[:120],
        )
        with self._lock:
            self._logs.insert(0, entry)
            del self._logs[MAX_LOG_ENTRIES:]
            self._redraw_pending = True

    def _write_discovery_file(self) -> None:
        path = get_discovery_file_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "host": self._host,
                "port": self._port,
                "session_id": self._session_id,
                "token": self._auth_token if self._require_auth else "",
                "require_auth": self._require_auth,
                "pid": os.getpid(),
                "blender_version": getattr(bpy.app, "version_string", "unknown"),
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            tmp_path = path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            tmp_path.replace(path)
        except OSError as exc:
            self._last_error = f"Discovery file warning: {exc}"

    def _remove_discovery_file(self) -> None:
        path = get_discovery_file_path()
        try:
            if path.exists():
                existing = json.loads(path.read_text(encoding="utf-8"))
                if existing.get("session_id") == self._session_id:
                    path.unlink(missing_ok=True)
        except Exception:
            pass

    def start(
        self,
        host: str = "127.0.0.1",
        port: int = 9876,
        *,
        require_auth: bool = True,
        auth_token: str | None = None,
        write_discovery: bool = True,
    ) -> tuple[bool, str]:
        if self.is_running:
            return True, f"Already running on {self._host}:{self._port} (session {self._session_id})"

        # Always restrict to loopback addresses.
        if host not in ("127.0.0.1", "localhost", "::1"):
            return False, "Bridge only binds to localhost (127.0.0.1) for security."

        self._host = "127.0.0.1"
        self._port = int(port)
        self._require_auth = bool(require_auth)
        self._session_id = secrets.token_hex(4)
        self._auth_token = (auth_token or secrets.token_urlsafe(32)) if self._require_auth else ""
        self._stop_event.clear()
        self._last_error = ""
        with self._lock:
            self._cancelled_ids.clear()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((self._host, self._port))
            sock.listen(8)
            sock.settimeout(0.25)
        except OSError as exc:
            sock.close()
            self._last_error = str(exc)
            return False, f"Failed to bind {self._host}:{self._port}: {exc}"

        self._sock = sock
        self._thread = threading.Thread(
            target=self._accept_loop,
            name="AntigravityBridgeAccept",
            daemon=True,
        )
        self._thread.start()

        self._ensure_timer_registered()
        if write_discovery:
            self._write_discovery_file()

        auth_label = "auth=token" if self._require_auth else "auth=off"
        self._record_log("bridge.start", True, 0, f"{self._host}:{self._port} ({auth_label})")
        self._tag_ui_redraw_main_thread()
        return True, f"Listening on {self._host}:{self._port} (session {self._session_id})"

    def stop(self) -> None:
        was_running = self.is_running or self._sock is not None
        self._stop_event.set()

        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

        self._remove_discovery_file()
        self._auth_token = ""
        self._session_id = ""

        if not self._keep_timer_alive:
            self._unregister_timer()
        if was_running:
            self._record_log("bridge.stop", True, 0, "Stopped")
        self._tag_ui_redraw_main_thread()

    def _ensure_timer_registered(self) -> None:
        if not self._timer_registered:
            try:
                bpy.app.timers.register(
                    self._timer_callback,
                    first_interval=TIMER_INTERVAL_SEC,
                    persistent=True,
                )
                self._timer_registered = True
            except Exception as exc:
                self._last_error = f"Timer registration failed: {exc}"

    def ensure_pump_timer(self) -> None:
        """Ensure main-thread timer is registered (must be called from Blender's main thread)."""
        self._ensure_timer_registered()

    def set_keep_timer_alive(self, keep: bool) -> None:
        self._keep_timer_alive = bool(keep)
        if keep:
            self._ensure_timer_registered()

    def _unregister_timer(self) -> None:
        if self._timer_registered:
            try:
                if bpy.app.timers.is_registered(self._timer_callback):
                    bpy.app.timers.unregister(self._timer_callback)
            except Exception:
                pass
            self._timer_registered = False

    def _accept_loop(self) -> None:
        while not self._stop_event.is_set():
            sock = self._sock
            if sock is None:
                break
            try:
                conn, _addr = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            worker = threading.Thread(
                target=self._handle_client,
                args=(conn,),
                name="AntigravityBridgeClient",
                daemon=True,
            )
            worker.start()

    def _handle_client(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(SOCKET_READ_TIMEOUT)
            buf = bytearray()
            while not self._stop_event.is_set():
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > MAX_MESSAGE_BYTES:
                    self._send_json(
                        conn,
                        {
                            "ok": False,
                            "error_code": "PAYLOAD_TOO_LARGE",
                            "error": "Request exceeded maximum size (16 MiB).",
                        },
                    )
                    return

                while b"\n" in buf:
                    line_bytes, _, remainder = buf.partition(b"\n")
                    buf = bytearray(remainder)
                    line_str = line_bytes.decode("utf-8", errors="replace").strip()
                    if not line_str:
                        continue
                    response = self._process_raw_line(line_str)
                    self._send_json(conn, response)
        except socket.timeout:
            pass
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _verify_token(self, request: dict[str, Any]) -> bool:
        if not self._require_auth:
            return True
        provided = request.get("token")
        if not isinstance(provided, str) or not provided:
            return False
        return hmac.compare_digest(provided, self._auth_token)

    def _process_raw_line(self, line: str) -> dict[str, Any]:
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error_code": "INVALID_JSON", "error": f"Invalid JSON request: {exc}"}

        if not isinstance(request, dict) or not isinstance(request.get("action"), str):
            return {
                "ok": False,
                "error_code": "INVALID_REQUEST",
                "error": "Request must be a JSON object with a string 'action'.",
            }

        if not self._verify_token(request):
            self._record_log(str(request.get("action")), False, 0, "Unauthorized token")
            return {
                "ok": False,
                "error_code": "UNAUTHORIZED",
                "error": (
                    "Invalid or missing bridge authentication token. "
                    "Ensure the MCP client can read the discovery file or set BLENDER_BRIDGE_TOKEN."
                ),
            }

        # Out-of-band cancellation for queued (not yet executing) requests
        if request.get("action") == "cancel_request":
            params = request.get("params") or {}
            req_id = params.get("request_id")
            if req_id is not None:
                with self._lock:
                    self._cancelled_ids.add(str(req_id))
                    if len(self._cancelled_ids) > 256:
                        self._cancelled_ids.clear()
            return {"ok": True, "summary": f"Marked cancel for {req_id}", "data": {"cancelled": True}}

        return self._enqueue_and_wait(request)

    def _enqueue_and_wait(self, request: dict[str, Any], timeout: float = MAIN_THREAD_TIMEOUT) -> dict[str, Any]:
        resp_q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        self._request_queue.put((request, resp_q))
        try:
            return resp_q.get(timeout=timeout)
        except queue.Empty:
            return {
                "ok": False,
                "error_code": "TIMEOUT",
                "error": (
                    "Timed out waiting for Blender main thread. "
                    "Make sure Blender is not blocked by a modal dialog or heavy render."
                ),
            }

    def execute_on_main_thread(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        request_id: str | None = None,
        timeout: float = MAIN_THREAD_TIMEOUT,
    ) -> dict[str, Any]:
        """Safely dispatch an internal action (e.g. from Local AI worker) onto Blender's main thread."""
        req: dict[str, Any] = {"action": action, "params": params or {}}
        if request_id is not None:
            req["request_id"] = request_id
        return self._enqueue_and_wait(req, timeout=timeout)

    def cancel_queued(self, request_id: str) -> None:
        with self._lock:
            self._cancelled_ids.add(str(request_id))

    @staticmethod
    def _send_json(conn: socket.socket, payload: dict[str, Any]) -> None:
        encoded = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        conn.sendall(encoded)

    def _timer_callback(self) -> float | None:
        if self._stop_event.is_set() and self._request_queue.empty() and not self._keep_timer_alive:
            self._timer_registered = False
            return None
        self.pump_once()
        return TIMER_INTERVAL_SEC

    def pump_once(self) -> int:
        """Process all queued requests & pending UI redraws on Blender's main thread."""
        processed = 0
        while True:
            try:
                request, resp_q = self._request_queue.get_nowait()
            except queue.Empty:
                break

            req_id = request.get("request_id")
            if req_id is not None:
                with self._lock:
                    was_cancelled = str(req_id) in self._cancelled_ids
                    self._cancelled_ids.discard(str(req_id))
                if was_cancelled:
                    self._record_log(str(request.get("action", "unknown")), False, 0, "Cancelled before execution")
                    resp_q.put(
                        {
                            "ok": False,
                            "error_code": "CANCELLED",
                            "error": f"Request '{req_id}' was cancelled before execution.",
                        }
                    )
                    processed += 1
                    continue

            action = str(request.get("action", "unknown"))
            params = request.get("params")
            if not isinstance(params, dict):
                params = {}

            t0 = time.perf_counter()
            try:
                result = self._dispatcher(action, params)
                duration_ms = int((time.perf_counter() - t0) * 1000)
                ok = bool(result.get("ok", True))
                summary = str(result.get("summary") or result.get("error") or "OK")
                self._record_log(action, ok, duration_ms, summary)
                resp_q.put(result)
            except Exception as exc:
                duration_ms = int((time.perf_counter() - t0) * 1000)
                self._record_log(action, False, duration_ms, str(exc))
                resp_q.put(
                    {
                        "ok": False,
                        "error_code": "INTERNAL_ERROR",
                        "error": f"Unhandled Blender error in '{action}': {exc}",
                    }
                )

            processed += 1

        with self._lock:
            need_redraw = self._redraw_pending or processed > 0
            self._redraw_pending = False

        if need_redraw:
            self._tag_ui_redraw_main_thread()
        return processed

    @staticmethod
    def _tag_ui_redraw_main_thread() -> None:
        wm = getattr(bpy.context, "window_manager", None)
        if wm is None:
            return
        for window in wm.windows:
            screen = window.screen
            if screen is None:
                continue
            for area in screen.areas:
                area.tag_redraw()
