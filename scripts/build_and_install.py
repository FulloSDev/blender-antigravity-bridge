"""Build the single universal All-in-One Blender 4.2-5.3+ Extension .zip and sync local plugin."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

VERSION = "0.1.0"
ROOT = Path(__file__).resolve().parent.parent
EXT_SRC = ROOT / "blender_extension" / "antigravity_bridge"
PAYLOAD_DIR = EXT_SRC / "payload"
MCP_SRC = ROOT / "mcp_server"
PLUGIN_SRC = ROOT / "antigravity_plugin"
DIST_DIR = ROOT / "dist"
PLUGIN_INSTALL_DIR = Path.home() / ".gemini" / "config" / "plugins" / "blender-bridge"
OUTPUT_ZIP_NAME = f"FoS_Antigravity_Bridge-{VERSION}.zip"


def find_blender_executable() -> Path | None:
    base = Path(r"C:\Program Files\Blender Foundation")
    if base.exists():
        candidates = sorted(base.glob("Blender */blender.exe"), reverse=True)
        if candidates:
            return candidates[0]
    found = shutil.which("blender")
    return Path(found) if found else None


def stage_payload_into_extension() -> None:
    """Copy mcp_server, antigravity_plugin, and LICENSE inside the Blender extension directory."""
    if PAYLOAD_DIR.exists():
        shutil.rmtree(PAYLOAD_DIR)
    PAYLOAD_DIR.mkdir(parents=True, exist_ok=True)

    shutil.copytree(
        PLUGIN_SRC,
        PAYLOAD_DIR / "antigravity_plugin",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(
        MCP_SRC,
        PAYLOAD_DIR / "mcp_server",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    license_src = ROOT / "LICENSE"
    if license_src.exists():
        shutil.copy2(license_src, EXT_SRC / "LICENSE")


def build_all_in_one_extension() -> Path:
    stage_payload_into_extension()

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    # Remove old split zip artifacts so dist/ only contains the single universal All-in-One .zip
    for old_zip in DIST_DIR.glob("*.zip"):
        old_zip.unlink()

    out_zip = DIST_DIR / OUTPUT_ZIP_NAME

    blender_exe = find_blender_executable()
    if blender_exe is not None:
        print(f"Building All-in-One extension with Blender CLI: {blender_exe}")
        proc = subprocess.run(
            [
                str(blender_exe),
                "--command",
                "extension",
                "build",
                "--source-dir",
                str(EXT_SRC),
                "--output-filepath",
                str(out_zip),
            ],
            capture_output=True,
            text=True,
        )
        print(proc.stdout)
        if proc.stderr:
            print(proc.stderr, file=sys.stderr)
        if proc.returncode == 0 and out_zip.exists():
            print(f"Built official All-in-One Blender extension: {out_zip} ({out_zip.stat().st_size} bytes)")
            return out_zip
        raise RuntimeError(f"Blender extension build failed (rc={proc.returncode}).")

    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(EXT_SRC.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            arcname = path.relative_to(EXT_SRC).as_posix()
            zf.write(path, arcname)
    print(f"Built zip package: {out_zip}")
    return out_zip


def install_antigravity_plugin() -> Path:
    PLUGIN_INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copytree(PLUGIN_SRC, PLUGIN_INSTALL_DIR, dirs_exist_ok=True)

    dest_mcp = PLUGIN_INSTALL_DIR / "mcp_server"
    shutil.copytree(
        MCP_SRC,
        dest_mcp,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        dirs_exist_ok=True,
    )

    mcp_cfg_path = PLUGIN_INSTALL_DIR / "mcp_config.json"
    py_exe = Path(sys.executable).as_posix()
    server_py = (dest_mcp / "server.py").as_posix()
    mcp_cfg_path.write_text(
        f"""{{
  "mcpServers": {{
    "blender-bridge": {{
      "command": "{py_exe}",
      "args": [
        "-u",
        "{server_py}"
      ],
      "env": {{
        "BLENDER_BRIDGE_HOST": "127.0.0.1",
        "BLENDER_BRIDGE_PORT": "9876"
      }}
    }}
  }}
}}
""",
        encoding="utf-8",
    )
    print(f"Installed Antigravity plugin to: {PLUGIN_INSTALL_DIR}")
    return PLUGIN_INSTALL_DIR


def main() -> None:
    build_all_in_one_extension()
    install_antigravity_plugin()


if __name__ == "__main__":
    main()
