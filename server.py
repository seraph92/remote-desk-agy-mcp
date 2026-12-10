"""Screen Share MCP App server for Antigravity.

Captures the local display via mss, deduplicates unchanged frames, compresses
changed frames as WebP for minimal bandwidth, and injects mouse/keyboard events
across Linux (X11 XTEST), Windows (user32 SendInput), and macOS (Quartz CGEvent).
"""

from __future__ import annotations

import base64
import contextlib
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

import clipboard

ROOT = Path(__file__).resolve().parent

APP_URI = "ui://screen-share/app.html"
LATEST_FRAME_URI = "screen://screen-share/latest.jpg"

MAX_EVENTS_PER_CALL = 256
MAX_TEXT_LENGTH = 4000
MAX_PASTE_TYPED = 20000  # longest paste typed character-by-character as a fallback
LATEST_FRAME_MAX_WIDTH = 1920
MONITOR_CACHE_TTL = 3.0
SCT_MAX_AGE = 10.0


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


# Defense in depth on top of host-enforced tool visibility.
READ_ONLY = _env_flag("SCREEN_SHARE_READONLY")
DISABLE_MODEL_CAPTURE = _env_flag("SCREEN_SHARE_DISABLE_MODEL_CAPTURE")
DISABLE_CLIPBOARD = _env_flag("SCREEN_SHARE_DISABLE_CLIPBOARD")
HOST_PLATFORM = "linux" if sys.platform.startswith("linux") else sys.platform


def _read_version() -> str:
    try:
        import tomllib

        with open(ROOT / "pyproject.toml", "rb") as fh:
            return str(tomllib.load(fh)["project"]["version"])
    except Exception:
        pass
    try:
        from importlib.metadata import version

        return version("remote-desk-agy-mcp")
    except Exception:
        return "0.0.0"


__version__ = _read_version()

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

# Raw BGRA bytes and size of the most recent capture, stored as one tuple so
# readers never observe bytes from one frame paired with the size of another.
_latest_frame: tuple[bytes, tuple[int, int]] | None = None


# ---------------------------------------------------------------------------
# Key tables
# ---------------------------------------------------------------------------

MODIFIER_KEYS = frozenset({"Shift", "Control", "Alt", "Meta", "AltGraph"})
SHORTCUT_MODIFIERS = frozenset({"Control", "Alt", "Meta"})

# Shifted US-layout characters -> unshifted key that produces them. Used to
# find the physical key for shortcuts such as Ctrl+Shift+1 (reported as "!").
_US_SHIFTED_TO_BASE: dict[str, str] = dict(zip('~!@#$%^&*()_+{}|:"<>?', "`1234567890-=[]\\;',./", strict=True))


def _us_base_char(ch: str) -> str:
    if len(ch) == 1 and "A" <= ch <= "Z":
        return ch.lower()
    return _US_SHIFTED_TO_BASE.get(ch, ch)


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
    "AltGraph": "ISO_Level3_Shift",
    "Meta": "Super_L",
    "CapsLock": "Caps_Lock",
    "NumLock": "Num_Lock",
    "ScrollLock": "Scroll_Lock",
    "PrintScreen": "Print",
    "Pause": "Pause",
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

# Windows virtual-key codes; the bool marks keys that need KEYEVENTF_EXTENDEDKEY
# (otherwise arrows/Home/End/etc. are interpreted as numpad keys).
_WIN_VK_MAP: dict[str, tuple[int, bool]] = {
    "Backspace": (0x08, False),
    "Tab": (0x09, False),
    "Enter": (0x0D, False),
    "Shift": (0x10, False),
    "Control": (0x11, False),
    "Alt": (0x12, False),
    "AltGraph": (0xA5, True),
    "Pause": (0x13, False),
    "CapsLock": (0x14, False),
    "Escape": (0x1B, False),
    " ": (0x20, False),
    "PageUp": (0x21, True),
    "PageDown": (0x22, True),
    "End": (0x23, True),
    "Home": (0x24, True),
    "ArrowLeft": (0x25, True),
    "ArrowUp": (0x26, True),
    "ArrowRight": (0x27, True),
    "ArrowDown": (0x28, True),
    "PrintScreen": (0x2C, True),
    "Insert": (0x2D, True),
    "Delete": (0x2E, True),
    "Meta": (0x5B, True),
    "ContextMenu": (0x5D, True),
    "NumLock": (0x90, True),
    "ScrollLock": (0x91, False),
}
for _f in range(1, 13):
    _WIN_VK_MAP[f"F{_f}"] = (0x6F + _f, False)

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
    "Insert": 114,  # Help key on Apple keyboards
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
_MAC_MODIFIER_KEYCODES = frozenset({54, 55, 56, 57, 58, 59, 60, 61, 62})

# ANSI (US) virtual keycodes for printable keys, used for shortcuts.
_MAC_CHAR_KEYCODES: dict[str, int] = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
    "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
    "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
    "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
    "`": 50,
}  # fmt: skip


