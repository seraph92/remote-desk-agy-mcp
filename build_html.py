"""Bundle ui/index.html and vendor/ext-apps.js into a single self-contained app.html."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def build() -> Path:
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

    patched_sdk = (
        sdk_src[: export_match.start()]
        + f"window.__McpExtApps={{{','.join(mappings)}}};"
    )

    inline_tag = f'<script type="module">\n{patched_sdk}\n</script>'
    marker = "<!-- EXT_APPS_SDK -->"
    if marker not in html_src:
        raise RuntimeError(f"Marker {marker!r} not found in ui/index.html")

    out_html = html_src.replace(marker, inline_tag, 1)
    out_path = ROOT / "app.html"
    out_path.write_text(out_html, encoding="utf-8")
    return out_path


if __name__ == "__main__":
    out = build()
    print(f"Built {out} ({out.stat().st_size:,} bytes)")
