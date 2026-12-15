"""Build the single universal All-in-One Blender 4.2-5.3+ Extension .zip with version & payload checks."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT_SRC = ROOT / "blender_extension" / "antigravity_bridge"
REGISTRY_SRC = EXT_SRC / "tool_registry.py"
PAYLOAD_DIR = EXT_SRC / "payload"
MCP_SRC = ROOT / "mcp_server"
PLUGIN_SRC = ROOT / "antigravity_plugin"
DIST_DIR = ROOT / "dist"
PLUGIN_INSTALL_DIR = Path.home() / ".gemini" / "config" / "plugins" / "blender-bridge"


def load_single_source_version() -> str:
    spec = importlib.util.spec_from_file_location("tool_registry", REGISTRY_SRC)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load {REGISTRY_SRC}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    version = getattr(mod, "BRIDGE_VERSION", None)
    if not isinstance(version, str) or not version.strip():
        raise RuntimeError("BRIDGE_VERSION missing in tool_registry.py")
    return version.strip()


def check_version_consistency(expected_version: str) -> None:
    """Fail the build if manifest or plugin metadata drift from tool_registry.BRIDGE_VERSION."""
    manifest_path = EXT_SRC / "blender_manifest.toml"
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_ver = manifest.get("version")

    plugin_path = PLUGIN_SRC / "plugin.json"
    plugin_meta = json.loads(plugin_path.read_text(encoding="utf-8"))
    plugin_ver = plugin_meta.get("version")

    mismatches = []
    if manifest_ver != expected_version:
        mismatches.append(f"blender_manifest.toml={manifest_ver!r}")
    if plugin_ver != expected_version:
        mismatches.append(f"antigravity_plugin/plugin.json={plugin_ver!r}")
    if mismatches:
        raise RuntimeError(
            f"Version drift detected! Expected {expected_version!r} from tool_registry.py, "
            f"found: {', '.join(mismatches)}."
        )
    print(f"Version consistency check PASSED: {expected_version}")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync_shared_registry() -> None:
    """Keep mcp_server/tool_registry.py byte-identical to blender_extension/.../tool_registry.py."""
    dest = MCP_SRC / "tool_registry.py"
    shutil.copy2(REGISTRY_SRC, dest)
    if _sha256(REGISTRY_SRC) != _sha256(dest):
        raise RuntimeError("SHA-256 mismatch syncing tool_registry.py into mcp_server/")


def verify_tree_parity(src_dir: Path, dst_dir: Path) -> None:
    """Assert every non-cache file in src_dir exists in dst_dir with identical SHA-256."""
    checked = 0
    for src_file in sorted(src_dir.rglob("*")):
        if src_file.is_dir() or "__pycache__" in src_file.parts or src_file.suffix == ".pyc":
            continue
        rel = src_file.relative_to(src_dir)
        dst_file = dst_dir / rel
        if not dst_file.exists():
            raise RuntimeError(f"Payload verification failed: missing {dst_file}")
        if _sha256(src_file) != _sha256(dst_file):
            raise RuntimeError(f"Payload verification failed: hash mismatch for {rel}")
        checked += 1
    if checked == 0:
        raise RuntimeError(f"Payload verification failed: no files verified in {src_dir}")


def find_blender_executable() -> Path | None:
    base = Path(r"C:\Program Files\Blender Foundation")
    if base.exists():
        candidates = sorted(base.glob("Blender */blender.exe"), reverse=True)
        if candidates:
            return candidates[0]
    found = shutil.which("blender")
    return Path(found) if found else None


def stage_payload_into_extension() -> None:
    sync_shared_registry()

    if PAYLOAD_DIR.exists():
        shutil.rmtree(PAYLOAD_DIR)
    PAYLOAD_DIR.mkdir(parents=True, exist_ok=True)

    dst_plugin = PAYLOAD_DIR / "antigravity_plugin"
    dst_mcp = PAYLOAD_DIR / "mcp_server"

    shutil.copytree(
        PLUGIN_SRC,
        dst_plugin,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(
        MCP_SRC,
        dst_mcp,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    license_src = ROOT / "LICENSE"
    if license_src.exists():
        shutil.copy2(license_src, EXT_SRC / "LICENSE")

    verify_tree_parity(PLUGIN_SRC, dst_plugin)
    verify_tree_parity(MCP_SRC, dst_mcp)
    print("Payload SHA-256 parity check PASSED.")


def clean_dist_dir() -> None:
    """Clean ALL old files AND extracted subdirectories under dist/."""
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    for item in DIST_DIR.iterdir():
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()


def build_all_in_one_extension(version: str) -> Path:
    check_version_consistency(version)
    stage_payload_into_extension()
    clean_dist_dir()

    out_zip = DIST_DIR / f"FoS_Antigravity_Bridge-{version}.zip"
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
    no_install = "--no-install" in sys.argv
    version = load_single_source_version()
    build_all_in_one_extension(version)
    if not no_install:
        install_antigravity_plugin()


if __name__ == "__main__":
    main()
