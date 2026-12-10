# Architecture & Design

[한국어](ko/architecture.md)

## 1. Overview

**Screen Share** (`remote-desk-agy-mcp`) is an Antigravity MCP App plugin that renders a live view of the host desktop inside Antigravity's side pane (`+` menu / `aux_pane`) and left sidebar (`global`), with optional remote mouse/keyboard control and AI chat integration.

### Design Goals
- **Native Antigravity Integration**: Uses the MCP Apps specification (`@modelcontextprotocol/ext-apps`, SEP-1865) with `com.google.antigravity/ui` entrypoints so it behaves like a first-class pane alongside *Open File* and *Terminal*.
- **Zero Extra Ports**: All frames and input events travel over the existing `stdio` MCP channel (`app.callServerTool()`), avoiding extra HTTP/WebSocket servers, port forwarding, or CSP relaxations.
- **Minimal Bandwidth**: Deduplicates static frames via `blake2b` hashing, encodes changed frames as WebP, and backs off polling when idle.
- **Zero Idle Traffic**: Automatically halts all polling and RPC calls when the pane is closed, hidden, or switched to another tab.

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
        Input["Input Injector (X11 / Win32 / Quartz)"]
    end

    subgraph OS["Host Desktop Session"]
        Desktop["Linux X11 / Windows / macOS"]
    end

    UI <-->|"postMessage JSON-RPC"| LS
    LS <-->|"stdio MCP (tools/call, resources/read)"| Tools
    Tools --> Cap
    Tools --> Input
    Cap -->|"mss Screen Grab"| Desktop
    Input -->|"OS Input API"| Desktop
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
| `send_input` | `app` only | Applies an ordered batch of input events (`mouse`, `wheel`, `key`, `text`, `paste`, `clipboard_set`, `release_all`). Pointer coordinates are normalized to `[0, 1]` of the selected monitor. Disabled when `SCREEN_SHARE_READONLY=1`. |
| `get_clipboard` | `app` only | Returns the host clipboard as plain text (host → viewer sync). Disabled when `SCREEN_SHARE_DISABLE_CLIPBOARD=1`. |
| `capture_screenshot` | `model` only | Returns `ImageContent` (JPEG) so the AI assistant can directly inspect the screen when requested. Not registered when `SCREEN_SHARE_DISABLE_MODEL_CAPTURE=1`. |

---

## 4. Bandwidth & Latency Optimizations

1. **Frame Deduplication (`last_hash`)**:
   - `capture_frame` hashes the raw `shot.bgra` buffer using `hashlib.blake2b(..., digest_size=16)`.
   - If the hash matches `last_hash`, the server skips resizing, WebP encoding, and base64 conversion, returning `{"unchanged": true, "hash": ..., "monitor": ..., "timestamp": ...}` (~80 bytes).
2. **Fast WebP Compression**:
   - Changed frames are resized with `Image.Resampling.BILINEAR` when wider than `max_width` and encoded with Pillow `format="WEBP", method=0` for fast compression and ~30–40% smaller payloads than JPEG.
3. **Adaptive Backoff & Post-Input Refresh**:
   - After 3 consecutive unchanged frames, the client backs off the polling interval (up to `1.75×` base interval, capped at `1800 ms`).
   - Mouse clicks, wheel events, and key presses reset the backoff and schedule a fast `75 ms` refresh so UI feedback appears immediately.
4. **In-Flight Concurrency Guard**:
   - Antigravity limits each MCP App to 4 concurrent `callServerTool` calls. The client keeps at most 1 capture request and 1 input request in flight.
   - Input events go through a FIFO queue and are sent as one `send_input` batch per call, so events are **never dropped and never reordered**. While a call is in flight, consecutive `move`/`drag` events are coalesced (latest position wins) and `wheel` deltas are summed. Pointer moves are throttled to `33 ms`.
   - Forced captures (Snap, Attach, preset/monitor change) wait for an in-flight capture and then take a fresh frame.

---

## 5. Idle & Tab-Switch Suspension

