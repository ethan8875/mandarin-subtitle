from collections import deque
from dataclasses import dataclass
import urllib.request as ureq,numpy as np
from app.config import BASE_DIR

SILERO_MODEL_PATH=BASE_DIR/"models"/"silero_vad.onnx"
SILERO_DOWNLOAD_URL="https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"
SAMPLE_RATE=SR=16000;FRAME_SAMPLES=FS=512;CONTEXT_SAMPLES=CS=64;PRE_ROLL_FRAMES=PR=18
F32,_cat,_z=np.float32,np.concatenate,np.zeros
_HANN,_TH=np.hanning(FS).astype(F32),float(np.tanh(1.15))
_rms=lambda a:float(np.sqrt(np.mean(a*a)))
_RULES={
 "ja":(tuple("。 ！ ？ ! ? ね よ な た だ です ます かな よね ぞ わ 草 じゃん でしょ かも".split()),
       tuple("、 けど けれど けどさ から ので のに って けども だし てさ てね".split()),10,13),
 "en":((".","!","?"),(","," but"," because"," so"," though"," right"," wait"),6,9),
}
SPEED_PRESETS={k:dict(zip(("silence_end_sec","max_speech_sec","min_speech_sec"),v)) for k,v in (("fast",(.24,3.6,.16)),("balanced",(.28,4.2,.16)),("complete",(.5,6.5,.25)))}

@dataclass
class VADEvent:
 utterance_id:int;audio:np.ndarray;is_final:bool;active_speech_ms:int=0;was_forced_split:bool=False

