from collections import deque
import http.client as hc,json,re,ssl,threading,time
from urllib.parse import urlsplit
rc,jl=re.compile,json.loads
_RT=rc(r"<think>[\s\S]*?</think>|<\|[^|]+\|>|/{2,}|\\{2,}|\s*/+\s*(?:no_)?(?:think|speak|talk|reply|output|translate)\b.*$",re.I|re.M)
_META=rc(r"(?:修正後的(?:繁體|繁中)?(?:中文)?(?:譯文|翻譯|上一句)|修正後(?:的上一句)?|最終(?:繁體中文)?(?:譯文|翻譯))[：:]")
_PFX=rc(r"^(?:(?:(?:(?:繁體)?中文|繁中|國語|口語)?(?:譯文|翻譯)|繁中|中文|修正後(?:的上一句)?)[：:]\s*)+")
_NOTE,_NP,_KANA,REFINE_TAG,_DU=rc(r"[（(](?:註|注|說明|補充|備註|譯註)[：:][^）)]*(?:[）)]|$)"),rc(r"[\W_]+"),rc(r"[\u3040-\u309F\u30A0-\u30FF]"),"[修正前句]","http://127.0.0.1:11434"
_BAD_SUB=rc(r"^(?:\[[^\]]{1,40}\]$|(?:HTTP\s+\d{3}|Traceback|Error:|Exception:|timed out|ConnectionRefused|WinError))|(?:\[(?:標題|名詞|前文|相關|本句|修正前句|錯|無API|內建)|你是日本VTuber|自然道地的台灣繁體中文|請提供(?:需要|要)?翻譯|抱歉[，,]?\s*我無法|無法翻譯此|As an AI|I cannot translate)",re.I)
_P0,_P2="你是日本VTuber與多語直播即時口譯字幕員，請將[本句]譯成自然道地的台灣繁體中文口語（禁中國用語）。\n","\n2. 日本人名與暱稱維持日文原樣（念全名留全名、念暱稱留暱稱）。\n3. 依語境自然解讀ASR同音字並遵守詞彙表指定譯詞。"
SYSTEM_PROMPT=SYSTEM_PROMPT_SIMPLE=_P0+"1. 只輸出該句自然道地的台灣繁體中文口語翻譯，絕對不要加任何前綴、解釋、引號、斜線、括號備註或換行。"+_P2
SYSTEM_PROMPT_REFINE=_P0+"1. 第一行只輸出本句繁體中文翻譯，禁前綴、解釋、引號、斜線與括號備註。"+_P2+"\n4. 只有當本句明顯揭露前一句中文翻錯時，才在第二行輸出：[修正前句] 修正後的繁中譯文（必須是繁體中文，嚴禁輸出日文原文）；若前句沒錯絕不輸出第二行。"
_ST="</think>|<|im_end|>|<|endoftext|>|/no_think|/no_speak|/ no_think|/ no_speak|///".split("|")
_D=lambda b:b.decode(errors="replace")
class HTTPStatusError(RuntimeError):
 def __init__(s,status,body=""):super().__init__(f"HTTP {status}:{body[:200]}");s.status=status
class KeepAliveClient:
 def __init__(s):s._l,s._c,s._x=threading.Lock(),{},ssl.create_default_context()
 def _d(s,k):
  try:s._c.pop(k).close()
  except Exception:pass
 def stream_lines(s,method,url,body=None,headers=None,timeout=(5.,20.),cancel_event=None):
  p=urlsplit(url);hs=p.scheme=="https";k=(hs,p.hostname or "127.0.0.1",p.port or (443 if hs else 80))
  pt=(p.path or "/")+(p.query and "?"+p.query);t0,t1=timeout
  pl=json.dumps(body,ensure_ascii=False).encode() if body is not None else None
  hd={"Connection":"keep-alive",**(headers or {})};ic=lambda:cancel_event and cancel_event.is_set()
  if pl:hd.setdefault("Content-Type","application/json")
  with s._l:
   for a in 0,1:
    yd=0
    try:
     if not (c:=s._c.get(k)):c=s._c[k]=hc.HTTPSConnection(k[1],k[2],timeout=t0,context=s._x) if hs else hc.HTTPConnection(k[1],k[2],t0)
     else:c.timeout=t0;c.sock and c.sock.settimeout(t0)
     c.request(method,pt,pl,hd);rp=c.getresponse();c.sock and c.sock.settimeout(t1)
     if rp.status>=400:raise HTTPStatusError(rp.status,_D(rp.read()))
     done=False
     try:
      while not ic() and (rw:=rp.readline()):yd=1;yield _D(rw).rstrip("\r\n")
      done=not ic()
     finally:
      if not done:s._d(k)
     return
    except (hc.HTTPException,OSError):
     s._d(k)
     if a or yd:raise
