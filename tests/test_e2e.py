"""End-to-end tests for the Antigravity <-> Blender MCP bridge (v0.3.0).

Tests:
- MCP handshake, annotations, and graceful offline error
- Token authentication (rejects missing/wrong token, accepts discovery token)
- True Read-Only mode blocking mutate/destructive/write_file/execute_code
- Opt-in Allow Python Execution toggle
- Atomic modify_object validation (invalid parent leaves object untouched)
- Full live tool suite against real Blender 5.1
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MCP_SERVER_PY = ROOT / "mcp_server" / "server.py"
EXT_PARENT = ROOT / "blender_extension"
sys.path.insert(0, str(ROOT / "mcp_server"))
from tool_registry import BRIDGE_VERSION  # noqa: E402

TEST_PORT = 19876


def find_blender_exe() -> Path | None:
    base = Path(r"C:\Program Files\Blender Foundation")
    if base.exists():
        candidates = sorted(base.glob("Blender */blender.exe"), reverse=True)
        if candidates:
            return candidates[0]
    found = shutil.which("blender")
    return Path(found) if found else None


class McpStdioClient:
    def __init__(self, port: int, discovery_file: Path | None = None, token: str | None = None) -> None:
        env = os.environ.copy()
        env["BLENDER_BRIDGE_HOST"] = "127.0.0.1"
        env["BLENDER_BRIDGE_PORT"] = str(port)
        if discovery_file is not None:
            env["BLENDER_BRIDGE_DISCOVERY_FILE"] = str(discovery_file)
        if token is not None:
            env["BLENDER_BRIDGE_TOKEN"] = token
        else:
            env.pop("BLENDER_BRIDGE_TOKEN", None)
        self.proc = subprocess.Popen(
            [sys.executable, "-u", str(MCP_SERVER_PY)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self._next_id = 1

    def send(self, method: str, params: dict[str, Any] | None = None, *, notify: bool = False) -> dict[str, Any] | None:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            msg["id"] = self._next_id
            self._next_id += 1

        self.proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

        if notify:
            return None

        line = self.proc.stdout.readline()
        assert line, f"MCP server closed stdout unexpectedly. stderr={self.read_stderr()}"
        return json.loads(line.decode("utf-8"))

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = self.send("tools/call", {"name": name, "arguments": arguments or {}})
        assert resp is not None and "result" in resp, f"Unexpected RPC response: {resp}"
        return resp["result"]

    def read_stderr(self) -> str:
        if self.proc.stderr is None:
            return ""
        try:
            return self.proc.stderr.read().decode("utf-8", errors="replace")
        except Exception:
            return ""

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.terminate()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def raw_tcp_call(port: int, payload: dict[str, Any]) -> dict[str, Any]:
    with socket.create_connection(("127.0.0.1", port), timeout=5.0) as s:
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        data = b""
        while b"\n" not in data:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        return json.loads(data.decode("utf-8").strip())


def test_mcp_protocol_offline() -> None:
    print("[1/2] Testing MCP stdio handshake & offline error handling...")
    client = McpStdioClient(port=19877)
    try:
        init = client.send(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "test-harness", "version": "1.0"},
            },
        )
        assert init is not None
        assert init["result"]["protocolVersion"] == "2025-03-26"
        assert init["result"]["serverInfo"]["name"] == "blender-bridge"
        assert init["result"]["serverInfo"]["version"] == BRIDGE_VERSION

        client.send("notifications/initialized", notify=True)
        ping = client.send("ping")
        assert ping is not None and ping["result"] == {}

        tools = client.send("tools/list")
        assert tools is not None
        tool_list = tools["result"]["tools"]
        assert len(tool_list) == 10
        assert all("annotations" in t for t in tool_list)

        offline = client.call_tool("blender_ping")
        assert offline["isError"] is True
        err_obj = json.loads(offline["content"][0]["text"])
        assert err_obj["error_code"] == "CONNECTION_ERROR"
        print("  -> PASS")
    finally:
        client.close()


def test_live_blender_e2e() -> None:
    blender_exe = find_blender_exe()
    if blender_exe is None:
        print("[2/2] SKIP: Blender executable not found on system.")
        return

    print(f"[2/2] Testing live E2E (auth, read-only, atomic validation, all tools) against {blender_exe}...")

    with tempfile.TemporaryDirectory(prefix="ag_blender_test_") as tmp_dir:
        tmp = Path(tmp_dir)
        stop_file = tmp / "stop.flag"
        ready_file = tmp / "ready.flag"
        disc_file = tmp / "discovery.json"
        blend_out = tmp / "saved_test.blend"
        driver_py = tmp / "driver.py"

        driver_py.write_text(
            f"""
