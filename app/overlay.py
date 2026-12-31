import ctypes,time
from PySide6.QtCore import QPoint as Pt,QSize,Qt as Q,Signal
from PySide6.QtGui import QColor as C,QCursor,QFont,QFontMetricsF,QPainter as P,QPainterPath as PP,QPen,QTextLayout,QTextOption
from PySide6.QtWidgets import QApplication as App,QSizeGrip,QSizePolicy as SP,QVBoxLayout,QWidget
from app.window_tracker import detect_chrome_layout_mode
_u,_AA,_TAA=ctypes.windll.user32,P.RenderHint.Antialiasing,P.RenderHint.TextAntialiasing
_LB,_NB=Q.MouseButton.LeftButton,Q.MouseButton.NoButton
_cl=lambda v,a,b:max(a,min(b,v))

class NineDotHandle(QWidget):
  drag_started,drag_moved,drag_ended=Signal(Pt),Signal(Pt),Signal()
  def __init__(self,p):
    super().__init__(p); self.setFixedSize(26,26); self.setCursor(Q.CursorShape.SizeAllCursor)
    self.setToolTip("按住拖曳移動字幕位置"); self._d=False
  def paintEvent(self,_):
    s=self; p=P(s); p.setRenderHint(_AA)
    bg=PP(); bg.addRoundedRect(1,1,s.width()-2,s.height()-2,6,6)
    p.fillPath(bg,C(15,23,42,215)); p.setPen(QPen(C(147,197,253,210),1)); p.drawPath(bg)
    p.setPen(Q.PenStyle.NoPen); p.setBrush(C(248,250,252,240))
    for r in range(3):
      for c in range(3): p.drawEllipse(Pt(7+c*6,7+r*6),1.6,1.6)
  def mousePressEvent(self,e):
    if e.button()==_LB: self._d=True; self.drag_started.emit(e.globalPosition().toPoint()); e.accept()
  def mouseMoveEvent(self,e):
    if self._d and e.buttons()&_LB: self.drag_moved.emit(e.globalPosition().toPoint()); e.accept()
  def mouseReleaseEvent(self,e):
    if self._d: self._d=False; self.drag_ended.emit(); e.accept()

class OutlinedSubtitleWidget(QWidget):
  def __init__(self,p=None):
    super().__init__(p); self._ls,self._ff,self._ch=[],"Microsoft JhengHei UI",48
    self.setSizePolicy(SP.Policy.Expanding,SP.Policy.Fixed)
  def set_content(self,ls,ff): self._ls,self._ff=ls,ff; self._rc(); self.updateGeometry(); self.update()
  def _lay(self,mw):
    uw,y,res=max(120.,mw-12.),4.,[]
    opt=QTextOption(Q.AlignmentFlag.AlignHCenter); opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    for t,px,b,col,a in self._ls:
      f=QFont(self._ff); f.setPixelSize(px); f.setBold(b)
      lo=QTextLayout(t,f); lo.setTextOption(opt); lo.beginLayout(); bh=0.
      while (ln:=lo.createLine()).isValid(): ln.setLineWidth(uw); ln.setPosition(Pt(6,int(bh))); bh+=ln.height()
      lo.endLayout(); res.append((lo,f,col,a,y)); y+=bh+4.
    return res,max(36,int(y+4))
  def _rc(self):
    w=self.width(); _,self._ch=self._lay(float(w if w>100 else 900)); self.setFixedHeight(self._ch)
  def sizeHint(self): return QSize(max(240,self.width()),self._ch)
  def resizeEvent(self,e): super().resizeEvent(e); self._rc()
  def paintEvent(self,_):
    if not self._ls: return
    p,w=P(self),self.width(); p.setRenderHint(_AA); p.setRenderHint(_TAA)
    for lo,f,col,a,yb in self._lay(float(w))[0]:
      if a<=0: continue
      asc,fc=QFontMetricsF(f).ascent(),C(col); fc.setAlpha(int(255*a))
      pen=QPen(C(0,0,0,int(245*a)),max(3.5,f.pixelSize()*.22),Q.PenStyle.SolidLine,Q.PenCapStyle.RoundCap,Q.PenJoinStyle.RoundJoin)
      t=lo.text()
      for i in range(lo.lineCount()):
        ln=lo.lineAt(i); sub=t[ln.textStart():ln.textStart()+ln.textLength()]
        if not sub.strip(): continue
        pa=PP(); pa.addText((w-ln.naturalTextWidth())/2.,yb+ln.y()+asc,f,sub)
        p.strokePath(pa,pen); p.fillPath(pa,fc)

