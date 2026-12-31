import re
from PySide6.QtCore import Signal
from PySide6 import QtWidgets as W
from app.audio_capture import list_loopback_devices as ldev
from app.config import BASE_DIR
from app.translator import list_ollama_models as lol
_LP=re.compile(r"\s*\[Loopback\]\s*",re.I)
L,G,F,H,V,CB,SP=W.QLabel,W.QGroupBox,W.QFormLayout,W.QHBoxLayout,W.QVBoxLayout,W.QComboBox,W.QSpinBox

def _gd(fn):
  def w(s,*a):
    p,s._ld=s._ld,True
    try: return fn(s,*a)
    finally: s._ld=p
  return w

class AutoRefreshComboBox(CB):
  def __init__(s,f,p=None): super().__init__(p); s._f=f
  def showPopup(s): s._f(); super().showPopup()

class SettingsWindow(W.QWidget):
  start_stop_requested,pause_requested,config_updated=Signal(),Signal(),Signal()
  open_history_requested,toggle_overlay_requested=Signal(),Signal()
  def __init__(s,cfg):
    super().__init__()
    s.config,s._ld,s._b,s._ps=cfg,True,[],[]
    s.setWindowTitle("LiveJP Caption — 控制與設定面板"); s.resize(510,490)
    up,dn=((BASE_DIR/f"app/icons/arrow_{k}.svg").as_posix() for k in ("up","down"))
    S,R,E,D,A,B,P,K,X="QAbstractSpinBox","QRadioButton::indicator","QComboBox,QLineEdit","border:1px solid ","border-radius:","background:","padding:","color:","font-weight:"
    U,DW,T,C3,SC,Q,Z,RR,BT=f"{S}::up-",f"{S}::down-","QTabBar::tab","#4B5563","subcontrol-","QPushButton","border-","-right-radius:","button"
    D3,TP,GB,HV=f"1px solid {C3}","QTabWidget::pane","QGroupBox",":hover"
    s.setStyleSheet(f"""QWidget{{{B}#131620;{K}#E5E7EB;font-family:'Microsoft JhengHei UI';font-size:13px}}\
{T},{E},{S},{R},#st{{{B}#1C2030}}{TP},{GB},#st{{{D}#2A3042;{A}6px}}{TP}{{{P}6px}}\
{T}{{{K}#9CA3AF;{P}8px 18px;{Z}top-left-radius:6px;{Z}top{RR}6px;margin-right:2px}}{T}:selected{{{B}#2563EB;{K}#FFF;{X}600}}\
{GB}{{margin-top:10px;{P}12px 10px 10px;{X}600;{K}#93C5FD}}{GB}::title{{{SC}origin:margin;left:10px;{P}0 4px}}\
{E},{S}{{{A}5px;{K}#F9FAFB}}{E}{{{D}#374151;{P}5px 8px}}{S}{{{Z}{D3};{P}4px 24px 4px 8px;min-height:22px}}\
{U}{BT},{DW}{BT}{{{SC}origin:border;width:22px;{B}#2D364D;{Z}left:{D3}}}{U}{BT}{{{SC}position:top right;{Z}bottom:{D3};{Z}top{RR}4px}}\
{DW}{BT}{{{SC}position:bottom right;{Z}bottom{RR}4px}}{U}{BT}{HV},{DW}{BT}{HV}{{{B}#3B82F6}}\
{U}arrow,{DW}arrow{{width:10px;height:10px}}{U}arrow{{image:url("{up}")}}{DW}arrow{{image:url("{dn}")}}\
QRadioButton{{spacing:8px;{K}#F3F4F6}}{R}{{width:16px;height:16px;{A}9px;{Z}2px solid #9CA3AF}}{R}{HV}{{{Z}color:#60A5FA}}\
{R}:checked{{{Z}color:#3B82F6;{B}qradialgradient(cx:.5,cy:.5,radius:.5,stop:0 #111827,stop:.42 #111827,stop:.48 #FFF,stop:1 #FFF)}}\
{Q}{{{B}#2563EB;{K}#FFF;{Z}none;{A}6px;{P}7px 14px;{X}600}}{Q}{HV}{{{B}#1D4ED8}}\
#s{{{B}#374151;{X}500}}#s{HV}{{{B}{C3}}}#d{{{B}#DC2626}}#d{HV}{{{B}#B91C1C}}#st{{{P}8px 10px;{K}#A7F3D0}}""")
    rt=V(s); rt.setSpacing(10)
    s._sl=st=L("狀態：尚未啟動"); st.setObjectName("st"); st.setWordWrap(True); rt.addWidget(st)
    btns=H()
    for t,o,en,cb in (("▶ 啟動即時字幕","",1,s.start_stop_requested),("⏸ 暫停","s",0,s.pause_requested),
                      ("歷史紀錄","s",1,s.open_history_requested),("顯示/隱藏字幕","s",1,s.toggle_overlay_requested)):
      b=W.QPushButton(t); b.clicked.connect(cb)
      if o: b.setObjectName(o)
      else: s._bs=b
      if not en: b.setEnabled(False); s._bp=b
      btns.addWidget(b)
    rt.addLayout(btns)
    tb=W.QTabWidget(); tb.addTab(s._ai(),"辨識與翻譯"); tb.addTab(s._dp(),"字幕外觀與追蹤"); rt.addWidget(tb)
    tip=L(f"快捷鍵：  暫停/繼續 {cfg.hotkey_toggle_pause}  |  顯示/隱藏 {cfg.hotkey_toggle_hide}  |  鎖定/解鎖穿透 {cfg.hotkey_toggle_lock}")
    tip.setStyleSheet("color:#9CA3AF;font-size:12px"); rt.addWidget(tip); s._ld=False

  def _bn(s,sig,o,k,g): sig.connect(s._chg); s._b.append((o,k,g))
  def _ar(s,fn): c=AutoRefreshComboBox(fn); c.currentIndexChanged.connect(s._chg); return c
  def _grp(s,lay,t): g=G(t); fm=F(g); lay.addWidget(g); return fm
  def _cb(s,spec,o,k):
    c=CB()
    for x in spec.split("|"): p=x.split(":"); c.addItem(p[0],p[-1])
    c.setCurrentIndex(max(0,c.findData(getattr(o,k)))); s._bn(c.currentIndexChanged,o,k,c.currentData); return c
  def _sp(s,lo,hi,o,k):
    x=SP(); x.setRange(lo,hi); x.setValue(getattr(o,k)); s._bn(x.valueChanged,o,k,x.value); return x

  def _ai(s):
    w,c=W.QWidget(),s.config; lay=V(w); fm=s._grp(lay,"辨識與翻譯設定"); fm.setVerticalSpacing(14)
    ra,rl=s.refresh_audio_devices,s.refresh_ollama_models; s._dev=s._ar(ra)
    ds=W.QDoubleSpinBox(); ds.setRange(.2,1.); ds.setSingleStep(.05); ds.setDecimals(2); ds.setSuffix(" 秒"); ds.setValue(c.vad_silence_sec)
    s._bn(ds.valueChanged,c,"vad_silence_sec",lambda:round(ds.value(),2))
    for l,x in (("擷取音訊裝置：",s._dev),("語音辨識模型：",s._cb("large-v3-turbo|large-v3|sensevoice-small",c,"whisper_model")),
                ("辨識語言：",s._cb("自動:auto|日文:ja|英文:en",c,"asr_language")),("上下文記憶句數：",s._sp(0,8,c,"context_sentences")),("斷句延遲：",ds)): fm.addRow(l,x)
    br=H(); ro,s._rc,bg=W.QRadioButton("本機 Ollama"),W.QRadioButton("雲端 API"),W.QButtonGroup(s)
    for r in (ro,s._rc): bg.addButton(r); br.addWidget(r)
    (s._rc if c.translator_backend=="cloud_api" else ro).setChecked(True)
    ro.toggled.connect(lambda:(s._sb(),s._chg())); br.addStretch(); fm.addRow("翻譯引擎：",br)
    s._b.append((c,"translator_backend",lambda:"cloud_api" if s._rc.isChecked() else "ollama"))
    s._co=s._ar(rl); lo=L("Ollama 翻譯模型："); fm.addRow(lo,s._co); s._ol=(lo,s._co); s._b.append((c,"ollama_model",s._co.currentText)); s._cl=[]
    for lt,k,ph in (("API 網址：","cloud_api_url",""),("API Key：","cloud_api_key","填入 Gemini / OpenAI / Groq API Key"),("雲端模型：","cloud_api_model","")):
      ed,lb=W.QLineEdit(getattr(c,k)),L(lt); s._bn(ed.textChanged,c,k,lambda e=ed:e.text().strip())
      if ph: ed.setEchoMode(ed.EchoMode.Password); ed.setPlaceholderText(ph)
      s._cl+=[lb,ed]; fm.addRow(lb,ed)
    lay.addStretch(); ra(); rl(); s._sb(); return w

  def _dp(s):
    w,c=W.QWidget(),s.config; lay=V(w); fm=s._grp(lay,"字幕顯示與追蹤")
    fm.addRow("顯示內容：",s._cb("雙語:both|僅繁體中文:zh_only|僅原文:jp_only",c,"display_mode"))
    fm.addRow("同時保留句數：",s._sp(1,3,c,"max_lines")); cks=[]
    for x in "自動追蹤 Chrome 視窗:auto_track_chrome|鎖定在影片中央下方:lock_video_bottom_center|切換到非直播視窗時自動隱藏字幕:hide_when_not_watching|鎖定字幕點擊穿透:click_through".split("|"):
      t,k=x.split(":"); ck=W.QCheckBox(t); ck.setChecked(getattr(c,k)); s._bn(ck.stateChanged,c,k,ck.isChecked); fm.addRow("",ck); cks.append(ck)
    s._lv,s._ct=cks[1],cks[3]; fp=s._grp(lay,"全螢幕與視窗模式字體與高度")
    for ttl,pf,zlo,mhi in (("視窗模式：",c.windowed_profile,12,260),("全螢幕模式：",c.fullscreen_profile,14,300)):
      r=H()
      for l,lo,hi,k in (("中文",zlo,60,"zh_font_size"),("原文",10,44,"jp_font_size"),("距底部",0,mhi,"bottom_margin")):
        sp=s._sp(lo,hi,pf,k); s._ps.append((sp,pf,k)); r.addWidget(L(l)); r.addWidget(sp)
      fp.addRow(ttl,r)
    lay.addStretch(); return w

  @_gd
  def refresh_audio_devices(s):
    cb,c=s._dev,s.config; cb.clear(); cb.addItem("自動",("chrome_only",None)); sel=0
    for i,d in enumerate(ldev(),1):
      cb.addItem(_LP.sub("",d.name).strip(),("system",d.index))
      if c.audio_mode=="system" and c.audio_device_index==d.index: sel=i
    cb.setCurrentIndex(sel)
  @_gd
  def refresh_ollama_models(s):
    cb,c=s._co,s.config; cb.clear(); inst=lol(c.ollama_url); cb.addItems(inst or [c.ollama_model])
    if (i:=cb.findText(c.ollama_model))>=0: cb.setCurrentIndex(i)
    elif inst: cb.setCurrentIndex(0); c.ollama_model=inst[0]
  def set_running_state(s,run,paused=False):
    b=s._bs; b.setText("■ 停止翻譯" if run else "▶ 啟動即時字幕"); b.setObjectName("d" if run else "")
    s._bp.setEnabled(run); s._bp.setText("▶ 繼續" if run and paused else "⏸ 暫停")
    st=b.style(); st.unpolish(b); st.polish(b)
  def set_status(s,t): s._sl.setText(f"狀態：{t}")
  @_gd
  def set_click_through_checked(s,v): s._ct.setChecked(v)
  @_gd
  def sync_profiles_from_config(s):
    s._lv.setChecked(s.config.lock_video_bottom_center)
    for sp,pf,k in s._ps: sp.setValue(getattr(pf,k))
  def _sb(s):
    cl=s._rc.isChecked()
    [w.setVisible(v) for ws,v in ((s._ol,not cl),(s._cl,cl)) for w in ws]
  def _chg(s):
    if s._ld: return
    c=s.config
    if isinstance(d:=s._dev.currentData(),tuple) and len(d)==2: c.audio_mode,c.audio_device_index=d
    for o,k,g in s._b: setattr(o,k,g())
    c.save(); s.config_updated.emit()
