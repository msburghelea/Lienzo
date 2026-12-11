"""The notification area ("system tray"): the protocol, without Windows.

Programs put their icon next to the clock with ``Shell_NotifyIcon``. Windows
turns every call into a ``WM_COPYDATA`` message sent to the first top-level
window of class ``Shell_TrayWnd``: normally the taskbar of Explorer. Lienzo
creates its own window with that class (see ``tray_win32.py``) so the
messages come to it, and here they are decoded into a list of icons.

The data travels in a layout that keeps window and icon handles as 32-bit
numbers, so that 32- and 64-bit programs can talk to the same taskbar.
Only the parts Lienzo uses are read; anything short or odd is ignored.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field, replace
from typing import Callable

SIGNATURE = 0x34753423
COPYDATA_APPBAR, COPYDATA_NOTIFY, COPYDATA_ICON_RECT = 0, 1, 3
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETFOCUS, NIM_SETVERSION = 0, 1, 2, 3, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_STATE, NIF_INFO, NIF_GUID = 0x1, 0x2, 0x4, 0x8, 0x10, 0x20
NIS_HIDDEN = 0x1

WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x200, 0x201, 0x202, 0x203
WM_RBUTTONDOWN, WM_RBUTTONUP, WM_CONTEXTMENU = 0x204, 0x205, 0x7B
NIN_SELECT = 0x400
LEFT, RIGHT, DOUBLE = "izquierdo", "derecho", "doble"

# Offsets inside the NOTIFYICONDATA that follows the 8-byte header.
_TIP, _TIP_CHARS = 24, 128
_STATE, _STATE_MASK = 280, 284
_VERSION = 800
_GUID = 936
_HEADER = struct.Struct("<II")  # signature, message
_BASE = struct.Struct("<IIIIII")  # cbSize, hWnd, uID, uFlags, uCallbackMessage, hIcon


@dataclass(frozen=True)
class TrayMessage:
    """One ``Shell_NotifyIcon`` call."""

    action: int
    hwnd: int
    uid: int
    flags: int
    callback: int = 0
    hicon: int = 0
    tip: str = ""
    state: int = 0
    state_mask: int = 0
    version: int = 0
    guid: bytes | None = None


def _text(data: bytes, offset: int, chars: int) -> str:
    raw = data[offset : offset + chars * 2]
    text = raw.decode("utf-16-le", errors="replace")
    return text.split("\0", 1)[0]


def parse_notify(data: bytes) -> TrayMessage | None:
    """Decode the data of a ``WM_COPYDATA`` with ``dwData == 1``. ``None`` if it is not one."""
    if len(data) < _HEADER.size + _BASE.size:
        return None
    signature, action = _HEADER.unpack_from(data, 0)
    if signature != SIGNATURE or action > NIM_SETVERSION:
        return None
    body = data[_HEADER.size :]
    _size, hwnd, uid, flags, callback, hicon = _BASE.unpack_from(body, 0)

    def number(offset: int) -> int:
        return struct.unpack_from("<I", body, offset)[0] if len(body) >= offset + 4 else 0

    tip = _text(body, _TIP, _TIP_CHARS) if flags & NIF_TIP and len(body) > _TIP else ""
    guid = None
    if flags & NIF_GUID and len(body) >= _GUID + 16:
        guid = bytes(body[_GUID : _GUID + 16])
    return TrayMessage(
        action=action,
        hwnd=hwnd,
        uid=uid,
        flags=flags,
        callback=callback if flags & NIF_MESSAGE else 0,
        hicon=hicon if flags & NIF_ICON else 0,
        tip=tip,
        state=number(_STATE) if flags & NIF_STATE else 0,
        state_mask=number(_STATE_MASK) if flags & NIF_STATE else 0,
        version=number(_VERSION),
        guid=guid,
    )


def parse_icon_rect_request(data: bytes) -> tuple[int, int, int, bytes | None] | None:
    """``(what, hwnd, uid, guid)`` of a "where is my icon?" question (``dwData == 3``).

    ``what`` is 1 for the top-left corner and 2 for the bottom-right one.
    """
    if len(data) < 24:
        return None
    signature, what, _size, _padding, hwnd, uid = struct.unpack_from("<IIIIII", data, 0)
    if signature != SIGNATURE:
        return None
    guid = bytes(data[24:40]) if len(data) >= 40 and any(data[24:40]) else None
    return what, hwnd, uid, guid


@dataclass
class TrayIcon:
    hwnd: int
    uid: int
    guid: bytes | None = None
    callback: int = 0
    hicon: int = 0
    tip: str = ""
    hidden: bool = False
    version: int = 0
    pid: int = 0
    revision: int = field(default=0, compare=False)  # goes up whenever the picture changes

    @property
    def key(self) -> object:
        return self.guid if self.guid else (self.hwnd, self.uid)


def message_key(message: TrayMessage) -> object:
    return message.guid if message.guid else (message.hwnd, message.uid)


class TrayModel:
    """The icons, in the order they arrived, kept up to date by ``apply``.

    ``release`` is called with each icon handle that is no longer used, so the
    Windows side can free its copy.
    """

    def __init__(self, release: Callable[[int], None] | None = None) -> None:
        self._icons: dict[object, TrayIcon] = {}
        self._release = release or (lambda handle: None)

    def apply(self, message: TrayMessage) -> bool:
        key = message_key(message)
        icon = self._icons.get(key)
        if message.action == NIM_DELETE:
            if icon is None:
                return False
            self._forget(key)
            return True
        if message.action == NIM_SETVERSION:
            if icon is None:
                return False
            icon.version = message.version
            return True
        if message.action == NIM_SETFOCUS:
            return icon is not None
        if icon is None:
            if message.action != NIM_ADD:
                return False  # Windows says no to changes of unknown icons; the program then adds it again
            icon = TrayIcon(hwnd=message.hwnd, uid=message.uid, guid=message.guid)
            self._icons[key] = icon
        if message.flags & NIF_MESSAGE:
            icon.callback = message.callback
        if message.flags & NIF_ICON and message.hicon != icon.hicon:
            if icon.hicon:
                self._release(icon.hicon)
            icon.hicon = message.hicon
            icon.revision += 1
        if message.flags & NIF_TIP:
            icon.tip = message.tip
        if message.flags & NIF_STATE and message.state_mask & NIS_HIDDEN:
            icon.hidden = bool(message.state & NIS_HIDDEN)
        if message.flags & NIF_GUID and message.guid and icon.guid is None:
            icon.guid = message.guid
        return True

    def _forget(self, key: object) -> None:
        icon = self._icons.pop(key, None)
        if icon is not None and icon.hicon:
            self._release(icon.hicon)

    def visible(self) -> list[TrayIcon]:
        """What to draw: icons with a picture that their program has not hidden."""
        return [replace(icon) for icon in self._icons.values() if not icon.hidden and icon.hicon]

    def find(self, key: object) -> TrayIcon | None:
        return self._icons.get(key)

    def remove_dead(self, alive: Callable[[int], bool]) -> bool:
        """Forget the icons of programs that closed without saying goodbye. True if any went."""
        dead = [key for key, icon in self._icons.items() if not alive(icon.hwnd)]
        for key in dead:
            self._forget(key)
        return bool(dead)

    def clear(self) -> None:
        for key in list(self._icons):
            self._forget(key)

    def __len__(self) -> int:
        return len(self._icons)


def _makelong(low: int, high: int) -> int:
    return ((high & 0xFFFF) << 16) | (low & 0xFFFF)


def click_messages(icon: TrayIcon, button: str, x: int, y: int) -> list[tuple[int, int]]:
    """``(wParam, lParam)`` of each message to post to the program, as the Windows taskbar does.

    Programs that asked for version 4 get the position in wParam and the icon
    id next to the mouse message in lParam, plus the "selected" / "context menu"
    notices; older ones get the id in wParam and the mouse message in lParam.
    """
    sequences = {
        LEFT: (WM_LBUTTONDOWN, WM_LBUTTONUP),
        RIGHT: (WM_RBUTTONDOWN, WM_RBUTTONUP),
        DOUBLE: (WM_LBUTTONDBLCLK, WM_LBUTTONUP),
    }
    events = list(sequences[button])
    if icon.version >= 4:
        events.append(WM_CONTEXTMENU if button == RIGHT else NIN_SELECT)
        position = _makelong(x, y)
        return [(position, _makelong(event, icon.uid)) for event in events]
    return [(icon.uid, event) for event in events]
