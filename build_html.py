"""Bundle ui/index.html and vendor/ext-apps.js into a single self-contained app.html."""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent


VERSION_MARKER = "__APP_VERSION__"


def project_version() -> str:
    with open(ROOT / "pyproject.toml", "rb") as fh:
        return str(tomllib.load(fh)["project"]["version"])


def render() -> str:
    """Return the bundled app.html contents without writing it."""
    html_src = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    sdk_src = (ROOT / "vendor" / "ext-apps.js").read_text(encoding="utf-8")

    # Convert the trailing ESM export block into a global object assignment so it
    # can live inside an inline <script type="module"> without a top-level export.
    export_match = re.search(r"export\s*\{([^}]+)\}\s*;?\s*$", sdk_src)
    if not export_match:
        raise RuntimeError("Could not find trailing export{...} block in vendor/ext-apps.js")

    mappings = []
    for item in export_match.group(1).split(","):
        item = item.strip()
        if not item:
            continue
        if " as " in item:
            local_name, public_name = [p.strip() for p in item.split(" as ", 1)]
        else:
            local_name = public_name = item
        mappings.append(f"{public_name}:{local_name}")

    patched_sdk = sdk_src[: export_match.start()] + f"window.__McpExtApps={{{','.join(mappings)}}};"

    inline_tag = f'<script type="module">\n{patched_sdk}\n</script>'
    marker = "<!-- EXT_APPS_SDK -->"
    if marker not in html_src:
        raise RuntimeError(f"Marker {marker!r} not found in ui/index.html")

    if VERSION_MARKER not in html_src:
        raise RuntimeError(f"Marker {VERSION_MARKER!r} not found in ui/index.html")
    html_src = html_src.replace(VERSION_MARKER, project_version())

    return html_src.replace(marker, inline_tag, 1)


def build() -> Path:
    out_path = ROOT / "app.html"
    out_path.write_text(render(), encoding="utf-8")
    return out_path


def check() -> bool:
    """Return True if the committed app.html matches a fresh build."""
    out_path = ROOT / "app.html"
    return out_path.is_file() and out_path.read_text(encoding="utf-8") == render()


if __name__ == "__main__":
    if "--check" in sys.argv[1:]:
        if not check():
            print("app.html is out of date; run: python build_html.py", file=sys.stderr)
            sys.exit(1)
        print("app.html is up to date")
    else:
        out = build()
        print(f"Built {out} ({out.stat().st_size:,} bytes)")
