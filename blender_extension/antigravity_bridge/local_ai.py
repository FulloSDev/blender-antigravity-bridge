"""Zero-dependency OpenAI-compatible Local AI agent (Strata, Ollama, LM Studio, Custom).

Features:
- Shared tool schemas from `tool_registry` (no schema drift with MCP).
- Real mid-request HTTP cancellation via `http.client` socket close.
- SSE streaming responses with transparent non-streaming JSON fallback.
- Atomic tool-call group history pruning with character budget.
- Explicit error feedback on malformed tool-call JSON.
- 100% main-thread UI redraws (never touches `bpy` from worker threads).
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Callable

from .tool_registry import get_openai_tools

PRESET_ENDPOINTS: dict[str, dict[str, str]] = {
    "STRATA": {
        "label": "Strata (Qwen 4.0 / MoE)",
        "base_url": "http://127.0.0.1:8080/v1",
        "default_model": "qwen4",
    },
    "OLLAMA": {
        "label": "Ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen3:latest",
    },
    "LMSTUDIO": {
        "label": "LM Studio",
        "base_url": "http://127.0.0.1:1234/v1",
        "default_model": "local-model",
    },
    "CUSTOM": {
        "label": "Custom OpenAI-Compatible",
        "base_url": "http://127.0.0.1:8080/v1",
        "default_model": "",
    },
}

SYSTEM_PROMPT = """You are an expert 3D technical artist and Blender Python (bpy/bmesh/mathutils) assistant embedded directly inside Blender via FoS Antigravity Bridge.

Guidelines:
- Inspect the scene before making destructive edits using `get_scene_info` or `get_object_info`.
- Use `create_primitive` and `modify_object` for simple shapes/transforms, and `execute_python` for procedural modeling, materials, modifiers, lighting, or architectural/CAD structures.
- Always pass a clear `undo_label` when calling `execute_python`.
- Blender 4.2 - 5.3+ compatibility:
  - Do not set `material.use_nodes = True` on Blender 5.0+ (check `if bpy.app.version < (5, 0, 0): mat.use_nodes = True`).
  - Use uppercase render engine identifiers (`CYCLES`, `BLENDER_EEVEE`, `BLENDER_EEVEE_NEXT`) and check `available_render_engines` from `ping`.
  - Check `if "Socket Name" in bsdf.inputs:` before assigning Principled BSDF sockets.
  - Set `poly.use_smooth = True/False` on mesh polygons instead of deprecated `use_auto_smooth`.
