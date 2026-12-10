# Installation Guide

[한국어](ko/installation.md)

Step-by-step instructions to install and run the **Screen Share** (`remote-desk-agy-mcp`) MCP App plugin on Linux (X11), Windows, and macOS.

---

## 1. Prerequisites

- **OS**: Linux (X11), Windows 10/11, or macOS
- **Python**: 3.11 or newer (`python3` / `python`)
- **Package Manager**: [`uv`](https://docs.astral.sh/uv/) (recommended) or `pip`
- **Antigravity** installed

---

## 2. Clone and Install Dependencies

```bash
git clone https://github.com/seraph92/remote-desk-agy-mcp.git
cd remote-desk-agy-mcp
```

### Linux / macOS (`uv` recommended)
```bash
uv venv .venv
uv pip install --python .venv/bin/python -e .
```

### Windows (PowerShell)
```powershell
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -e .
```

> If you don't use `uv`, run `python -m venv .venv` followed by `.venv/bin/pip install -e .` (Windows: `.venv\Scripts\pip install -e .`).  
> Platform markers in `pyproject.toml` automatically install `python-xlib` on Linux and `pyobjc-framework-Quartz` on macOS. Windows uses the built-in `ctypes` module with no extra input packages.

---

## 3. Register the Antigravity Plugin

Antigravity automatically discovers plugins placed under `~/.gemini/config/plugins/<plugin-name>/` (Windows: `%USERPROFILE%\.gemini\config\plugins\<plugin-name>\`).

### Automatic setup (recommended)

```bash
.venv/bin/python scripts/install_plugin.py          # Windows: .venv\Scripts\python.exe scripts\install_plugin.py
```

This writes `plugin.json`, `mcp_config.json`, and (Linux/macOS) `bin/screen-share-server` pointing at this checkout. Options:

- `--readonly`: disable remote input on the server (`SCREEN_SHARE_READONLY=1`)
- `--no-model-capture`: hide `capture_screenshot` from the AI (`SCREEN_SHARE_DISABLE_MODEL_CAPTURE=1`)
- `--no-clipboard`: disable clipboard sync (`SCREEN_SHARE_DISABLE_CLIPBOARD=1`)
- `--display DISPLAY` (Linux): X display the server falls back to when Antigravity starts it without `DISPLAY`. Defaults to the `DISPLAY` of the shell running the installer (e.g. `:10.0` in an xrdp session), or `:0` if unset
- `--dry-run`: print the files without writing them; `--force`: overwrite existing files

The sections below describe the same files for manual setup.

### 3.1 `plugin.json` (All Platforms)
`~/.gemini/config/plugins/screen-share/plugin.json`:
```json
{
  "name": "screen-share",
  "description": "Live local computer screen sharing panel in the Antigravity side pane (+) menu and sidebar."
}
```

### 3.2 Linux / macOS

**`~/.gemini/config/plugins/screen-share/mcp_config.json`**:
```json
{
  "mcpServers": {
    "screen-share": {
      "command": "bash",
      "args": ["${PLUGIN_ROOT}/bin/screen-share-server"]
    }
  }
}
```

**`~/.gemini/config/plugins/screen-share/bin/screen-share-server`** (replace `/path/to/remote-desk-agy-mcp` with your cloned path):
```bash
#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" == "Linux" && -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  export DISPLAY=":0"
fi

exec /path/to/remote-desk-agy-mcp/.venv/bin/python /path/to/remote-desk-agy-mcp/server.py "$@"
```

Set the `DISPLAY` fallback to your X display (`echo $DISPLAY`; xrdp sessions often use `:10.0`).

Make it executable:
```bash
chmod +x ~/.gemini/config/plugins/screen-share/bin/screen-share-server
```

### 3.3 Windows

On Windows, invoke `.venv\Scripts\python.exe` directly without `bash` (replace `C:\\path\\to\\remote-desk-agy-mcp` with your cloned path):

**`%USERPROFILE%\.gemini\config\plugins\screen-share\mcp_config.json`**:
```json
{
  "mcpServers": {
    "screen-share": {
      "command": "C:\\path\\to\\remote-desk-agy-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\remote-desk-agy-mcp\\server.py"]
    }
  }
}
```

---

## 4. macOS Permissions (Required)

On macOS, grant both permissions to **Antigravity** (or the terminal/Python binary running the server), then restart Antigravity:

1. **System Settings > Privacy & Security > Screen & System Audio Recording**
2. **System Settings > Privacy & Security > Accessibility**

---

## 5. Verify and Launch

1. In Antigravity, open **`...` (Additional Options) > MCP Servers** and refresh/restart `screen-share_screen-share`.
2. Open **Screen Share** from the side pane **`+` menu** or the left **sidebar**.
