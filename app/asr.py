from dataclasses import dataclass
import gc,json,os,re,shutil,sys,tarfile,time,urllib.request as ureq,zlib
from pathlib import Path
import numpy as n
from app.config import BASE_DIR
_SN="sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
_SVD,_SVU=BASE_DIR/"models"/_SN,f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{_SN}.tar.bz2"
_M="faster-whisper-large-v3";_RP={"kotoba-whisper":"kotoba-tech/kotoba-whisper-v2.0-faster","distil-whisper":"Systran/faster-distil-whisper-large-v3","large-v3-turbo":f"mobiuslabsgmbh/{_M}-turbo","large-v3":f"Systran/{_M}"}
_HB={"ご覧いただきありがとうございました","ありがとうございました"}
_HE=_HB|{x+"。" for x in _HB}|set("んあうえお。")|set("おやすみなさい|お疲れ様でした|字幕|字幕作成|...|Thank you.|Thank you for watching.|Thanks for watching.|Thanks for watching!|you|You".split("|"))
_HS=tuple("ご視聴ありがとう|チャンネル登録|高評価|視聴いただきありがとう|字幕は|提供でお送りしました|Amara.org|Subtitles by".split("|"))
rc=re.compile
_NT,_SG,_OP=rc(r"[♪♫♬♩🎵🎶]+"),rc(r"(.{2,10})\1{3,}"),rc(r"^[\s/\\.,。、!！?？…・\-_~～]+$")
_ST,_LT,_NS=rc(r"<\|[^|]+\|>"),rc(r"<\|(ja|en|zh|ko|yue)\|>"),rc(r"<\|(BGM|nospeech|Applause)\|>")
F,FF,M,P,C,A,sw=n.float32,n.fft,n.maximum,n.pad,n.concatenate,n.arange,n.lib.stride_tricks.sliding_window_view
_MC,_MEL={},{}
def _dl(u,d,on_status=None,label=""):
 tmp=Path(str(d)+".part");req=ureq.Request(u,headers={"User-Agent":"StreamCaption"})
 with ureq.urlopen(req,timeout=120) as r,open(tmp,"wb") as f:
  tot=int(r.headers.get("Content-Length") or 0);dn=0;lp=-1
  while ck:=r.read(262144):
   f.write(ck);dn+=len(ck)
   if on_status and tot>2*1048576:
    pc=int(dn*100/tot)
    if pc!=lp and pc%2==0:lp=pc;on_status(f"下載語音模型({label}) {pc}% ({dn//1048576}/{tot//1048576} MB)...")
 tmp.replace(d)
_ex=lambda *ps:all(p.exists() for p in ps)
_zr=lambda t:len(b)/max(1,len(zlib.compress(b))) if len(b:=t.encode())>23 else 1.
def _tri(b,p):l,c,r=p[:-2,None],p[1:-1,None],p[2:,None];return M(0,n.minimum((b-l)/M(c-l,1e-6),(r-b)/M(r-c,1e-6)))
def register_cuda_dlls():
 if sys.platform!="win32":return
 sp=Path(sys.prefix)/"Lib/site-packages"
 for p in ("nvidia/cublas/bin","nvidia/cudnn/bin","ctranslate2"):
  if (d:=sp/p).exists():
   try:os.add_dll_directory(str(d))
   except Exception:pass
   os.environ["PATH"]=f"{d};{os.environ.get('PATH','')}"