# ---------------------------------------------------------------------------
# OS-specific input backends
# ---------------------------------------------------------------------------
#
# Each backend exposes:
#   mouse(action, x, y, button, mods)   action in move/drag/down/up/click/dblclick
#   wheel(x, y, dx, dy, mods)           browser-style pixel deltas (+y = down)
#   resolve_key(key, mods) -> spec|None physical key chosen at keydown time
#   key_event(spec, is_down, mods)
#   type_char(ch)                       layout-independent text entry
#
# The spec returned at keydown is reused for the matching keyup so the same
# physical key is always released, even if modifiers changed in between.


class _WheelAccumulator:
    """Convert browser pixel deltas into discrete wheel notches.

    A mouse-wheel notch arrives as ~100 px and maps to one click; small
    trackpad deltas accumulate until they add up to a notch instead of each
    producing a full click (which made trackpad scrolling far too fast).
    """

    PER_STEP = 100.0
    MAX_STEPS = 10
    IDLE_RESET = 0.6

    def __init__(self) -> None:
        self._acc = [0.0, 0.0]
        self._dir = [0, 0]
        self._last = 0.0

    def add(self, dx: float, dy: float) -> tuple[int, int]:
        now = time.monotonic()
        idle = now - self._last > self.IDLE_RESET
        self._last = now
        steps = []
        for i, delta in enumerate((dx, dy)):
            acc = self._acc[i]
            sign = (delta > 0) - (delta < 0)
            fresh = idle or (sign != 0 and sign != self._dir[i])
            if sign:
                self._dir[i] = sign
            if fresh:
                acc = 0.0  # new gesture or direction change
            acc += delta
            n = int(acc / self.PER_STEP)
            if fresh and n == 0 and delta:
                # The first event of a gesture always scrolls, so a single
                # small wheel notch (e.g. 53 px on Linux Chrome) is not lost.
                n = 1 if delta > 0 else -1
            acc -= n * self.PER_STEP
            self._acc[i] = acc
            steps.append(max(-self.MAX_STEPS, min(self.MAX_STEPS, n)))
        return steps[0], steps[1]


class _X11Backend:
    def __init__(self) -> None:
        from Xlib import XK, X
        from Xlib import display as xdisplay
        from Xlib.ext import xtest

        self.X = X
        self.XK = XK
        self.xtest = xtest
        self.d = xdisplay.Display()
        self._spare_keycode: int | None = None
        self._wheel = _WheelAccumulator()

    # -- mouse -------------------------------------------------------------
    def mouse(self, action: str, x: int, y: int, button: str, mods: frozenset[str]) -> None:
        X, fake, d = self.X, self.xtest.fake_input, self.d
        btn = {"left": 1, "middle": 2, "right": 3}.get(button, 1)
        fake(d, X.MotionNotify, x=x, y=y)
        if action == "down":
            fake(d, X.ButtonPress, btn)
        elif action == "up":
            fake(d, X.ButtonRelease, btn)
        elif action in ("click", "dblclick"):
            for _ in range(2 if action == "dblclick" else 1):
                fake(d, X.ButtonPress, btn)
                fake(d, X.ButtonRelease, btn)
        d.sync()

    def wheel(self, x: int, y: int, dx: float, dy: float, mods: frozenset[str]) -> None:
        X, fake, d = self.X, self.xtest.fake_input, self.d
        fake(d, X.MotionNotify, x=x, y=y)
        steps_x, steps_y = self._wheel.add(dx, dy)
        for steps, neg_btn, pos_btn in ((steps_y, 4, 5), (steps_x, 6, 7)):
            btn = pos_btn if steps > 0 else neg_btn
            for _ in range(abs(steps)):
                fake(d, X.ButtonPress, btn)
                fake(d, X.ButtonRelease, btn)
        d.sync()

    # -- keyboard ----------------------------------------------------------
    def _keysym(self, key: str) -> int:
        XK = self.XK
        mapped = _X11_KEY_MAP.get(key)
        if mapped:
            return XK.string_to_keysym(mapped)
        if len(key) == 1:
            sym = XK.string_to_keysym(key)
            if sym:
                return sym
            cp = ord(key)
            # Latin-1 keysyms equal their code point; everything else uses the
            # X11 Unicode keysym range.
            return cp if (0x20 <= cp <= 0x7E or 0xA0 <= cp <= 0xFF) else 0x01000000 | cp
        return XK.string_to_keysym(key)

    def resolve_key(self, key: str, mods: frozenset[str]) -> tuple | None:
        sym = self._keysym(key)
        if not sym:
            return None
        keycode = self.d.keysym_to_keycode(sym)
        if not keycode:
            # Not on the current layout (e.g. Hangul): type via a remapped key.
            return ("remap", sym) if len(key) == 1 else None
        need_shift = False
        if len(key) == 1 and "Shift" not in mods:
            pairs = self.d.keysym_to_keycodes(sym)
            if pairs and all((idx & 1) == 1 for _, idx in pairs):
                need_shift = True
        return ("kc", keycode, need_shift)

    def key_event(self, spec: tuple, is_down: bool, mods: frozenset[str]) -> None:
        X, fake, d = self.X, self.xtest.fake_input, self.d
        if spec[0] == "remap":
            # Remapped keys are typed atomically on keydown.
            if is_down:
                self._type_remapped(spec[1])
            return
        _, keycode, need_shift = spec
        shift_kc = d.keysym_to_keycode(self.XK.XK_Shift_L) if need_shift else 0
        if is_down:
            if shift_kc:
                fake(d, X.KeyPress, shift_kc)
            fake(d, X.KeyPress, keycode)
        else:
            fake(d, X.KeyRelease, keycode)
            if shift_kc:
                fake(d, X.KeyRelease, shift_kc)
        d.sync()

    def _find_spare_keycode(self) -> int:
        if self._spare_keycode is not None:
            return self._spare_keycode
        info = self.d.display.info
        first, last = info.min_keycode, info.max_keycode
        mapping = self.d.get_keyboard_mapping(first, last - first + 1)
        for offset in range(len(mapping) - 1, -1, -1):
            if not any(mapping[offset]):
                self._spare_keycode = first + offset
                return self._spare_keycode
        raise RuntimeError("No unused X11 keycode available for Unicode input")

    def _type_remapped(self, sym: int) -> None:
        X, fake, d = self.X, self.xtest.fake_input, self.d
        kc = self._find_spare_keycode()
        d.change_keyboard_mapping(kc, [(sym, sym)])
        d.sync()
        # Give clients time to process MappingNotify before the key event.
        time.sleep(0.02)
        fake(d, X.KeyPress, kc)
        fake(d, X.KeyRelease, kc)
        d.sync()
        time.sleep(0.02)
        d.change_keyboard_mapping(kc, [(0, 0)])
        d.sync()

    def type_char(self, ch: str) -> None:
        spec = self.resolve_key(ch, frozenset())
        if spec is None:
            raise RuntimeError(f"Cannot type character {ch!r}")
        self.key_event(spec, True, frozenset())
        self.key_event(spec, False, frozenset())