- Reply concisely in the same language as the user once done, summarizing what you created or modified."""

MAX_HISTORY_CHARS = 28000
MAX_HISTORY_GROUPS = 14

_PY_FENCE_RE = re.compile(r"```(?:python|py)\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_THINK_TAG_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)


class CancelledError(RuntimeError):
    """Raised internally when the user cancels an active Local AI request."""


@dataclass
class ChatMessage:
    role: str  # "user" | "assistant" | "tool" | "error"
    text: str
    timestamp: str


def _normalize_base_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return "http://127.0.0.1:8080/v1"
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    return url


def _msg_char_len(msg: dict[str, Any]) -> int:
    return len(json.dumps(msg, ensure_ascii=False))


def prune_api_messages(
    messages: list[dict[str, Any]],
    *,
    max_chars: int = MAX_HISTORY_CHARS,
    max_groups: int = MAX_HISTORY_GROUPS,
) -> list[dict[str, Any]]:
    """Prune conversation history without ever separating assistant `tool_calls` from their `tool` responses."""
    if not messages:
        return []

    system_msgs: list[dict[str, Any]] = []
    start_idx = 0
    if messages[0].get("role") == "system":
        system_msgs.append(messages[0])
        start_idx = 1

    # Partition remaining messages into atomic groups
    groups: list[list[dict[str, Any]]] = []
    i = start_idx
    n = len(messages)
    while i < n:
        msg = messages[i]
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            group = [msg]
            i += 1
            while i < n and messages[i].get("role") == "tool":
                group.append(messages[i])
                i += 1
            groups.append(group)
        elif msg.get("role") == "tool":
            # Orphan tool message (defensive: drop rather than sending invalid sequence)
            i += 1
        else:
            groups.append([msg])
            i += 1

    # Drop oldest whole groups while exceeding max_groups or max_chars (always keep newest group)
    sys_chars = sum(_msg_char_len(m) for m in system_msgs)
    total_chars = sys_chars + sum(_msg_char_len(m) for g in groups for m in g)

    while len(groups) > 1 and (len(groups) > max_groups or total_chars > max_chars):
        dropped = groups.pop(0)
        total_chars -= sum(_msg_char_len(m) for m in dropped)

    flattened = list(system_msgs)
    for g in groups:
        flattened.extend(g)
    return flattened


def _open_http_connection(url: str, timeout: float) -> tuple[http.client.HTTPConnection, str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise RuntimeError(f"Unsupported URL scheme '{parsed.scheme}'. Use http:// or https://.")
    host = parsed.hostname
    if not host:
        raise RuntimeError(f"Invalid URL '{url}': missing host.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    if parsed.scheme == "https":
        ctx = ssl.create_default_context()
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    return conn, path


def fetch_available_models(base_url: str, api_key: str = "", timeout: float = 10.0) -> list[str]:
    """Query GET <base_url>/models and return model IDs."""
    url = _normalize_base_url(base_url) + "/models"
    conn, path = _open_http_connection(url, timeout=timeout)
    headers = {"Accept": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status} from {url}: {raw[:400]}")
        data = json.loads(raw)
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(
            f"Cannot reach local AI server at {url} ({exc}). "
            "Make sure Strata / Ollama / LM Studio is running."
        ) from exc
    finally:
        try:
            conn.close()
        except Exception:
            pass

    models: list[str] = []
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        for item in data["data"]:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                models.append(item["id"])
    elif isinstance(data, dict) and isinstance(data.get("models"), list):
        for item in data["models"]:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                models.append(item["name"])
    return models


class LocalAIAgent:
    """Manages non-blocking multi-turn streaming chat and tool calling against local/OpenAI APIs."""

    def __init__(
        self,
        main_thread_executor: Callable[..., dict[str, Any]],
        *,
        redraw_callback: Callable[[], None] | None = None,
        cancel_queued_callback: Callable[[str], None] | None = None,
    ) -> None:
        self._exec_blender = main_thread_executor
        self._request_redraw = redraw_callback or (lambda: None)
        self._cancel_queued = cancel_queued_callback or (lambda _rid: None)
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._active_conn: http.client.HTTPConnection | None = None
        self._active_sock: socket.socket | None = None
        self._active_blender_req_id: str | None = None
        self._status: str = "Idle"
        self._streaming_preview: str = ""
        self._last_error: str = ""
        self._available_models: list[str] = []
        self._display_history: list[ChatMessage] = []
        self._api_messages: list[dict[str, Any]] = []

    @property
    def is_busy(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    @property
    def streaming_preview(self) -> str:
        with self._lock:
            return self._streaming_preview

    @property
    def last_error(self) -> str:
        with self._lock:
            return self._last_error

    @property
    def available_models(self) -> list[str]:
        with self._lock:
            return list(self._available_models)

    @property
    def history(self) -> list[ChatMessage]:
        with self._lock:
            return list(self._display_history)

    def _set_status(self, text: str, error: str | None = None, preview: str | None = None) -> None:
        with self._lock:
            self._status = text
            if error is not None:
                self._last_error = error
            if preview is not None:
                self._streaming_preview = preview
        self._request_redraw()

    def _append_display(self, role: str, text: str) -> None:
        clean = _THINK_TAG_RE.sub("", text or "").strip()
        if not clean:
            return
        with self._lock:
            self._display_history.append(
                ChatMessage(role=role, text=clean[:1200], timestamp=time.strftime("%H:%M:%S"))
            )
            del self._display_history[:-30]
        self._request_redraw()

    def clear_chat(self) -> None:
        with self._lock:
            self._display_history.clear()
            self._api_messages.clear()
            self._last_error = ""
            self._streaming_preview = ""
            if not self.is_busy:
                self._status = "Idle"
        self._request_redraw()

    def cancel(self) -> None:
        """Immediately interrupt active HTTP stream/request and cancel queued Blender work."""
        with self._lock:
            self._cancel_event.set()
            conn = self._active_conn
            sock = self._active_sock
            req_id = self._active_blender_req_id
            if self.is_busy and self._status != "Cancelled":
                self._status = "Cancelling..."
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if req_id is not None:
            try:
                self._cancel_queued(req_id)
            except Exception:
                pass
        self._request_redraw()

    def refresh_models_async(
        self,
        base_url: str,
        api_key: str = "",
        on_found: Callable[[list[str]], None] | None = None,
    ) -> None:
        def _run() -> None:
            self._set_status("Fetching models...", error="")
            try:
                models = fetch_available_models(base_url, api_key=api_key)
                with self._lock:
                    self._available_models = models
                if models:
                    self._set_status(f"Found {len(models)} model(s): {models[0]}", error="")
                else:
                    self._set_status("Connected, no models listed", error="")
                if on_found is not None:
                    on_found(models)
            except Exception as exc:
                self._set_status("Connection failed", error=str(exc))

        threading.Thread(target=_run, name="FoSLocalAIFetchModels", daemon=True).start()

    def send_prompt(
        self,
        prompt: str,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        temperature: float = 0.2,
        max_steps: int = 8,
        include_scene_context: bool = True,
        auto_run_code_blocks: bool = True,
        use_streaming: bool = True,
        on_done: Callable[[], None] | None = None,
    ) -> tuple[bool, str]:
        if self.is_busy:
            return False, "Local AI is already processing a request."
        prompt_clean = (prompt or "").strip()
        if not prompt_clean:
            return False, "Prompt cannot be empty."

        self._cancel_event.clear()
        self._append_display("user", prompt_clean)

        self._worker = threading.Thread(
            target=self._run_agent_loop,
            kwargs={
                "prompt": prompt_clean,
                "base_url": _normalize_base_url(base_url),
                "model": (model or "").strip(),
                "api_key": api_key,
                "temperature": float(temperature),
                "max_steps": max(1, min(16, int(max_steps))),
                "include_scene_context": bool(include_scene_context),
                "auto_run_code_blocks": bool(auto_run_code_blocks),
                "use_streaming": bool(use_streaming),
                "on_done": on_done,
            },
            name="FoSLocalAIAgent",
            daemon=True,
        )
        self._worker.start()
        return True, "Sent prompt to Local AI."

    def _call_blender(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        req_id = f"local_ai_{time.time_ns()}"
        with self._lock:
            self._active_blender_req_id = req_id
        try:
            if self._cancel_event.is_set():
                raise CancelledError("Cancelled before Blender execution.")
            try:
                return self._exec_blender(action, params, request_id=req_id)
            except TypeError:
                # Backward-compatible fallback if test passes a 2-arg mock executor
                return self._exec_blender(action, params)
        finally:
            with self._lock:
                if self._active_blender_req_id == req_id:
                    self._active_blender_req_id = None

    def _post_chat_completion(
        self,
        chat_url: str,
        payload: dict[str, Any],
        api_key: str,
        timeout: float = 240.0,
    ) -> tuple[str, list[dict[str, Any]]]:
        """POST /chat/completions with real socket cancellation and SSE streaming support."""
        if self._cancel_event.is_set():
            raise CancelledError("Cancelled.")

        conn, path = _open_http_connection(chat_url, timeout=timeout)
        with self._lock:
            self._active_conn = conn

        headers = {
            "Accept": "text/event-stream, application/json",
            "Content-Type": "application/json",
        }
        if api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"

        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            conn.connect()
            with self._lock:
                self._active_sock = conn.sock
            if self._cancel_event.is_set():
                raise CancelledError("Cancelled.")
            conn.request("POST", path, body=body_bytes, headers=headers)
            resp = conn.getresponse()

            if resp.status >= 400:
                err_body = resp.read().decode("utf-8", errors="replace")[:500]
                raise RuntimeError(f"HTTP {resp.status} from {chat_url}: {err_body or resp.reason}")

            ctype = (resp.getheader("Content-Type") or "").lower()
            if "text/event-stream" in ctype:
                return self._read_sse_stream(resp, deadline=time.monotonic() + timeout)

            raw = resp.read().decode("utf-8", errors="replace")
            if self._cancel_event.is_set():
                raise CancelledError("Cancelled.")
            data = json.loads(raw)
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError(f"Empty choices from {chat_url}: {raw[:300]}")
            msg = choices[0].get("message") or {}
            return str(msg.get("content") or ""), list(msg.get("tool_calls") or [])
        except CancelledError:
            raise
        except Exception as exc:
            if self._cancel_event.is_set():
                raise CancelledError("Cancelled.") from exc
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError(
                f"Cannot reach local AI server at {chat_url} ({exc}). "
                "Make sure Strata / Ollama / LM Studio is running."
            ) from exc
        finally:
            with self._lock:
                if self._active_conn is conn:
                    self._active_conn = None
                self._active_sock = None
            try:
                conn.close()
            except Exception:
                pass

    def _read_sse_stream(self, resp: http.client.HTTPResponse, *, deadline: float) -> tuple[str, list[dict[str, Any]]]:
        content_parts: list[str] = []
        tool_calls_by_idx: dict[int, dict[str, Any]] = {}
        last_ui_refresh = 0.0

        # Use short socket poll timeout so cancel() interrupts cleanly even if shutdown is delayed
        raw_sock = getattr(resp.fp, "raw", None)
        underlying_sock = getattr(raw_sock, "_sock", None)
        if underlying_sock is not None:
            try:
                underlying_sock.settimeout(0.25)
            except Exception:
                pass

        while True:
            if self._cancel_event.is_set():
                raise CancelledError("Cancelled.")
            if time.monotonic() > deadline:
                raise RuntimeError("Timed out reading SSE stream from local AI server.")
            try:
                raw_line = resp.readline()
            except socket.timeout:
                continue
            if self._cancel_event.is_set():
                raise CancelledError("Cancelled.")
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
            except json.JSONDecodeError:
                continue

            choices = chunk.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}

            delta_content = delta.get("content")
            if isinstance(delta_content, str) and delta_content:
                content_parts.append(delta_content)
                now = time.monotonic()
                if now - last_ui_refresh > 0.15:
                    preview = _THINK_TAG_RE.sub("", "".join(content_parts)).strip()[-160:]
                    self._set_status(self.status, preview=preview)
                    last_ui_refresh = now

            delta_tcs = delta.get("tool_calls")
            if isinstance(delta_tcs, list):
                for item in delta_tcs:
                    if not isinstance(item, dict):
                        continue
                    idx = int(item.get("index", 0))
                    entry = tool_calls_by_idx.setdefault(
                        idx,
                        {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                    )
                    if item.get("id"):
                        entry["id"] = str(item["id"])
                    fn = item.get("function") or {}
                    if fn.get("name"):
                        entry["function"]["name"] += str(fn["name"])
                    if fn.get("arguments"):
                        entry["function"]["arguments"] += str(fn["arguments"])

        ordered_tcs = [tool_calls_by_idx[k] for k in sorted(tool_calls_by_idx)]
        return "".join(content_parts), ordered_tcs

    def _resolve_model_name(self, base_url: str, model: str, api_key: str) -> str:
        if model:
            return model
        models = fetch_available_models(base_url, api_key=api_key, timeout=8.0)
        if models:
            with self._lock:
                self._available_models = models
            return models[0]
        raise RuntimeError("No model specified and server returned no models at /v1/models.")

    def _run_agent_loop(
        self,
        *,
        prompt: str,
        base_url: str,
        model: str,
        api_key: str,
        temperature: float,
        max_steps: int,
        include_scene_context: bool,
        auto_run_code_blocks: bool,
        use_streaming: bool,
        on_done: Callable[[], None] | None,
    ) -> None:
        try:
            self._set_status("Connecting to local AI...", error="", preview="")
            resolved_model = self._resolve_model_name(base_url, model, api_key)

            with self._lock:
                if not self._api_messages:
                    self._api_messages.append({"role": "system", "content": SYSTEM_PROMPT})

            user_content = prompt
            if include_scene_context:
                scene_resp = self._call_blender("get_scene_info", {"max_objects": 40, "include_collections": False})
                if scene_resp.get("ok"):
                    d = scene_resp.get("data") or {}
                    compact = {
                        "scene": d.get("scene_name"),
                        "engine": (d.get("render") or {}).get("engine"),
                        "active_object": d.get("active_object"),
                        "objects": [
                            {"name": o["name"], "type": o["type"], "loc": o["location"]}
                            for o in (d.get("objects") or [])[:40]
                        ],
                    }
                    user_content = f"{prompt}\n\n[Current Blender Scene Context: {json.dumps(compact)}]"

            with self._lock:
                self._api_messages.append({"role": "user", "content": user_content})
                self._api_messages = prune_api_messages(self._api_messages)

            chat_url = base_url + "/chat/completions"
            openai_tools = get_openai_tools()
            use_tools = True

            for step in range(1, max_steps + 1):
                if self._cancel_event.is_set():
                    raise CancelledError("Cancelled.")

                self._set_status(f"{resolved_model}: Thinking (step {step}/{max_steps})...", preview="")
                with self._lock:
                    self._api_messages = prune_api_messages(self._api_messages)
                    messages_snapshot = list(self._api_messages)

                payload: dict[str, Any] = {
                    "model": resolved_model,
                    "messages": messages_snapshot,
                    "temperature": temperature,
                    "stream": use_streaming,
                }
                if use_tools:
                    payload["tools"] = openai_tools
                    payload["tool_choice"] = "auto"

                try:
                    content, tool_calls = self._post_chat_completion(chat_url, payload, api_key)
                except RuntimeError as exc:
                    if use_tools and ("400" in str(exc) or "tool" in str(exc).lower()):
                        use_tools = False
                        payload.pop("tools", None)
                        payload.pop("tool_choice", None)
                        content, tool_calls = self._post_chat_completion(chat_url, payload, api_key)
                    else:
                        raise

                self._set_status(self.status, preview="")

                assistant_record: dict[str, Any] = {"role": "assistant", "content": content}
                if tool_calls:
                    assistant_record["tool_calls"] = tool_calls
                with self._lock:
                    self._api_messages.append(assistant_record)

                if tool_calls:
                    for tc in tool_calls:
                        if self._cancel_event.is_set():
                            raise CancelledError("Cancelled.")

                        tc_id = tc.get("id") or f"call_{step}"
                        fn = tc.get("function") or {}
                        fn_name = str(fn.get("name", ""))
                        raw_args = fn.get("arguments", "{}")

                        parse_error: str | None = None
                        fn_args: dict[str, Any] = {}
                        if isinstance(raw_args, str):
                            if raw_args.strip():
                                try:
                                    parsed = json.loads(raw_args)
                                    if not isinstance(parsed, dict):
                                        parse_error = "Tool arguments JSON must be an object."
                                    else:
                                        fn_args = parsed
                                except json.JSONDecodeError as exc:
                                    parse_error = f"Malformed JSON in tool arguments: {exc}"
                        elif isinstance(raw_args, dict):
                            fn_args = raw_args
                        else:
                            parse_error = "Tool arguments must be a JSON object or JSON string."

                        if parse_error is not None:
                            self._append_display("error", f"{fn_name}: {parse_error}")
                            tool_result: dict[str, Any] = {
                                "ok": False,
                                "error_code": "INVALID_TOOL_ARGUMENTS",
                                "error": parse_error,
                            }
                        else:
                            # Keep capture_viewport compact for text-only local models (no megabyte base64)
                            if fn_name == "capture_viewport" and "include_base64" not in fn_args:
                                fn_args = dict(fn_args)
                                fn_args["include_base64"] = False

                            self._set_status(f"Running Blender tool: {fn_name}...")
                            self._append_display("tool", f"-> {fn_name}")
                            tool_result = self._call_blender(fn_name, fn_args)

                        result_json = json.dumps(tool_result, ensure_ascii=False)
                        if len(result_json) > 8000:
                            result_json = result_json[:8000] + "...(truncated)"

                        with self._lock:
                            self._api_messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc_id,
                                    "name": fn_name,
                                    "content": result_json,
                                }
                            )
                    continue

                # Fallback for fenced ```python``` blocks when model doesn't emit structured tool_calls
                cleaned_content = _THINK_TAG_RE.sub("", content).strip()
                if auto_run_code_blocks and cleaned_content:
                    blocks = _PY_FENCE_RE.findall(cleaned_content)
                    if blocks:
                        code = "\n\n".join(b.strip() for b in blocks if b.strip())
                        if code:
                            self._set_status("Running generated Python in Blender...")
                            self._append_display("tool", "-> execute_python (from code block)")
                            py_res = self._call_blender(
                                "execute_python",
                                {"code": code, "undo_label": f"Local AI ({resolved_model})"},
                            )
                            if py_res.get("ok"):
                                self._append_display("assistant", cleaned_content)
                                self._set_status(f"Done ({resolved_model})")
                                return
                            # If blocked by policy (Read-Only / Python disabled), do not retry loop!
                            if py_res.get("error_code") in ("READ_ONLY_MODE", "PYTHON_EXECUTION_DISABLED"):
                                self._append_display("error", str(py_res.get("error")))
                                self._set_status("Blocked by safety setting", error=str(py_res.get("error")))
                                return
                            err_msg = json.dumps(py_res, ensure_ascii=False)[:3000]
                            self._append_display("error", f"Python error (retrying): {py_res.get('error')}")
                            with self._lock:
                                self._api_messages.append(
                                    {
                                        "role": "user",
                                        "content": (
                                            f"Executing your Python code failed with:\n{err_msg}\n"
                                            "Please fix the script and provide the corrected code."
                                        ),
                                    }
                                )
                            continue

                if cleaned_content:
                    self._append_display("assistant", cleaned_content)
                self._set_status(f"Done ({resolved_model})")
                return

            self._set_status(f"Reached max steps ({max_steps})")
        except CancelledError:
            self._append_display("tool", "Cancelled by user.")
            self._set_status("Cancelled", error="", preview="")
        except Exception as exc:
            self._append_display("error", str(exc))
            self._set_status("Error", error=str(exc), preview="")
        finally:
            if on_done is not None:
                try:
                    on_done()
                except Exception:
                    pass
            self._request_redraw()