def enhance_voice_for_asr(audio_16k,sr=16000,target_db=-21.4,boost_db=2.,knee_db=8.,ratio=3.5):
 x=n.array(audio_16k,F);sz=x.size
 if sz<64:return x
 x-=x.mean();nd=sz+512;nf=next((b<<10 for b in (1,2,4,8,16,32,48,64,80,96,128) if b<<10>=nd),1<<(nd-1).bit_length());k=(nf,sr)
 if k not in _MC:
  f=FF.rfftfreq(nf,1/sr).astype(F)
  bp=(.25*(1-n.cos(n.pi*n.clip((f-65)/50,0,1)))*(1+n.cos(n.pi*n.clip((f-7200)/600,0,1)))).astype(F)
  bs=(n.sin(n.pi*n.clip((n.log(M(f,1))-7.313220387)/1.299282984,0,1))**2).astype(F)
  vb,hb=n.flatnonzero((f>=150)&(f<=4000)),n.flatnonzero((f>=2000)&(f<=6000))
  _MC[k]=(bp,bs,int(vb[0]),int(vb[-1])+1,int(hb[0]),int(hb[-1])+1)
 bp,bs,i0,i1,h0,h1=_MC[k];X=FF.rfft(x,nf);v=X[i0:i1];rms=(2*n.vdot(v,v).real/(nf*sz))**.5
 hi_r=float(n.vdot(X[h0:h1],X[h0:h1]).real/max(1e-12,n.vdot(X[i0:h1],X[i0:h1]).real))
 eb=boost_db*float(n.clip((.35-hi_r)/.2,0.,1.)) if boost_db>0 else 0.
 y=FF.irfft(X*(bp*(1+(10**(eb/20)-1)*bs) if eb>.05 else bp),nf)[:sz].astype(F)
 if rms<1e-4:return y
 xd=20*n.log10(rms);d,hw=xd-target_db,knee_db/2
 g=min(12.,-d)*(max(0.,(xd+60)/12) if xd<-48 else 1.) if d<-hw else (max(-12.,d/ratio-d) if d>hw else max(-12.,min(12.,(1/ratio-1)*((d+hw)**2)/(2*knee_db))))
 s=y*F(10**(g/20));ab=n.abs(s);ov=ab>.78
 if ov.any():s[ov]=n.sign(s[ov])*(.78+.14*n.tanh((ab[ov]-.78)/.14))
 return s
def _lmel(a,nm):
 if nm not in _MEL:
  w=n.hanning(401)[:-1,None];g=-2*n.pi*A(400)[:,None]*A(201)/400;L=n.linspace
  fr,mp=L(0,8000,201),L(0,45.245640471924965,nm+2)
  fp=n.where(mp<15,200/3*mp,1000*n.exp(.06875177742094912*(mp-15)))
  fb=(_tri(fr[None],fp)*(2/(fp[2:]-fp[:-2]))[:,None]).astype(F)
  _MEL[nm]=((w*n.cos(g)).astype(F),(w*n.sin(g)).astype(F),fb)
 dc,ds,fb=_MEL[nm];f=sw(P(P(a,(0,160)),200,"reflect"),400)[::160][:-1]
 r,i=f@dc,f@ds;ls=n.log10(M(fb@(r*r+i*i).T,1e-10))
 return (M(ls,ls.max()-8)+4)/4
def _rdir(name,on_status=None):
 if (p:=Path(name)).is_dir():return p
 rp=_RP.get(name,name);sl=rp.replace("/","--")
 sn,lc=Path.home()/f".cache/huggingface/hub/models--{sl}/snapshots",BASE_DIR/"models"/sl
 for d in (*(sorted(sn.iterdir(),reverse=True) if sn.is_dir() else ()),lc):
  if _ex(d/"model.bin",d/"tokenizer.json"):return d
 os.makedirs(lc,exist_ok=True);u=f"https://huggingface.co/{rp}/resolve/main/"
 for fn in "config.json model.bin tokenizer.json".split():
  if not (d:=lc/fn).exists():_dl(u+fn,d,on_status,name)
 if not (d:=lc/"preprocessor_config.json").exists():
  try:_dl(u+"preprocessor_config.json",d)
  except Exception:pass
 for vf in "vocabulary.json","vocabulary.txt":
  if (lc/vf).exists():break
  try:_dl(u+vf,lc/vf);break
  except Exception:pass
 return lc
def ensure_sensevoice_model(on_status=None):
 d=_SVD;mf,tf=d/"model.int8.onnx",d/"tokens.txt"
 if _ex(mf,tf):return mf,tf
 rt=BASE_DIR/"models";os.makedirs(rt,exist_ok=True);ac=rt/"sv.tar.bz2";_dl(_SVU,ac,on_status,"SenseVoice")
 try:
  with tarfile.open(ac,"r:bz2") as t:t.extractall(rt)
 finally:
  ac.unlink(missing_ok=True)
  for u in "model.onnx","export-onnx.py":(d/u).unlink(missing_ok=True)
  shutil.rmtree(d/"test_wavs",1)
 if not _ex(mf,tf):raise RuntimeError("SV失敗")
 return mf,tf