class _WinBackend:
    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1
    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    MOUSEEVENTF_WHEEL = 0x0800
    MOUSEEVENTF_HWHEEL = 0x01000
    _BUTTON_FLAGS = {
        "left": (0x0002, 0x0004),
        "right": (0x0008, 0x0010),
        "middle": (0x0020, 0x0040),
    }

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)

        ulong_ptr = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ulong_ptr),
            ]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ulong_ptr),
            ]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [
                ("uMsg", wintypes.DWORD),
                ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD),
            ]

        # The union must contain all members so sizeof(INPUT) matches what
        # SendInput expects (40 bytes on x64); otherwise SendInput fails.
        class _INPUTUNION(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

        self.MOUSEINPUT = MOUSEINPUT
        self.KEYBDINPUT = KEYBDINPUT
        self.INPUT = INPUT
        self.user32.VkKeyScanW.restype = ctypes.c_short
        self.user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
        self.user32.MapVirtualKeyW.restype = wintypes.UINT
        self.user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]

    def _send(self, *inputs: Any) -> None:
        if not inputs:
            return
        arr = (self.INPUT * len(inputs))(*inputs)
        sent = self.user32.SendInput(len(inputs), arr, self.ctypes.sizeof(self.INPUT))
        if sent != len(inputs):
            err = self.ctypes.get_last_error()
            raise RuntimeError(f"SendInput failed (sent {sent}/{len(inputs)}, error {err})")

    def _mouse_input(self, flags: int, data: int = 0) -> Any:
        return self.INPUT(
            type=self.INPUT_MOUSE,
            mi=self.MOUSEINPUT(dx=0, dy=0, mouseData=data & 0xFFFFFFFF, dwFlags=flags, time=0, dwExtraInfo=0),
        )

    def _key_input(self, vk: int, scan: int, flags: int) -> Any:
        return self.INPUT(
            type=self.INPUT_KEYBOARD,
            ki=self.KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0),
        )

    def mouse(self, action: str, x: int, y: int, button: str, mods: frozenset[str]) -> None:
        self.user32.SetCursorPos(x, y)
        down, up = self._BUTTON_FLAGS.get(button, self._BUTTON_FLAGS["left"])
        if action == "down":
            self._send(self._mouse_input(down))
        elif action == "up":
            self._send(self._mouse_input(up))
        elif action in ("click", "dblclick"):
            seq = [self._mouse_input(down), self._mouse_input(up)]
            self._send(*(seq * (2 if action == "dblclick" else 1)))

    def wheel(self, x: int, y: int, dx: float, dy: float, mods: frozenset[str]) -> None:
        self.user32.SetCursorPos(x, y)

        def amount(delta: float) -> int:
            # ~100 px of browser delta == one 120-unit notch.
            if not delta:
                return 0
            val = int(round(delta * 1.2))
            if val == 0:
                val = 1 if delta > 0 else -1
            return max(-1200, min(1200, val))

        events = []
        if dy:
            events.append(self._mouse_input(self.MOUSEEVENTF_WHEEL, -amount(dy)))
        if dx:
            events.append(self._mouse_input(self.MOUSEEVENTF_HWHEEL, amount(dx)))
        self._send(*events)

    def resolve_key(self, key: str, mods: frozenset[str]) -> tuple | None:
        entry = _WIN_VK_MAP.get(key)
        if entry is not None:
            return ("vk", entry[0], entry[1])
        if len(key) == 1:
            if mods & SHORTCUT_MODIFIERS:
                res = self.user32.VkKeyScanW(_us_base_char(key))
                if res != -1 and (res & 0xFF) != 0xFF:
                    return ("vk", res & 0xFF, False)
            return ("uni", key)
        return None

    def key_event(self, spec: tuple, is_down: bool, mods: frozenset[str]) -> None:
        up_flag = 0 if is_down else self.KEYEVENTF_KEYUP
        if spec[0] == "vk":
            _, vk, extended = spec
            scan = self.user32.MapVirtualKeyW(vk, 0)
            flags = up_flag | (self.KEYEVENTF_EXTENDEDKEY if extended else 0)
            self._send(self._key_input(vk, scan, flags))
            return
        # Unicode: characters outside the BMP are sent as surrogate pairs.
        units = spec[1].encode("utf-16-le")
        codes = [int.from_bytes(units[i : i + 2], "little") for i in range(0, len(units), 2)]
        self._send(*(self._key_input(0, c, self.KEYEVENTF_UNICODE | up_flag) for c in codes))

    def type_char(self, ch: str) -> None:
        spec = self.resolve_key(ch, frozenset())
        if spec is None:
            raise RuntimeError(f"Cannot type character {ch!r}")
        self.key_event(spec, True, frozenset())
        self.key_event(spec, False, frozenset())