class OverlayWindow(QWidget):
  lock_toggled,profile_changed=Signal(bool),Signal()
  def __init__(self,config):
    super().__init__()
    s=self; s.config,s._items=config,[]
    s._fs=s._rsz=s._hovered=False; s._drag_offset=s._win=s._pend=None; s._lay,s._hits,s._tc="standard",0,0.
    WT=Q.WindowType; s.setWindowFlags(WT.FramelessWindowHint|WT.WindowStaysOnTopHint|WT.Tool)
    s.setAttribute(Q.WidgetAttribute.WA_TranslucentBackground); s.setMinimumSize(280,60)
    r=QVBoxLayout(s); r.setContentsMargins(16,10,16,10); r.setSpacing(0)
    s._sw=OutlinedSubtitleWidget(s); r.addWidget(s._sw)
    s._h=h=NineDotHandle(s); h.move(4,4); h.hide()
    h.drag_started.connect(s._ds); h.drag_moved.connect(s._dm); h.drag_ended.connect(s._de)
    s._g=g=QSizeGrip(s); g.setFixedSize(16,16); g.hide()
    s.apply_profile(s.active_profile()); s.set_click_through(config.click_through,False)

  def _gd(self,fn):
    self._rsz=True
    try: fn()
    finally: self._rsz=False
  def _tl(self,v): self._h.setVisible(v); self._g.setVisible(v)
  def _pc(self):
    s=self; s._h.move(4,4); s._h.raise_(); s._g.move(max(0,s.width()-18),max(0,s.height()-18)); s._g.raise_()
  def _wr(self,w):
    d=self.devicePixelRatioF() or 1.
    wl,wr,wt,wb=(int(v/d) for v in (w.left,w.right,w.top,w.bottom))
    return wl,wt,max(320,wr-wl),max(200,wb-wt),wb,d
  def active_profile(self): return self.config.fullscreen_profile if self._fs else self.config.windowed_profile
  def apply_profile(self,p): self._gd(lambda:(self.resize(max(280,p.width),self.height()),self.move(p.x,p.y),self._rnd()))
  def apply_config(self,cfg): self.config=cfg; self.set_click_through(cfg.click_through,False); self._rnd(); self.update()
  def adjust_font_size(self,zd,jd):
    p=self.active_profile(); p.zh_font_size,p.jp_font_size=_cl(p.zh_font_size+zd,12,60),_cl(p.jp_font_size+jd,10,44)
    self._rnd(); self.profile_changed.emit()
  def set_click_through(self,en,emit_signal=True):
    s=self; s.config.click_through=en
    if en: s._hovered=False; s._tl(False)
    h=int(s.winId()); ex=_u.GetWindowLongW(h,-20)
    _u.SetWindowLongW(h,-20,(ex|0x80020) if en else (ex&~0x20)); s.update()
    if emit_signal: s.lock_toggled.emit(en)
  def clear_captions(self):
    if self._items: self._items.clear(); self._rnd()
  def update_caption(self,it):
    s=self
    for i,x in enumerate(s._items):
      if x.id==it.id: s._items[i]=it; break
    else: s._items.append(it)
    s._items=s._items[-_cl(s.config.max_lines,1,3):]; s._rnd()

  def _rnd(self):
    s=self; c=s.config; p,m,mk=s.active_profile(),c.display_mode,_cl(c.max_lines,1,3); ls=[]
    if not s._items:
      ls.append(("LiveJP Caption 已就緒",p.jp_font_size,True,"#FFF",.95))
      if m=="both": ls.append((" ",p.zh_font_size,True,"#FFF",0.))
    else:
      def push(jp,zh,a):
        if m!="zh_only": ls.append((jp or " ",p.jp_font_size,True,"#F3F4F6",a if jp else 0.))
        if m!="jp_only": ls.append((zh or " ",p.zh_font_size,True,"#FFF",a if zh else 0.))
      for _ in range(max(0,mk-len(s._items))): push("","",0.)
      for i,it in enumerate(s._items): push(it.jp,it.zh,1. if i==len(s._items)-1 else .78)
    s._gd(lambda:(s.setFixedWidth(max(280,p.width)),s._sw.set_content(ls,c.font_family),
                  s.adjustSize(),s.setMinimumWidth(280),s.setMaximumWidth(16777215),s._pc()))

  def apply_tracked_window(self,win):
    s=self; s._win=win; c=s.config
    if not win or not c.auto_track_chrome or s._drag_offset is not None or App.mouseButtons()!=_NB: return
    mc=win.is_fullscreen!=s._fs; s._fs=win.is_fullscreen
    p=s.active_profile(); wl,wt,ww,wh,wb,dpr=s._wr(win); lk=c.lock_video_bottom_center
    if lk and not win.is_fullscreen and ww>=1020 and (now:=time.monotonic())-s._tc>=1.:
      s._tc=now
      if (det:=detect_chrome_layout_mode(win,dpr)) is not None:
        if det==s._lay: s._pend,s._hits=None,0
        elif det==s._pend:
          s._hits+=1
          if s._hits>=2: s._lay,s._pend,s._hits=det,None,0
        else: s._pend,s._hits=det,1
    std=lk and not win.is_fullscreen and s._lay=="standard" and ww>=1020
    vw=max(480,ww-454) if std else ww; tw=min(max(280,p.width),max(280,vw-(32 if std else 24)))
    if abs(s.width()-tw)>4 or mc: s._gd(lambda:(s.resize(tw,s.height()),s._rnd()))
    h=s.height()
    if lk:
      if win.is_fullscreen: cx,ty=wl+ww//2,wb-h-28
      elif std: cx,ty=wl+24+vw//2,min(wb-36,wt+132+int(vw*9/16))-h-12
      else: cx,ty=wl+ww//2,(wt+int(wh*.865) if wh>500 else wb-24)-h-12
    else: cx,ty=wl+int(ww*p.offset_x_ratio),wb-h-p.bottom_margin
    tx,ty=cx-s.width()//2,max(wt+6,ty)
    if abs(s.x()-tx)>3 or abs(s.y()-ty)>3: s.move(tx,ty)

  def _sg(self):
    s=self; p=s.active_profile(); w=s.width(); p.x,p.y,p.width=s.x(),s.y(),max(280,w)
    if s.config.auto_track_chrome and s._win:
      wl,_,ww,wh,wb,_=s._wr(s._win)
      p.offset_x_ratio=_cl(round((s.x()+w/2-wl)/ww,4),.05,.95)
      p.bottom_margin=_cl(int(wb-s.y()-s.height()),-80,wh-40)
    s.profile_changed.emit()

  def _ds(self,pos):
    if not self.config.click_through: self._drag_offset=pos-self.frameGeometry().topLeft()
  def _dm(self,pos):
    if self._drag_offset is not None: self.move(pos-self._drag_offset)
  def _de(self):
    s=self
    if s._drag_offset is not None: s._drag_offset=None; s.config.lock_video_bottom_center=False; s._sg()
  def paintEvent(self,_):
    s=self
    if s.config.click_through: return
    p=P(s); p.setRenderHint(_AA); pa=PP(); pa.addRoundedRect(s.rect().adjusted(1,1,-1,-1),10,10); p.fillPath(pa,C(0,0,0,1))
    if s._hovered: p.setPen(QPen(C(147,197,253,185),1.5,Q.PenStyle.DashLine)); p.drawPath(pa)
  def enterEvent(self,e):
    s=self
    if not s.config.click_through: s._hovered=True; s._tl(True); s._pc(); s.update()
    super().enterEvent(e)
  def leaveEvent(self,e):
    s=self
    if s._drag_offset is None and not s.rect().contains(s.mapFromGlobal(QCursor.pos())): s._hovered=False; s._tl(False); s.update()
    super().leaveEvent(e)
  def wheelEvent(self,e):
    s=self
    if not s.config.click_through and e.modifiers()&Q.KeyboardModifier.ControlModifier:
      if d:=e.angleDelta().y(): s.adjust_font_size(2 if d>0 else -2,1 if d>0 else -1)
      e.accept(); return
    super().wheelEvent(e)
  def resizeEvent(self,e):
    s=self; super().resizeEvent(e); s._pc()
    if not s._rsz and not s.config.click_through:
      s.active_profile().width=max(280,s.width())
      if App.mouseButtons()!=_NB: s._sg()
