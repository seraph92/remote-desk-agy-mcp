"""Clipboard sync tests: server paste logic (fake clipboard) and real backends where available."""

from __future__ import annotations

import os
import shutil
import sys

import pytest

import clipboard
import server
from tests.test_server import FakeBackend


@pytest.fixture
def fake(monkeypatch):
    backend = FakeBackend()
    monkeypatch.setattr(server, "_backend_instance", backend)
    server._held_keys.clear()
    yield backend
    server._held_keys.clear()


@pytest.fixture
def fake_clip(monkeypatch):
    store = {"text": "", "fail": False}

    def set_text(text):
        if store["fail"]:
            raise clipboard.ClipboardError("no clipboard")
        store["text"] = text

    monkeypatch.setattr(clipboard, "set_text", set_text)
    monkeypatch.setattr(clipboard, "get_text", lambda: store["text"])
    return store


def test_native_paste_syncs_clipboard_then_presses_key(fake, fake_clip):
    server.send_input(events=[{"type": "key", "action": "down", "key": "Control"}])
    fake.log.clear()
    res = server.send_input(events=[{"type": "paste", "text": "https://example.com", "key": "v"}])
    assert not res.is_error
    assert fake_clip["text"] == "https://example.com"
    assert not any(e[0] == "type" for e in fake.log)  # nothing typed
    v_events = [e for e in fake.log if e[0] == "key" and e[1][1] == "v"]
    assert [e[2] for e in v_events] == [True, False]
    assert v_events[0][3] == frozenset({"Control"})  # Ctrl still held -> host Ctrl+V


def test_non_native_paste_types_text_but_still_syncs(fake, fake_clip):
    server.send_input(events=[{"type": "paste", "text": "hi", "key": None}])
    assert fake_clip["text"] == "hi"
    assert [e for e in fake.log if e[0] == "type"] == [("type", "h"), ("type", "i")]


def test_paste_falls_back_to_typing_when_clipboard_fails(fake, fake_clip):
    fake_clip["fail"] = True
    res = server.send_input(events=[{"type": "paste", "text": "ok", "key": "v"}])
    assert not res.is_error
    assert [e[1] for e in fake.log if e[0] == "type"] == ["o", "k"]


def test_paste_respects_disable_switch(fake, fake_clip, monkeypatch):
    monkeypatch.setattr(server, "DISABLE_CLIPBOARD", True)
    server.send_input(events=[{"type": "paste", "text": "x", "key": "v"}])
    assert fake_clip["text"] == ""
    assert ("type", "x") in fake.log
    assert server.get_clipboard().is_error
    assert server.send_input(events=[{"type": "clipboard_set", "text": "x"}]).is_error


def test_typed_fallback_has_length_limit(fake, fake_clip):
    fake_clip["fail"] = True
    text = "a" * (server.MAX_PASTE_TYPED + 1)
    assert server.send_input(events=[{"type": "paste", "text": text, "key": "v"}]).is_error


def test_get_clipboard_tool(fake_clip):
    fake_clip["text"] = "복사됨"
    res = server.get_clipboard()
    assert res.structured_content == {"text": "복사됨", "truncated": False}


def test_read_only_blocks_paste_but_not_get(fake, fake_clip, monkeypatch):
    monkeypatch.setattr(server, "READ_ONLY", True)
    assert server.send_input(events=[{"type": "paste", "text": "x", "key": "v"}]).is_error
    assert not server.get_clipboard().is_error


def test_server_info_reports_clipboard():
    info = server.open_screen_share().structured_content if os.environ.get("DISPLAY") else server._server_info()
    assert info["clipboard"] is True
    assert info["hostPlatform"] in ("linux", "win32", "darwin")


def test_set_text_length_limit():
    with pytest.raises(clipboard.ClipboardError):
        clipboard.set_text("x" * (clipboard.MAX_CLIPBOARD_CHARS + 1))


# -- real backends ---------------------------------------------------------------

SAMPLES = ["https://example.com/?q=1&x=한글", "line1\nline2\ttab", "é€😀"]


@pytest.mark.skipif(not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"), reason="needs X11")
def test_x11_round_trip_on_private_selection():
    # A private selection name avoids touching the user's real clipboard.
    owner = clipboard.X11Clipboard("SCREEN_SHARE_PYTEST_SEL")
    reader = clipboard.X11Clipboard("SCREEN_SHARE_PYTEST_SEL")
    for text in SAMPLES:
        owner.set_text(text)
        assert reader.get_text() == text
    reader.set_text("taken")
    assert owner.get_text() == "taken"


# These overwrite the real clipboard, so they only run on CI machines.
@pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("CI"), reason="Windows CI only")
def test_windows_round_trip():
    cb = clipboard.WinClipboard()
    for text in SAMPLES:
        cb.set_text(text)
        assert cb.get_text() == text


@pytest.mark.skipif(
    sys.platform != "darwin" or not shutil.which("pbcopy") or not os.environ.get("CI"), reason="macOS CI only"
)
def test_macos_round_trip():
    cb = clipboard.MacClipboard()
    for text in SAMPLES:
        cb.set_text(text)
        assert cb.get_text() == text
