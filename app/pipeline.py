from collections import deque
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
import queue,re,threading,time
from app.asr import WhisperASR
from app.audio_capture import ChromeAudioCapture,LoopbackAudioCapture
from app.local_llm import VTUBER_PATCH_PATH,get_embedded_server,is_vtuber_patch_available
from app.translator import OllamaTranslator
from app.vad import AdaptiveVADSegmenter
_JA,_CJK,_EN,_NP=re.compile(r"[\u3040-\u309F\u30A0-\u30FF]"),re.compile(r"[\u4E00-\u9FFF]"),re.compile(r"[A-Za-z]{2,}"),re.compile(r"[\W_]+")
def detect_language_from_title(title):
 t=title.strip()
 if not t:return None
 if _JA.search(t):return "ja"
 if _CJK.search(t):return None
 ws=[w for w in _EN.findall(t) if w.lower() not in ("youtube","twitch","live","stream")]
 return "en" if len(ws)>=2 or sum(len(w) for w in ws)>=8 else None
@dataclass
class CaptionItem:
 id:int;timestamp:str;jp:str;zh:str;is_final:bool;asr_ms:int=0;translate_ms:int=0;is_refinement:bool=False
class CaptionPipeline:
 def __init__(s,config,glossary,on_caption,on_status):
  c=config;s.config,s.glossary,s.on_caption,s.on_status=c,glossary,on_caption,on_status
  s._run=s._pau=False;s._stop=threading.Event()
  s._fq=queue.Queue(6);s._plk,s._lpv,s._aev=threading.Lock(),None,threading.Event()
  s._llk,s._lpd,s._lev=threading.Lock(),[],threading.Event()
  s._lfi,s._ljp,s._pc,s._tit,s._dl,s._wu,s._last_final_jp_at=None,"",None,"",None,0.,("",0.)
  s._pm,s._pa,s._sig=None,False,(c.audio_mode,c.audio_device_index,c.target_app)
  s.vad=AdaptiveVADSegmenter("balanced",c.vad_threshold,c.vad_silence_sec)
  s.asr=WhisperASR(s._resolve_target_model(),c.whisper_device,c.whisper_compute_type,c.filter_singing_hallucinations)
  s.translator=OllamaTranslator(c.translator_backend,c.ollama_url,c.ollama_model,c.cloud_api_url,c.cloud_api_key,c.cloud_api_model,glossary,c.context_sentences,c.disable_thinking,c.retroactive_refine)
  s.translator.glossary_enabled=c.glossary_enabled;s._cap=s._ath=s._lth=None
 @property
 def is_running(s):return s._run
 @property
 def is_paused(s):return s._pau
 def _st(s,p):s.on_status(f"{p} | {s.asr.model_name} | {s.translator.active_model_label}")
 def _resolve_target_model(s):
  m=s.config.whisper_model
  return m if m!="auto" else ("kotoba-whisper" if s._dl=="ja" else "distil-whisper" if s._dl=="en" else "sensevoice-small")
 def set_auto_title(s,title):
  if not title or title==s._tit:return
  s._tit=s.translator.auto_title_hint=title;s._dl=detect_language_from_title(title)
  if s.config.whisper_model=="auto" and s._run and (t:=s._resolve_target_model())!=s.asr.model_name and t in ("kotoba-whisper","distil-whisper"):s._pm=t;s._aev.set()
 def _lang(s):return "ja" if s.asr.model_name=="kotoba-whisper" else ("en" if s.asr.model_name=="distil-whisper" else "auto")
 def set_paused(s,paused):
  s._pau=paused
  if paused:s.vad.reset();s._drn();s._pc=None;s._last_final_jp_at=("",0.);s.on_status("已暫停")
  else:s.on_status("運行中")
 def apply_config(s,cfg):
  prev_lora=s.config.vtuber_lora_enabled
  s.config=cfg;s.vad.set_speed("balanced");s.vad.set_threshold(cfg.vad_threshold);s.vad.set_silence_sec(cfg.vad_silence_sec)
  s.asr.filter_singing_hallucinations=cfg.filter_singing_hallucinations
  if (t:=s._resolve_target_model())!=s.asr.model_name:
   if s._run:s._pm=t;s._aev.set()
   else:s.asr.unload();s.asr.model_name=t
  elif s._pm and s._pm!=t:s._pm=None
  if (sg:=(cfg.audio_mode,cfg.audio_device_index,cfg.target_app))!=s._sig:
   s._sig=sg
   if s._run:s._pa=True;s._aev.set()
  tr=s.translator;prev_bk=tr.backend
  for k,a in (("backend","translator_backend"),("model","ollama_model"),("cloud_api_key","cloud_api_key"),("cloud_api_model","cloud_api_model"),("disable_thinking","disable_thinking"),("retroactive_refine","retroactive_refine"),("glossary_enabled","glossary_enabled")):setattr(tr,k,getattr(cfg,a))
  tr.context_size=max(0,cfg.context_sentences);tr.base_url,tr.cloud_api_url=cfg.ollama_url.rstrip("/"),cfg.cloud_api_url.rstrip("/")
  if prev_bk=="embedded" and tr.backend!="embedded":get_embedded_server().stop();tr.embedded_url=""
  elif tr.backend=="embedded":
   if prev_lora!=cfg.vtuber_lora_enabled:get_embedded_server().stop();tr.embedded_url=""
   if s._run:s._lev.set()
  if tr._h.maxlen!=(ml:=max(2,tr.context_size)):tr._h=deque(tr._h,maxlen=ml)
 def start(s):
  if s._run:return
  s._run,s._pau=True,False;s._stop.clear();s.vad.reset();s._drn();s._lfi,s._ljp,s._pc,s._last_final_jp_at=None,"",None,("",0.)
  s._ath=threading.Thread(target=s._aloop,name="ASRWorker",daemon=True)
  s._lth=threading.Thread(target=s._lloop,name="LLMWorker",daemon=True)
  s._ath.start();s._lth.start()
 def stop(s):
  s._run=False;s._stop.set();s._aev.set();s._lev.set()
  if s._cap:s._cap.stop();s._cap=None
  s._drn()
  for th in (s._ath,s._lth):
   if th and th.is_alive():th.join(3.)
  s.on_status("已停止")
 def _drn(s):
  while not s._fq.empty():
   with suppress(queue.Empty):s._fq.get_nowait()
  with s._plk:s._lpv=None
  with s._llk:s._lpd.clear()
 def _on_ck(s,ck):
  if s._pau or s._stop.is_set() or time.monotonic()<s._wu:return
  for ev in s.vad.feed_events(ck):
   if ev.is_final:
    with s._plk:
     if s._lpv and s._lpv.utterance_id==ev.utterance_id:s._lpv=None
    if s._fq.full():
     with suppress(queue.Empty):s._fq.get_nowait()
    with suppress(queue.Full):s._fq.put_nowait(ev)
   elif s._fq.empty():
    with s._plk:s._lpv=ev
   s._aev.set()
 def _pop(s):
  with suppress(queue.Empty):return s._fq.get_nowait()
  if not s._fq.empty():return None
  with s._plk:ev,s._lpv=s._lpv,None;return ev
 def _scap(s):
  if s._cap:s._cap.stop();s._cap=None
  c=s.config
  if c.audio_mode=="chrome_only":
   tg="自動影片視窗" if c.target_app=="auto" else c.target_app.replace(".exe","")
   s._cap=ChromeAudioCapture(s._on_ck,s.on_status,c.target_app)
  else:
   s._cap,tg=LoopbackAudioCapture(s._on_ck,c.audio_device_index,s.on_status),"系統音訊"
  s._wu=time.monotonic()+.5;s._cap.start();return tg
 def _reuse(s,ev):
  c=s._pc
  if not c or ev.was_forced_split or c[0]!=ev.utterance_id or len(c[2])<4:return None
  sv=s.asr.model_name=="sensevoice-small";d=ev.active_speech_ms-c[1]
  return c[2:] if 0<=d<=(160 if sv else 128) and (sv or c[3]>=-.35) else None
 def _dedup_final(s,tx,now=None):
  now=time.monotonic() if now is None else now;pt,p0=s._last_final_jp_at
  if pt and now-p0<=6.:
   np=_NP.sub("",pt).lower();ix=[i for i,ch in enumerate(tx) if not _NP.match(ch)];nc="".join(tx[i].lower() for i in ix)
   if not nc or np.endswith(nc):return None
   if (k:=next((k for k in range(min(len(np),len(nc)),3,-1) if np.endswith(nc[:k])),0)) and len(nc)-k>=2:tx=tx[ix[k]:]
  s._last_final_jp_at=(tx,now);return tx
 def _aloop(s):
  CI,t=CaptionItem,s._resolve_target_model();s.on_status(f"載入({t})...")
  try:
   if s.asr.model_name!=t:s.asr.reload(t,s.on_status)
   else:s.asr.load(s.on_status)
  except Exception as e:s.on_status(f"載入失敗:{e}");s._run=False;return
  if s._stop.is_set():return
  s._st(f"運行({s._scap()})")
  while not s._stop.is_set():
   if s._pm is not None:
    m,s._pm=s._pm,None;s.on_status(f"切換({m})...")
    try:s._drn();s._pc=None;s.asr.reload(m,s.on_status);s._st("已切換模型")
    except Exception as e:s.on_status(f"切換失敗:{e}")
    continue
   if s._pa:
    s._pa=False;s.vad.reset();s._drn();s._pc=None;s._st(f"已切換({s._scap()})");continue
   if (ev:=s._pop()) is None:s._aev.wait(.15);s._aev.clear();continue
   if s._pau:continue
   ip,uid=not ev.is_final,ev.utterance_id
   if ip and not s._fq.empty():continue
   try:
    ts=datetime.now().strftime("%H:%M:%S");ru=None if ip else s._reuse(ev)
    if ru:tx,lp,lg,ms=ru;s._pc=None
    else:
     if not ip and s._pc and s._pc[0]<=uid:s._pc=None
     r=s.asr.transcribe(ev.audio,s._ljp[-40:],s.glossary.get_hotwords(s._tit),ip,s._lang())
     if r.filtered or not r.text:continue
     lg,lp,ms=r.language,r.avg_logprob,r.elapsed_ms
     tx=s.glossary.correct_jp_text(r.text) if lg=="ja" else r.text
    if ip:
     s._pc=(uid,ev.active_speech_ms,tx,lp,lg,ms)
     if lg in ("ja","en"):s.vad.set_hangover_hint(tx,uid,True,lg)
     if s.config.display_mode!="zh_only":s.on_caption(CI(uid,ts,tx,"",False,ms))
     continue
    if (tx:=s._dedup_final(tx)) is None:continue
    if s.config.whisper_model=="auto" and s.asr.model_name=="sensevoice-small" and lg in ("ja","en"):
     s._dl=lg;s._pm="kotoba-whisper" if lg=="ja" else "distil-whisper";s._aev.set()
    s._ljp=tx;lg in ("ja","en") and s.vad.set_hangover_hint(tx,uid,False,lg)
    if s.config.display_mode=="jp_only":dn=CI(uid,ts,tx,"",True,ms);s._lfi=dn;s.on_caption(dn);continue
    s.on_caption(CI(uid,ts,tx,"",False,ms));mk=max(1,min(3,s.config.max_lines))
    with s._llk:
     s._lpd.append((uid,ts,tx,lg,ms,lp<-.55))
     if len(s._lpd)>mk:s._lpd=s._lpd[-mk:]
    s._lev.set()
   except Exception as e:s.on_status(f"辨識錯:{e}")
 def _ensure_embedded(s):
  if s.translator.backend!="embedded":return True
  srv=get_embedded_server()
  lora=VTUBER_PATCH_PATH if (s.config.vtuber_lora_enabled and is_vtuber_patch_available()) else None
  tgt=str(lora) if lora else ""
  if srv.is_alive() and s.translator.embedded_url and srv._active_lora==tgt:return True
  try:s.translator.embedded_url=srv.start(s.on_status,lora_path=lora);return True
  except Exception as e:s.on_status(f"內建翻譯失敗:{e}");return False
 def _lloop(s):
  CI=CaptionItem
  if s.translator.backend=="embedded":s._ensure_embedded()
  while not s._stop.is_set():
   if s.translator.backend=="embedded" and not s.translator.embedded_url:
    if not s._ensure_embedded():s._lev.wait(2.);s._lev.clear();continue
   with s._llk:jb=s._lpd.pop(0) if s._lpd else None
   if jb is None:s._lev.wait(.15);s._lev.clear();continue
   if s._pau:continue
   if s.translator.backend=="embedded" and not s._ensure_embedded():continue
   uid,ts,tx,_,ms,lc=jb
   try:
    op=lambda p:not s._stop.is_set() and s.on_caption(CI(uid,ts,tx,p,False,ms))
    zh,rf,tm=s.translator.translate_stream(tx,op,lc)
    if s.translator.last_error:
     s.on_status(f"翻譯錯:{s.translator.last_error}")
     continue
    if not zh:continue
    if rf and (lf:=s._lfi):s.on_caption(CI(lf.id,lf.timestamp,lf.jp,rf,True,lf.asr_ms,lf.translate_ms,True))
    dn=CI(uid,ts,tx,zh,True,ms,tm);s._lfi=dn;s.on_caption(dn)
    s.on_status(f"運行 | ASR {ms}ms + 翻譯 {tm}ms | {s.translator.active_model_label}")
   except Exception as e:s.on_status(f"翻譯錯:{e}")