def list_ollama_models(base_url=_DU,timeout=1.):
 c=KeepAliveClient()
 try:return [m["name"] for m in jl("".join(c.stream_lines("GET",base_url.rstrip("/")+"/api/tags",timeout=(timeout,timeout)))).get("models",[]) if "name" in m]
 except Exception:return []
 finally:c._d(next(iter(c._c),None))
def _strip_outer_quotes(t):
 while len(t)>=2:
  for lo,hi in (("「","」"),("『","』"),("“","”")):
   if t[0]==lo and t[-1]==hi:
    d,ok=0,True
    for ch in t[:-1]:
     d+=(ch==lo)-(ch==hi)
     if d<=0:ok=False;break
    if ok and d==1:t=t[1:-1].strip();break
  else:
   if t[0]==t[-1] and t[0] in "\"'" and t.count(t[0])==2:t=t[1:-1].strip();continue
   break
 return t
class OllamaTranslator:
 auto_title_hint,glossary_enabled="",True
 def __init__(s,backend="embedded",base_url=_DU,model="qwen3:4b-instruct-2507-q4_K_M",
  cloud_api_url="https://generativelanguage.googleapis.com/v1beta/openai",cloud_api_key="",
  cloud_api_model="gemini-2.5-flash",glossary=None,context_size=2,disable_thinking=True,retroactive_refine=False,embedded_url=""):
  s.__dict__.update(locals());s.__dict__.pop("s")
  s.base_url,s.cloud_api_url,s.embedded_url,s.context_size=base_url.rstrip("/"),cloud_api_url.rstrip("/"),embedded_url.rstrip("/"),max(0,context_size)
  s._h,s._c,s._t,s.last_error=deque(maxlen=max(2,s.context_size)),KeepAliveClient(),None,""
 @property
 def active_model_label(s):return "qwen3:4b (內建)" if s.backend=="embedded" else (s.cloud_api_model if s.backend=="cloud_api" else s.model)
 def clear_history(s):s._h.clear()
 def _build_user_prompt(s,jp_text,low_confidence=False):
  t,g,h=s.auto_title_hint.strip(),s.glossary,s._h;ge=s.glossary_enabled and g;k=(t,bool(ge),id(g),len(g.entries) if g else 0)
  if s._t and s._t[0]==k:bp,sr=s._t[1:]
  else:
   bp,sr=[],set()
   if t:
    bp.append(f"[標題]{t}")
    if ge and (pn:=g.match(t,None,"",8)):sr={e.source for e in pn};bp.append("[名詞]\n"+g.format_for_prompt(pn))
   s._t=(k,bp,sr)
  ps=[*bp]
  if (cs:=s.context_size) and h:ps.append("[前文]\n"+"\n".join(f"原:{j}\n中:{z}" for j,z in list(h)[-cs:]))
  if ge and (mt:=[e for e in g.match(jp_text,[j for j,_ in h],"",10) if e.source not in sr]):ps.append("[相關]\n"+g.format_for_prompt(mt[:6]))
  return "\n\n".join((*ps,f"[本句{'(同音)' if low_confidence else ''}]\n{jp_text}"))
 @classmethod
 def _parse_response(c,raw,allow_refine,prev_zh="",prev_jp="",cur_jp="",keep_names=()):
  def cl(t):
   t=_NOTE.sub("",t).strip()
   if _META.search(t):ps=_META.split(t);t=ps[-1].strip() or ps[0].strip()
   t=_strip_outer_quotes(_PFX.sub("",t).strip(" /\\").lstrip("：:").strip()).strip(" /\\").strip()
   return "" if (not t or _BAD_SUB.search(t)) else t
  ls=[*filter(None,map(str.strip,_RT.sub("",raw).split("<think>",1)[0].splitlines()))]
  if not ls:return "",None
  cz,rf=cl(ls[0]),None;nb=_NP.sub("",cz);sb=set(nb)
  for l in (ls[1:] if allow_refine else ()):
   if REFINE_TAG in l:
    if (cd:=cl(l.split(REFINE_TAG,1)[1])) and cd not in (prev_zh,cz,prev_jp,cur_jp):
     na=_NP.sub("",cd);sa=set(na)
     if not ((nb and nb in na) or (sa and sb and len(sa&sb)/min(len(sa),len(sb))>=.6)):
      ck=cd
      for nm in sorted(keep_names,key=len,reverse=True):ck=ck.replace(nm,"") if nm else ck
      kc=len(_KANA.findall(ck))
      if not (kc>=4 and kc/max(1,len(ck.replace(" ","")))>=.25):rf=cd
    break
  return cz,rf
 def translate_stream(s,jp_text,on_partial=None,low_confidence=False,cancel_event=None):
  t0,h,ce,op=time.perf_counter(),s._h,cancel_event,on_partial;ms=lambda:int((time.perf_counter()-t0)*1e3);s.last_error=""
  ic=lambda:ce and ce.is_set();cr=s.retroactive_refine and bool(h);sse=s.backend in ("cloud_api","embedded")
  M=lambda r,c:dict(role=r,content=c);msl=[M("system",SYSTEM_PROMPT_REFINE if cr else SYSTEM_PROMPT_SIMPLE),M("user",s._build_user_prompt(jp_text,low_confidence))]
  pl=dict(messages=msl,stream=True)
  try:
   if s.backend=="embedded":
    if not (eu:=s.embedded_url.strip()):s.last_error="內建翻譯引擎未就緒";return "",None,ms()
    u,hd,to=f"{eu}/v1/chat/completions",None,(15.,25.)
    pl.update(model="qwen3-4b",temperature=.25,max_tokens=160,repeat_penalty=1.15,stop=_ST if cr else [*_ST,"\n"])
   elif s.backend=="cloud_api":
    if not (ak:=s.cloud_api_key.strip()):s.last_error="未填入雲端 API Key";return "",None,ms()
    u,hd,to=f"{s.cloud_api_url}/chat/completions",{"Authorization":f"Bearer {ak}"},(12.,25.)
    pl.update(model=s.cloud_api_model.strip(),temperature=.25,max_tokens=160)
   else:
    ml,dt=s.model.lower(),s.disable_thinking
    if dt and "qwen3" in ml and "instruct" not in ml:msl.append(M("assistant","<think>\n\n</think>\n\n"))
    u,hd,to=f"{s.base_url}/api/chat",None,(15.,25.)
    pl.update(model=s.model,keep_alive="60m",options=dict(temperature=.25,num_ctx=1024,num_predict=160,repeat_penalty=1.15,stop=_ST if cr else [*_ST,"\n"]))
    if dt:pl["think"]=False
   for _ in 0,1:
    try:
     acc,le,fz,sd="","",0,0
     for ln in s._c.stream_lines("POST",u,pl,hd,to,ce):
      if sd or not ln or sse and ln[:5]!="data:":continue
      if sse and (ds:=ln[5:].strip())=="[DONE]":sd=1;continue
      d=jl(ds if sse else ln)
      if ch:=(d["choices"][0]["delta"] if sse else d.get("message",{})).get("content"):
       acc+=ch
       if op and not fz:
        fz="\n" in acc
        if (p:=s._parse_response(acc.split("\n",1)[0],0)[0]) and p!=le and REFINE_TAG not in p:le=p;op(p)
      if not sse and d.get("done"):sd=1;continue
     break
    except HTTPStatusError as e:
     if not sse and e.status==400 and "think" in pl:pl.pop("think")
     else:raise
  except Exception as e:
   if not ic():s.last_error=str(e)
   return "",None,ms()
  if ic():return "",None,ms()
  pj,pz=h[-1] if h else ("","")
  kn=tuple(w for e in (s.glossary.match(pj,None,s.auto_title_hint,8) if s.glossary and pj else ()) if _KANA.search(e.target) for w in (e.target,e.source,*e.aliases) if w and _KANA.search(w) and (w in pj or w==e.target))
  fz,rf=s._parse_response(acc,cr,pz,pj,jp_text,kn)
  if rf and h:h[-1]=(h[-1][0],rf)
  if fz:h.append((jp_text,fz))
  return fz,rf,ms()