import os, sys, time
from pathlib import Path

os.environ["BLENDER_BRIDGE_DISCOVERY_FILE"] = r"{disc_file}"
sys.path.insert(0, r"{EXT_PARENT}")
import antigravity_bridge
from antigravity_bridge import handlers

# Start in normal mode with auth token enabled and python execution initially OFF (opt-in default!)
handlers.set_runtime_policy_override(read_only_mode=False, allow_python_execution=False)
srv = antigravity_bridge.get_server()
ok, msg = srv.start(port={TEST_PORT}, require_auth=True, write_discovery=True)
assert ok, f"Failed to start bridge: {{msg}}"
Path(r"{ready_file}").write_text("READY", encoding="utf-8")

# Allow test harness to flip policies via sentinel files cleanly on main thread
ro_flag = Path(r"{tmp / 'ro.flag'}")
py_flag = Path(r"{tmp / 'py_on.flag'}")
deadline = time.time() + 45.0
stop_path = Path(r"{stop_file}")
while time.time() < deadline and not stop_path.exists():
    handlers.set_runtime_policy_override(
        read_only_mode=ro_flag.exists(),
        allow_python_execution=py_flag.exists(),
    )
    srv.pump_once()
    time.sleep(0.02)

srv.stop()
""",
            encoding="utf-8",
        )

        blender_proc = subprocess.Popen(
            [str(blender_exe), "--background", "--factory-startup", "--python", str(driver_py)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        client = McpStdioClient(port=TEST_PORT, discovery_file=disc_file)
        try:
            t0 = time.time()
            while not ready_file.exists():
                if blender_proc.poll() is not None:
                    out, err = blender_proc.communicate()
                    raise RuntimeError(
                        f"Blender exited early.\nSTDOUT:\n{out.decode(errors='replace')}\nSTDERR:\n{err.decode(errors='replace')}"
                    )
                if time.time() - t0 > 20.0:
                    raise TimeoutError("Timed out waiting for Blender bridge.")
                time.sleep(0.1)

            # A. Verify unauthorized TCP call is rejected!
            unauth = raw_tcp_call(TEST_PORT, {"action": "ping", "params": {}})
            assert unauth["ok"] is False and unauth["error_code"] == "UNAUTHORIZED", unauth
            bad_tok = raw_tcp_call(TEST_PORT, {"action": "ping", "params": {}, "token": "wrong"})
            assert bad_tok["ok"] is False and bad_tok["error_code"] == "UNAUTHORIZED", bad_tok
            print("  -> auth token enforcement OK (missing & wrong tokens rejected)")

            # B. Authenticated MCP client automatically reads discovery file!
            client.send("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}})
            client.send("notifications/initialized", notify=True)

            res = client.call_tool("blender_ping")
            assert not res["isError"], res
            ping_data = json.loads(res["content"][0]["text"])
            assert ping_data["bridge_version"] == BRIDGE_VERSION
            assert ping_data["auth_required"] is True
            assert ping_data["allow_python_execution"] is False
            print(f"  -> ping OK via auto-discovered token (session={ping_data['session_id']})")

            # C. Python execution is opt-in (blocked by default)
            res = client.call_tool("blender_execute_python", {"code": "result = 1"})
            assert res["isError"] is True
            assert json.loads(res["content"][0]["text"])["error_code"] == "PYTHON_EXECUTION_DISABLED"
            print("  -> opt-in Python execution block OK")

            # D. True Read-Only mode blocks create/modify/undo/save/capture(output_path) but allows read!
            (tmp / "ro.flag").write_text("1", encoding="utf-8")
            time.sleep(0.08)
            for tool_name, args in (
                ("blender_create_primitive", {"primitive": "CUBE"}),
                ("blender_modify_object", {"name": "Cube", "location": [1, 2, 3]}),
                ("blender_undo", {}),
                ("blender_save_blend", {"filepath": str(blend_out)}),
                ("blender_capture_viewport", {"output_path": str(tmp / "blocked.png")}),
                ("blender_execute_python", {"code": "result = 1"}),
            ):
                r = client.call_tool(tool_name, args)
                assert r["isError"] is True, f"Expected READ_ONLY_MODE block for {tool_name}, got {r}"
                assert json.loads(r["content"][0]["text"])["error_code"] == "READ_ONLY_MODE", r
            # Read-only inspection STILL works!
            r_scene = client.call_tool("blender_get_scene_info")
            assert not r_scene["isError"], r_scene
            (tmp / "ro.flag").unlink()
            (tmp / "py_on.flag").write_text("1", encoding="utf-8")
            time.sleep(0.08)
            print("  -> true Read-Only mode enforcement OK (all 6 non-read categories blocked, reads allowed)")

            # E. Create primitive & test ATOMIC modify_object failure (nonexistent parent must NOT mutate location/name!)
            res = client.call_tool(
                "blender_create_primitive",
                {
                    "primitive": "MONKEY",
                    "name": "TestSuzanne",
                    "location": [0.0, 0.0, 2.0],
                    "rotation_deg": [0.0, 0.0, 45.0],
                    "scale": [1.2, 1.2, 1.2],
                    "color": [0.9, 0.3, 0.1],
                },
            )
            assert not res["isError"], res

            bad_mod = client.call_tool(
                "blender_modify_object",
                {
                    "name": "TestSuzanne",
                    "new_name": "ShouldNotRename",
                    "location": [9.0, 9.0, 9.0],
                    "parent": "DoesNotExist_XYZ",
                },
            )
            assert bad_mod["isError"] is True
            assert json.loads(bad_mod["content"][0]["text"])["error_code"] == "OBJECT_NOT_FOUND"
            # Verify TestSuzanne was completely untouched (atomic!)
            check_obj = client.call_tool("blender_get_object_info", {"name": "TestSuzanne"})
            assert not check_obj["isError"], "Object was renamed despite validation failure!"
            obj_info = json.loads(check_obj["content"][0]["text"])
            assert obj_info["location"] == [0.0, 0.0, 2.0], f"Location was partially mutated: {obj_info['location']}"
            print("  -> atomic modify_object validation OK (zero partial mutations on error)")

            # F. Valid modify, node tree, execute_python, capture_viewport, save_blend
            res = client.call_tool("blender_modify_object", {"name": "TestSuzanne", "location": [1.0, -1.0, 1.5], "shading": "smooth"})
            assert not res["isError"], res

            res = client.call_tool("blender_get_node_tree", {"target_type": "material", "name": "TestSuzanne_Mat"})
            assert not res["isError"], res

            res = client.call_tool(
                "blender_execute_python",
                {"code": "obj = bpy.data.objects['TestSuzanne']; result = {'name': obj.name, 'polys': len(obj.data.polygons)}"},
            )
            assert not res["isError"], res
            assert json.loads(res["content"][0]["text"])["result"]["name"] == "TestSuzanne"

            res = client.call_tool("blender_capture_viewport", {"mode": "viewport", "width": 256, "height": 192})
            assert not res["isError"], res
            assert base64.b64decode(res["content"][1]["data"])[:8] == b"\x89PNG\r\n\x1a\n"

            res = client.call_tool("blender_save_blend", {"filepath": str(blend_out)})
            assert not res["isError"], res
            assert blend_out.exists() and blend_out.stat().st_size > 0
            print("  -> ALL LIVE E2E CHECKS PASSED!")
        finally:
            stop_file.write_text("STOP", encoding="utf-8")
            client.close()
            try:
                blender_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                blender_proc.kill()
            # Discovery file should be cleanly removed on bridge stop!
            assert not disc_file.exists(), "Discovery file was not cleaned up on bridge stop!"


if __name__ == "__main__":
    test_mcp_protocol_offline()
    test_live_blender_e2e()