class _SV:
 def __init__(s,mp,tp):
  import onnxruntime as ort
  o=ort.SessionOptions();o.inter_op_num_threads=1;o.intra_op_num_threads=min(8,os.cpu_count() or 4)
  s.ss=ort.InferenceSession(str(mp),o,["CPUExecutionProvider"])
  mt=s.ss.get_modelmeta().custom_metadata_map;g=mt.get;fs=lambda k:n.fromstring(mt[k],F,-1,",")
  s.m,s.n,s.itn,s.sc=int(g("lfr_window_size",7)),int(g("lfr_window_shift",6)),int(g("with_itn",14)),1. if int(g("normalize_samples",0)) else 32768.
  s.nm,s.sd,s.lg=fs("neg_mean"),fs("inv_stddev"),{k[5:]:int(v) for k,v in mt.items() if k[:5]=="lang_"}
  s.au,s.tk=s.lg.get("auto",0),[l.rsplit(" ",1)[0] for l in tp.read_text("utf8").splitlines() if l.strip()]
  s.w=n.hamming(400).astype(F);pt=700*(n.exp(n.linspace(31.748698,2840.0377,82)/1127)-1)
  s.fbt=_tri(FF.rfftfreq(512,1/16000)[None],pt).T.astype(F)
 def decode(s,a,lg="auto"):
  w=a*s.sc;m,st=s.m,s.n
  if w.size<400:w=P(w,(0,400-w.size))
  f=sw(w,400)[::160];f=f-f.mean(1,keepdims=True);f[:,1:]-=.97*f[:,:-1];f[:,0]*=.03;f*=s.w
  fb=n.log(M((n.abs(FF.rfft(f,512))**2).astype(F)@s.fbt,1e-10))
  tl=len(fb);tlf=-(-tl//st);pl=m//2;fp=P(fb,((pl,max(0,(tlf-1)*st+m-tl-pl)),(0,0)),"edge")
  x=((fp[A(tlf)[:,None]*st+A(m)].reshape(tlf,-1)+s.nm)*s.sd).astype(F)[None]
  I=lambda v:n.array([v],n.int32)
  lg_out=s.ss.run(None,dict(x=x,x_length=I(tlf),language=I(s.lg.get(lg,s.au)),text_norm=I(s.itn)))[0][0]
  ids=n.argmax(lg_out,-1);kp=C(([True],ids[1:]!=ids[:-1])) if ids.size else n.zeros(0,bool)
  ei=n.flatnonzero(kp&(ids>0)&(ids<len(s.tk)));tk=[s.tk[ids[i]] for i in ei]
  ci=[i for i,t in zip(ei,tk) if not (t[:2]=="<|" and t[-2:]=="|>")]
  lp=-float(n.log(n.exp((r:=lg_out[ci])-r.max(-1,keepdims=True)).sum(-1)).mean()) if ci else -9.
  return "".join(tk).replace("\u2581"," ").strip(),lp
@dataclass
class ASRResult:
 text:str;elapsed_ms:int;filtered:bool=False;avg_logprob:float=0.;language:str="ja"
class WhisperASR:
 def __init__(s,model_name="large-v3-turbo",device="cuda",compute_type="float16",filter_singing_hallucinations=True):
  s.__dict__.update(locals());s.__dict__.pop("s");s._m=s._tk=s._sv=s._sf=None;s._nm=128
 def unload(s):s._m=s._tk=s._sv=None;gc.collect()
 def reload(s,new_model_name,on_status=None):s.unload();s.model_name=new_model_name;s.load(on_status)
 def load(s,on_status=None):
  if s.model_name in ("auto","sensevoice-small"):s.model_name="sensevoice-small";s._sv=_SV(*ensure_sensevoice_model(on_status));s._m=s._tk=None;return
  register_cuda_dlls();import ctranslate2 as ct;from tokenizers import Tokenizer
  s._sv,s._sf=None,ct.StorageView.from_array;md=_rdir(s.model_name,on_status);pc=md/"preprocessor_config.json"
  s._nm=int(json.loads(pc.read_text()).get("feature_size",128)) if pc.exists() else 128
  s._tk=Tokenizer.from_file(str(md/"tokenizer.json"))
  for dv,cp in (s.device,s.compute_type),("cpu","int8"):
   try:s._m=ct.models.Whisper(str(md),dv,compute_type=cp);s.device,s.compute_type=dv,cp;return
   except Exception:
    if dv=="cpu":raise
 def _clean(s,text):
  c=text.strip()
  return _NT.sub("",c).strip() if s.filter_singing_hallucinations else c
 def _is_hallucination(s,text,avg_logprob,no_speech_prob):
  c,lp,ns=s._clean(text),avg_logprob,no_speech_prob
  return (not c or "\ufffd" in c or lp<-1.25 or lp<-1.05 and ns>=.25 or bool(_OP.match(c)) or _zr(c)>2.4
   or ns>.9 or ns>.6 and lp<-1 or ns>.85 and lp<-.85 or len(c)<=2 and (lp<-1.1 or lp<-.85 and ns>=.25)
   or c in _HE or any(x in c for x in _HS) or bool(s.filter_singing_hallucinations and _SG.search(c)))
 def transcribe(s,audio_16k,initial_prompt="",hotwords="",fast_preview=False,language="ja"):
  if s._m is None and s._sv is None:s.load()
  t0,ih,R=time.perf_counter(),s._is_hallucination,ASRResult;el=lambda:int((time.perf_counter()-t0)*1e3)
  sv=s._sv;le=language in ("ja","en");enh=enhance_voice_for_asr(audio_16k,boost_db=.5 if sv else 2.)
  if not enh.size or float(n.sqrt(n.mean(enh*enh)))<4e-4:return R("",el(),True,-9.,language if le else "ja")
  pd=n.zeros(2400 if sv else 1920,F);wav=C([pd,enh,pd])
  if sv:
   raw,lp=sv.decode(wav,language if le else "auto")
   lg=ml.group(1) if (ml:=_LT.search(raw)) else (language if le else "ja");cl=s._clean(_ST.sub("",raw))
   return R("",el(),True,lp,lg) if (_NS.search(raw) and not cl) or ih(cl,lp,0.) else R(cl,el(),False,lp,lg)
  m,tk=s._m,s._tk;mel=_lmel(wav,s._nm);tr=mel.shape[1]
  tp=min(3000,max(1000,tr+16+((tr+16)&1))) if fast_preview else 3000
  ft=n.zeros((1,s._nm,tp),F) if tr<tp else n.ascontiguousarray(mel[None,:,:tp],F)
  if tr<tp:ft[0,:,:tr]=mel
  enc=m.encode(s._sf(ft));lg=language if le else m.detect_language(enc)[0][0][0].strip("<|>")
  tid=lambda t:tk.token_to_id(f"<|{t}|>")
  pr=[i for k in ("startoftranscript",lg,"transcribe","notimestamps") if (i:=tid(k)) is not None]
  ml=min(448,len(pr)+max(24,min(160,audio_16k.size*9//8000+8)))
  dec=lambda bm:(r:=m.generate(enc,[pr],beam_size=bm,max_length=ml,repetition_penalty=1.1,no_repeat_ngram_size=3,return_scores=1,return_no_speech_prob=1)[0]) and (tk.decode(r.sequences_ids[0],skip_special_tokens=True).strip(),float(r.scores[0]),float(r.no_speech_prob))
  tx,lp,nsp=dec(1)
  if not fast_preview and nsp<.8 and lp>=-1.6 and (lp<-.75 or _zr(tx)>2.4):
   tx2,lp2,nsp2=dec(5)
   if not ih(tx2,lp2,nsp2) and (ih(tx,lp,nsp) or lp2>lp):tx,lp,nsp=tx2,lp2,nsp2
  tx=s._clean(tx);return R("",el(),True,lp,lg) if ih(tx,lp,nsp) else R(tx,el(),False,lp,lg)
