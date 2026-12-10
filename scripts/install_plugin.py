"""Register this checkout as the Antigravity "screen-share" plugin.

Writes plugin.json, mcp_config.json and (on Linux/macOS) bin/screen-share-server
under ~/.gemini/config/plugins/screen-share/, pointing at this repository and
its .venv interpreter.

    python scripts/install_plugin.py [--readonly] [--no-model-capture] [--no-clipboard] [--display DISPLAY]
                                     [--dry-run] [--force]

On Linux the launcher falls back to the X display that was current when the
installer ran (or --display) if Antigravity starts the server without DISPLAY.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PLUGIN_NAME = "screen-share"
DESCRIPTION = "Live local computer screen sharing panel in the Antigravity side pane (+) menu and sidebar."
DEFAULT_DISPLAY = ":0"
# Host names, socket paths (macOS XQuartz) and ":N.S" — nothing a shell would expand.
_DISPLAY_RE = re.compile(r"[A-Za-z0-9_.\-/]*:[0-9]+(\.[0-9]+)?")


def venv_python(repo: Path) -> Path:
    if sys.platform == "win32":
        return repo / ".venv" / "Scripts" / "python.exe"
    return repo / ".venv" / "bin" / "python"


def env_vars(args: argparse.Namespace) -> dict[str, str]:
    env = {}
    if args.readonly:
        env["SCREEN_SHARE_READONLY"] = "1"
    if args.no_model_capture:
        env["SCREEN_SHARE_DISABLE_MODEL_CAPTURE"] = "1"
    if args.no_clipboard:
        env["SCREEN_SHARE_DISABLE_CLIPBOARD"] = "1"
    return env


def default_display() -> str:
    """The X display the launcher should fall back to: the installer's own DISPLAY, else ":0"."""
    current = os.environ.get("DISPLAY", "")
    return current if _DISPLAY_RE.fullmatch(current) else DEFAULT_DISPLAY


def display_arg(value: str) -> str:
    if not _DISPLAY_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(f"invalid X display {value!r} (expected e.g. :0 or localhost:10.0)")
    return value


def launcher_script(python: Path, server: Path, env: dict[str, str], display: str = DEFAULT_DISPLAY) -> str:
    exports = "".join(f'export {k}="{v}"\n' for k, v in env.items())
    return f"""#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" == "Linux" && -z "${{DISPLAY:-}}" && -z "${{WAYLAND_DISPLAY:-}}" ]]; then
  export DISPLAY="{display}"
fi
{exports}
exec "{python}" "{server}" "$@"
"""


def plan(dest: Path, args: argparse.Namespace) -> dict[Path, str]:
    python = venv_python(REPO)
    server = REPO / "server.py"
    env = env_vars(args)
    files: dict[Path, str] = {
        dest / "plugin.json": json.dumps({"name": PLUGIN_NAME, "description": DESCRIPTION}, indent=2) + "\n",
    }
    if sys.platform == "win32":
        entry: dict[str, object] = {"command": str(python), "args": [str(server)]}
        if env:
            entry["env"] = env
    else:
        files[dest / "bin" / "screen-share-server"] = launcher_script(python, server, env, args.display)
        entry = {"command": "bash", "args": ["${PLUGIN_ROOT}/bin/screen-share-server"]}
    files[dest / "mcp_config.json"] = json.dumps({"mcpServers": {PLUGIN_NAME: entry}}, indent=2) + "\n"
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--dest",
        type=Path,
        default=Path.home() / ".gemini" / "config" / "plugins" / PLUGIN_NAME,
        help="plugin directory (default: %(default)s)",
    )
    parser.add_argument("--readonly", action="store_true", help="disable remote mouse/keyboard input")
    parser.add_argument("--no-model-capture", action="store_true", help="do not expose capture_screenshot to the AI")
    parser.add_argument("--no-clipboard", action="store_true", help="disable clipboard sync with the host")
    parser.add_argument(
        "--display",
        type=display_arg,
        default=default_display(),
        help="X display used when the server starts without DISPLAY (Linux; default: current DISPLAY, %(default)s)",
    )
    parser.add_argument("--dry-run", action="store_true", help="print the files instead of writing them")
    parser.add_argument("--force", action="store_true", help="overwrite existing files")
    args = parser.parse_args(argv)

    python = venv_python(REPO)
    if not python.exists():
        print(f"warning: {python} not found; create the virtualenv first (see docs/installation.md)", file=sys.stderr)

    files = plan(args.dest.expanduser(), args)

    if args.dry_run:
        for path, content in files.items():
            print(f"--- {path}\n{content}")
        return 0

    existing = [p for p, c in files.items() if p.exists() and p.read_text(encoding="utf-8") != c]
    if existing and not args.force:
        print("These files already exist with different content (use --force to overwrite):", file=sys.stderr)
        for p in existing:
            print(f"  {p}", file=sys.stderr)
        return 1

    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        if path.parent.name == "bin":
            path.chmod(path.stat().st_mode | 0o755)
        print(f"wrote {path}")

    print("Done. Restart the screen-share MCP server in Antigravity (... > MCP Servers).")
    return 0


if __name__ == "__main__":
    os.chdir(REPO)
    sys.exit(main())
