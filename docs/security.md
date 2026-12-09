# Security & Public Release Guide

[한국어](ko/security.md)

This document outlines the security model of `remote-desk-agy-mcp`, operational best practices, and the pre-release checklist.

---

## 1. Security Architecture

### 1.1 Tool Visibility Separation
- **`visibility: ["app"]` (App UI Only)**
  - `send_mouse`, `send_key`, `capture_frame`, `list_monitors`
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

---

## 2. Operational Best Practices

1. **View-Only Mode**: Toggle **`Control: Off`** in the toolbar when you only need to monitor the screen without risking accidental clicks or keystrokes.
2. **Minimize OS Permissions (macOS)**: Only grant *Screen Recording* and *Accessibility* permissions to Antigravity in trusted environments.
3. **Shared Systems**: On X11, any process running under the same user with `DISPLAY` / `XAUTHORITY` access can capture and inject events into that X session.

---

## 3. Public Release Checklist

- [x] **No Secrets or Personal Paths**: Verified no API keys, tokens, internal IPs, or personal home paths (`/home/<user>/...`) remain in tracked files.
- [x] **Clean Git Commit History**: All commit authors/committers normalized to `seraph92 <seraph92@users.noreply.github.com>` with no local hostnames.
- [x] **License Added**: MIT License ([LICENSE](../LICENSE)) added to repository root.
