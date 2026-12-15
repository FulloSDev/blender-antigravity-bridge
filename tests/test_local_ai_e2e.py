"""End-to-end test for Local AI (Strata / Qwen 4.0 OpenAI-compatible tool calling) inside real Blender 5.1."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT_PARENT = ROOT / "blender_extension"


def find_blender_exe() -> Path | None:
    base = Path(r"C:\Program Files\Blender Foundation")
    if base.exists():
        candidates = sorted(base.glob("Blender */blender.exe"), reverse=True)
        if candidates:
            return candidates[0]
    found = shutil.which("blender")
    return Path(found) if found else None


class MockStrataHandler(BaseHTTPRequestHandler):
    call_count = 0

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):  # noqa: N802
        if self.path == "/v1/models":
            body = json.dumps({"object": "list", "data": [{"id": "Qwen4-35B-A3B", "object": "model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):  # noqa: N802
        if self.path != "/v1/chat/completions":
            self.send_response(404)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", "0"))
        req = json.loads(self.rfile.read(length).decode("utf-8"))
        MockStrataHandler.call_count += 1
        step = MockStrataHandler.call_count

        if step == 1:
            # First turn: Qwen 4.0 calls `create_primitive` via native OpenAI tool_calls
            resp = {
                "id": "chatcmpl-1",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "create_primitive",
                                        "arguments": json.dumps(
                                            {
                                                "primitive": "TORUS",
                                                "name": "StrataQwenTorus",
                                                "location": [0.0, 0.0, 1.5],
                                                "color": [0.2, 0.7, 0.9],
                                            }
                                        ),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
            }
        elif step == 2:
            # Second turn: verify tool output arrived and reply with <think> + summary
            tool_msgs = [m for m in req["messages"] if m.get("role") == "tool"]
            assert tool_msgs and "StrataQwenTorus" in tool_msgs[-1]["content"]
            resp = {
                "id": "chatcmpl-2",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "<think>Torus created cleanly.</think>Created StrataQwenTorus at Z=1.5m!",
                        },
                        "finish_reason": "stop",
                    }
                ],
            }
        else:
            # Third call (second prompt): fenced ```python``` fallback test
            resp = {
                "id": "chatcmpl-3",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": "Here is the script:\n```python\nbpy.data.objects['StrataQwenTorus'].scale = (2.0, 2.0, 2.0)\n```",
                        },
                        "finish_reason": "stop",
                    }
                ],
            }

        body = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    blender_exe = find_blender_exe()
    assert blender_exe is not None, "Blender executable not found"

    server = HTTPServer(("127.0.0.1", 0), MockStrataHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    print(f"[Local AI E2E] Mock Strata server listening on http://127.0.0.1:{port}/v1")

    with tempfile.TemporaryDirectory(prefix="ag_local_ai_test_") as tmp_dir:
        script = Path(tmp_dir) / "run_local_ai.py"
        script.write_text(
            f"""
import sys, time
import bpy

sys.path.insert(0, r"{EXT_PARENT}")
import antigravity_bridge
from antigravity_bridge import handlers, local_ai

handlers.set_runtime_policy_override(read_only_mode=False, allow_python_execution=True)

# 1. Verify /v1/models auto-detection
base_url = "http://127.0.0.1:{port}/v1"
models = local_ai.fetch_available_models(base_url)
assert models == ["Qwen4-35B-A3B"], f"Unexpected models: {{models}}"
print("LOCAL_AI_MODELS_OK:", models)

srv = antigravity_bridge.get_server()
agent = antigravity_bridge.get_local_ai()

def wait_for_agent():
    deadline = time.time() + 15.0
    while agent.is_busy and time.time() < deadline:
        srv.pump_once()
        time.sleep(0.02)
    srv.pump_once()
    assert not agent.is_busy, "Agent timed out"
    assert not agent.last_error, f"Agent error: {{agent.last_error}}"

# 2. Test native tool_calls agent loop (auto-detecting Qwen4-35B-A3B!)
ok, msg = agent.send_prompt("Create a blue torus", base_url=base_url, model="")
assert ok, msg
wait_for_agent()

obj = bpy.data.objects.get("StrataQwenTorus")
assert obj is not None, "StrataQwenTorus was not created!"
assert any("Created StrataQwenTorus" in m.text and "<think>" not in m.text for m in agent.history)
print("LOCAL_AI_TOOL_CALL_OK:", obj.name, list(obj.location))

# 3. Test fenced ```python``` fallback execution
ok, msg = agent.send_prompt("Scale it 2x", base_url=base_url, model="Qwen4-35B-A3B")
assert ok, msg
wait_for_agent()

assert tuple(round(v, 2) for v in obj.scale) == (2.0, 2.0, 2.0), f"Unexpected scale: {{obj.scale}}"
print("LOCAL_AI_CODE_FALLBACK_OK:", list(obj.scale))
print("ALL_LOCAL_AI_E2E_PASSED")
""",
            encoding="utf-8",
        )

        proc = subprocess.run(
            [str(blender_exe), "--background", "--factory-startup", "--python", str(script)],
            capture_output=True,
            text=True,
            timeout=40,
        )
        server.shutdown()
        print(proc.stdout)
        if proc.returncode != 0 or "ALL_LOCAL_AI_E2E_PASSED" not in proc.stdout:
            print(proc.stderr)
            raise RuntimeError(f"Local AI E2E failed (rc={proc.returncode})")


if __name__ == "__main__":
    main()
