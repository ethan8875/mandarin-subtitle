import ctypes, re
from ctypes import wintypes as w, byref as _by
from dataclasses import dataclass
import numpy as np

_u, _buf = ctypes.windll.user32, ctypes.create_unicode_buffer
_NOTIF = re.compile(r"^\(\d+\)\s*")
_SUFFIX = re.compile(r"\s*[-–—]\s*(YouTube|Twitch|Google Chrome)\s*$", re.I)
_NON_VID = frozenset("|youtube|twitch|youtube music|首頁|home|subscriptions|訂閱內容|shorts|browse|目錄|following|追隨中|history|觀看紀錄|watch later|稍後觀看|library|媒體庫|explore|探索".split("|"))

class RECT(ctypes.Structure):
  _fields_ = [(k,w.LONG) for k in ("left","top","right","bottom")]

class MONITORINFO(ctypes.Structure):
  _fields_ = [("cbSize",w.DWORD),("rcMonitor",RECT),("rcWork",RECT),("dwFlags",w.DWORD)]

@dataclass
class TrackedWindowInfo:
  hwnd:int;pid:int;title:str;left:int;top:int;right:int;bottom:int;is_fullscreen:bool
  @property
  def width(self): return max(0,self.right-self.left)
  @property
  def height(self): return max(0,self.bottom-self.top)

def clean_stream_title(raw_title:str)->str:
  t = _NOTIF.sub("",raw_title.strip())
  for _ in range(3):
    if (nt:=_SUFFIX.sub("",t).strip())==t: break
    t = nt
  return t

def _pid(h):
  p = w.DWORD(0); _u.GetWindowThreadProcessId(h,_by(p)); return int(p.value)

def _is_stream(t):
  lo = t.lower()
  if "youtube" not in lo and "twitch" not in lo: return False
  c = clean_stream_title(t).lower()
  return c not in _NON_VID and not c.startswith("search ") and not c.endswith((" - search"," - 搜尋"))

def _inspect(h):
  if not _u.IsWindowVisible(h) or _u.IsIconic(h): return None
  cb = _buf(256); _u.GetClassNameW(h,cb,256)
  if cb.value!="Chrome_WidgetWin_1" or (n:=_u.GetWindowTextLengthW(h))<=0: return None
  tb = _buf(n+1); _u.GetWindowTextW(h,tb,n+1); r = RECT()
  if not _u.GetWindowRect(h,_by(r)): return None
  l,t,ri,b = r.left,r.top,r.right,r.bottom
  if ri-l<200 or b-t<150: return None
  hm, mi, fs = _u.MonitorFromWindow(h,2), MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO)), False
  if hm and _u.GetMonitorInfoW(hm,_by(mi)):
    m = mi.rcMonitor; fs = l<=m.left+8 and t<=m.top+8 and ri>=m.right-8 and b>=m.bottom-8
  return TrackedWindowInfo(h,_pid(h),tb.value,l,t,ri,b,fs)

def find_target_chrome_window():
  fg = _u.GetForegroundWindow(); fi = _inspect(fg) if fg else None
  if fi and _is_stream(fi.title): return fi
  cs = []
  @ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
  def cb(h,_):
    if x:=_inspect(h): cs.append(x)
    return True
  _u.EnumWindows(cb,0)
  return next((c for c in cs if _is_stream(c.title)), fi or (cs[0] if cs else None))

def is_watching_stream_foreground(own_pid:int)->bool:
  if not (fg:=_u.GetForegroundWindow()): return False
  if _pid(fg)==own_pid: return True
  return bool((x:=_inspect(fg)) and _is_stream(x.title))

def classify_layout_from_strips(strip_35,strip_55,strip_80):
  n = strip_35.shape[0]
  if n<100: return "theater"
  l35,l55,l80 = strip_35.mean(1),strip_55.mean(1),strip_80.mean(1)
  sl = lambda a,b: slice(int(n*a),int(n*b))
  mid,ls,rs,cs = sl(.2,.58),sl(.03,.12),sl(.88,.97),sl(.76,.96)
  if all(l[mid].std()<4 and l[mid].mean()<14 for l in (l35,l55)): return None
  dk = lambda s: l35[s].mean()<12 and l35[s].std()<8 and l55[s].mean()<12
  if dk(ls) and dk(rs): return "theater"
  la = all(l[ls].std()>10 or l[ls].mean()>35 for l in (l35,l55))
  c35,c55,med = l35[cs],l55[cs],np.median
  bg = .5*sum(float((np.abs(c-med(c))<12).mean()) for c in (c35,c55))
  y80 = l80[mid].std()>14 or l80[mid].mean()>40
  if la and ((bg>=.55 and not y80) or (bg>=.65 and med(c35)<35 and l35[ls].mean()>45)): return "standard"
  if y80 and bg<.5: return "theater"
  return "standard" if not y80 and la else "theater"

def detect_chrome_layout_mode(win:TrackedWindowInfo,dpr:float=1.0):
  if win.is_fullscreen: return "theater"
  wl,wt,ww,wh = (int(v/dpr) for v in (win.left,win.top,win.width,win.height))
  if ww<1020 or wh<400: return "theater"
  try:
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication as GA,QImage
    if not (scr:=GA.screenAt(QPoint(wl+ww//2,wt+wh//2)) or GA.primaryScreen()): return None
    st = []
    for r in (.35,.55,.8):
      if (pix:=scr.grabWindow(0,wl,wt+int(wh*r),ww,1)).isNull(): return None
      im = pix.toImage().convertToFormat(QImage.Format.Format_RGB888)
      a = np.frombuffer(im.constBits(),np.uint8,im.width()*3).reshape(im.width(),3)
      st.append(a[::max(1,a.shape[0]//200)].astype(np.float32))
    return classify_layout_from_strips(*st)
  except Exception: return None
