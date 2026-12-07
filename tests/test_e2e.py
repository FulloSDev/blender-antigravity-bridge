"""End-to-end tests for the Antigravity <-> Blender MCP bridge."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MCP_SERVER_PY = ROOT / "mcp_server" / "server.py"
EXT_PARENT = ROOT / "blender_extension"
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
    """Minimal JSON-RPC 2.0 MCP stdio client for testing."""

    def __init__(self, port: int) -> None:
        env = os.environ.copy()
        env["BLENDER_BRIDGE_HOST"] = "127.0.0.1"
        env["BLENDER_BRIDGE_PORT"] = str(port)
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

        client.send("notifications/initialized", notify=True)

        ping = client.send("ping")
        assert ping is not None and ping["result"] == {}

        tools = client.send("tools/list")
        assert tools is not None
        tool_names = {t["name"] for t in tools["result"]["tools"]}
        expected = {
            "blender_ping",
            "blender_get_scene_info",
            "blender_get_object_info",
            "blender_get_node_tree",
            "blender_execute_python",
            "blender_capture_viewport",
            "blender_create_primitive",
            "blender_modify_object",
            "blender_undo",
            "blender_save_blend",
        }
        assert expected == tool_names, f"Tool mismatch: {tool_names ^ expected}"

        offline = client.call_tool("blender_ping")
        assert offline["isError"] is True
        assert "Could not connect to Blender Bridge" in offline["content"][0]["text"]
        print("  -> PASS (protocol handshake, 10 tools listed, graceful offline error)")
    finally:
        client.close()


def test_live_blender_e2e() -> None:
    blender_exe = find_blender_exe()
    if blender_exe is None:
        print("[2/2] SKIP: Blender executable not found on system.")
        return

    print(f"[2/2] Testing live E2E against {blender_exe}...")

    with tempfile.TemporaryDirectory(prefix="ag_blender_test_") as tmp_dir:
        stop_file = Path(tmp_dir) / "stop.flag"
        ready_file = Path(tmp_dir) / "ready.flag"
        blend_out = Path(tmp_dir) / "saved_test.blend"
        driver_py = Path(tmp_dir) / "driver.py"

        driver_py.write_text(
            f"""
import sys, time
from pathlib import Path

sys.path.insert(0, r"{EXT_PARENT}")
import antigravity_bridge

srv = antigravity_bridge.get_server()
ok, msg = srv.start(port={TEST_PORT})
assert ok, f"Failed to start bridge: {{msg}}"
Path(r"{ready_file}").write_text("READY", encoding="utf-8")

deadline = time.time() + 45.0
stop_path = Path(r"{stop_file}")
while time.time() < deadline and not stop_path.exists():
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

        client = McpStdioClient(port=TEST_PORT)
        try:
            # Wait for Blender bridge to signal ready.
            t0 = time.time()
            while not ready_file.exists():
                if blender_proc.poll() is not None:
                    out, err = blender_proc.communicate()
                    raise RuntimeError(
                        f"Blender exited early (rc={blender_proc.returncode}).\nSTDOUT:\n{out.decode(errors='replace')}\nSTDERR:\n{err.decode(errors='replace')}"
                    )
                if time.time() - t0 > 20.0:
                    raise TimeoutError("Timed out waiting for Blender bridge to become ready.")
                time.sleep(0.1)

            client.send("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}})
            client.send("notifications/initialized", notify=True)

            # 1. Ping
            res = client.call_tool("blender_ping")
            assert not res["isError"], res
            ping_data = json.loads(res["content"][0]["text"])
            assert ping_data["bridge_version"] == "0.1.0"
            print(f"  -> ping OK: Blender {ping_data['blender_version_string']} (engines={ping_data['available_render_engines']})")

            # 2. Scene info
            res = client.call_tool("blender_get_scene_info")
            assert not res["isError"], res
            scene_data = json.loads(res["content"][0]["text"])
            assert scene_data["total_objects"] >= 1
            print(f"  -> get_scene_info OK: {scene_data['total_objects']} objects")

            # 3. Create primitive with color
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
            created = json.loads(res["content"][0]["text"])
            assert created["name"] == "TestSuzanne"
            print("  -> create_primitive OK: TestSuzanne created with material")

            # 4. Object info
            res = client.call_tool("blender_get_object_info", {"name": "TestSuzanne"})
            assert not res["isError"], res
            obj_info = json.loads(res["content"][0]["text"])
            assert obj_info["mesh"]["vertices"] > 100
            assert "TestSuzanne_Mat" in obj_info["materials"]
            print(f"  -> get_object_info OK: {obj_info['mesh']['vertices']} verts")

            # 5. Node tree inspection
            res = client.call_tool(
                "blender_get_node_tree",
                {"target_type": "material", "name": "TestSuzanne_Mat"},
            )
            assert not res["isError"], res
            tree_info = json.loads(res["content"][0]["text"])
            assert any(n["type"] == "BSDF_PRINCIPLED" for n in tree_info["nodes"])
            print(f"  -> get_node_tree OK: {len(tree_info['nodes'])} nodes")

            # 6. Modify object
            res = client.call_tool(
                "blender_modify_object",
                {"name": "TestSuzanne", "location": [1.0, -1.0, 1.5], "shading": "smooth"},
            )
            assert not res["isError"], res
            mod_info = json.loads(res["content"][0]["text"])
            assert mod_info["location"] == [1.0, -1.0, 1.5]
            print("  -> modify_object OK: moved & smoothed")

            # 7. Execute Python
            res = client.call_tool(
                "blender_execute_python",
                {
                    "code": "obj = bpy.data.objects['TestSuzanne']; result = {'name': obj.name, 'polys': len(obj.data.polygons)}; print('hello from blender')",
                    "undo_label": "Inspect Suzanne via Python",
                },
            )
            assert not res["isError"], res
            py_data = json.loads(res["content"][0]["text"])
            assert "hello from blender" in py_data["stdout"]
            assert py_data["result"]["name"] == "TestSuzanne"
            print(f"  -> execute_python OK: result={py_data['result']}")

            # 8. Capture viewport (falls back cleanly to camera render in --background mode)
            res = client.call_tool(
                "blender_capture_viewport",
                {"mode": "viewport", "width": 256, "height": 192},
            )
            assert not res["isError"], res
            assert len(res["content"]) == 2
            assert res["content"][1]["type"] == "image"
            assert res["content"][1]["mimeType"] == "image/png"
            png_bytes = base64.b64decode(res["content"][1]["data"])
            assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
            print(f"  -> capture_viewport OK: valid PNG ({len(png_bytes)} bytes)")

            # 9. Save blend
            res = client.call_tool("blender_save_blend", {"filepath": str(blend_out)})
            assert not res["isError"], res
            assert blend_out.exists() and blend_out.stat().st_size > 0
            print(f"  -> save_blend OK: {blend_out.stat().st_size} bytes")

            print("  -> ALL LIVE E2E CHECKS PASSED!")
        finally:
            stop_file.write_text("STOP", encoding="utf-8")
            client.close()
            try:
                blender_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                blender_proc.kill()


if __name__ == "__main__":
    test_mcp_protocol_offline()
    test_live_blender_e2e()
