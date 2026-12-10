# remote-desk-agy-mcp

**English** | [한국어](README.ko.md)

**An Antigravity MCP App plugin that shares your live desktop screen in the Antigravity side pane (`+` menu) and sidebar, with remote mouse and keyboard control.**

---

## Why This Project?

Antigravity Remote is usually enough for day-to-day development, but there are times when you inevitably need to view and control a remote desktop screen (e.g., GUI configuration, browser/app testing). In many corporate or restricted networks, dedicated remote desktop protocols and ports such as RDP or VNC are blocked by firewalls.

**`remote-desk-agy-mcp`** solves this by letting you **view and control the screen directly over Antigravity Remote's existing MCP channel without opening any extra ports**, while **minimizing actual network bandwidth** via frame deduplication, WebP compression, and automatic idle suspension.

---

## Demo

![Screen Share Demo](docs/images/demo.png)

---

## Key Features

- **Native Antigravity Panel Integration**: Registers in the side pane `+` menu (`aux_pane`) and left sidebar (`global`), right alongside *Open File* and *Terminal*.
- **Cross-Platform Support**:
  - **Screen Capture**: `mss` + `Pillow` (Linux X11, Windows, macOS)
  - **Mouse & Keyboard Control**: Linux (`python-xlib` XTEST), Windows (`ctypes` `SendInput`), macOS (`Quartz` `CGEvent`)
- **Bandwidth Optimization**:
  - `blake2b` frame hashing skips unchanged frames (`0 B` payload)
  - Fast WebP encoding (`method=0`) and adaptive polling backoff when idle
  - `75 ms` post-input quick refresh for snappy interaction
- **Zero Idle Traffic**: Immediately halts all polling and RPCs when the panel is closed, hidden, or switched to another tab.
- **Text Entry & Special Keys**: `Type` sends text layout-independently (Korean/CJK supported); `Keys…` sends combinations like `Alt+Tab` that the host would intercept.
- **Clipboard Sync**: `Ctrl/Cmd+V` pastes your local clipboard on the host; `Ctrl/Cmd+C` on the host (or **Clip ⇣**) copies back to your local clipboard.
- **AI Chat Integration**: `Attach` the current frame to your next message or `Ask AI` directly from the toolbar.

---

## Quick Start

1. **Clone and set up a virtual environment**
   ```bash
   git clone https://github.com/seraph92/remote-desk-agy-mcp.git
   cd remote-desk-agy-mcp
   uv venv .venv
   uv pip install --python .venv/bin/python -e .
   ```
   *(Windows: use `.venv\Scripts\python.exe` — see the [Installation Guide](docs/installation.md) for details.)*

2. **Register the Antigravity plugin**
   ```bash
   .venv/bin/python scripts/install_plugin.py
   ```
   This writes `plugin.json`, `mcp_config.json`, and `bin/screen-share-server` under `~/.gemini/config/plugins/screen-share/`. See [docs/installation.md](docs/installation.md) for options and manual setup.

3. **Launch**
   Open **Screen Share** from the side pane **`+` menu** or the left **sidebar** in Antigravity.

---

## macOS Permissions

On macOS, TCC (Transparency, Consent, and Control) requires two permissions; otherwise the screen will appear black (wallpaper only) or mouse/keyboard input will not work:

1. **Screen & System Audio Recording** — required for `mss` screen capture
   - Enable **Antigravity** (or your terminal/Python host) under **System Settings > Privacy & Security > Screen & System Audio Recording**.
2. **Accessibility** — required for `Quartz` (`CGEvent`) mouse and keyboard injection
   - Enable **Antigravity** (or your terminal/Python host) under **System Settings > Privacy & Security > Accessibility**.

> **Notes**
> - Restart **Antigravity** (and the MCP server) completely after granting permissions.
> - When connecting to **macOS over Remote SSH**, non-interactive SSH sessions cannot trigger permission prompts. Grant both permissions in a local macOS GUI session beforehand.

---

## Documentation

- [Installation Guide (Linux / Windows / macOS)](docs/installation.md)
- [User Manual](docs/user-manual.md)
- [Architecture & Design](docs/architecture.md)
- [Security & Public Release Guide](docs/security.md)

---

## Security Summary

- **No Autonomous OS Control by AI**: `send_input` and `capture_frame` use `visibility: ["app"]` so only the human user interacting with the UI can invoke them—never the LLM. `SCREEN_SHARE_READONLY=1` additionally disables input on the server.
- **No Extra Ports / Isolated iframe**: Runs solely over `stdio` MCP; the UI ([app.html](app.html)) runs inside Antigravity's `default-src 'none'` CSP sandbox.
- **Screen Privacy**: `capture_screenshot` (`visibility: ["model"]`) lets the AI inspect your screen when requested—avoid having passwords or secrets visible on screen when using it, or set `SCREEN_SHARE_DISABLE_MODEL_CAPTURE=1` to remove the tool.

See [docs/security.md](docs/security.md) for the full security review.
