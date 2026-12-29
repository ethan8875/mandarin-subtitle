"""Windows 原生全域快捷鍵 (RegisterHotKey)，全螢幕觀看時也能即時觸發。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QByteArray

user32 = ctypes.windll.user32

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000


def _parse_hotkey(spec: str) -> tuple[int, int] | None:
    parts = [p.strip().upper() for p in spec.split("+") if p.strip()]
    if not parts:
        return None
    mods = MOD_NOREPEAT
    vk = 0
    for p in parts:
        if p == "ALT":
            mods |= MOD_ALT
        elif p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        elif len(p) == 1 and ("A" <= p <= "Z" or "0" <= p <= "9"):
            vk = ord(p)
        elif p.startswith("F") and p[1:].isdigit():
            fnum = int(p[1:])
            if 1 <= fnum <= 12:
                vk = 0x6F + fnum
    if vk == 0:
        return None
    return mods, vk


class GlobalHotkeyManager(QAbstractNativeEventFilter):
    def __init__(self) -> None:
        super().__init__()
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_id = 100

    def register(self, spec: str, callback: Callable[[], None]) -> bool:
        parsed = _parse_hotkey(spec)
        if not parsed:
            return False
        mods, vk = parsed
        hk_id = self._next_id
        self._next_id += 1
        ok = bool(user32.RegisterHotKey(None, hk_id, mods, vk))
        if ok:
            self._callbacks[hk_id] = callback
        return ok

    def unregister_all(self) -> None:
        for hk_id in list(self._callbacks.keys()):
            user32.UnregisterHotKey(None, hk_id)
        self._callbacks.clear()

    def nativeEventFilter(self, eventType: QByteArray, message: int):  # noqa: N802
        if eventType == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                cb = self._callbacks.get(int(msg.wParam))
                if cb:
                    cb()
                return True, 0
        return False, 0
