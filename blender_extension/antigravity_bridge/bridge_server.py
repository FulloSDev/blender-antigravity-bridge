"""Thread-safe localhost JSON-lines TCP server and main-thread dispatcher for Blender."""

from __future__ import annotations

import json
import queue
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import bpy

MAX_MESSAGE_BYTES = 16 * 1024 * 1024  # 16 MiB safety cap
SOCKET_READ_TIMEOUT = 15.0
MAIN_THREAD_TIMEOUT = 120.0
TIMER_INTERVAL_SEC = 0.05
MAX_LOG_ENTRIES = 25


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
        self._lock = threading.Lock()
        self._logs: list[ActivityEntry] = []
        self._last_error: str = ""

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
    def last_error(self) -> str:
        return self._last_error

    @property
    def logs(self) -> list[ActivityEntry]:
        with self._lock:
            return list(self._logs)

    def clear_logs(self) -> None:
        with self._lock:
            self._logs.clear()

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

    def start(self, host: str = "127.0.0.1", port: int = 9876) -> tuple[bool, str]:
        if self.is_running:
            return True, f"Already running on {self._host}:{self._port}"

        # Always restrict to loopback addresses.
        if host not in ("127.0.0.1", "localhost", "::1"):
            return False, "Bridge only binds to localhost (127.0.0.1) for security."

        self._host = "127.0.0.1"
        self._port = int(port)
        self._stop_event.clear()
        self._last_error = ""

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
        self._record_log("bridge.start", True, 0, f"Listening on {self._host}:{self._port}")
        self._tag_ui_redraw()
        return True, f"Listening on {self._host}:{self._port}"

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

        self._unregister_timer()
        if was_running:
            self._record_log("bridge.stop", True, 0, "Stopped")
        self._tag_ui_redraw()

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
                    self._send_json(conn, {"ok": False, "error": "Request exceeded maximum size."})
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

    def _process_raw_line(self, line: str) -> dict[str, Any]:
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"Invalid JSON request: {exc}"}

        if not isinstance(request, dict) or not isinstance(request.get("action"), str):
            return {"ok": False, "error": "Request must be a JSON object with a string 'action'."}

        resp_q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        self._request_queue.put((request, resp_q))

        try:
            return resp_q.get(timeout=MAIN_THREAD_TIMEOUT)
        except queue.Empty:
            return {
                "ok": False,
                "error": (
                    "Timed out waiting for Blender main thread. "
                    "Make sure Blender is not blocked by a modal dialog or heavy render."
                ),
            }

    def execute_on_main_thread(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Safely dispatch any bridge action onto Blender's main thread (used by Local AI worker)."""
        self._ensure_timer_registered()
        request = {"action": action, "params": params or {}}
        resp_q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        self._request_queue.put((request, resp_q))
        try:
            return resp_q.get(timeout=MAIN_THREAD_TIMEOUT)
        except queue.Empty:
            return {
                "ok": False,
                "error": "Timed out waiting for Blender main thread.",
            }

    def ensure_pump_timer(self) -> None:
        """Ensure the main-thread timer is registered (must be called from Blender's main thread)."""
        self._ensure_timer_registered()

    @staticmethod
    def _send_json(conn: socket.socket, payload: dict[str, Any]) -> None:
        encoded = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        conn.sendall(encoded)

    def _timer_callback(self) -> float | None:
        if self._stop_event.is_set() and self._request_queue.empty() and not getattr(self, "_keep_timer_alive", False):
            self._timer_registered = False
            return None
        self.pump_once()
        return TIMER_INTERVAL_SEC

    def set_keep_timer_alive(self, keep: bool) -> None:
        self._keep_timer_alive = bool(keep)
        if keep:
            self._ensure_timer_registered()

    def pump_once(self) -> int:
        """Process all currently queued requests on Blender's main thread. Returns count processed."""
        processed = 0
        while True:
            try:
                request, resp_q = self._request_queue.get_nowait()
            except queue.Empty:
                break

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
                resp_q.put({"ok": False, "error": f"Unhandled Blender error in '{action}': {exc}"})

            processed += 1

        if processed > 0:
            self._tag_ui_redraw()
        return processed

    @staticmethod
    def _tag_ui_redraw() -> None:
        wm = getattr(bpy.context, "window_manager", None)
        if wm is None:
            return
        for window in wm.windows:
            screen = window.screen
            if screen is None:
                continue
            for area in screen.areas:
                area.tag_redraw()
