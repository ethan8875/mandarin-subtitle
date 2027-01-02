import ctypes,os,sys,threading,time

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
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication as App,QMenu,QSystemTrayIcon as Tray
from app.asr import register_cuda_dlls
from app.config import AppConfig
from app.extension_bridge import get_extension_bridge
from app.glossary import GlossaryManager
from app.history_window import HistoryWindow
from app.hotkeys import GlobalHotkeyManager
from app.local_llm import get_embedded_server
from app.overlay import OverlayWindow
from app.pipeline import CaptionPipeline
from app.settings_window import SettingsWindow
from app.theme import create_brand_icon as _create_app_icon
from app.updater import apply_update_zip,check_for_update,relaunch_app
from app.window_tracker import clean_stream_title as ct,find_target_media_window as fw,is_watching_media_foreground as wf

class PipelineBridge(QObject):
  caption_received,status_received,update_found,update_done,update_failed=Signal(object),Signal(str),Signal(object),Signal(),Signal()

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
  ext=get_extension_bridge(); ext.start()
  pl=CaptionPipeline(cfg,gl,br.caption_received.emit,br.status_received.emit)
  st,pid,show=[0,0,0.],os.getpid(),lambda w:(w.show(),w.raise_())

  def is_watching():
    if not wf(pid,cfg.target_app): return False
    if ext.is_connected() and ext.get_video_rect() is None:
      fg=ctypes.windll.user32.GetForegroundWindow()
      p_dw=ctypes.c_ulong(0); ctypes.windll.user32.GetWindowThreadProcessId(fg,ctypes.byref(p_dw))
      if int(p_dw.value)!=pid: return False
    return True

  def on_cap(it):
    st[2],st[1]=time.monotonic(),0; ov.update_caption(it); hw.add_record(it)
    if not st[0] and (not cfg.hide_when_not_watching or is_watching()) and not ov.isVisible(): ov.show()

  def t_run():
    if pl.is_running: pl.stop(); sw.set_running_state(False); ov.hide()
    else: gl.load(); pl.apply_config(cfg); pl.start(); sw.set_running_state(True,False)

  def t_pau():
    if not pl.is_running: return
    np=not pl.is_paused; pl.set_paused(np); sw.set_running_state(True,np)
    if np: ov.hide()

  def t_vis():
    v=ov.isVisible(); st[0],st[1]=v,not v; ov.hide() if v else ov.show()

  upd_busy=[False]
  def on_upd(info):
    if upd_busy[0] or not getattr(info,"update_zip_url",""): return
    upd_busy[0]=True
    def _run():
      try: apply_update_zip(info.update_zip_url,on_status=br.status_received.emit); br.update_done.emit()
      except Exception as e: upd_busy[0]=False; br.status_received.emit(f"更新失敗：{e}"); br.update_failed.emit()
    threading.Thread(target=_run,daemon=True).start()

  t_lk=lambda:ov.set_click_through(not cfg.click_through)
  for sg,fn in (
    (br.caption_received,on_cap),(br.status_received,sw.set_status),(br.update_found,sw.show_update_available),
    (br.update_failed,sw.reset_update_button),(sw.update_requested,on_upd),(sw.start_stop_requested,t_run),
    (sw.pause_requested,t_pau),(sw.config_updated,lambda:(pl.apply_config(cfg),ov.apply_config(cfg))),
    (sw.open_history_requested,lambda:show(hw)),(sw.toggle_overlay_requested,t_vis),
    (ov.lock_toggled,lambda lk:(sw.set_click_through_checked(lk),cfg.save())),
    (ov.profile_changed,lambda:(sw.sync_profiles_from_config(),cfg.save())),
  ): sg.connect(fn)

  def on_tick():
    sw.set_extension_connected(ext.is_connected())
    if w:=fw(cfg.target_app):
      if t:=ct(w.title): pl.set_auto_title(t)
      ov.apply_tracked_window(w,ext.get_video_rect())
    if st[0] or ov._drag_offset is not None: return
    if cfg.hide_when_not_watching and not is_watching():
      st[2],st[1]=0.,0; ov.hide(); ov.clear_captions(); return
    if ov._hovered: return
    rec=st[2]>0 and time.monotonic()-st[2]<=max(2.,float(cfg.idle_hide_seconds))
    s=bool(st[1]) or (pl.is_running and not pl.is_paused and rec)
    if s!=ov.isVisible(): ov.show() if s else ov.hide()

  tm=QTimer(); tm.setInterval(200); tm.timeout.connect(on_tick); tm.start()
  hk=GlobalHotkeyManager(); app.installNativeEventFilter(hk)
  for sp,fn in ((cfg.hotkey_toggle_pause,t_pau),(cfg.hotkey_toggle_hide,t_vis),(cfg.hotkey_toggle_lock,t_lk)): hk.register(sp,fn)

  mh_ref=[mh]
  def quit_app():
    tm.stop(); hk.unregister_all(); pl.stop(); ext.stop(); get_embedded_server().stop(); cfg.save(); tr.hide()
    if mh_ref[0]: ctypes.windll.kernel32.CloseHandle(mh_ref[0]); mh_ref[0]=None
    app.quit()
  br.update_done.connect(lambda:(relaunch_app(),quit_app()))
  tr=Tray(ic,app); tr.setToolTip("LiveJP Caption"); mn=QMenu()
  for tx,fn in (("開啟設定面板",lambda:show(sw)),("顯示 / 隱藏字幕",t_vis),("暫停 / 繼續",t_pau),
                ("鎖定 / 解鎖點擊穿透",t_lk),("字幕歷史紀錄",lambda:show(hw)),(None,None),("結束程式",quit_app)):
    if tx is None: mn.addSeparator()
    else: a=QAction(tx,mn); a.triggered.connect(fn); mn.addAction(a)
  tr.setContextMenu(mn); tr.activated.connect(lambda r:show(sw) if r==Tray.ActivationReason.DoubleClick else None)
  tr.show(); show(sw); sw.activateWindow()
  if cfg.auto_start: QTimer.singleShot(200,t_run)
  def _chk_upd():
    if info:=check_for_update(): br.update_found.emit(info)
  QTimer.singleShot(2000,lambda:threading.Thread(target=_chk_upd,daemon=True).start())
  return app.exec()

if __name__=="__main__":
  try: sys.exit(main())
  except Exception:
    import traceback; from pathlib import Path
    (Path(__file__).resolve().parent/"error.log").write_text(traceback.format_exc(),"utf-8"); raise
