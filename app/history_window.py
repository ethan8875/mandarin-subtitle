from pathlib import Path
from PySide6 import QtWidgets as W

class HistoryWindow(W.QWidget):
  def __init__(self):
    super().__init__()
    s=self; s.setWindowTitle("字幕歷史紀錄 — LiveJP Caption"); s.resize(680,480); s._r=[]
    s.setStyleSheet(
      "QWidget{background:#161922;color:#E5E7EB;font-family:'Microsoft JhengHei UI'}"
      "QPlainTextEdit,QPushButton{border-radius:6px;font-size:13px}"
      "QPlainTextEdit{background:#0F1117;color:#F3F4F6;border:1px solid #2D3343;padding:8px}"
      "QPushButton{background:#2563EB;color:#FFF;border:none;padding:6px 14px}"
      "QPushButton:hover{background:#1D4ED8}#s{background:#374151}#s:hover{background:#4B5563}")
    lay=W.QVBoxLayout(s); s.text_edit=te=W.QPlainTextEdit(); te.setReadOnly(True); lay.addWidget(te)
    row=W.QHBoxLayout(); row.addStretch()
    for t,sec,cb in (("清空紀錄",1,s.clear),("匯出 .txt",1,s._txt),("匯出 .srt",0,s._srt)):
      b=W.QPushButton(t); b.clicked.connect(cb)
      if sec: b.setObjectName("s")
      row.addWidget(b)
    lay.addLayout(row)

  def add_record(self,it):
    if not it.is_final: return
    te=self.text_edit
    if it.is_refinement:
      for i,r in enumerate(self._r):
        if r.id==it.id: self._r[i]=it; break
      te.appendPlainText(f"[{it.timestamp}] 修正前句 → {it.zh}\n")
    else:
      self._r.append(it)
      te.appendPlainText(f"[{it.timestamp}] {it.jp}"+(f"\n    → {it.zh}" if it.zh else "")+"\n")
    sb=te.verticalScrollBar(); sb.setValue(sb.maximum())

  def clear(self): self._r.clear(); self.text_edit.clear()
  def _sv(self,t,fn,flt): return W.QFileDialog.getSaveFileName(self,t,str(Path.home()/"Desktop"/fn),flt)[0]

  def _txt(self):
    if p:=self._sv("匯出字幕紀錄","livejp_captions.txt","Text Files (*.txt)"):
      Path(p).write_text("\n".join(x for r in self._r for x in ([f"[{r.timestamp}] {r.jp}"]+([f"  {r.zh}"] if r.zh else []))),"utf-8")

  @staticmethod
  def _sec_to_srt_time(s):
    t=int(s); return f"{t//3600:02d}:{(t//60)%60:02d}:{t%60:02d},{int(round((s%1)*1000)):03d}"

  def _srt(self):
    if not (p:=self._sv("匯出 SRT 字幕檔","livejp_captions.srt","SubRip Subtitle (*.srt)")): return
    base,sc=None,[]
    for x in self._r:
      ps=x.timestamp.split(":"); s=int(ps[0])*3600+int(ps[1])*60+int(ps[2]) if len(ps)==3 else 0
      if base is None: base=s
      sc.append((s-base)%86400)
    f=self._sec_to_srt_time
    bl=[f"{i+1}\n{f(sc[i])} --> {f(min(sc[i]+5.,max(sc[i]+1.5,sc[i+1] if i+1<len(sc) else sc[i]+3.5)))}\n"+"\n".join([x.jp]+([x.zh] if x.zh else [])) for i,x in enumerate(self._r)]
    Path(p).write_text("\n\n".join(bl)+"\n","utf-8")
