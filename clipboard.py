"""Host clipboard access (plain text) for Linux/X11, Windows and macOS.

    get_text() -> str
    set_text(text) -> None

X11 has no clipboard storage: the owning client must answer every paste
request, so a background thread owns the selection and serves requests for
as long as the server runs (or until another app takes ownership).
"""

from __future__ import annotations

import os
import queue
import select
import subprocess
import sys
import threading
import time
from typing import Any

MAX_CLIPBOARD_CHARS = 200_000


class ClipboardError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Linux / X11
# ---------------------------------------------------------------------------


class X11Clipboard:
    TIMEOUT = 1.5
    TEXT_TARGETS = ("UTF8_STRING", "text/plain;charset=utf-8", "STRING", "TEXT", "text/plain")

    def __init__(self, selection: str = "CLIPBOARD") -> None:
        from Xlib import X, Xatom
        from Xlib import display as xdisplay

        self.X = X
        self.Xatom = Xatom
        self._xdisplay = xdisplay
        self.selection_name = selection

        # Reader connection, used under _read_lock from caller threads.
        self._read_lock = threading.Lock()
        self._rd = xdisplay.Display()
        self._rw = self._rd.screen().root.create_window(
            0, 0, 1, 1, 0, X.CopyFromParent, event_mask=X.PropertyChangeMask
        )
        self._r_atoms = self._atoms(self._rd)
        self._r_prop = self._rd.intern_atom("SCREEN_SHARE_CLIP")

        # Owner connection, used only by the owner thread.
        self._owned: bytes | None = None
        self._owned_lock = threading.Lock()
        self._requests: queue.Queue[tuple[bytes, threading.Event, list[Any]]] = queue.Queue()
        self._owner_thread: threading.Thread | None = None
        self._owner_window_id: int | None = None

    def _atoms(self, d: Any) -> dict[str, int]:
        names = ("TARGETS", "INCR", "ATOM", "MULTIPLE", self.selection_name, *self.TEXT_TARGETS)
        return {name: d.intern_atom(name) for name in names}

    # -- reading ---------------------------------------------------------------
    def get_text(self) -> str:
        with self._owned_lock:
            if self._owned is not None and self._owner_window_id is not None:
                owner = self._rd.get_selection_owner(self._r_atoms[self.selection_name])
                if owner and owner.id == self._owner_window_id:
                    return self._owned.decode("utf-8")
        with self._read_lock:
            for target in ("UTF8_STRING", "STRING"):
                data = self._convert(target)
                if data is not None:
                    return data.decode("utf-8" if target == "UTF8_STRING" else "latin-1", errors="replace")
            return ""

    def _wait_event(self, predicate: Any, deadline: float) -> Any:
        d = self._rd
        while True:
            while d.pending_events():
                ev = d.next_event()
                if predicate(ev):
                    return ev
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            select.select([d.fileno()], [], [], remaining)

    def _convert(self, target_name: str) -> bytes | None:
        X, d, w, atoms = self.X, self._rd, self._rw, self._r_atoms
        sel = atoms[self.selection_name]
        owner = d.get_selection_owner(sel)
        if not owner or owner == X.NONE:
            return b""
        w.delete_property(self._r_prop)
        w.convert_selection(sel, atoms[target_name], self._r_prop, X.CurrentTime)
        d.flush()
        deadline = time.monotonic() + self.TIMEOUT
        ev = self._wait_event(lambda e: e.type == X.SelectionNotify and e.requestor.id == w.id, deadline)
        if ev is None:
            raise ClipboardError("Timed out waiting for the clipboard owner")
        if ev.property == X.NONE:
            return None
        prop = w.get_full_property(self._r_prop, X.AnyPropertyType)
        if prop is None:
            return b""
        if prop.property_type == atoms["INCR"]:
            return self._read_incr(deadline)
        w.delete_property(self._r_prop)
        d.flush()
        return bytes(prop.value)

    def _read_incr(self, deadline: float) -> bytes:
        """Receive a large selection in chunks (ICCCM INCR protocol)."""
        X, d, w = self.X, self._rd, self._rw
        chunks: list[bytes] = []
        w.delete_property(self._r_prop)  # signals the owner to send the first chunk
        d.flush()
        while True:
            deadline = max(deadline, time.monotonic() + self.TIMEOUT)
            ev = self._wait_event(
                lambda e: e.type == X.PropertyNotify and e.atom == self._r_prop and e.state == X.PropertyNewValue,
                deadline,
            )
            if ev is None:
                raise ClipboardError("Timed out during incremental clipboard transfer")
            prop = w.get_full_property(self._r_prop, X.AnyPropertyType)
            w.delete_property(self._r_prop)
            d.flush()
            if prop is None or not prop.value:
                return b"".join(chunks)
            chunks.append(bytes(prop.value))

    # -- owning ------------------------------------------------------------------
    def set_text(self, text: str) -> None:
        self._ensure_owner_thread()
        done = threading.Event()
        result: list[Any] = []
        self._requests.put((text.encode("utf-8"), done, result))
        if not done.wait(self.TIMEOUT):
            raise ClipboardError("Timed out taking clipboard ownership")
        if result and isinstance(result[0], Exception):
            raise result[0]

    def _ensure_owner_thread(self) -> None:
        if self._owner_thread is None or not self._owner_thread.is_alive():
            ready = threading.Event()
            self._owner_thread = threading.Thread(target=self._owner_loop, args=(ready,), daemon=True)
            self._owner_thread.start()
            ready.wait(self.TIMEOUT)

    def _owner_loop(self, ready: threading.Event) -> None:
        X = self.X
        d = self._xdisplay.Display()
        w = d.screen().root.create_window(0, 0, 1, 1, 0, X.CopyFromParent)
        atoms = self._atoms(d)
        sel = atoms[self.selection_name]
        max_bytes = d.display.info.max_request_length * 4 - 256
        self._owner_window_id = w.id
        ready.set()
        while True:
            try:
                data, done, result = self._requests.get_nowait()
            except queue.Empty:
                pass
            else:
                try:
                    if len(data) > max_bytes:
                        raise ClipboardError(f"Clipboard text too large for X11 ({len(data)} bytes)")
                    with self._owned_lock:
                        self._owned = data
                    w.set_selection_owner(sel, X.CurrentTime)
                    owner = d.get_selection_owner(sel)
                    if not owner or owner.id != w.id:
                        raise ClipboardError("Could not take clipboard ownership")
                except Exception as exc:
                    result.append(exc)
                done.set()

            while d.pending_events():
                self._handle_owner_event(d, w, atoms, d.next_event())
            select.select([d.fileno()], [], [], 0.05)

    def _handle_owner_event(self, d: Any, w: Any, atoms: dict[str, int], ev: Any) -> None:
        X, Xatom = self.X, self.Xatom
        from Xlib.protocol import event as xevent

        if ev.type == X.SelectionClear:
            with self._owned_lock:
                self._owned = None
            return
        if ev.type != X.SelectionRequest:
            return

        prop = ev.property if ev.property != X.NONE else ev.target
        with self._owned_lock:
            data = self._owned
        text_targets = {atoms[name]: name for name in self.TEXT_TARGETS}
        try:
            if data is None:
                prop = X.NONE
            elif ev.target == atoms["TARGETS"]:
                targets = [atoms["TARGETS"], *text_targets]
                ev.requestor.change_property(prop, Xatom.ATOM, 32, targets)
            elif ev.target in text_targets:
                name = text_targets[ev.target]
                payload = data if name != "STRING" else data.decode("utf-8").encode("latin-1", "replace")
                ev.requestor.change_property(prop, ev.target, 8, payload)
            else:
                prop = X.NONE
        except Exception:
            prop = X.NONE
        notify = xevent.SelectionNotify(
            time=ev.time,
            requestor=ev.requestor,
            selection=ev.selection,
            target=ev.target,
            property=prop,
        )
        ev.requestor.send_event(notify, event_mask=0)
        d.flush()


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------


