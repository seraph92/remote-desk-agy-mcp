"""Screen Share MCP App server for Antigravity.

Captures the local display via mss, deduplicates unchanged frames, compresses
changed frames as WebP for minimal bandwidth, and injects mouse/keyboard events
across Linux (X11 XTEST), Windows (user32 SendInput), and macOS (Quartz CGEvent).
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import mss
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent
from PIL import Image

APP_URI = "ui://screen-share/app.html"
LATEST_FRAME_URI = "screen://screen-share/latest.jpg"

PANE_META: dict[str, Any] = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Screen Share"},
            {"type": "global", "title": "Screen Share"},
        ]
    },
}

APP_ONLY_META: dict[str, Any] = {"ui": {"visibility": ["app"]}}
MODEL_ONLY_META: dict[str, Any] = {"ui": {"visibility": ["model"]}}

mcp = MCPServer("screen-share")

_input_lock = threading.Lock()
_x_disp: Any = None

_latest_jpeg_bytes: bytes | None = None
_latest_raw_bgra: bytes | None = None
_latest_raw_size: tuple[int, int] | None = None


# ---------------------------------------------------------------------------
# OS-specific input injection backends
# ---------------------------------------------------------------------------

_X11_KEY_MAP: dict[str, str] = {
    "Enter": "Return",
    "Backspace": "BackSpace",
    "Tab": "Tab",
    "Escape": "Escape",
    " ": "space",
    "ArrowUp": "Up",
    "ArrowDown": "Down",
    "ArrowLeft": "Left",
    "ArrowRight": "Right",
    "Home": "Home",
    "End": "End",
    "PageUp": "Page_Up",
    "PageDown": "Page_Down",
    "Insert": "Insert",
    "Delete": "Delete",
    "Control": "Control_L",
    "Shift": "Shift_L",
    "Alt": "Alt_L",
    "Meta": "Super_L",
    "CapsLock": "Caps_Lock",
    "ContextMenu": "Menu",
    "-": "minus",
    "=": "equal",
    "[": "bracketleft",
    "]": "bracketright",
    "\\": "backslash",
    ";": "semicolon",
    "'": "apostrophe",
    ",": "comma",
    ".": "period",
    "/": "slash",
    "`": "grave",
    "~": "asciitilde",
    "!": "exclam",
    "@": "at",
    "#": "numbersign",
    "$": "dollar",
    "%": "percent",
    "^": "asciicircum",
    "&": "ampersand",
    "*": "asterisk",
    "(": "parenleft",
    ")": "parenright",
    "_": "underscore",
    "+": "plus",
    "{": "braceleft",
    "}": "braceright",
    "|": "bar",
    ":": "colon",
    '"': "quotedbl",
    "<": "less",
    ">": "greater",
    "?": "question",
}
for _f in range(1, 13):
    _X11_KEY_MAP[f"F{_f}"] = f"F{_f}"

_WIN_VK_MAP: dict[str, int] = {
    "Backspace": 0x08,
    "Tab": 0x09,
    "Enter": 0x0D,
    "Shift": 0x10,
    "Control": 0x11,
    "Alt": 0x12,
    "CapsLock": 0x14,
    "Escape": 0x1B,
    " ": 0x20,
    "PageUp": 0x21,
    "PageDown": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "ArrowLeft": 0x25,
    "ArrowUp": 0x26,
    "ArrowRight": 0x27,
    "ArrowDown": 0x28,
    "Insert": 0x2D,
    "Delete": 0x2E,
    "Meta": 0x5B,
    "ContextMenu": 0x5D,
}
for _f in range(1, 13):
    _WIN_VK_MAP[f"F{_f}"] = 0x6F + _f

_MAC_KEYCODE_MAP: dict[str, int] = {
    "Enter": 36,
    "Tab": 48,
    " ": 49,
    "Backspace": 51,
    "Escape": 53,
    "Meta": 55,
    "Shift": 56,
    "CapsLock": 57,
    "Alt": 58,
    "Control": 59,
    "ArrowLeft": 123,
    "ArrowRight": 124,
    "ArrowDown": 125,
    "ArrowUp": 126,
    "Home": 115,
    "End": 119,
    "PageUp": 116,
    "PageDown": 121,
    "Delete": 117,
    "F1": 122,
    "F2": 120,
    "F3": 99,
    "F4": 118,
    "F5": 96,
    "F6": 97,
    "F7": 98,
    "F8": 100,
    "F9": 101,
    "F10": 109,
    "F11": 103,
    "F12": 111,
}


def _x11_display() -> Any:
    global _x_disp
    if _x_disp is None:
        from Xlib import display as xdisplay

        _x_disp = xdisplay.Display()
    return _x_disp


def _x11_mouse(action: str, abs_x: int, abs_y: int, button: str, delta_y: int) -> None:
    from Xlib import X
    from Xlib.ext import xtest

    btn = {"left": 1, "middle": 2, "right": 3}.get(button, 1)
    d = _x11_display()
    xtest.fake_input(d, X.MotionNotify, x=abs_x, y=abs_y)
    if action == "down":
        xtest.fake_input(d, X.ButtonPress, btn)
    elif action == "up":
        xtest.fake_input(d, X.ButtonRelease, btn)
    elif action == "click":
        xtest.fake_input(d, X.ButtonPress, btn)
        xtest.fake_input(d, X.ButtonRelease, btn)
    elif action == "dblclick":
        for _ in range(2):
            xtest.fake_input(d, X.ButtonPress, btn)
            xtest.fake_input(d, X.ButtonRelease, btn)
    elif action == "wheel":
        scroll_btn = 4 if delta_y < 0 else 5
        steps = max(1, min(5, abs(int(delta_y)) // 100 or 1))
        for _ in range(steps):
            xtest.fake_input(d, X.ButtonPress, scroll_btn)
            xtest.fake_input(d, X.ButtonRelease, scroll_btn)
    d.sync()


def _x11_key(key: str, action: str) -> bool:
    from Xlib import X, XK
    from Xlib.ext import xtest

    mapped = _X11_KEY_MAP.get(key)
    sym = XK.string_to_keysym(mapped) if mapped else 0
    if sym == 0 and len(key) == 1:
        sym = XK.string_to_keysym(key) or ord(key)
    if sym == 0:
        sym = XK.string_to_keysym(key)
    if sym == 0:
        return False

    d = _x11_display()
    keycode = d.keysym_to_keycode(sym)
    if keycode == 0:
        return False

    need_shift = False
    if len(key) == 1 and key not in ("Control", "Shift", "Alt", "Meta"):
        pairs = d.keysym_to_keycodes(sym)
        if pairs and all((idx & 1) == 1 for _, idx in pairs):
            need_shift = True

    shift_kc = d.keysym_to_keycode(XK.XK_Shift_L) if need_shift else 0
    if action == "down":
        if shift_kc:
            xtest.fake_input(d, X.KeyPress, shift_kc)
        xtest.fake_input(d, X.KeyPress, keycode)
    elif action == "up":
        xtest.fake_input(d, X.KeyRelease, keycode)
        if shift_kc:
            xtest.fake_input(d, X.KeyRelease, shift_kc)
    else:
        if shift_kc:
            xtest.fake_input(d, X.KeyPress, shift_kc)
        xtest.fake_input(d, X.KeyPress, keycode)
        xtest.fake_input(d, X.KeyRelease, keycode)
        if shift_kc:
            xtest.fake_input(d, X.KeyRelease, shift_kc)
    d.sync()
    return True


def _win_mouse(action: str, abs_x: int, abs_y: int, button: str, delta_y: int) -> None:
    import ctypes

    user32 = ctypes.windll.user32
    user32.SetCursorPos(abs_x, abs_y)

    flags_down = {"left": 0x0002, "right": 0x0008, "middle": 0x0020}.get(button, 0x0002)
    flags_up = {"left": 0x0004, "right": 0x0010, "middle": 0x0040}.get(button, 0x0004)

    if action == "down":
        user32.mouse_event(flags_down, 0, 0, 0, 0)
    elif action == "up":
        user32.mouse_event(flags_up, 0, 0, 0, 0)
    elif action == "click":
        user32.mouse_event(flags_down, 0, 0, 0, 0)
        user32.mouse_event(flags_up, 0, 0, 0, 0)
    elif action == "dblclick":
        for _ in range(2):
            user32.mouse_event(flags_down, 0, 0, 0, 0)
            user32.mouse_event(flags_up, 0, 0, 0, 0)
    elif action == "wheel":
        wheel_delta = 120 if delta_y < 0 else -120
        user32.mouse_event(0x0800, 0, 0, wheel_delta, 0)


def _win_key(key: str, action: str) -> bool:
    import ctypes

    user32 = ctypes.windll.user32
    vk = _WIN_VK_MAP.get(key)
    if vk is not None:
        if action in ("down", "press"):
            user32.keybd_event(vk, 0, 0, 0)
        if action in ("up", "press"):
            user32.keybd_event(vk, 0, 0x0002, 0)
        return True

    if len(key) == 1:
        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_ushort),
                ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class INPUT_I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("ii", INPUT_I)]

        def send_unicode(is_up: bool) -> None:
            flags = 0x0004 | (0x0002 if is_up else 0)
            inp = INPUT(
                type=1,
                ii=INPUT_I(ki=KEYBDINPUT(wVk=0, wScan=ord(key), dwFlags=flags, time=0, dwExtraInfo=0)),
            )
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))

        if action in ("down", "press"):
            send_unicode(False)
        if action in ("up", "press"):
            send_unicode(True)
        return True

    return False


_mac_pressed_buttons: set[str] = set()


def _mac_mouse(action: str, abs_x: int, abs_y: int, button: str, delta_y: int) -> None:
    import Quartz

    pt = (float(abs_x), float(abs_y))

    def event_spec(btn_name: str) -> tuple[int, int, int, int]:
        if btn_name == "right":
            return (
                Quartz.kCGEventRightMouseDown,
                Quartz.kCGEventRightMouseUp,
                Quartz.kCGEventRightMouseDragged,
                Quartz.kCGMouseButtonRight,
            )
        if btn_name == "middle":
            return (
                Quartz.kCGEventOtherMouseDown,
                Quartz.kCGEventOtherMouseUp,
                Quartz.kCGEventOtherMouseDragged,
                Quartz.kCGMouseButtonCenter,
            )
        return (
            Quartz.kCGEventLeftMouseDown,
            Quartz.kCGEventLeftMouseUp,
            Quartz.kCGEventLeftMouseDragged,
            Quartz.kCGMouseButtonLeft,
        )

    down_ev, up_ev, drag_ev, cg_btn = event_spec(button)

    def post(ev_type: int, btn_id: int = cg_btn) -> None:
        ev = Quartz.CGEventCreateMouseEvent(None, ev_type, pt, btn_id)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)

    if action == "drag":
        post(drag_ev)
    elif action == "move":
        if _mac_pressed_buttons:
            pressed_btn = "left" if "left" in _mac_pressed_buttons else next(iter(_mac_pressed_buttons))
            _, _, active_drag_ev, active_cg_btn = event_spec(pressed_btn)
            post(active_drag_ev, active_cg_btn)
        else:
            post(Quartz.kCGEventMouseMoved)
    elif action == "down":
        _mac_pressed_buttons.add(button)
        post(down_ev)
    elif action == "up":
        _mac_pressed_buttons.discard(button)
        post(up_ev)
    elif action == "click":
        post(down_ev)
        post(up_ev)
    elif action == "dblclick":
        for click_state in (1, 2):
            for ev_type in (down_ev, up_ev):
                ev = Quartz.CGEventCreateMouseEvent(None, ev_type, pt, cg_btn)
                Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, click_state)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
    elif action == "wheel":
        lines = 3 if delta_y < 0 else -3
        ev = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 1, lines)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def _mac_key(key: str, action: str) -> bool:
    import Quartz

    kc = _MAC_KEYCODE_MAP.get(key)
    if kc is not None:
        if action in ("down", "press"):
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateKeyboardEvent(None, kc, True))
        if action in ("up", "press"):
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateKeyboardEvent(None, kc, False))
        return True

    if len(key) == 1:
        def post_unicode(is_down: bool) -> None:
            ev = Quartz.CGEventCreateKeyboardEvent(None, 0, is_down)
            Quartz.CGEventKeyboardSetUnicodeString(ev, len(key), key)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)

        if action in ("down", "press"):
            post_unicode(True)
        if action in ("up", "press"):
            post_unicode(False)
        return True

    return False


# ---------------------------------------------------------------------------
# Screen capture helpers
# ---------------------------------------------------------------------------

def _get_monitors() -> list[dict[str, Any]]:
    """Return available monitors (1-based index for individual displays, 0 for all)."""
    with mss.MSS() as sct:
        monitors: list[dict[str, Any]] = []
        for idx, mon in enumerate(sct.monitors):
            label = "All Displays" if idx == 0 else (mon.get("output") or f"Display {idx}")
            monitors.append(
                {
                    "id": idx,
                    "label": label,
                    "left": mon["left"],
                    "top": mon["top"],
                    "width": mon["width"],
                    "height": mon["height"],
                    "isPrimary": bool(mon.get("is_primary", idx == 1)),
                }
            )
        return monitors


def _grab_frame(
    monitor: int = 1,
    max_width: int = 1280,
    quality: int = 70,
    last_hash: str = "",
    force_jpeg: bool = False,
) -> dict[str, Any]:
    """Capture a monitor; skip encoding if frame hash matches last_hash."""
    global _latest_jpeg_bytes, _latest_raw_bgra, _latest_raw_size

    quality = max(10, min(95, int(quality)))
    max_width = max(320, min(3840, int(max_width)))

    with mss.MSS() as sct:
        if monitor < 0 or monitor >= len(sct.monitors):
            monitor = 1 if len(sct.monitors) > 1 else 0
        mon = sct.monitors[monitor]
        shot = sct.grab(mon)

    frame_hash = hashlib.blake2b(shot.bgra, digest_size=16).hexdigest()
    _latest_raw_bgra = shot.bgra
    _latest_raw_size = shot.size

    if last_hash and frame_hash == last_hash and not force_jpeg:
        return {
            "unchanged": True,
            "hash": frame_hash,
            "monitor": monitor,
            "timestamp": time.time(),
        }

    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    orig_w, orig_h = img.size

    if orig_w > max_width:
        scale = max_width / orig_w
        new_h = max(1, int(orig_h * scale))
        img = img.resize((max_width, new_h), Image.Resampling.BILINEAR)

    buf = io.BytesIO()
    if force_jpeg:
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        mime = "image/jpeg"
        img_bytes = buf.getvalue()
        _latest_jpeg_bytes = img_bytes
    else:
        img.save(buf, format="WEBP", quality=quality, method=0)
        mime = "image/webp"
        img_bytes = buf.getvalue()

    return {
        "unchanged": False,
        "hash": frame_hash,
        "mime": mime,
        "bytesRaw": img_bytes,
        "width": img.width,
        "height": img.height,
        "origWidth": orig_w,
        "origHeight": orig_h,
        "monitor": monitor,
        "bytes": len(img_bytes),
        "timestamp": time.time(),
    }


# ---------------------------------------------------------------------------
# MCP Resources & Tools
# ---------------------------------------------------------------------------

@mcp.resource(
    APP_URI,
    name="Screen Share UI",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": {"prefersBorder": False}},
)
def app_html() -> str:
    """Serve the self-contained MCP App HTML document."""
    override = os.environ.get("SCREEN_SHARE_APP_HTML")
    if override and Path(override).is_file():
        return Path(override).read_text(encoding="utf-8")

    bundled = Path(__file__).resolve().parent / "app.html"
    if bundled.is_file():
        return bundled.read_text(encoding="utf-8")

    return "<html><body><p>Screen Share UI not found (app.html missing).</p></body></html>"


@mcp.resource(
    LATEST_FRAME_URI,
    name="Latest Screen Frame",
    description="Most recently captured screen frame as JPEG.",
    mime_type="image/jpeg",
)
def latest_frame_resource() -> bytes:
    """Return the latest captured frame as JPEG."""
    if _latest_raw_bgra is not None and _latest_raw_size is not None:
        img = Image.frombytes("RGB", _latest_raw_size, _latest_raw_bgra, "raw", "BGRX")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80, optimize=True)
        return buf.getvalue()
    if _latest_jpeg_bytes is not None:
        return _latest_jpeg_bytes
    res = _grab_frame(force_jpeg=True)
    return res["bytesRaw"]


@mcp.tool(
    name="open_screen_share",
    title="Screen Share",
    description="Open the live Screen Share viewer in the side pane or sidebar.",
    meta=PANE_META,
)
def open_screen_share(
    monitor: int = 1,
    fps: float = 2.0,
    quality: int = 70,
    max_width: int = 1280,
) -> CallToolResult:
    """Entrypoint tool for opening the Screen Share MCP App."""
    try:
        monitors = _get_monitors()
    except Exception as exc:
        return CallToolResult(
            content=[TextContent(type="text", text=f"Failed to query displays: {exc}")],
            structuredContent={"error": str(exc), "monitors": []},
            isError=True,
        )

    if monitor < 0 or monitor >= len(monitors):
        monitor = 1 if len(monitors) > 1 else 0

    return CallToolResult(
        content=[
            TextContent(
                type="text",
                text=f"Screen Share opened ({len(monitors) - 1 if len(monitors) > 1 else 1} display(s) available).",
            )
        ],
        structuredContent={
            "monitors": monitors,
            "config": {
                "monitor": monitor,
                "fps": max(0.5, min(10.0, float(fps))),
                "quality": max(10, min(95, int(quality))),
                "maxWidth": max(320, min(3840, int(max_width))),
            },
        },
    )


@mcp.tool(
    name="list_monitors",
    title="List Monitors",
    description="List available displays for screen sharing.",
    meta=APP_ONLY_META,
)
def list_monitors() -> CallToolResult:
    """Return available displays to the app."""
    try:
        monitors = _get_monitors()
        return CallToolResult(
            content=[TextContent(type="text", text=f"{len(monitors)} monitor entries")],
            structuredContent={"monitors": monitors},
        )
    except Exception as exc:
        return CallToolResult(
            content=[TextContent(type="text", text=f"Failed to list monitors: {exc}")],
            isError=True,
        )


@mcp.tool(
    name="capture_frame",
    title="Capture Frame",
    description="Capture a WebP frame from the selected monitor, skipping unchanged frames.",
    meta=APP_ONLY_META,
)
def capture_frame(
    monitor: int = 1,
    max_width: int = 1280,
    quality: int = 70,
    last_hash: str = "",
) -> CallToolResult:
    """Capture a screen frame; returns unchanged=True when pixels match last_hash."""
    try:
        res = _grab_frame(
            monitor=monitor,
            max_width=max_width,
            quality=quality,
            last_hash=last_hash,
        )
        if res["unchanged"]:
            return CallToolResult(
                content=[TextContent(type="text", text="unchanged")],
                structuredContent=res,
            )

        img_bytes = res.pop("bytesRaw")
        mime = res.pop("mime")
        b64 = base64.b64encode(img_bytes).decode("ascii")
        return CallToolResult(
            content=[
                TextContent(
                    type="text",
                    text=f"Captured {res['width']}x{res['height']} ({res['bytes']} bytes)",
                )
            ],
            structuredContent={
                "image": f"data:{mime};base64,{b64}",
                **res,
            },
        )
    except Exception as exc:
        return CallToolResult(
            content=[TextContent(type="text", text=f"Screen capture failed: {exc}")],
            structuredContent={"error": str(exc)},
            isError=True,
        )


@mcp.tool(
    name="send_mouse",
    title="Send Mouse Event",
    description="Inject a mouse move, click, button press/release, or wheel event.",
    meta=APP_ONLY_META,
)
def send_mouse(
    action: str,
    x: int,
    y: int,
    button: str = "left",
    delta_y: int = 0,
    monitor: int = 1,
) -> CallToolResult:
    """Inject mouse input at monitor-relative coordinates (x, y)."""
    try:
        monitors = _get_monitors()
        mon = monitors[monitor] if 0 <= monitor < len(monitors) else monitors[0]
        abs_x = max(mon["left"], min(mon["left"] + mon["width"] - 1, int(mon["left"] + x)))
        abs_y = max(mon["top"], min(mon["top"] + mon["height"] - 1, int(mon["top"] + y)))

        with _input_lock:
            if sys.platform.startswith("linux"):
                _x11_mouse(action, abs_x, abs_y, button, delta_y)
            elif sys.platform == "win32":
                _win_mouse(action, abs_x, abs_y, button, delta_y)
            elif sys.platform == "darwin":
                _mac_mouse(action, abs_x, abs_y, button, delta_y)
            else:
                raise RuntimeError(f"Unsupported platform: {sys.platform}")

        return CallToolResult(
            content=[TextContent(type="text", text=f"mouse {action} ({abs_x},{abs_y})")],
            structuredContent={"ok": True, "x": abs_x, "y": abs_y},
        )
    except Exception as exc:
        return CallToolResult(
            content=[TextContent(type="text", text=f"Mouse input failed: {exc}")],
            isError=True,
        )


@mcp.tool(
    name="send_key",
    title="Send Keyboard Event",
    description="Inject a keyboard press, down, or up event.",
    meta=APP_ONLY_META,
)
def send_key(
    key: str,
    action: str = "press",
) -> CallToolResult:
    """Inject keyboard input for a browser KeyboardEvent.key."""
    try:
        with _input_lock:
            if sys.platform.startswith("linux"):
                ok = _x11_key(key, action)
            elif sys.platform == "win32":
                ok = _win_key(key, action)
            elif sys.platform == "darwin":
                ok = _mac_key(key, action)
            else:
                raise RuntimeError(f"Unsupported platform: {sys.platform}")

        if not ok:
            return CallToolResult(
                content=[TextContent(type="text", text=f"Unmapped key: {key}")],
                structuredContent={"ok": False, "unmapped": key},
            )

        return CallToolResult(
            content=[TextContent(type="text", text=f"key {action} {key}")],
            structuredContent={"ok": True},
        )
    except Exception as exc:
        return CallToolResult(
            content=[TextContent(type="text", text=f"Keyboard input failed: {exc}")],
            isError=True,
        )


@mcp.tool(
    name="capture_screenshot",
    title="Capture Screenshot",
    description="Capture the current computer screen as an image for the assistant to inspect.",
    meta=MODEL_ONLY_META,
)
def capture_screenshot(
    monitor: int = 1,
    max_width: int = 1280,
    quality: int = 80,
) -> list[TextContent | ImageContent]:
    """Capture the screen and return an ImageContent block for the model."""
    res = _grab_frame(
        monitor=monitor,
        max_width=max_width,
        quality=quality,
        force_jpeg=True,
    )
    b64 = base64.b64encode(res["bytesRaw"]).decode("ascii")
    return [
        TextContent(
            type="text",
            text=f"Screenshot of monitor {res['monitor']} ({res['origWidth']}x{res['origHeight']}, sent at {res['width']}x{res['height']}).",
        ),
        ImageContent(type="image", data=b64, mimeType="image/jpeg"),
    ]


if __name__ == "__main__":
    mcp.run(transport="stdio")