class _MacBackend:
    DOUBLE_CLICK_SECONDS = 0.5
    DOUBLE_CLICK_DISTANCE = 4

    def __init__(self) -> None:
        import Quartz

        self.Q = Quartz
        # (time, x, y, button, click_count) of the last mouse-down, so separate
        # down/up pairs are reported to macOS as double/triple clicks.
        self._last_down: tuple[float, int, int, str, int] | None = None
        self._click_count = 1
        self._mod_flags = {
            "Shift": Quartz.kCGEventFlagMaskShift,
            "Control": Quartz.kCGEventFlagMaskControl,
            "Alt": Quartz.kCGEventFlagMaskAlternate,
            "Meta": Quartz.kCGEventFlagMaskCommand,
        }

    def _flags(self, mods: frozenset[str]) -> int:
        flags = 0
        for m in mods:
            flags |= self._mod_flags.get(m, 0)
        return flags

    def _post(self, ev: Any, mods: frozenset[str]) -> None:
        self.Q.CGEventSetFlags(ev, self._flags(mods))
        self.Q.CGEventPost(self.Q.kCGHIDEventTap, ev)

    def _button_spec(self, button: str) -> tuple[int, int, int, int]:
        Q = self.Q
        if button == "right":
            return (
                Q.kCGEventRightMouseDown,
                Q.kCGEventRightMouseUp,
                Q.kCGEventRightMouseDragged,
                Q.kCGMouseButtonRight,
            )
        if button == "middle":
            return (
                Q.kCGEventOtherMouseDown,
                Q.kCGEventOtherMouseUp,
                Q.kCGEventOtherMouseDragged,
                Q.kCGMouseButtonCenter,
            )
        return (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, Q.kCGEventLeftMouseDragged, Q.kCGMouseButtonLeft)

    def mouse(self, action: str, x: int, y: int, button: str, mods: frozenset[str]) -> None:
        Q = self.Q
        pt = (float(x), float(y))
        down_ev, up_ev, drag_ev, cg_btn = self._button_spec(button)

        def post(ev_type: int, btn: int = cg_btn, click_state: int = 1) -> None:
            ev = Q.CGEventCreateMouseEvent(None, ev_type, pt, btn)
            if ev_type in (down_ev, up_ev):
                Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, click_state)
            self._post(ev, mods)

        if action in ("move", "drag"):
            held = _held_buttons
            if held:
                active = "left" if "left" in held else next(iter(held))
                _, _, active_drag, active_btn = self._button_spec(active)
                post(active_drag, active_btn)
            else:
                post(Q.kCGEventMouseMoved)
        elif action == "down":
            now = time.monotonic()
            last = self._last_down
            if (
                last
                and last[3] == button
                and now - last[0] <= self.DOUBLE_CLICK_SECONDS
                and abs(last[1] - x) <= self.DOUBLE_CLICK_DISTANCE
                and abs(last[2] - y) <= self.DOUBLE_CLICK_DISTANCE
            ):
                self._click_count = min(3, last[4] + 1)
            else:
                self._click_count = 1
            self._last_down = (now, x, y, button, self._click_count)
            post(down_ev, click_state=self._click_count)
        elif action == "up":
            post(up_ev, click_state=self._click_count)
        elif action == "click":
            post(down_ev)
            post(up_ev)
        elif action == "dblclick":
            for state in (1, 2):
                post(down_ev, click_state=state)
                post(up_ev, click_state=state)

    def wheel(self, x: int, y: int, dx: float, dy: float, mods: frozenset[str]) -> None:
        Q = self.Q
        # Scroll events go to the window under the cursor, so move there first.
        self._post(Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, (float(x), float(y)), 0), mods)
        ev = Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 2, -int(round(dy)), -int(round(dx)))
        self._post(ev, mods)

    def resolve_key(self, key: str, mods: frozenset[str]) -> tuple | None:
        kc = _MAC_KEYCODE_MAP.get(key)
        if kc is not None:
            return ("kc", kc)
        if len(key) == 1:
            if mods & SHORTCUT_MODIFIERS:
                kc = _MAC_CHAR_KEYCODES.get(_us_base_char(key))
                if kc is not None:
                    return ("kc", kc)
            return ("uni", key)
        return None

    def key_event(self, spec: tuple, is_down: bool, mods: frozenset[str]) -> None:
        Q = self.Q
        if spec[0] == "kc":
            ev = Q.CGEventCreateKeyboardEvent(None, spec[1], is_down)
            if spec[1] in _MAC_MODIFIER_KEYCODES:
                Q.CGEventSetType(ev, Q.kCGEventFlagsChanged)
        else:
            ev = Q.CGEventCreateKeyboardEvent(None, 0, is_down)
            Q.CGEventKeyboardSetUnicodeString(ev, len(spec[1].encode("utf-16-le")) // 2, spec[1])
        self._post(ev, mods)

    def type_char(self, ch: str) -> None:
        spec = self.resolve_key(ch, frozenset())
        if spec is None:
            raise RuntimeError(f"Cannot type character {ch!r}")
        self.key_event(spec, True, frozenset())
        self.key_event(spec, False, frozenset())


_backend_instance: Any = None


def _backend() -> Any:
    global _backend_instance
    if _backend_instance is None:
        if sys.platform.startswith("linux"):
            _backend_instance = _X11Backend()
        elif sys.platform == "win32":
            _backend_instance = _WinBackend()
        elif sys.platform == "darwin":
            _backend_instance = _MacBackend()
        else:
            raise RuntimeError(f"Unsupported platform: {sys.platform}")
    return _backend_instance


# ---------------------------------------------------------------------------
# Input state machine (backend-independent)
# ---------------------------------------------------------------------------

_input_lock = threading.RLock()
# key -> backend spec used at keydown, so keyup releases the same physical key.
_held_keys: dict[str, Any] = {}
_held_buttons: set[str] = set()
_last_pointer: tuple[int, int] | None = None


def _held_modifiers() -> frozenset[str]:
    return frozenset(k for k in _held_keys if k in MODIFIER_KEYS)


def _key(key: str, action: str) -> bool:
    """Apply a key action; returns False if the key cannot be mapped."""
    b = _backend()
    if action == "down":
        spec = _held_keys.get(key)  # auto-repeat reuses the original key
        if spec is None:
            spec = b.resolve_key(key, _held_modifiers())
            if spec is None:
                return False
            _held_keys[key] = spec
        # A modifier's own keydown carries its flag (macOS semantics).
        b.key_event(spec, True, _held_modifiers())
        return True
    if action == "up":
        spec = _held_keys.pop(key, None)
        if spec is None:
            spec = b.resolve_key(key, _held_modifiers())
            if spec is None:
                return False
        b.key_event(spec, False, _held_modifiers())
        return True
    # press
    mods = _held_modifiers()
    spec = b.resolve_key(key, mods)
    if spec is None:
        return False
    b.key_event(spec, True, mods)
    b.key_event(spec, False, mods)
    return True


def _mouse(action: str, x: int, y: int, button: str) -> None:
    global _last_pointer
    b = _backend()
    if action == "down":
        _held_buttons.add(button)
    elif action == "up":
        _held_buttons.discard(button)
    b.mouse(action, x, y, button, _held_modifiers())
    _last_pointer = (x, y)


def _type_text(text: str) -> None:
    """Type text literally.

    Modifiers still held on the host (e.g. Ctrl from the Ctrl+V that triggered
    a paste) are released while typing so characters are not interpreted as
    shortcuts, then pressed again to keep host state in sync with the client.
    """
    b = _backend()
    held = {k: spec for k, spec in _held_keys.items() if k in MODIFIER_KEYS}
    for spec in held.values():
        b.key_event(spec, False, frozenset())
    try:
        for ch in text.replace("\r\n", "\n"):
            if ch in ("\n", "\r"):
                b.key_event(b.resolve_key("Enter", frozenset()), True, frozenset())
                b.key_event(b.resolve_key("Enter", frozenset()), False, frozenset())
            elif ch == "\t":
                b.key_event(b.resolve_key("Tab", frozenset()), True, frozenset())
                b.key_event(b.resolve_key("Tab", frozenset()), False, frozenset())
            else:
                b.type_char(ch)
    finally:
        restored: set[str] = set()
        for key, spec in held.items():
            restored.add(key)
            b.key_event(spec, True, frozenset(restored))


def _paste(text: str, key: Any = None) -> str:
    """Paste viewer text on the host.

    The host clipboard is set to the text first. If the viewer pressed the
    host's native paste shortcut, that key is then pressed (its modifiers are
    already held) so the focused app pastes natively; otherwise, or if the
    clipboard is unavailable, the text is typed. Returns the mode used.
    """
    synced = False
    if not DISABLE_CLIPBOARD:
        try:
            clipboard.set_text(text)
            synced = True
        except Exception as exc:
            print(f"screen-share: clipboard sync failed, typing instead: {exc}", file=sys.stderr)
    if synced and key:
        _key(str(key), "press")
        return "clipboard"
    if len(text) > MAX_PASTE_TYPED:
        raise ValueError(f"Text too long to type ({len(text)} > {MAX_PASTE_TYPED} characters)")
    _type_text(text)
    return "typed"


def _release_all() -> list[str]:
    """Release every key and button we believe is held (stuck-key recovery)."""
    released: list[str] = []
    for key in list(_held_keys):
        try:
            _key(key, "up")
            released.append(key)
        except Exception:
            _held_keys.pop(key, None)
    for button in list(_held_buttons):
        try:
            x, y = _last_pointer or (0, 0)
            _mouse("up", x, y, button)
            released.append(f"mouse:{button}")
        except Exception:
            _held_buttons.discard(button)
    return released


# ---------------------------------------------------------------------------
# Screen capture helpers
# ---------------------------------------------------------------------------

_tls = threading.local()


def _sct() -> Any:
    """Thread-local mss instance, refreshed periodically to pick up display changes."""
    sct = getattr(_tls, "sct", None)
    if sct is not None and time.monotonic() - _tls.created > SCT_MAX_AGE:
        _drop_sct()
        sct = None
    if sct is None:
        sct = None
        if sys.platform.startswith("linux"):
            # Draw the pointer into X11 frames (needs XFixes); fall back silently.
            try:
                sct = mss.MSS(with_cursor=True)
            except Exception:
                sct = None
        if sct is None:
            sct = mss.MSS()
        _tls.sct = sct
        _tls.created = time.monotonic()
    return sct


def _drop_sct() -> None:
    sct = getattr(_tls, "sct", None)
    _tls.sct = None
    if sct is not None:
        with contextlib.suppress(Exception):
            sct.close()


def _platform_warning() -> str | None:
    if not sys.platform.startswith("linux"):
        return None
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    has_x = bool(os.environ.get("DISPLAY"))
    if session == "wayland" or (os.environ.get("WAYLAND_DISPLAY") and not has_x):
        return (
            "Wayland session detected: capture and input only reach XWayland windows "
            "(the screen may appear black). Log in with an X11/Xorg session for full support."
        )
    if not has_x:
        return "DISPLAY is not set: start the server from a graphical X11 session or export DISPLAY."
    return None


def _with_hint(exc: Exception) -> str:
    warning = _platform_warning()
    return f"{exc} ({warning})" if warning else str(exc)


def _query_monitors() -> list[dict[str, Any]]:
    with mss.MSS() as sct:
        monitors: list[dict[str, Any]] = []
        for idx, mon in enumerate(sct.monitors):
            label = "All Displays" if idx == 0 else (mon.get("output") or mon.get("name") or f"Display {idx}")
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


_monitor_cache: tuple[float, list[dict[str, Any]]] | None = None
_monitor_cache_lock = threading.Lock()


def _get_monitors(fresh: bool = False) -> list[dict[str, Any]]:
    """Return available monitors (1-based index for individual displays, 0 for all)."""
    global _monitor_cache
    with _monitor_cache_lock:
        now = time.monotonic()
        if not fresh and _monitor_cache and now - _monitor_cache[0] < MONITOR_CACHE_TTL:
            return _monitor_cache[1]
        monitors = _query_monitors()
        _monitor_cache = (now, monitors)
        return monitors


def _resolve_monitor(monitors: list[dict[str, Any]], monitor: int) -> dict[str, Any]:
    if 0 <= monitor < len(monitors):
        return monitors[monitor]
    return monitors[1] if len(monitors) > 1 else monitors[0]


def _to_abs(mon: dict[str, Any], nx: float, ny: float) -> tuple[int, int]:
    """Map normalized [0, 1] image coordinates to absolute desktop coordinates.

    Using normalized coordinates keeps input correct when the captured image
    resolution differs from the input coordinate space (e.g. macOS Retina,
    where mss returns 2x pixels but CGEvent uses points).
    """
    nx = max(0.0, min(1.0, float(nx)))
    ny = max(0.0, min(1.0, float(ny)))
    x = mon["left"] + min(mon["width"] - 1, int(nx * mon["width"]))
    y = mon["top"] + min(mon["height"] - 1, int(ny * mon["height"]))
    return x, y


def _grab_raw(monitor: int) -> tuple[Any, int]:
    for attempt in range(2):
        try:
            sct = _sct()
            monitors = sct.monitors
            if monitor < 0 or monitor >= len(monitors):
                monitor = 1 if len(monitors) > 1 else 0
            return sct.grab(monitors[monitor]), monitor
        except Exception:
            _drop_sct()
            if attempt:
                raise
    raise AssertionError("unreachable")


def _grab_frame(
    monitor: int = 1,
    max_width: int = 1280,
    quality: int = 70,
    last_hash: str = "",
    force_jpeg: bool = False,
) -> dict[str, Any]:
    """Capture a monitor; skip encoding if frame hash matches last_hash."""
    global _latest_frame

    quality = max(10, min(95, int(quality)))
    max_width = max(320, min(3840, int(max_width)))

    shot, monitor = _grab_raw(monitor)
    raw = bytes(shot.bgra)
    frame_hash = hashlib.blake2b(raw, digest_size=16).hexdigest()
    _latest_frame = (raw, tuple(shot.size))

    if last_hash and frame_hash == last_hash and not force_jpeg:
        return {
            "unchanged": True,
            "hash": frame_hash,
            "monitor": monitor,
            "timestamp": time.time(),
        }

    img = Image.frombytes("RGB", shot.size, raw, "raw", "BGRX")
    orig_w, orig_h = img.size
    img = _downscale(img, max_width)

    buf = io.BytesIO()
    if force_jpeg:
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        mime = "image/jpeg"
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


def _downscale(img: Image.Image, max_width: int) -> Image.Image:
    if img.width <= max_width:
        return img
    new_h = max(1, int(img.height * max_width / img.width))
    return img.resize((max_width, new_h), Image.Resampling.BILINEAR)


def _server_info() -> dict[str, Any]:
    return {
        "readOnly": READ_ONLY,
        "clipboard": not DISABLE_CLIPBOARD,
        "hostPlatform": HOST_PLATFORM,
        "serverVersion": __version__,
        "warning": _platform_warning(),
    }


def _error(text: str, **structured: Any) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structuredContent={"error": text, **structured},
        isError=True,
    )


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

    bundled = ROOT / "app.html"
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
    """Return the latest captured frame as JPEG (downscaled to keep chat attachments small)."""
    frame = _latest_frame
    if frame is None:
        return _grab_frame(max_width=LATEST_FRAME_MAX_WIDTH, quality=80, force_jpeg=True)["bytesRaw"]
    raw, size = frame
    img = _downscale(Image.frombytes("RGB", size, raw, "raw", "BGRX"), LATEST_FRAME_MAX_WIDTH)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80, optimize=True)
    return buf.getvalue()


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
        monitors = _get_monitors(fresh=True)
    except Exception as exc:
        return _error(f"Failed to query displays: {_with_hint(exc)}", monitors=[])

    if monitor < 0 or monitor >= len(monitors):
        monitor = 1 if len(monitors) > 1 else 0

    warning = _platform_warning()
    count = len(monitors) - 1 if len(monitors) > 1 else 1
    text = f"Screen Share opened ({count} display(s) available)."
    if warning:
        text += f" Warning: {warning}"
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structuredContent={
            "monitors": monitors,
            "config": {
                "monitor": monitor,
                "fps": max(0.5, min(10.0, float(fps))),
                "quality": max(10, min(95, int(quality))),
                "maxWidth": max(320, min(3840, int(max_width))),
                "readOnly": READ_ONLY,
            },
            **_server_info(),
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
        monitors = _get_monitors(fresh=True)
    except Exception as exc:
        return _error(f"Failed to list monitors: {_with_hint(exc)}")
    return CallToolResult(
        content=[TextContent(type="text", text=f"{len(monitors)} monitor entries")],
        structuredContent={
            "monitors": monitors,
            **_server_info(),
        },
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
    except Exception as exc:
        return _error(f"Screen capture failed: {_with_hint(exc)}")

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


def _apply_event(ev: dict[str, Any], mon: dict[str, Any]) -> str | None:
    """Apply one input event. Returns an 'unmapped' key name, if any."""
    kind = ev.get("type")
    if kind == "mouse":
        action = str(ev.get("action", "move"))
        if action not in ("move", "drag", "down", "up", "click", "dblclick"):
            raise ValueError(f"Unknown mouse action: {action}")
        x, y = _to_abs(mon, ev.get("x", 0), ev.get("y", 0))
        _mouse(action, x, y, str(ev.get("button", "left")))
    elif kind == "wheel":
        x, y = _to_abs(mon, ev.get("x", 0), ev.get("y", 0))
        _backend().wheel(x, y, float(ev.get("dx", 0)), float(ev.get("dy", 0)), _held_modifiers())
    elif kind == "key":
        action = str(ev.get("action", "press"))
        if action not in ("down", "up", "press"):
            raise ValueError(f"Unknown key action: {action}")
        key = str(ev.get("key", ""))
        if not key or not _key(key, action):
            return key
    elif kind == "text":
        text = str(ev.get("text", ""))
        if len(text) > MAX_TEXT_LENGTH:
            raise ValueError(f"Text too long ({len(text)} > {MAX_TEXT_LENGTH} characters)")
        _type_text(text)
    elif kind == "paste":
        _paste(str(ev.get("text", "")), ev.get("key"))
    elif kind == "clipboard_set":
        if DISABLE_CLIPBOARD:
            raise ValueError("Clipboard sync is disabled (SCREEN_SHARE_DISABLE_CLIPBOARD is set)")
        clipboard.set_text(str(ev.get("text", "")))
    elif kind == "release_all":
        _release_all()
    else:
        raise ValueError(f"Unknown input event type: {kind!r}")
    return None


@mcp.tool(
    name="send_input",
    title="Send Input Events",
    description=(
        "Inject an ordered batch of input events. Mouse/wheel coordinates are normalized "
        "to [0, 1] of the selected monitor. Event types: mouse, wheel, key, text, paste, clipboard_set, release_all."
    ),
    meta=APP_ONLY_META,
)
def send_input(events: list[dict[str, Any]], monitor: int = 1) -> CallToolResult:
    """Apply input events in order under a single lock."""
    if READ_ONLY:
        return _error("Input is disabled (SCREEN_SHARE_READONLY is set).", readOnly=True)
    if len(events) > MAX_EVENTS_PER_CALL:
        return _error(f"Too many events in one call ({len(events)} > {MAX_EVENTS_PER_CALL}).")

    unmapped: list[str] = []
    applied = 0
    try:
        needs_monitor = any(ev.get("type") in ("mouse", "wheel") for ev in events)
        mon = _resolve_monitor(_get_monitors(), monitor) if needs_monitor else {}
        with _input_lock:
            for ev in events:
                missing = _apply_event(ev, mon)
                if missing is not None:
                    unmapped.append(missing)
                applied += 1
    except Exception as exc:
        return _error(f"Input failed after {applied} event(s): {_with_hint(exc)}", applied=applied)

    text = f"applied {applied} event(s)"
    if unmapped:
        text += f"; unmapped keys: {', '.join(unmapped)}"
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structuredContent={"ok": True, "applied": applied, "unmapped": unmapped},
    )


@mcp.tool(
    name="get_clipboard",
    title="Get Clipboard",
    description="Read the host clipboard as plain text (for copying from the remote screen to the viewer).",
    meta=APP_ONLY_META,
)
def get_clipboard() -> CallToolResult:
    """Return the host clipboard text to the app."""
    if DISABLE_CLIPBOARD:
        return _error("Clipboard sync is disabled (SCREEN_SHARE_DISABLE_CLIPBOARD is set).", disabled=True)
    try:
        text = clipboard.get_text()
    except Exception as exc:
        return _error(f"Reading the clipboard failed: {_with_hint(exc)}")
    truncated = len(text) > clipboard.MAX_CLIPBOARD_CHARS
    if truncated:
        text = text[: clipboard.MAX_CLIPBOARD_CHARS]
    return CallToolResult(
        content=[TextContent(type="text", text=f"clipboard: {len(text)} character(s)")],
        structuredContent={"text": text, "truncated": truncated},
    )


def capture_screenshot(
    monitor: int = 1,
    max_width: int = 1280,
    quality: int = 80,
) -> CallToolResult:
    """Capture the screen and return an ImageContent block for the model."""
    try:
        res = _grab_frame(
            monitor=monitor,
            max_width=max_width,
            quality=quality,
            force_jpeg=True,
        )
    except Exception as exc:
        return _error(f"Screen capture failed: {_with_hint(exc)}")
    b64 = base64.b64encode(res["bytesRaw"]).decode("ascii")
    return CallToolResult(
        content=[
            TextContent(
                type="text",
                text=(
                    f"Screenshot of monitor {res['monitor']} ({res['origWidth']}x{res['origHeight']}, "
                    f"sent at {res['width']}x{res['height']})."
                ),
            ),
            ImageContent(type="image", data=b64, mimeType="image/jpeg"),
        ]
    )


if not DISABLE_MODEL_CAPTURE:
    mcp.tool(
        name="capture_screenshot",
        title="Capture Screenshot",
        description="Capture the current computer screen as an image for the assistant to inspect.",
        meta=MODEL_ONLY_META,
    )(capture_screenshot)


if __name__ == "__main__":
    mcp.run(transport="stdio")
