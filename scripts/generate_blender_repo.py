"""Generate a Blender 4.2-5.3+ Remote Extension Repository (index.json + landing index.html)."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = ROOT / "dist"
SITE_DIR = ROOT / "site"
REPO_PUBLIC_URL = "https://fullosdev.github.io/blender-antigravity-bridge/index.json"
GITHUB_URL = "https://github.com/FulloSDev/blender-antigravity-bridge"
GUMROAD_URL = "https://fos3d.gumroad.com/"

# Exact top-level manifest keys expected by Blender 4.2-5.3+ remote repository index.json (v1)
MANIFEST_KEYS = (
    "schema_version",
    "id",
    "name",
    "tagline",
    "version",
    "type",
    "maintainer",
    "license",
    "blender_version_min",
    "blender_version_max",
    "website",
    "copyright",
    "permissions",
    "tags",
    "platforms",
)


def _sha256_hex(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_repository(dist_dir: Path = DIST_DIR, out_dir: Path = SITE_DIR) -> Path:
    zips = sorted(dist_dir.glob("*.zip"))
    if not zips:
        raise RuntimeError(f"No extension .zip files found in {dist_dir}. Run build_and_install.py first.")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    entries: list[dict] = []
    latest_zip_name = ""
    latest_version = ""

    for zp in zips:
        dest_zip = out_dir / zp.name
        shutil.copy2(zp, dest_zip)

        with zipfile.ZipFile(zp, "r") as zf:
            manifest = tomllib.loads(zf.read("blender_manifest.toml").decode("utf-8"))

        entry: dict = {}
        for key in MANIFEST_KEYS:
            if key in manifest:
                entry[key] = manifest[key]

        entry["archive_url"] = f"./{zp.name}"
        entry["archive_size"] = dest_zip.stat().st_size
        entry["archive_hash"] = f"sha256:{_sha256_hex(dest_zip)}"
        entries.append(entry)

        latest_zip_name = zp.name
        latest_version = str(entry.get("version", ""))

    index_payload = {
        "version": "v1",
        "blocklist": [],
        "data": entries,
    }
    index_path = out_dir / "index.json"
    index_path.write_text(json.dumps(index_payload, indent=2) + "\n", encoding="utf-8")

    # Clean landing page for browsers visiting the GitHub Pages URL
    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>FoS Blender Extensions Repository</title>
  <style>
    :root {{ color-scheme: dark; }}
    body {{
      margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0b1120; color: #e2e8f0; display: flex; min-height: 100vh;
      align-items: center; justify-content: center; padding: 24px;
    }}
    .card {{
      max-width: 680px; width: 100%; background: #111827; border: 1px solid #334155;
      border-radius: 16px; padding: 32px; box-shadow: 0 20px 50px rgba(0,0,0,0.45);
    }}
    .badge {{
      display: inline-block; padding: 4px 12px; border-radius: 999px; font-size: 12px;
      font-weight: 700; color: #fdba74; background: rgba(251,146,60,0.14);
      border: 1px solid rgba(251,146,60,0.45); margin-bottom: 12px;
    }}
    h1 {{ margin: 0 0 8px; font-size: 28px; color: #fff; }}
    p {{ margin: 0 0 18px; color: #94a3b8; line-height: 1.55; }}
    .url-box {{
      display: flex; gap: 8px; background: #0f172a; border: 1px solid #334155;
      border-radius: 10px; padding: 10px 12px; align-items: center; margin-bottom: 20px;
    }}
    code {{ flex: 1; font-family: Consolas, monospace; font-size: 13px; color: #38bdf8; word-break: break-all; }}
    button, a.btn {{
      background: #2563eb; color: #fff; border: none; border-radius: 8px; padding: 9px 14px;
      font-weight: 600; font-size: 13px; cursor: pointer; text-decoration: none; display: inline-block;
    }}
    button:hover, a.btn:hover {{ background: #1d4ed8; }}
    a.btn.secondary {{ background: #1e293b; border: 1px solid #475569; }}
    a.btn.secondary:hover {{ background: #334155; }}
    a.btn.warm {{ background: #ea580c; }}
    a.btn.warm:hover {{ background: #c2410c; }}
    ol {{ padding-left: 20px; color: #cbd5e1; line-height: 1.7; margin: 0 0 22px; }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 10px; }}
  </style>
</head>
<body>
  <main class="card">
    <span class="badge">FoS BLENDER EXTENSIONS REPOSITORY &bull; v{latest_version}</span>
    <h1>Antigravity Bridge (FoS)</h1>
    <p>Official remote Blender 4.2&ndash;5.3+ extension repository for live MCP (Google Antigravity, Gemini CLI, Claude, Cursor) &amp; built-in Local AI (Strata / Qwen 4.0 / Ollama / LM Studio).</p>

    <div class="url-box">
      <code id="repoUrl">{REPO_PUBLIC_URL}</code>
      <button onclick="navigator.clipboard.writeText(document.getElementById('repoUrl').textContent); this.textContent='Copied!'; setTimeout(()=>this.textContent='Copy URL',1800)">Copy URL</button>
    </div>

    <ol>
      <li>Open <strong>Blender (4.2 &ndash; 5.3+)</strong> &rarr; <strong>Edit &gt; Preferences &gt; Get Extensions</strong>.</li>
      <li>Click <strong>Repositories</strong> (top right) &rarr; <strong>+</strong> &rarr; <strong>Add Remote Repository</strong>.</li>
      <li>Paste the URL above, enable <em>Check for Updates on Startup</em>, and click <strong>Create</strong>.</li>
      <li>Search <strong>Antigravity Bridge (FoS)</strong> and click <strong>Install</strong>!</li>
    </ol>

    <div class="actions">
      <a class="btn" href="./{latest_zip_name}">Download .zip (v{latest_version})</a>
      <a class="btn secondary" href="{GITHUB_URL}">GitHub Repository</a>
      <a class="btn warm" href="{GUMROAD_URL}">Support FoS on Gumroad</a>
    </div>
  </main>
</body>
</html>
"""
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    # Prevent GitHub Pages Jekyll processing so dotfiles/raw JSON stay untouched
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    print(f"Generated Blender Remote Repository at {out_dir} ({len(entries)} extension(s), v{latest_version})")
    return index_path


if __name__ == "__main__":
    build_repository()
