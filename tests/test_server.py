"""Platform-independent tests for server.py (no real display or input injection)."""

from __future__ import annotations

import sys
import types
from collections import namedtuple

import pytest

import server

MON = {"id": 1, "left": 100, "top": 50, "width": 1440, "height": 900}


class FakeBackend:
    def __init__(self) -> None:
        self.log: list[tuple] = []

    def mouse(self, action, x, y, button, mods):
        self.log.append(("mouse", action, x, y, button, mods))

    def wheel(self, x, y, dx, dy, mods):
        self.log.append(("wheel", x, y, dx, dy))

    def resolve_key(self, key, mods):
        if key == "Unmappable":
            return None
        # Mimic real backends: the chosen spec depends on held modifiers.
        return ("spec", key, "shortcut" if mods & server.SHORTCUT_MODIFIERS else "plain")

    def key_event(self, spec, is_down, mods):
        self.log.append(("key", spec, is_down, mods))

    def type_char(self, ch):
        self.log.append(("type", ch))


@pytest.fixture
def fake(monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(server, "_backend_instance", backend)
    monkeypatch.setattr(server, "_get_monitors", lambda fresh=False: [MON, MON])
    server._held_keys.clear()
    server._held_buttons.clear()
    yield backend
    server._held_keys.clear()
    server._held_buttons.clear()


# -- coordinates -------------------------------------------------------------


def test_to_abs_maps_normalized_coordinates():
    assert server._to_abs(MON, 0, 0) == (100, 50)
    assert server._to_abs(MON, 0.5, 0.5) == (100 + 720, 50 + 450)
    assert server._to_abs(MON, 1, 1) == (100 + 1439, 50 + 899)


def test_to_abs_clamps_out_of_range():
    assert server._to_abs(MON, -3, 7) == (100, 50 + 899)


def test_to_abs_is_independent_of_capture_resolution():
    # Retina: mss captures 2880x1800 pixels for a 1440x900-point display. The
    # UI sends normalized positions, so input lands at the same point.
    retina_click_px = (2160, 450)
    nx, ny = retina_click_px[0] / 2880, retina_click_px[1] / 1800
    assert server._to_abs(MON, nx, ny) == (100 + 1080, 50 + 225)


# -- key helpers -------------------------------------------------------------


@pytest.mark.parametrize(("ch", "base"), [("A", "a"), ("!", "1"), ("?", "/"), ("a", "a"), ("가", "가")])
def test_us_base_char(ch, base):
    assert server._us_base_char(ch) == base


def test_wheel_accumulator_first_event_always_scrolls():
    w = server._WheelAccumulator()
    assert w.add(0, 53) == (0, 1)  # small Linux notch is not lost
    assert w.add(0, 53) == (0, 0)  # then deltas accumulate
    assert w.add(0, 100) == (0, 1)
    assert w.add(0, -10) == (0, -1)  # direction change scrolls immediately
    assert w.add(250, 0)[0] == 2


def test_wheel_accumulator_caps_steps():
    assert server._WheelAccumulator().add(0, 100_000) == (0, server._WheelAccumulator.MAX_STEPS)


# -- send_input --------------------------------------------------------------


def _ok(res):
    assert not res.is_error, res.content[0].text
    return res.structured_content


def test_send_input_applies_events_in_order(fake):
    events = [
        {"type": "mouse", "action": "down", "x": 0.5, "y": 0.5, "button": "left"},
        {"type": "mouse", "action": "drag", "x": 0.6, "y": 0.5},
        {"type": "mouse", "action": "up", "x": 0.6, "y": 0.5, "button": "left"},
        {"type": "wheel", "x": 0, "y": 0, "dx": 0, "dy": 120},
        {"type": "key", "action": "press", "key": "a"},
        {"type": "text", "text": "hi\n"},
    ]
    assert _ok(server.send_input(events=events, monitor=1))["applied"] == len(events)
    kinds = [entry[0] for entry in fake.log]
    assert kinds == ["mouse", "mouse", "mouse", "wheel", "key", "key", "type", "type", "key", "key"]
    assert fake.log[0][1:4] == ("down", 820, 500)
    assert not server._held_buttons


def test_keyup_reuses_keydown_spec(fake):
    server.send_input(events=[{"type": "key", "action": "down", "key": "Control"}])
    server.send_input(events=[{"type": "key", "action": "down", "key": "c"}])
    server.send_input(events=[{"type": "key", "action": "up", "key": "Control"}])
    server.send_input(events=[{"type": "key", "action": "up", "key": "c"}])
    c_events = [e for e in fake.log if e[1][1] == "c"]
    # Released with the same (shortcut) spec it was pressed with, even though
    # Control was already released.
    assert c_events[0][1] == c_events[1][1] == ("spec", "c", "shortcut")
    assert not server._held_keys


def test_modifier_flags_follow_press_state(fake):
    server.send_input(events=[{"type": "key", "action": "down", "key": "Shift"}])
    server.send_input(events=[{"type": "key", "action": "up", "key": "Shift"}])
    assert fake.log[0][3] == frozenset({"Shift"})  # keydown carries its own flag
    assert fake.log[1][3] == frozenset()


def test_release_all_releases_held_keys_and_buttons(fake):
    server.send_input(
        events=[
            {"type": "key", "action": "down", "key": "Alt"},
            {"type": "key", "action": "down", "key": "Tab"},
            {"type": "mouse", "action": "down", "x": 0.1, "y": 0.1, "button": "right"},
        ]
    )
    fake.log.clear()
    _ok(server.send_input(events=[{"type": "release_all"}]))
    assert not server._held_keys and not server._held_buttons
    assert {(e[0], e[2]) for e in fake.log if e[0] == "key"} == {("key", False)}
    assert ("mouse", "up") in {(e[0], e[1]) for e in fake.log}


def test_unmapped_keys_are_reported(fake):
    sc = _ok(server.send_input(events=[{"type": "key", "action": "press", "key": "Unmappable"}]))
    assert sc["unmapped"] == ["Unmappable"]


@pytest.mark.parametrize(
    "event",
    [
        {"type": "bogus"},
        {"type": "mouse", "action": "explode"},
        {"type": "key", "action": "sideways", "key": "a"},
        {"type": "text", "text": "x" * (server.MAX_TEXT_LENGTH + 1)},
    ],
)
def test_invalid_events_are_rejected(fake, event):
    assert server.send_input(events=[event]).is_error


def test_too_many_events_rejected(fake):
    events = [{"type": "key", "action": "press", "key": "a"}] * (server.MAX_EVENTS_PER_CALL + 1)
    assert server.send_input(events=events).is_error
    assert not fake.log


def test_read_only_mode_blocks_input(fake, monkeypatch):
    monkeypatch.setattr(server, "READ_ONLY", True)
    res = server.send_input(events=[{"type": "key", "action": "press", "key": "a"}])
    assert res.is_error and res.structured_content["readOnly"] is True
    assert not fake.log


# -- capture -----------------------------------------------------------------

Shot = namedtuple("Shot", "bgra size")


@pytest.fixture
def fake_screen(monkeypatch):
    frame = {"color": 0}

    def grab(monitor):
        w, h = 2000, 1000
        return Shot(bytes([frame["color"], 0, 0, 255]) * (w * h), (w, h)), 1

    monkeypatch.setattr(server, "_grab_raw", grab)
    return frame


def test_grab_frame_dedupes_and_downscales(fake_screen):
    first = server._grab_frame(max_width=1280)
    assert not first["unchanged"]
    assert (first["width"], first["origWidth"]) == (1280, 2000)
    assert first["mime"] == "image/webp"
    assert server._grab_frame(last_hash=first["hash"])["unchanged"]
    fake_screen["color"] = 200
    assert not server._grab_frame(last_hash=first["hash"])["unchanged"]


def test_latest_frame_resource_is_downscaled_jpeg(fake_screen):
    from io import BytesIO

    from PIL import Image

    server._grab_frame()
    img = Image.open(BytesIO(server.latest_frame_resource()))
    assert img.format == "JPEG"
    assert img.width == server.LATEST_FRAME_MAX_WIDTH


def test_capture_screenshot_reports_errors(monkeypatch):
    def boom(monitor):
        raise RuntimeError("no display")

    monkeypatch.setattr(server, "_grab_raw", boom)
    res = server.capture_screenshot()
    assert res.is_error and "no display" in res.content[0].text


# -- platform warnings ---------------------------------------------------------


def test_wayland_warning(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    assert "Wayland" in server._platform_warning()
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("DISPLAY", ":0")
    assert server._platform_warning() is None


# -- macOS backend (with a fake Quartz module) ---------------------------------


@pytest.fixture
def quartz(monkeypatch):
    q = types.ModuleType("Quartz")
    q.posted = []
    names = [
        "kCGEventLeftMouseDown", "kCGEventLeftMouseUp", "kCGEventLeftMouseDragged",
        "kCGEventRightMouseDown", "kCGEventRightMouseUp", "kCGEventRightMouseDragged",
        "kCGEventOtherMouseDown", "kCGEventOtherMouseUp", "kCGEventOtherMouseDragged",
        "kCGEventMouseMoved", "kCGEventFlagsChanged", "kCGMouseButtonLeft",
        "kCGMouseButtonRight", "kCGMouseButtonCenter", "kCGHIDEventTap",
        "kCGMouseEventClickState", "kCGScrollEventUnitPixel",
    ]  # fmt: skip
    for i, name in enumerate(names):
        setattr(q, name, i)
    q.kCGEventFlagMaskShift, q.kCGEventFlagMaskControl = 1, 2
    q.kCGEventFlagMaskAlternate, q.kCGEventFlagMaskCommand = 4, 8

    def event(**kw):
        return dict(kw)

    q.CGEventCreateMouseEvent = lambda src, t, pt, btn: event(kind="mouse", type=t, pt=pt)
    q.CGEventCreateKeyboardEvent = lambda src, kc, down: event(kind="key", kc=kc, down=down, type="key")
    q.CGEventCreateScrollWheelEvent = lambda src, unit, n, dy, dx: event(kind="scroll", dy=dy, dx=dx)
    q.CGEventSetIntegerValueField = lambda ev, field, val: ev.__setitem__("click", val)
    q.CGEventSetType = lambda ev, t: ev.__setitem__("type", t)
    q.CGEventSetFlags = lambda ev, flags: ev.__setitem__("flags", flags)
    q.CGEventKeyboardSetUnicodeString = lambda ev, n, s: ev.__setitem__("text", s)
    q.CGEventPost = lambda tap, ev: q.posted.append(ev)
    monkeypatch.setitem(sys.modules, "Quartz", q)
    return q


def test_mac_shortcut_uses_keycode_and_command_flag(quartz):
    mac = server._MacBackend()
    mods = frozenset({"Meta"})
    spec = mac.resolve_key("c", mods)
    assert spec == ("kc", server._MAC_CHAR_KEYCODES["c"])  # not keycode 0 ("a")
    mac.key_event(spec, True, mods)
    assert quartz.posted[-1]["flags"] == quartz.kCGEventFlagMaskCommand


def test_mac_plain_text_uses_unicode(quartz):
    mac = server._MacBackend()
    mac.type_char("한")
    assert [e.get("text") for e in quartz.posted] == ["한", "한"]


def test_mac_modifier_posts_flags_changed(quartz):
    mac = server._MacBackend()
    mac.key_event(mac.resolve_key("Shift", frozenset()), True, frozenset({"Shift"}))
    assert quartz.posted[-1]["type"] == quartz.kCGEventFlagsChanged


def test_mac_double_click_from_two_clicks(quartz, monkeypatch):
    monkeypatch.setattr(server, "_held_buttons", set())
    mac = server._MacBackend()
    for _ in range(2):
        mac.mouse("down", 10, 10, "left", frozenset())
        mac.mouse("up", 10, 10, "left", frozenset())
    assert [e["click"] for e in quartz.posted] == [1, 1, 2, 2]


# -- Windows backend (runs only on Windows CI) ---------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_win_input_struct_size_matches_sendinput():
    import ctypes

    win = server._WinBackend()
    assert ctypes.sizeof(win.INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
    assert win.resolve_key("c", frozenset({"Control"}))[0] == "vk"
    assert win.resolve_key("한", frozenset()) == ("uni", "한")


def test_text_is_typed_with_held_modifiers_released(fake):
    # Ctrl is still held from the Ctrl+V that triggered a local paste.
    server.send_input(events=[{"type": "key", "action": "down", "key": "Control"}])
    fake.log.clear()
    _ok(server.send_input(events=[{"type": "text", "text": "a\n"}]))
    ctrl = ("spec", "Control", "plain")
    assert fake.log[0] == ("key", ctrl, False, frozenset())  # released first
    assert fake.log[1] == ("type", "a")
    assert fake.log[-1] == ("key", ctrl, True, frozenset({"Control"}))  # restored
    assert "Control" in server._held_keys