- `isViewActive()` checks `document.visibilityState === 'visible'`, `window.innerWidth > 0 && window.innerHeight > 0`, and `!state.unloaded`.
- `visibilitychange`, `ResizeObserver` on `document.documentElement`, and `pagehide` immediately call `stopLoop()`, clearing all timers and transitioning the status pill to `Hidden`.
- Switching back to the Screen Share tab automatically restarts the capture loop.
- Hiding the pane, losing window focus, turning control off, or switching monitors sends `release_all`, so keys held at that moment are not left stuck on the host.

---

## 6. Cross-Platform Input Injection

- **Input Backends (`send_input`)**:
  - **Linux (X11)**: `Xlib.ext.xtest.fake_input` (`python-xlib`). Characters missing from the current keymap (e.g. Hangul) are typed by temporarily mapping their Unicode keysym onto an unused keycode.
  - **Windows**: `user32.SendInput` (virtual keys with `KEYEVENTF_EXTENDEDKEY` for navigation keys, `KEYEVENTF_UNICODE` for text, `MOUSEEVENTF_WHEEL`/`HWHEEL`) plus `SetCursorPos`.
  - **macOS**: `Quartz` `CGEvent` with explicit modifier flags (`CGEventSetFlags`), `kCGEventFlagsChanged` for modifier keys, click-state tracking for double clicks, and pixel-unit scroll events.
- **Coordinates**: the UI maps pointer events on `<img id="screenImg">` via `getBoundingClientRect()` to normalized `[0, 1]` positions. The server converts them with the selected monitor's geometry from mss (`_to_abs`). This keeps input correct when the captured image size differs from the input coordinate space (macOS Retina captures at 2× pixels while `CGEvent` uses points).
- **Key state**: the server records, per key, the physical key chosen at keydown and reuses it for the keyup, so the same key is always released even if modifiers changed in between. Shortcuts (Ctrl/Alt/Cmd + character) use layout virtual keys; plain characters use Unicode events so text is layout-independent.
- **Wheel**: browser pixel deltas are converted per platform: notch accumulation on X11 (buttons 4–7), proportional `WHEEL_DELTA` on Windows, pixel scroll on macOS. Horizontal scrolling is supported.
- All events in a batch are applied in order under `_input_lock`.

---

## 7. Clipboard Sync

- `clipboard.py` reads and writes plain text on the host:
  - **Linux (X11)**: python-xlib. A background thread with its own X connection owns `CLIPBOARD` and answers `SelectionRequest` events (`TARGETS`, `UTF8_STRING`, `STRING`, `TEXT`, `text/plain;charset=utf-8`). Reads use `ConvertSelection`, including the ICCCM `INCR` protocol for large transfers.
  - **Windows**: Win32 `OpenClipboard` / `GetClipboardData` / `SetClipboardData` with `CF_UNICODETEXT` (line endings converted to and from `\r\n`).
  - **macOS**: `pbcopy` / `pbpaste` with a UTF-8 locale.
- **Viewer → host**: the UI keeps the paste shortcut from being forwarded, reads the browser `paste` event, and sends a `paste` event `{text, key}`. The server sets the host clipboard and presses `key` (its modifiers are already held) when the shortcut is the host's native paste. Otherwise, or if setting the clipboard fails, it types the text. If no `paste` event arrives within 300 ms, the shortcut is forwarded unchanged.
- **Host → viewer**: after a forwarded copy/cut shortcut, the UI waits for the input queue to drain, polls `get_clipboard` (150/350/700 ms), and writes the text with `navigator.clipboard.writeText` or a `copy`-event fallback. If the browser blocks both, it shows a banner whose button performs the copy with a fresh user gesture.

---

## 8. Single-File Bundling & Plugin Packaging

- **Single-File HTML (`build_html.py`)**: Antigravity's default CSP (`default-src 'none'`) blocks external scripts. `build_html.py` patches the trailing `export{...}` block of `vendor/ext-apps.js` (`@modelcontextprotocol/ext-apps@2.0.4`) into `window.__McpExtApps` and inlines it inside `ui/index.html` to produce `app.html`.
- **Plugin Directory (`~/.gemini/config/plugins/screen-share/`)**:
  - `plugin.json`: Plugin metadata (`name`, `description`).
  - `mcp_config.json`: Launches `${PLUGIN_ROOT}/bin/screen-share-server` (or `.venv\Scripts\python.exe` on Windows).