class AdaptiveVADSegmenter:
 def __init__(s,speed="balanced",threshold=.38,silence_end_sec=.45):
  s.threshold=threshold;s.speed=speed if speed in SPEED_PRESETS else "balanced"
  s.base_silence_sec=max(.2,min(1.,float(silence_end_sec)))
  s._ss,s._in=None,set();s._init_silero()
  s._nid,s._cid,s._rg,s._fr,s._sc,s._ac=1,0,deque(maxlen=PR),[],[],[]
  s.reset()

 def _init_silero(s):
  try:
   import onnxruntime as ort
   mp=SILERO_MODEL_PATH
   if not mp.exists():mp.parent.mkdir(parents=True,exist_ok=True);ureq.urlretrieve(SILERO_DOWNLOAD_URL,str(mp))
   o=ort.SessionOptions();o.inter_op_num_threads=o.intra_op_num_threads=1
   s._ss=ort.InferenceSession(str(mp),providers=["CPUExecutionProvider"],sess_options=o)
   s._in={i.name for i in s._ss.get_inputs()}
  except Exception:s._ss,s._in=None,set()

 def set_speed(s,speed):
  if speed in SPEED_PRESETS:s.speed=speed
 def set_threshold(s,threshold):s.threshold=max(.1,min(.95,float(threshold)))
 def set_silence_sec(s,sec):s.base_silence_sec=max(.2,min(1.,float(sec)))

 def set_hangover_hint(s,text_jp,utterance_id=0,is_preview=False,language="ja"):
  t=text_jp.strip()
  if not t:s._hv=None;return
  lg="en" if language=="en" else "ja";ce,cl,cm,lm=_RULES[lg]
  ck=t.lower() if lg=="en" else t;sz=len(ck.split()) if lg=="en" else len(ck)
  if ck.endswith(ce):
   s._hv=max(.16,s.base_silence_sec-.14)
   if is_preview and utterance_id and sz>=cm:s._cs=utterance_id
  elif ck.endswith(cl):
   s._hv=max(.16,s.base_silence_sec-.12)
   if is_preview and utterance_id and sz>=lm:s._cs=utterance_id
  else:s._hv=None

 def _clr(s):
  s._fr.clear();s._sc.clear();s._ac.clear()
  s._sp=s._sl=s._lp=s._cs=0;s._li=-1;s._hv=None

 def reset(s):
  s._h,s._c,s._x,s._rs=_z((1,1,128),F32),_z((1,1,128),F32),_z(CS,F32),_z(0,F32)
  s._rg.clear();s._clr();s._sn,s._on,s._id,s._rr,s.last_prob,s.last_rms=PR,False,0,.06,0.,0.
  s._hr=s._hd=0;s._hl=-1.

 def _hp(s,f,r,p):
  sth=max(.15,s.threshold-.05)
  if r<.012 or p>=sth:s._hr=s._hd=0;s._hl=-1.;return p
  x=f-float(f.mean());F=np.fft.rfft(x*_HANN);P=F.real*F.real+F.imag*F.imag;sp=P[10:177];es=float(sp.sum())+1e-12
  if es/(float(P.sum())+1e-12)<.78:s._hr=s._hd=0;s._hl=-1.;return p
  kp=int(sp.argmax());pk=float(sp[max(0,kp-3):min(sp.size,kp+4)].sum())
  sf=float(np.exp(np.mean(np.log(sp+1e-12)))/(np.mean(sp)+1e-12))
  if pk/es>.975 or sf>.16:s._hr=s._hd=0;s._hl=-1.;return p
  A=np.fft.rfft(x,1024);ac=np.fft.irfft(A.real*A.real+A.imag*A.imag,1024)[16:49];bi=int(ac.argmax())
  if float(ac[bi])/(float(np.dot(x,x))+1e-12)<.62:s._hr=s._hd=0;s._hl=-1.;return p
  dn=float(ac[bi-1]-2*ac[bi]+ac[bi+1]) if 0<bi<32 else 0.
  d=.5*float(ac[bi-1]-ac[bi+1])/dn if dn<-1e-12 else 0.
  lg=16.+bi+d;dl=abs(lg-s._hl) if s._hl>0 else 0.
  if s._hl>0:
   if .04<dl<2.2:s._hd=min(6,s._hd+1)
   elif dl<=.02 or dl>=2.2:s._hd=max(0,s._hd-1)
  s._hl=lg;s._hr+=1;kth=max(.1,s.threshold-.14)
  return max(p,min(.95,sth+.09) if (s._hr>=4 and s._hd>=2) else (min(.9,kth+.04) if s._hd>=2 else p))

 def _prob(s,f):
  r=_rms(f);s.last_rms=r
  if r>.002:a=.25 if r>2.*s._rr else .04;s._rr=(1.-a)*s._rr+a*r
  g=min(6.,max(.25,.08/max(s._rr,.004)));g=min(g,.92/max(float(np.max(np.abs(f))),1e-6))
  vf=(np.tanh(f*(g*1.15))/_TH).astype(F32,copy=False)
  if s._ss is not None:
   try:
    inp=_cat([s._x,vf]).reshape(1,FS+CS).astype(F32);s._x=vf[-CS:].copy()
    if "state" in s._in:
     o,st=s._ss.run(None,{"input":inp,"state":_cat([s._h,s._c],0),"sr":np.array(SR,np.int64)})
     s._h,s._c=st[:1],st[1:2]
    else:o,s._h,s._c=s._ss.run(None,{"input":inp,"h":s._h,"c":s._c})
    s.last_prob=s._hp(f,r,float(o.reshape(-1)[0]));return s.last_prob
   except Exception:pass
  s.last_prob=min(1.,_rms(vf)*18.);return s.last_prob

 def _val(s,mi,anc):
  sc=s._sc;n=len(sc)
  lo,hi=(max(mi,s._li-3),min(n-2,s._li+9)) if (anc and s._li>=0) else (max(mi,n-13),n-2)
  if lo>hi:lo,hi=max(mi,n-13),n-2
  return n-1 if (lo>hi or n<3) else min(range(lo,hi+1),key=lambda t:.25*sc[t-1]+.5*sc[t]+.25*sc[t+1])

 def feed_events(s,chunk)->list[VADEvent]:
  if not chunk.size:return []
  pr=SPEED_PRESETS[s.speed]
  se=int((s._hv if s._hv is not None else s.base_silence_sec)*SR)
  mxs,mns,grd=int(pr["max_speech_sec"]*SR),int(pr["min_speech_sec"]*SR),int(.45*SR)
  mp,ms,mc=int(max(.16,s.base_silence_sec*.55)*SR),int(1.6*SR),int(1.35*SR)
  sth,kth=max(.15,s.threshold-.05),max(.1,s.threshold-.14)
  d=_cat([s._rs,chunk]) if s._rs.size else chunk;evs,off,tot=[],0,d.size
  while off+FS<=tot:
   f=d[off:off+FS];off+=FS;p=s._prob(f)
   sc=p*(s.last_rms/max(s._rr,.004));s._rg.append((f,sc))
   if not s._on:
    s._sn+=1
    if p>=sth:
     s._on,s._id,s._cid,s._nid,s._hv,s._cs,s._lp,s._li=True,0,s._nid,s._nid+1,None,0,0,-1
     tk=min(len(s._rg),max(2,min(PR,s._sn+2)));rs=list(s._rg)[-tk:]
     s._fr,s._sc,s._ac,s._sp,s._sl=[x[0] for x in rs],[x[1] for x in rs],[False]*(tk-1)+[True],FS,0
    elif p<.12:
     s._id+=1
     if s._id>=64:s._h.fill(0.);s._c.fill(0.);s._id=0
    else:s._id=0
    continue
   isp=p>=kth;s._fr.append(f);s._sc.append(sc);s._ac.append(isp)
   if isp:s._sp+=FS;s._sl=0
   else:s._sl+=FS
   cl=s._cs==s._cid and s._sp>=mc
   if s._sl>=se or (s._sp>=ms and s._sl>=mp):
    if s._sp>=mns:evs.append(VADEvent(s._cid,_cat(s._fr),True,s._sp*1000//SR,False))
    s._clr();s._on,s._sn=False,0
   elif cl or s._sp>=mxs:
    c=s._val(max(4,mns//FS),cl);ems=sum(s._ac[:c+1])*FS*1000//SR
    if ems>=int(pr["min_speech_sec"]*1000):evs.append(VADEvent(s._cid,_cat(s._fr[:c+1]),True,ems,True))
    cs=max(0,c-1);s._fr,s._sc,s._ac=s._fr[cs:],s._sc[cs:],s._ac[cs:]
    s._sp=sum(s._ac)*FS;ts=0
    for a in reversed(s._ac):
     if a:break
     ts+=FS
    s._sl,s._on,s._cid,s._nid,s._lp,s._li,s._hv,s._cs=ts,True,s._nid,s._nid+1,0,-1,None,0
   else:
    sec=s._sp/SR;iv=int((.45 if sec<1.5 else (.65 if sec<=2.8 else .85))*SR)
    if isp and not s._sl and s._hv is None and p>=kth+.08 and s._sp-s._lp>=iv and mxs-s._sp>=grd:
     s._lp,s._li=s._sp,len(s._fr)-1
     evs.append(VADEvent(s._cid,_cat(s._fr),False,s._sp*1000//SR,False))
  s._rs=d[off:];return evs

 def feed(s,chunk)->list[np.ndarray]:return [e.audio for e in s.feed_events(chunk) if e.is_final]
