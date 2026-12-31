from contextlib import suppress
from dataclasses import dataclass
from math import ceil,gcd
from threading import Event,Thread
from time import monotonic as mo,sleep
import subprocess as sp,numpy as np
from app.config import BASE_DIR
from app.window_tracker import find_target_media_window as fc
try:import pyaudiowpatch as pa
except ImportError:pa=None
TARGET_SAMPLE_RATE,CHROME_HELPER_PATH=16000,BASE_DIR/"bin"/"chrome_audio.exe"
F32,F64,Z,A,C,sw=np.float32,np.float64,np.zeros,np.arange,np.ascontiguousarray,np.lib.stride_tricks.sliding_window_view
_pcm=lambda b:np.frombuffer(b,np.int16).astype(F32)/32768.
_a32=lambda a:np.asarray(a,F32)
_di=lambda d:(int(d["index"]),str(d["name"]),int(d["defaultSampleRate"]),max(1,int(d["maxInputChannels"])))
_dl=lambda p:p.get_default_wasapi_loopback()
@dataclass
class AudioDeviceInfo:
 index:int;name:str;sample_rate:int;channels:int;is_default:bool=False
class StreamingPolyphaseResampler:
 def __init__(s,src_rate,dst_rate=TARGET_SAMPLE_RATE,half_len=12,beta=8.,cutoff_scale=.94):
  sr,dr=int(src_rate),int(dst_rate);g=gcd(sr,dr);u,d=dr//g,sr//g;s.src_rate,s.dst_rate,s.up,s.down=sr,dr,u,d
  if u==d:return
  mr=max(u,d);nr=2*half_len*mr+1;t=ceil(nr/u);c=(nr-1)/2;k=A(nr,dtype=F64)-c;r=k/c
  w=np.i0(beta*np.sqrt(np.maximum(0,1-r*r)))/np.i0(beta);cf=.5*cutoff_scale/mr
  h=Z(u*t,F64);h[:nr]=2*cf*np.sinc(2*cf*k)*w;hp=h.reshape(t,u).T;hp/=hp.sum(1,keepdims=True)
  s._hp,s._t,s._p,s._s,s._ph=C(hp[:,::-1],F32),t,t-1,Z(t-1,F32),0
 def process(s,x):
  u,d=s.up,s.down
  if u==d or not x.size:return _a32(x)
  b=np.concatenate((s._s,_a32(x)));tu=x.size*u;pos=A(s._ph,tu,d,dtype=np.int64);s._s=b[-s._p:].copy()
  if not pos.size:s._ph-=tu;return np.empty(0,F32)
  w=sw(b,s._t)[pos//u];s._ph=int(pos[-1]+d-tu)
  return (w@s._hp[0] if u==1 else np.einsum("ij,ij->i",w,s._hp[pos%u])).astype(F32,copy=False)
def list_loopback_devices():
 if not pa:return []
 dv,p,di=[],pa.PyAudio(),-1
 try:
  with suppress(Exception):di=int(_dl(p)["index"])
  for d in p.get_loopback_device_info_generator():x=_di(d);dv.append(AudioDeviceInfo(*x,x[0]==di))
 finally:p.terminate()
 return dv
class _Cap:
 _tn,active_device_name="AudioCapture",""
 def __init__(s,on_audio_chunk,on_error=None):s.on_audio_chunk,s.on_error,s._e,s._t=on_audio_chunk,on_error,Event(),None
 def start(s):
  if s._t and s._t.is_alive():return
  s._e.clear();s._t=Thread(target=s._run,name=s._tn,daemon=True);s._t.start()
 def stop(s):
  s._e.set()
  if s._t and s._t.is_alive():s._t.join(2)
 def _err(s,m):s.on_error and s.on_error(m)
class ChromeAudioCapture(_Cap):
 _tn,active_device_name,_p="ProcessAudioCapture","應用程式專屬音訊",None
 def __init__(s,on_audio_chunk,on_error=None,target_process="auto"):super().__init__(on_audio_chunk,on_error);s.target_process=target_process
 def _kill(s):
  if s._p:
   with suppress(Exception):s._p.kill()
   s._p=None
 def stop(s):s._e.set();s._kill();super().stop()
 def _run(s):
  h=CHROME_HELPER_PATH
  if not h.exists():return s._err(f"無:{h}")
  ev,cb,P=s._e.is_set,s.on_audio_chunk,sp.PIPE
  while not ev():
   w=fc(s.target_process)
   if not w or w.pid<=0:s._err("等待影片視窗...");sleep(1.2);continue
   s.active_device_name=w.process_name or "影片視窗"
   try:s._p=sp.Popen([str(h),str(w.pid)],stdout=P,stderr=P,creationflags=0x08000000)
   except Exception as e:s._err(f"{e}");sleep(2);continue
   if not (so:=s._p.stdout):break
   pid,chk=w.pid,mo()
   while not ev():
    if (now:=mo())-chk>=1.5:
     chk=now
     if (cw:=fc(s.target_process)) and cw.pid>0 and cw.pid!=pid:break
    if not (raw:=so.read(2048)):break
    if (n:=len(raw)&~1):cb(_pcm(raw[:n]))
   s._kill()
   if not ev():sleep(.8)
ProcessAudioCapture=ChromeAudioCapture
class LoopbackAudioCapture(_Cap):
 def __init__(s,on_audio_chunk,device_index=None,on_error=None):super().__init__(on_audio_chunk,on_error);s.device_index=device_index
 def _run(s):
  if not pa:return s._err("無PyAudio")
  p,st,ev,cb,di=pa.PyAudio(),None,s._e.is_set,s.on_audio_chunk,s.device_index
  try:
   i,nm,sr,ch=_di(p.get_device_info_by_index(di) if di is not None else _dl(p))
   s.active_device_name=nm;fb=max(512,int(sr*.064));st=p.open(format=pa.paInt16,channels=ch,rate=sr,input=True,input_device_index=i,frames_per_buffer=fb);rs=StreamingPolyphaseResampler(sr)
   while not ev():
    try:raw=st.read(fb,exception_on_overflow=False)
    except Exception as e:
     if not ev():s._err(f"{e}")
     break
    a=_pcm(raw);a=a.reshape(-1,ch).mean(1) if ch>1 else a
    if (o:=rs.process(a)).size:cb(o)
  except Exception as e:s._err(f"{e}")
  finally:
   if st:
    with suppress(Exception):st.stop_stream();st.close()
   p.terminate()
