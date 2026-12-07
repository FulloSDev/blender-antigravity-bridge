"""One-click Antigravity plugin installer and MCP config generator inside Blender."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

EXT_DIR = Path(__file__).resolve().parent
PAYLOAD_DIR = EXT_DIR / "payload"
PLUGIN_INSTALL_DIR = Path.home() / ".gemini" / "config" / "plugins" / "blender-bridge"


def find_best_python() -> str:
    """Return a clean native Python 3 executable, falling back to Blender's bundled Python."""
    names = ("python", "python3") if os.name == "nt" else ("python3", "python")
    skip_tokens = ("windowsapps", "msys", "cygwin", "git\\usr\\bin")
    for candidate_name in names:
        found = shutil.which(candidate_name)
        if not found:
            continue
        low = found.lower()
        if any(tok in low for tok in skip_tokens):
            continue
        resolved = Path(found).resolve()
        if resolved.exists():
            return resolved.as_posix()
    return Path(sys.executable).resolve().as_posix()


def is_plugin_installed() -> bool:
    return (
        (PLUGIN_INSTALL_DIR / "plugin.json").exists()
        and (PLUGIN_INSTALL_DIR / "mcp_server" / "server.py").exists()
        and (PLUGIN_INSTALL_DIR / "mcp_config.json").exists()
    )


def get_mcp_server_path() -> Path:
    installed = PLUGIN_INSTALL_DIR / "mcp_server" / "server.py"
    if installed.exists():
        return installed.resolve()
    return (PAYLOAD_DIR / "mcp_server" / "server.py").resolve()


def build_mcp_config_dict(port: int = 9876, server_py: Path | None = None) -> dict:
    target_server = (server_py or get_mcp_server_path()).resolve()
    return {
        "mcpServers": {
            "blender-bridge": {
                "command": find_best_python(),
                "args": ["-u", target_server.as_posix()],
                "env": {
                    "BLENDER_BRIDGE_HOST": "127.0.0.1",
                    "BLENDER_BRIDGE_PORT": str(int(port)),
                },
            }
        }
    }


def build_mcp_json_snippet(port: int = 9876) -> str:
    return json.dumps(build_mcp_config_dict(port=port), indent=2) + "\n"


def install_antigravity_plugin(port: int = 9876) -> tuple[bool, str]:
    plugin_src = PAYLOAD_DIR / "antigravity_plugin"
    mcp_src = PAYLOAD_DIR / "mcp_server"

    if not plugin_src.exists() or not mcp_src.exists():
        return (
            False,
            f"Bundled payload missing inside extension ({PAYLOAD_DIR}). Reinstall the official FoS .zip.",
        )

    try:
        PLUGIN_INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            plugin_src,
            PLUGIN_INSTALL_DIR,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            dirs_exist_ok=True,
        )

        dest_mcp = PLUGIN_INSTALL_DIR / "mcp_server"
        shutil.copytree(
            mcp_src,
            dest_mcp,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            dirs_exist_ok=True,
        )

        server_py = (dest_mcp / "server.py").resolve()
        cfg = build_mcp_config_dict(port=port, server_py=server_py)
        (PLUGIN_INSTALL_DIR / "mcp_config.json").write_text(
            json.dumps(cfg, indent=2) + "\n",
            encoding="utf-8",
        )
        return True, f"Installed Antigravity plugin to {PLUGIN_INSTALL_DIR}"
    except Exception as exc:
        return False, f"Install failed: {exc}"
