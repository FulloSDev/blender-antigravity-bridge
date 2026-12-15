"""Unit & protocol tests for v0.3.0 hardening:
- Registry single source of truth & permission categories
- Concurrent MCP server (control requests never block behind slow tool calls)
- MCP notifications/cancelled propagation
- Local AI atomic tool-call group history pruning & character budget
- Local AI real mid-request HTTP cancellation & malformed tool-call JSON feedback
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "mcp_server"))

# Load pure-Python extension modules without triggering Blender's `bpy` import in `__init__.py`
def _load_mod(mod_name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, file_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod

_pkg = types.ModuleType("antigravity_bridge")
_pkg.__path__ = [str(ROOT / "blender_extension" / "antigravity_bridge")]
sys.modules["antigravity_bridge"] = _pkg

tool_registry = _load_mod(
    "antigravity_bridge.tool_registry",
    ROOT / "blender_extension" / "antigravity_bridge" / "tool_registry.py",
)
local_ai = _load_mod(
    "antigravity_bridge.local_ai",
    ROOT / "blender_extension" / "antigravity_bridge" / "local_ai.py",
)
LocalAIAgent = local_ai.LocalAIAgent
prune_api_messages = local_ai.prune_api_messages


def test_registry_consistency() -> None:
    print("[Unit 1/4] Checking tool registry categories & parity...")
    import tool_registry as mcp_reg

    assert mcp_reg.BRIDGE_VERSION == tool_registry.BRIDGE_VERSION
    assert tool_registry.get_action_category("ping") == "read"
    assert tool_registry.get_action_category("get_scene_info") == "read"
    assert tool_registry.get_action_category("capture_viewport", {}) == "read"
    assert tool_registry.get_action_category("capture_viewport", {"output_path": "x.png"}) == "write_file"
    assert tool_registry.get_action_category("create_primitive") == "mutate"
    assert tool_registry.get_action_category("modify_object", {"location": [1, 2, 3]}) == "mutate"
    assert tool_registry.get_action_category("modify_object", {"delete": True}) == "destructive"
    assert tool_registry.get_action_category("execute_python") == "execute_code"
    assert tool_registry.get_action_category("save_blend") == "write_file"

    openai_names = {t["function"]["name"] for t in tool_registry.get_openai_tools()}
    assert "capture_viewport" in openai_names
    assert len(openai_names) == len(tool_registry.TOOL_SPECS)
    print("  -> PASS")


def test_history_pruning_preserves_tool_groups() -> None:
    print("[Unit 2/4] Checking atomic tool-call group history pruning...")
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "u1 " + ("x" * 200)},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "tc1", "type": "function", "function": {"name": "ping", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "tc1", "name": "ping", "content": "{\"ok\":true} " + ("y" * 200)},
        {"role": "user", "content": "u2"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "tc2", "type": "function", "function": {"name": "ping", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "tc2", "name": "ping", "content": "{\"ok\":true}"},
    ]
    pruned = prune_api_messages(msgs, max_chars=450)
    assert pruned[0]["role"] == "system"
    # Verify NO orphan `tool` messages and EVERY `assistant(tool_calls)` is followed by its `tool` reply
    for idx, m in enumerate(pruned):
        if m.get("role") == "tool":
            assert idx > 0 and pruned[idx - 1].get("role") == "assistant" and pruned[idx - 1].get("tool_calls")
        if m.get("role") == "assistant" and m.get("tool_calls"):
            assert idx + 1 < len(pruned) and pruned[idx + 1].get("role") == "tool"
    print("  -> PASS")


def test_mcp_concurrency_and_cancellation() -> None:
    print("[Unit 3/4] Testing concurrent MCP server + notifications/cancelled...")
    # Spin up a mock TCP Blender server that sleeps 1.5s on `execute_python` and records `cancel_request`
    cancelled_seen: list[str] = []
    srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv_sock.bind(("127.0.0.1", 0))
    srv_sock.listen(8)
    port = srv_sock.getsockname()[1]
    stop_flag = threading.Event()

    def _serve() -> None:
        srv_sock.settimeout(0.2)
        while not stop_flag.is_set():
            try:
                conn, _ = srv_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            def _handle(c: socket.socket) -> None:
                try:
                    data = c.recv(65536).decode("utf-8").strip()
                    req = json.loads(data)
                    if req["action"] == "cancel_request":
                        cancelled_seen.append(str(req["params"]["request_id"]))
                        c.sendall(b'{"ok":true,"data":{"cancelled":true}}\n')
                    elif req["action"] == "execute_python":
                        time.sleep(1.2)
                        c.sendall(b'{"ok":true,"data":{"stdout":"done"}}\n')
                    else:
                        c.sendall(b'{"ok":true,"data":{"fast":true}}\n')
                except OSError:
                    pass
                finally:
                    c.close()

            threading.Thread(target=_handle, args=(conn,), daemon=True).start()

    t = threading.Thread(target=_serve, daemon=True)
    t.start()

    env = os.environ.copy()
    env["BLENDER_BRIDGE_HOST"] = "127.0.0.1"
    env["BLENDER_BRIDGE_PORT"] = str(port)
    env["BLENDER_BRIDGE_TOKEN"] = "test-secret"
    proc = subprocess.Popen(
        [sys.executable, "-u", str(ROOT / "mcp_server" / "server.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        assert proc.stdin and proc.stdout

        def _send(obj: dict[str, Any]) -> None:
            proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
            proc.stdin.flush()

        # 1. Start slow tool call (id=10)
        _send(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "blender_execute_python", "arguments": {"code": "pass"}},
            }
        )
        # 2. Immediately send control `ping` (id=11) — MUST return BEFORE the 1.2s slow tool!
        t0 = time.monotonic()
        _send({"jsonrpc": "2.0", "id": 11, "method": "ping"})
        line = proc.stdout.readline()
        elapsed = time.monotonic() - t0
        resp = json.loads(line.decode("utf-8"))
        assert resp["id"] == 11 and resp["result"] == {}, f"Expected immediate ping response, got {resp}"
        assert elapsed < 0.5, f"Ping was blocked by slow tool! elapsed={elapsed:.2f}s"

        # 3. Cancel in-flight request 10 via notifications/cancelled
        _send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 10}})
        cancel_deadline = time.monotonic() + 2.0
        while "10" not in cancelled_seen and time.monotonic() < cancel_deadline:
            time.sleep(0.05)
        # Send another fast ping (id=12) to confirm server stayed responsive & id=10 did not leak a response
        _send({"jsonrpc": "2.0", "id": 12, "method": "ping"})
        resp2 = json.loads(proc.stdout.readline().decode("utf-8"))
        assert resp2["id"] == 12
        assert "10" in cancelled_seen, f"Expected cancel_request for id 10, saw {cancelled_seen}"
        print(f"  -> PASS (ping returned in {elapsed*1000:.0f}ms during slow call, cancel propagated)")
    finally:
        stop_flag.set()
        srv_sock.close()
        proc.terminate()
        proc.wait(timeout=3)


def test_local_ai_real_cancel_and_malformed_json() -> None:
    print("[Unit 4/4] Testing Local AI instant HTTP cancel & malformed tool-call JSON feedback...")
    seen_tool_errors: list[str] = []

    class SlowAndMalformedHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length).decode("utf-8"))
            user_txt = str(req["messages"][-1].get("content", ""))

            if "HANG_FOREVER" in user_txt:
                # Hold response open for 10s so cancel() must interrupt the socket immediately!
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    self.wfile.write(b'data: {"choices":[{"delta":{"content":"Starting..."}}]}\n\n')
                    self.wfile.flush()
                    # Sleep in short increments so test server exits quickly on shutdown
                    for _ in range(50):
                        time.sleep(0.1)
                except OSError:
                    return
                return

            # Check if previous step fed back INVALID_TOOL_ARGUMENTS
            tool_msgs = [m for m in req["messages"] if m.get("role") == "tool"]
            if tool_msgs:
                seen_tool_errors.append(tool_msgs[-1]["content"])
                body = json.dumps(
                    {"choices": [{"message": {"role": "assistant", "content": "Fixed JSON!"}}]}
                ).encode("utf-8")
            else:
                body = json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": "bad_1",
                                            "type": "function",
                                            "function": {"name": "create_primitive", "arguments": "{invalid json"},
                                        }
                                    ],
                                }
                            }
                        ]
                    }
                ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), SlowAndMalformedHandler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    try:
        agent = LocalAIAgent(lambda action, params, **kw: {"ok": True, "data": {}})

        # A. Malformed tool-call JSON must be fed back as an error (NOT silently converted to {})
        ok, _ = agent.send_prompt(
            "Trigger malformed json",
            base_url=f"http://127.0.0.1:{port}/v1",
            model="test-model",
            include_scene_context=False,
        )
        assert ok
        deadline = time.monotonic() + 5.0
        while agent.is_busy and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not agent.is_busy
        assert seen_tool_errors and "INVALID_TOOL_ARGUMENTS" in seen_tool_errors[0], seen_tool_errors

        # B. Instant mid-stream HTTP cancellation (< 1.0s instead of waiting 10s!)
        t0 = time.monotonic()
        ok, _ = agent.send_prompt(
            "HANG_FOREVER",
            base_url=f"http://127.0.0.1:{port}/v1",
            model="test-model",
            include_scene_context=False,
        )
        assert ok
        time.sleep(0.25)
        agent.cancel()
        deadline = time.monotonic() + 2.0
        while agent.is_busy and time.monotonic() < deadline:
            time.sleep(0.02)
        cancel_elapsed = time.monotonic() - t0
        assert not agent.is_busy, "Agent failed to interrupt hung HTTP stream!"
        assert cancel_elapsed < 1.5, f"Cancel took too long: {cancel_elapsed:.2f}s"
        assert agent.status == "Cancelled"
        print(f"  -> PASS (malformed JSON error fed back; HTTP stream cancelled in {cancel_elapsed:.2f}s)")
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    test_registry_consistency()
    test_history_pruning_preserves_tool_groups()
    test_mcp_concurrency_and_cancellation()
    test_local_ai_real_cancel_and_malformed_json()
    print("ALL UNIT & PROTOCOL TESTS PASSED!")