class WinClipboard:
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        u.OpenClipboard.argtypes = [wintypes.HWND]
        u.OpenClipboard.restype = wintypes.BOOL
        u.CloseClipboard.restype = wintypes.BOOL
        u.EmptyClipboard.restype = wintypes.BOOL
        u.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        u.IsClipboardFormatAvailable.restype = wintypes.BOOL
        u.GetClipboardData.argtypes = [wintypes.UINT]
        u.GetClipboardData.restype = wintypes.HANDLE
        u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u.SetClipboardData.restype = wintypes.HANDLE
        k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k.GlobalAlloc.restype = wintypes.HGLOBAL
        k.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k.GlobalLock.restype = wintypes.LPVOID
        k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k.GlobalUnlock.restype = wintypes.BOOL
        k.GlobalFree.argtypes = [wintypes.HGLOBAL]
        k.GlobalFree.restype = wintypes.HGLOBAL
        self.u, self.k = u, k

    def _open(self) -> None:
        # Another application may hold the clipboard briefly.
        for _ in range(20):
            if self.u.OpenClipboard(None):
                return
            time.sleep(0.025)
        raise ClipboardError(f"OpenClipboard failed (error {self.ctypes.get_last_error()})")

    def get_text(self) -> str:
        self._open()
        try:
            if not self.u.IsClipboardFormatAvailable(self.CF_UNICODETEXT):
                return ""
            handle = self.u.GetClipboardData(self.CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = self.k.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                text = self.ctypes.wstring_at(ptr)
            finally:
                self.k.GlobalUnlock(handle)
        finally:
            self.u.CloseClipboard()
        return text.replace("\r\n", "\n")

    def set_text(self, text: str) -> None:
        data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\x00\x00"
        handle = self.k.GlobalAlloc(self.GMEM_MOVEABLE, len(data))
        if not handle:
            raise ClipboardError("GlobalAlloc failed")
        ptr = self.k.GlobalLock(handle)
        self.ctypes.memmove(ptr, data, len(data))
        self.k.GlobalUnlock(handle)
        try:
            self._open()
        except Exception:
            self.k.GlobalFree(handle)
            raise
        try:
            self.u.EmptyClipboard()
            if not self.u.SetClipboardData(self.CF_UNICODETEXT, handle):
                self.k.GlobalFree(handle)
                raise ClipboardError(f"SetClipboardData failed (error {self.ctypes.get_last_error()})")
            # On success the system owns the memory; do not free it.
        finally:
            self.u.CloseClipboard()


# ---------------------------------------------------------------------------
# macOS
# ---------------------------------------------------------------------------


class MacClipboard:
    TIMEOUT = 3

    def _env(self) -> dict[str, str]:
        # pbcopy/pbpaste pick the text encoding from the locale.
        return {**os.environ, "LANG": "en_US.UTF-8", "LC_CTYPE": "UTF-8"}

    def get_text(self) -> str:
        out = subprocess.run(
            ["pbpaste", "-Prefer", "txt"], capture_output=True, env=self._env(), timeout=self.TIMEOUT, check=True
        )
        return out.stdout.decode("utf-8", errors="replace")

    def set_text(self, text: str) -> None:
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), env=self._env(), timeout=self.TIMEOUT, check=True)


# ---------------------------------------------------------------------------

_instance: Any = None
_instance_lock = threading.Lock()


def backend() -> Any:
    global _instance
    with _instance_lock:
        if _instance is None:
            if sys.platform.startswith("linux"):
                _instance = X11Clipboard()
            elif sys.platform == "win32":
                _instance = WinClipboard()
            elif sys.platform == "darwin":
                _instance = MacClipboard()
            else:
                raise ClipboardError(f"Clipboard not supported on {sys.platform}")
        return _instance


def get_text() -> str:
    return backend().get_text()


def set_text(text: str) -> None:
    if len(text) > MAX_CLIPBOARD_CHARS:
        raise ClipboardError(f"Clipboard text too long ({len(text)} > {MAX_CLIPBOARD_CHARS} characters)")
    backend().set_text(text)
