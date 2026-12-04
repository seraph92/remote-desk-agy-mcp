# Screen Share MCP App — Architecture & Design

## 1. Overview

**Screen Share** is an Antigravity MCP App plugin that renders a live view of the host's Linux X11 desktop inside Antigravity's side pane (`+` menu / `aux_pane`) and left sidebar (`global`), with optional remote mouse/keyboard control and AI chat integration.

### Design Goals
- **Native Antigravity Integration**: Uses the MCP Apps specification (`@modelcontextprotocol/ext-apps`, SEP-1865) with `com.google.antigravity/ui` entrypoints so it behaves like a first-class pane alongside *Open File* and *Terminal*.
- **Zero External Ports**: All frames and input events travel over the existing `stdio` MCP channel (`app.callServerTool()`), avoiding extra HTTP/WebSocket servers, port forwarding, or CSP relaxations.
- **Minimal Bandwidth**: Deduplicates static frames via `blake2b` hashing, encodes changed frames as WebP, and backs off polling when idle.
- **Zero Idle Traffic**: Automatically halts all polling and RPC calls when the pane is closed, minimized, or switched to another tab.

---

## 2. System Architecture

```mermaid
flowchart LR
    subgraph Host["Antigravity Host"]
        UI["Isolated iframe (app.html)<br/>@modelcontextprotocol/ext-apps"]
        LS["Language Server / MCP Host"]
    end

    subgraph Plugin["MCP Server (server.py, stdio)"]
        Tools["MCP Tools & Resources"]
        Cap["Capture Engine (mss + Pillow)"]
        Input["Input Injector (python-xlib XTEST)"]
    end

    subgraph OS["Linux X11 Session (DISPLAY=:10.0)"]
        X11["X Server / Desktop"]
    end

    UI <-->|"postMessage JSON-RPC"| LS
    LS <-->|"stdio MCP (tools/call, resources/read)"| Tools
    Tools --> Cap
    Tools --> Input
    Cap -->|"XShm / GetImage"| X11
    Input -->|"XTest fake_input"| X11
```

---

## 3. MCP Interface Design

### 3.1 Resources
| URI | MIME Type | Purpose |
| --- | --- | --- |
| `ui://screen-share/app.html` | `text/html;profile=mcp-app` | Self-contained single-file HTML UI (`prefersBorder: false`). Supports `SCREEN_SHARE_APP_HTML` env override for fast iteration. |
| `screen://screen-share/latest.jpg` | `image/jpeg` | Most recently captured frame encoded as JPEG, used for `resource_link` attachments in chat. |

### 3.2 Tools & Visibility
| Tool | Visibility | Description |
| --- | --- | --- |
| `open_screen_share` | `model`, `app` | Entrypoint tool (`aux_pane` & `global`, title `"Screen Share"`). Accepts empty `{}` arguments; returns available monitors and initial config. |
| `list_monitors` | `app` only | Returns display geometry (`id`, `label`, `left`, `top`, `width`, `height`, `isPrimary`). |
| `capture_frame` | `app` only | Captures the target monitor, checks `blake2b` hash against `last_hash`, and returns either `unchanged: true` or a WebP `data:image/webp;base64,...` payload. |
| `send_mouse` | `app` only | Injects X11 mouse `move`, `down`, `up`, `click`, `dblclick`, and `wheel` events at monitor-relative coordinates. |
| `send_key` | `app` only | Injects X11 keyboard `down`, `up`, and `press` events mapped from browser `KeyboardEvent.key`. |
| `capture_screenshot` | `model` only | Returns `ImageContent` (JPEG) so the AI assistant can directly inspect the screen when requested. |

---

## 4. Bandwidth & Latency Optimizations

1. **Frame Deduplication (`last_hash`)**:
   - `capture_frame` hashes the raw `shot.bgra` buffer using `hashlib.blake2b(..., digest_size=16)`.
   - If the hash matches `last_hash`, the server skips resizing, WebP encoding, and base64 conversion, returning `{"unchanged": true, "hash": ..., "monitor": ..., "timestamp": ...}` (~80 bytes).
   - The client skips DOM `img.src` updates on unchanged responses.
2. **Fast WebP Compression**:
   - Changed frames are resized with `Image.Resampling.BILINEAR` when wider than `max_width` and encoded with Pillow `format="WEBP", method=0` for fast compression and ~30–40% smaller payloads than JPEG.
3. **Adaptive Backoff & Post-Input Refresh**:
   - After 3 consecutive unchanged frames, the client backs off the polling interval (up to `1.75×` base interval, capped at `1800 ms`).
   - Mouse clicks, wheel events, and key presses reset the backoff and schedule a fast `75 ms` refresh so UI feedback appears immediately.
4. **In-Flight Concurrency Guard**:
   - Antigravity limits each MCP App to 4 concurrent `callServerTool` calls. The client enforces at most 1 capture request (`state.inFlight`) and at most 2 concurrent input requests (`state.inputInFlight < 2`), throttling `mousemove` (during drag) and `wheel` events to `80 ms`.

---

## 5. Idle & Tab-Switch Suspension

To guarantee zero background traffic when Screen Share is not actively viewed:
- `isViewActive()` checks `document.visibilityState === 'visible'`, `window.innerWidth > 0 && window.innerHeight > 0`, and `!state.unloaded`.
- `visibilitychange`, `ResizeObserver` on `document.documentElement`, and `pagehide` immediately call `stopLoop()`, clearing all `setTimeout` timers and transitioning the status pill to `Hidden`.
- Switching back to the Screen Share tab automatically restarts the capture loop.

---

## 6. Input Coordinate Mapping & X11 Injection

- The UI maps pointer events on `<img id="screenImg">` via `getBoundingClientRect()` into original monitor pixel coordinates `[0, origWidth - 1] × [0, origHeight - 1]`.
- On the server, `send_mouse` adds the selected monitor's `(left, top)` offset and clamps to monitor bounds before calling `Xlib.ext.xtest.fake_input` under a thread lock (`_x_lock`).
- `send_key` translates browser `KeyboardEvent.key` values (navigation keys, modifiers, symbols, F1–F12, and printable characters) to X11 KeySyms and automatically wraps `Shift_L` when a single character requires shift state.

---

## 7. Single-File Bundling & Plugin Packaging

- **Single-File HTML (`build_html.py`)**: Antigravity's default CSP (`default-src 'none'`) blocks external scripts. `build_html.py` patches the trailing `export{...}` block of `vendor/ext-apps.js` (`@modelcontextprotocol/ext-apps@2.0.4`) into `window.__McpExtApps` and inlines it inside `ui/index.html` to produce `app.html`.
- **Plugin Directory (`~/.gemini/config/plugins/screen-share/`)**:
  - `plugin.json`: Plugin metadata (`name`, `description`).
  - `mcp_config.json`: Launches `${PLUGIN_ROOT}/bin/screen-share-server`.
  - `bin/screen-share-server`: Sets fallback `DISPLAY=:10.0` if unset and `exec`s `.venv/bin/python server.py`.
