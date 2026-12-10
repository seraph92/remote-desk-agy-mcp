# Security Guide

[한국어](ko/security.md)

This document outlines the security model of `remote-desk-agy-mcp` and operational best practices.

---

## 1. Security Architecture

### 1.1 Tool Visibility Separation
- **`visibility: ["app"]` (App UI Only)**
  - `send_input`, `capture_frame`, `list_monitors`
  - Callable only from the isolated MCP App UI (`app.html`); **hidden from the AI model (LLM)**.
  - Prevents prompt injection or autonomous agent actions from controlling the host mouse or keyboard.
- **`visibility: ["model"]` (AI Model Only)**
  - `capture_screenshot`
  - Used when the user explicitly asks the AI to inspect the screen. Because the image is sent to the LLM, avoid having passwords, tokens, or secrets visible on screen when invoking it.

### 1.2 Network & CSP Isolation
- **No External Ports**: Uses only the local `stdio` MCP pipe—no HTTP, WebSocket, or VNC ports are opened.
- **Strict CSP**: `app.html` bundles `@modelcontextprotocol/ext-apps` inline and runs under Antigravity's default `default-src 'none'` CSP with zero external script or network requests.

### 1.3 Idle Suspension
- `visibilitychange`, `ResizeObserver`, and `pagehide` immediately stop all capture polling when the tab is hidden or closed, preventing unintended background screen capture.

### 1.4 Server-Side Switches
Tool visibility is enforced by the host. As an additional layer that does not depend on the host, the server reads these environment variables at startup (set them with `scripts/install_plugin.py --readonly --no-model-capture` or in your launcher):

| Variable | Effect |
| --- | --- |
| `SCREEN_SHARE_READONLY=1` | `send_input` rejects all events; the UI shows **View only**. |
| `SCREEN_SHARE_DISABLE_MODEL_CAPTURE=1` | `capture_screenshot` is not registered, so the AI cannot request screenshots. |
| `SCREEN_SHARE_DISABLE_CLIPBOARD=1` | Clipboard sync is off: `get_clipboard` is refused and pastes are typed instead of setting the host clipboard. |

**Clipboard note**: `get_clipboard` (app-only) lets the viewer read the host clipboard, which may contain secrets copied on the host. It is allowed in read-only mode (viewing); pasting is blocked there. Use `SCREEN_SHARE_DISABLE_CLIPBOARD=1` if the host clipboard must not leave the machine.

---

## 2. Operational Best Practices

1. **View-Only Mode**: Toggle **`Control: Off`** in the toolbar when you only need to monitor the screen without risking accidental clicks or keystrokes. To enforce it on the server, set `SCREEN_SHARE_READONLY=1`.
2. **Minimize OS Permissions (macOS)**: Only grant *Screen Recording* and *Accessibility* permissions to Antigravity in trusted environments.
3. **Shared Systems**: On X11, any process running under the same user with `DISPLAY` / `XAUTHORITY` access can capture and inject events into that X session.
