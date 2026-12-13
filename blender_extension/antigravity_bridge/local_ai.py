"""Zero-dependency OpenAI-compatible Local AI agent for Blender (Strata, Ollama, LM Studio, Custom)."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

import bpy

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

OPENAI_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "ping",
            "description": "Check Blender version, active render engines, and scene stats.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_scene_info",
            "description": "List scene objects, transforms, collections, materials, camera, and lights.",
            "parameters": {
                "type": "object",
                "properties": {
                    "max_objects": {"type": "integer", "default": 100},
                    "include_collections": {"type": "boolean", "default": True},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_object_info",
            "description": "Get detailed transforms, bounds, mesh stats, modifiers, and materials of one object.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_node_tree",
            "description": "Inspect a material, geometry node group, or compositor node tree.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_type": {"type": "string", "enum": ["material", "geometry", "compositor"]},
                    "name": {"type": "string"},
                },
                "required": ["target_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_primitive",
            "description": "Create a mesh primitive with optional name, transform, and RGB color.",
            "parameters": {
                "type": "object",
                "properties": {
                    "primitive": {
                        "type": "string",
                        "enum": [
                            "CUBE", "UV_SPHERE", "ICO_SPHERE", "CYLINDER",
                            "CONE", "TORUS", "PLANE", "MONKEY", "CIRCLE", "GRID",
                        ],
                    },
                    "name": {"type": "string"},
                    "location": {"type": "array", "items": {"type": "number"}},
                    "rotation_deg": {"type": "array", "items": {"type": "number"}},
                    "scale": {"type": "array", "items": {"type": "number"}},
                    "color": {"type": "array", "items": {"type": "number"}},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "modify_object",
            "description": "Rename, move, rotate, scale, hide/show, parent, smooth/flat shade, or delete an object.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "new_name": {"type": "string"},
                    "location": {"type": "array", "items": {"type": "number"}},
                    "rotation_deg": {"type": "array", "items": {"type": "number"}},
                    "scale": {"type": "array", "items": {"type": "number"}},
                    "hide_viewport": {"type": "boolean"},
                    "hide_render": {"type": "boolean"},
                    "parent": {"type": ["string", "null"]},
                    "shading": {"type": "string", "enum": ["smooth", "flat"]},
                    "delete": {"type": "boolean"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_python",
            "description": (
                "Execute Python (bpy, bmesh, math, mathutils) safely on Blender's main thread. "
                "Assign a JSON-serializable value to `result` if you want structured output back."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string"},
                    "undo_label": {"type": "string"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "undo_last",
            "description": "Undo the last action in Blender.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_blend",
            "description": "Save the current .blend file or save to a specified path.",
            "parameters": {
                "type": "object",
                "properties": {"filepath": {"type": "string"}},
            },
        },
    },
]

_PY_FENCE_RE = re.compile(r"```(?:python|py)\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_THINK_TAG_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)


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


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    api_key: str = "",
    timeout: float = 180.0,
) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    data_bytes = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code} from {url}: {body or exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"Cannot reach local AI server at {url} ({exc}). "
            "Make sure Strata / Ollama / LM Studio is running."
        ) from exc


def fetch_available_models(base_url: str, api_key: str = "", timeout: float = 10.0) -> list[str]:
    """Query GET <base_url>/models and return model IDs."""
    url = _normalize_base_url(base_url) + "/models"
    data = _http_json(url, method="GET", api_key=api_key, timeout=timeout)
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
    """Manages non-blocking multi-turn chat and tool calling against Strata / Ollama / LM Studio."""

    def __init__(self, main_thread_executor: Callable[[str, dict[str, Any]], dict[str, Any]]) -> None:
        self._exec_blender = main_thread_executor
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._status: str = "Idle"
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

    def _set_status(self, text: str, error: str | None = None) -> None:
        with self._lock:
            self._status = text
            if error is not None:
                self._last_error = error
        self._tag_redraw()

    def _append_display(self, role: str, text: str) -> None:
        clean = _THINK_TAG_RE.sub("", text or "").strip()
        if not clean:
            return
        with self._lock:
            self._display_history.append(
                ChatMessage(role=role, text=clean[:1200], timestamp=time.strftime("%H:%M:%S"))
            )
            del self._display_history[:-30]
        self._tag_redraw()

    def clear_chat(self) -> None:
        with self._lock:
            self._display_history.clear()
            self._api_messages.clear()
            self._last_error = ""
            if not self.is_busy:
                self._status = "Idle"
        self._tag_redraw()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._set_status("Cancelling...")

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
                "on_done": on_done,
            },
            name="FoSLocalAIAgent",
            daemon=True,
        )
        self._worker.start()
        return True, "Sent prompt to Local AI."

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
        on_done: Callable[[], None] | None,
    ) -> None:
        try:
            self._set_status("Connecting to local AI...", error="")
            resolved_model = self._resolve_model_name(base_url, model, api_key)

            # Build / append conversation history
            with self._lock:
                if not self._api_messages:
                    self._api_messages.append({"role": "system", "content": SYSTEM_PROMPT})

            user_content = prompt
            if include_scene_context:
                scene_resp = self._exec_blender("get_scene_info", {"max_objects": 40, "include_collections": False})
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
                # Keep history bounded so local context windows stay fast
                if len(self._api_messages) > 25:
                    self._api_messages = [self._api_messages[0]] + self._api_messages[-24:]

            chat_url = base_url + "/chat/completions"
            use_tools = True

            for step in range(1, max_steps + 1):
                if self._cancel_event.is_set():
                    self._set_status("Cancelled")
                    return

                self._set_status(f"{resolved_model}: Thinking (step {step}/{max_steps})...")
                with self._lock:
                    messages_snapshot = list(self._api_messages)

                payload: dict[str, Any] = {
                    "model": resolved_model,
                    "messages": messages_snapshot,
                    "temperature": temperature,
                    "stream": False,
                }
                if use_tools:
                    payload["tools"] = OPENAI_TOOLS
                    payload["tool_choice"] = "auto"

                try:
                    resp = _http_json(chat_url, method="POST", payload=payload, api_key=api_key, timeout=240.0)
                except RuntimeError as exc:
                    # Some local runners reject `tools` on non-tool-tuned models; retry once without `tools`.
                    if use_tools and ("400" in str(exc) or "tool" in str(exc).lower()):
                        use_tools = False
                        payload.pop("tools", None)
                        payload.pop("tool_choice", None)
                        resp = _http_json(chat_url, method="POST", payload=payload, api_key=api_key, timeout=240.0)
                    else:
                        raise

                choices = resp.get("choices") or []
                if not choices:
                    raise RuntimeError(f"Unexpected empty response from {chat_url}: {str(resp)[:300]}")

                message = choices[0].get("message") or {}
                content = message.get("content") or ""
                tool_calls = message.get("tool_calls") or []

                # Record assistant message in API history
                assistant_record: dict[str, Any] = {"role": "assistant", "content": content}
                if tool_calls:
                    assistant_record["tool_calls"] = tool_calls
                with self._lock:
                    self._api_messages.append(assistant_record)

                if tool_calls:
                    for tc in tool_calls:
                        if self._cancel_event.is_set():
                            self._set_status("Cancelled")
                            return

                        tc_id = tc.get("id") or f"call_{step}"
                        fn = tc.get("function") or {}
                        fn_name = fn.get("name", "")
                        raw_args = fn.get("arguments", "{}")
                        if isinstance(raw_args, str):
                            try:
                                fn_args = json.loads(raw_args) if raw_args.strip() else {}
                            except json.JSONDecodeError:
                                fn_args = {}
                        elif isinstance(raw_args, dict):
                            fn_args = raw_args
                        else:
                            fn_args = {}

                        self._set_status(f"Running Blender tool: {fn_name}...")
                        self._append_display("tool", f"-> {fn_name}")
                        tool_result = self._exec_blender(fn_name, fn_args)

                        # Keep response compact for local context windows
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

                # No structured tool_calls: check fallback for ```python``` code blocks if enabled!
                cleaned_content = _THINK_TAG_RE.sub("", content).strip()
                if auto_run_code_blocks and cleaned_content:
                    blocks = _PY_FENCE_RE.findall(cleaned_content)
                    if blocks:
                        code = "\n\n".join(b.strip() for b in blocks if b.strip())
                        if code:
                            self._set_status("Running generated Python in Blender...")
                            self._append_display("tool", "-> execute_python (from code block)")
                            py_res = self._exec_blender(
                                "execute_python",
                                {"code": code, "undo_label": f"Local AI ({resolved_model})"},
                            )
                            if py_res.get("ok"):
                                self._append_display("assistant", cleaned_content)
                                self._set_status(f"Done ({resolved_model})")
                                return
                            # If Python threw an error, feed traceback back to the model so it can self-correct!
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
        except Exception as exc:
            self._append_display("error", str(exc))
            self._set_status("Error", error=str(exc))
        finally:
            if on_done is not None:
                try:
                    on_done()
                except Exception:
                    pass
            self._tag_redraw()

    @staticmethod
    def _tag_redraw() -> None:
        wm = getattr(bpy.context, "window_manager", None)
        if wm is None:
            return
        for window in wm.windows:
            screen = window.screen
            if screen is None:
                continue
            for area in screen.areas:
                area.tag_redraw()
