# User Manual

[한국어](ko/user-manual.md)

**Screen Share** is an Antigravity MCP App plugin that lets you view your host desktop in real time and control it with your mouse and keyboard from Antigravity's side pane (`+` menu) or left sidebar.

---

## 1. Key Features

- **Live Screen Sharing**: Streams your display (single monitor or all displays) in WebP format.
- **Remote Mouse & Keyboard Control**: Supports left/middle/right clicks, double-click, drag, hover, vertical/horizontal scrolling, keyboard shortcuts, and text entry (including Korean/CJK via **Type**).
- **Traffic Optimization**: Skips image encoding and transfer (`0 B`) when the screen hasn't changed, and backs off polling when idle.
- **Zero Idle Traffic**: Automatically stops all polling when the pane is closed or switched to another tab.
- **AI Chat Integration**: `Attach` the current frame to your next chat message or `Ask AI` to inspect the screen.

---

## 2. Launching Screen Share

1. Click the **`+` menu** in Antigravity's right side pane and select **Screen Share** (or click **Screen Share** in the left **sidebar** for full-page view).
2. If it doesn't appear immediately after installation or updates, open **`...` (Additional Options) > MCP Servers** and refresh `screen-share_screen-share`.

---

## 3. Toolbar & Controls

| Control | Description |
| --- | --- |
| **Status Pill** | `Live` (green): streaming / `Paused` (gray): manually paused / `Hidden` (yellow): paused because tab is hidden / `Error` (red): capture error |
| **Metrics (`1280×720 · 42 KB · 36 ms`)** | Current resolution, payload size, and round-trip latency. Displays `idle (0 B)` when the screen is static. |
| **Pause / Resume** | Manually pause or resume live frame polling. |
| **Control: On / Off** | Toggle remote mouse & keyboard input. Set to `Off` for view-only mode. Shows `View only` when the server runs with `SCREEN_SHARE_READONLY=1`. |
| **Snap** | Force-capture a single fresh frame immediately, even while paused. |
| **Display Selector** | Choose an individual monitor or `All Displays`. |
| **FPS Selector (`0.5` – `6 fps`)** | Adjust maximum capture frame rate. |
| **Resolution / Quality Preset** | Choose between `Fast (960px)`, `Balanced (1280px)`, `Sharp (1920px)`, and `Full (Native)`. |
| **Fit / 1:1** | Toggle between fit-to-pane scaling (`Fit`) and native pixel scrolling (`1:1`). |
| **Type** | Opens a text box. Text you send is typed on the remote screen character by character, independent of keyboard layout (use this for Korean/CJK or long text). `Enter` sends, `Shift+Enter` adds a newline. |
| **Clip ⇣** | Copies the host clipboard to your local clipboard (use after copying from a host menu). Hidden when clipboard sync is disabled. |
| **Keys…** | Sends combinations the host app would otherwise intercept (`Alt+Tab`, `Alt+F4`, `Win/Cmd`, `Ctrl+Esc`, `Ctrl+Shift+Esc`, `Ctrl+Alt+Del` on Linux, `PrintScreen`), or **Release all keys** if a key seems stuck. `Ctrl+V / Cmd+V (remote clipboard)` pastes the host's own clipboard. |
| **Attach** *(side pane only)* | Attach the latest screen frame as context for your next chat message. |
| **Ask AI** *(side pane only)* | Send a message asking the AI assistant to inspect the current screen. |

---

## 4. Mouse & Keyboard Control

1. Ensure **`Control: On`** is active in the toolbar.
2. **Mouse**: Left-click, right-click, double-click, drag, and scroll wheel events on the screen image are forwarded to the host OS.
3. **Keyboard**: Click inside the screen viewport until a **blue focus border** appears; keystrokes are then forwarded to the remote desktop. Clicking back into the Antigravity chat or editor returns keyboard focus locally.

---

## 5. Clipboard

Text is synchronized between your computer (the viewer) and the host:

- **Local → host**: with the viewport focused, press your paste shortcut (`Ctrl+V`, or `Cmd+V` on a Mac; `Shift+Insert` also works). The host clipboard is set to your local clipboard text and the shortcut is replayed on the host, so the focused app pastes normally (`Ctrl+Shift+V` in terminals works too). If the shortcut isn't the host's own paste key (e.g. `Cmd+V` from a Mac to a Windows/Linux host), the text is typed instead.
- **Host → local**: press `Ctrl+C`/`Ctrl+X` (`Cmd+C`/`Cmd+X` on a Mac) in the viewport. After the host app copies, the host clipboard is written to your local clipboard. For copies made with the mouse or menus, click **Clip ⇣**.
- To paste the host's own clipboard on the host, use **Keys… > Ctrl+V (remote clipboard)**.
- Plain text only (up to 200,000 characters). On Linux the server owns the X11 clipboard after a paste, so the pasted text stays available only while the server is running (unless a clipboard manager keeps it).
- Disable with `SCREEN_SHARE_DISABLE_CLIPBOARD=1` (then pastes are typed and **Clip ⇣** is hidden).

---

## 6. Idle & Bandwidth Behavior

- **Tab Switch / Pane Closed**: Transitions to `Hidden` and stops all `capture_frame` calls (**0 requests**) until you return to the Screen Share tab.
- **Static Screen**: The server compares `blake2b` frame hashes and returns `unchanged: true` (`0 B` image data), while the client gently slows polling until activity resumes.

---

## 7. Troubleshooting

- **Not visible in `+` menu**: Check **`...` > MCP Servers** to verify `screen-share_screen-share` is running without errors.
- **Clipboard sync**: see [Clipboard](#5-clipboard). If copying from the host only shows a *Remote clipboard ready* bar, click **Copy to local clipboard** (the browser requires a click).
- **IME (Korean/Japanese/Chinese) input does nothing**: Keystrokes composed by an IME cannot be forwarded one by one. Switch your local input method to English for shortcuts, and use **Type** for non-Latin text.
- **A key or mouse button seems stuck on the host**: Choose **Keys… > Release all keys**. Held keys are also released automatically when the pane is hidden or loses focus.
- **Black screen on Linux**: Wayland sessions are not supported (only XWayland windows are visible). Log in with an X11/Xorg session; the pane shows a warning when Wayland is detected.
- **UI changes not reflected**: Run `.venv/bin/python build_html.py` to rebuild `app.html`, then close and reopen the Screen Share tab.
- **Linux `Screen capture failed`**: Verify `DISPLAY` is active on the host (e.g., `echo $DISPLAY` in a GUI terminal) and matches the fallback in `bin/screen-share-server`.
