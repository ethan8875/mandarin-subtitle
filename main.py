import ctypes,os,sys,time

SINGLE_INSTANCE_MUTEX_NAME="Local\\LiveJPCaption_SingleInstance_Mutex"
SETTINGS_WINDOW_TITLE="LiveJP Caption — 控制與設定面板"

def _acquire_single_instance_mutex():
  k,u=ctypes.windll.kernel32,ctypes.windll.user32
  h=k.CreateMutexW(None,False,SINGLE_INSTANCE_MUTEX_NAME)
  if k.GetLastError()==183:
    if h: k.CloseHandle(h)
    if w:=u.FindWindowW(None,SETTINGS_WINDOW_TITLE): u.ShowWindow(w,9); u.SetForegroundWindow(w)
    return None
  return h

from PySide6.QtCore import QObject,QTimer,Signal
from PySide6.QtGui import QAction,QColor as C,QIcon,QPainter,QPixmap
from PySide6.QtWidgets import QApplication as App,QMenu,QSystemTrayIcon as Tray
from app.asr import register_cuda_dlls
from app.config import AppConfig
from app.glossary import GlossaryManager
from app.history_window import HistoryWindow
from app.hotkeys import GlobalHotkeyManager
from app.overlay import OverlayWindow
from app.pipeline import CaptionPipeline
from app.settings_window import SettingsWindow
from app.window_tracker import clean_stream_title as ct,find_target_chrome_window as fw,is_watching_stream_foreground as wf

class PipelineBridge(QObject):
  caption_received,status_received=Signal(object),Signal(str)

def _create_app_icon():
  px=QPixmap(64,64); px.fill(C(0,0,0,0))
  p=QPainter(px); p.setRenderHint(QPainter.RenderHint.Antialiasing)
  p.setBrush(C("#2563EB")); p.setPen(C("#93C5FD")); p.drawRoundedRect(4,4,56,56,14,14)
  p.setPen(C("#FFF")); f=p.font(); f.setPointSize(22); f.setBold(True); p.setFont(f)
  p.drawText(px.rect(),0x84,"訳"); p.end(); return QIcon(px)

def main():
  mh=_acquire_single_instance_mutex()
  if mh is None: return 0
  register_cuda_dlls()
  app=App(sys.argv); app.setQuitOnLastWindowClosed(False)
  ic=_create_app_icon(); app.setWindowIcon(ic); cfg=AppConfig.load()
  gd=cfg.resolved_glossary_dir(); gd.mkdir(parents=True,exist_ok=True)
  if not any(gd.glob("*.xlsx")):
    from scripts.build_glossary import build_glossary_excel
    build_glossary_excel(gd/"vtuber_glossary.xlsx")

  gl,br=GlossaryManager(gd),PipelineBridge()
  ov,sw,hw=OverlayWindow(cfg),SettingsWindow(cfg),HistoryWindow()
  pl=CaptionPipeline(cfg,gl,br.caption_received.emit,br.status_received.emit)
  st,pid,show=[0,0,0.],os.getpid(),lambda w:(w.show(),w.raise_())

  def on_cap(it):
    st[2],st[1]=time.monotonic(),0; ov.update_caption(it); hw.add_record(it)
    if not st[0] and (not cfg.hide_when_not_watching or wf(pid)) and not ov.isVisible(): ov.show()

  def t_run():
    if pl.is_running: pl.stop(); sw.set_running_state(False); ov.hide()
    else: gl.load(); pl.apply_config(cfg); pl.start(); sw.set_running_state(True,False)

  def t_pau():
    if not pl.is_running: return
    np=not pl.is_paused; pl.set_paused(np); sw.set_running_state(True,np)
    if np: ov.hide()

  def t_vis():
    v=ov.isVisible(); st[0],st[1]=v,not v; ov.hide() if v else ov.show()

  t_lk=lambda:ov.set_click_through(not cfg.click_through)
  for sg,fn in (
    (br.caption_received,on_cap),(br.status_received,sw.set_status),(sw.start_stop_requested,t_run),
    (sw.pause_requested,t_pau),(sw.config_updated,lambda:(pl.apply_config(cfg),ov.apply_config(cfg))),
    (sw.open_history_requested,lambda:show(hw)),(sw.toggle_overlay_requested,t_vis),
    (ov.lock_toggled,lambda lk:(sw.set_click_through_checked(lk),cfg.save())),
    (ov.profile_changed,lambda:(sw.sync_profiles_from_config(),cfg.save())),
  ): sg.connect(fn)

  def on_tick():
    if w:=fw():
      if t:=ct(w.title): pl.set_auto_title(t)
      ov.apply_tracked_window(w)
    if st[0] or ov._drag_offset is not None: return
    if cfg.hide_when_not_watching and not wf(pid):
      st[2],st[1]=0.,0; ov.hide(); ov.clear_captions(); return
    if ov._hovered: return
    rec=st[2]>0 and time.monotonic()-st[2]<=max(2.,float(cfg.idle_hide_seconds))
    s=bool(st[1]) or (pl.is_running and not pl.is_paused and rec)
    if s!=ov.isVisible(): ov.show() if s else ov.hide()

  tm=QTimer(); tm.setInterval(200); tm.timeout.connect(on_tick); tm.start()
  hk=GlobalHotkeyManager(); app.installNativeEventFilter(hk)
  for sp,fn in ((cfg.hotkey_toggle_pause,t_pau),(cfg.hotkey_toggle_hide,t_vis),(cfg.hotkey_toggle_lock,t_lk)): hk.register(sp,fn)

  def quit_app(): tm.stop(); hk.unregister_all(); pl.stop(); cfg.save(); tr.hide(); app.quit()
  tr=Tray(ic,app); tr.setToolTip("LiveJP Caption"); mn=QMenu()
  for tx,fn in (("開啟設定面板",lambda:show(sw)),("顯示 / 隱藏字幕",t_vis),("暫停 / 繼續",t_pau),
                ("鎖定 / 解鎖點擊穿透",t_lk),("字幕歷史紀錄",lambda:show(hw)),(None,None),("結束程式",quit_app)):
    if tx is None: mn.addSeparator()
    else: a=QAction(tx,mn); a.triggered.connect(fn); mn.addAction(a)
  tr.setContextMenu(mn); tr.activated.connect(lambda r:show(sw) if r==Tray.ActivationReason.DoubleClick else None)
  tr.show(); show(sw); sw.activateWindow()
  if cfg.auto_start: QTimer.singleShot(200,t_run)
  return app.exec()

if __name__=="__main__":
  try: sys.exit(main())
  except Exception:
    import traceback; from pathlib import Path
    (Path(__file__).resolve().parent/"error.log").write_text(traceback.format_exc(),"utf-8"); raise
