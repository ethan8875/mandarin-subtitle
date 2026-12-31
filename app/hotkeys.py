import ctypes
from ctypes import wintypes
from PySide6.QtCore import QAbstractNativeEventFilter

_u = ctypes.windll.user32
_MODS = {"ALT": 1, "CTRL": 2, "CONTROL": 2, "SHIFT": 4}


def _parse_hotkey(spec: str):
  mods, vk = 0x4000, 0
  for p in (s.strip().upper() for s in spec.split("+") if s.strip()):
    if p in _MODS: mods |= _MODS[p]
    elif len(p) == 1 and ("A" <= p <= "Z" or "0" <= p <= "9"): vk = ord(p)
    elif p.startswith("F") and p[1:].isdigit() and 1 <= int(p[1:]) <= 12: vk = 0x6F + int(p[1:])
  return (mods, vk) if vk else None


class GlobalHotkeyManager(QAbstractNativeEventFilter):
  def __init__(self):
    super().__init__()
    self._cb, self._id = {}, 100

  def register(self, spec: str, callback) -> bool:
    if not (p := _parse_hotkey(spec)): return False
    hid = self._id; self._id += 1
    if _u.RegisterHotKey(None, hid, *p): self._cb[hid] = callback; return True
    return False

  def unregister_all(self):
    for hid in list(self._cb): _u.UnregisterHotKey(None, hid)
    self._cb.clear()

  def nativeEventFilter(self, etype, msg):
    if etype == b"windows_generic_MSG":
      m = wintypes.MSG.from_address(int(msg))
      if m.message == 0x0312:
        if cb := self._cb.get(int(m.wParam)): cb()
        return True, 0
    return False, 0
