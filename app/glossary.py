from dataclasses import dataclass
from pathlib import Path
from posixpath import normpath as N
import re
from xml.etree.ElementTree import fromstring as X
from zipfile import ZipFile as Z
_O="http://schemas.openxmlformats.org/";_NM,_NR=f"{{{_O}spreadsheetml/2006/main}}",f"{{{_O}officeDocument/2006/relationships}}"
_K2H=str.maketrans({**{c:c-96 for c in range(12449,12535)},**dict(zip(map(ord,"ゑゐヱヰヴ"),map(ord,"えいえいゔ")))})
_KV={chr(12353+i):v for i,v in enumerate("aaiiuueeooaaiiuueeooaaiiuueeooaaii.uueeooaiueoaaaiiiuuueeeoooaiueoaauuooaiueo.a..o.") if v!="."}
_VM=dict(zip("ぁぃぇぉ","ばびべぼ"));_SP="・･ 　"
_RO=dict(sorted((x.split(":") for x in ("儒烏風亭:じゅうふうてい 虎金妃笑虎:こがねいにこ 一条莉々華:いちじょうりりか 博衣:はくい 紫咲:むらさき 紫宮:しのみや 宝鐘:ほうしょう 風真:かざま 白上:しらかみ 兎田:うさだ 兎咲:とさき 沙花叉:さかまた 水宮枢:みずみやすう 輪堂千速:りんどうちはや 癒月:ゆづき 大神:おおかみ 音乃瀬奏:おとのせかなで 神成:かみなり 甘結:あまゆい 火威青:ひおどしあお 綺々羅々:ききらら 千燈:せんどう 月ノ美兎:つきのみと 樋口楓:ひぐちかえで 静凛:しずかりん 宇志海:うしみ 家長:いえなが 物述有栖:もののべありす 文野環:ふみのたまき ギルザレンIII世:ぎるざれんさんせい 剣持刀也:けんもちとうや 森中花咲:もりなかかざき 叶:かなえ 笹木咲:ささきさく 椎名唯華:しいなゆいか 花畑:はなばたけ 社築:やしろきずく 鈴木勝:すずきまさる 緑仙:りゅーしぇん 神田笑一:かんだしょういち 桜凛月:さくらりつき 町田ちま:まちたちま 夢追翔:ゆめおいかける 葉山舞鈴:はやままりん 葉加瀬冬雪:はかせふゆき 天宮:あまみや 健屋花那:すこやかな 山神:やまがみ 魔使:まつかい ましろ爻:ましろめめ 弦月藤士郎:げんづきとうじろう 甲斐田晴:かいだはる 周央:すおう 天ヶ瀬:あまがせ 海妹四葉:うみせよつは 壱百満天原:ひゃくまんてんばら 風楽奏斗:ふうらかなと 渡会雲雀:わたらいひばり 小清水透:こしみずとおる 佐伯イッテツ:さいきいってつ 緋八:ひばち 星導:ほしるべ 小柳:こやなぎ 立伝都々:たちつてとと 魁星:かいせい 司賀:しが 珠乃井:たまのい 梢桃音:こずえもね 雲母:きらら 酒寄颯馬:さかよりそうま 一橋綾人:ひとつばしあやと 十河:とがわ 夜牛詩乃:やぎゅうしの 皇れお:すめらぎれお えま★おうがすと:えまおうがすと フレン・E・ルスタリオ:ふれんいーるすたりお 七次元生徒会:ななじげんせいとかい いずれ菖蒲か杜若:いずれあやめかかきつばた 今宵、××と夢を見る。:こよい、すぴねるとゆめをみる。 世怜音女学院:せれいねじょがくいん エデン組:えでんぐみ 咎人:とがびと 夜王国:ないときんぐだむ 紅ズワイガニ:べにずわいがに").split()),key=lambda kv:len(kv[0]),reverse=True))
_KK,_KJ=None,re.compile(r"[\u4e00-\u9fff]")
def _kk():
 global _KK
 if _KK is None:
  try:import pykakasi;_KK=pykakasi.kakasi()
  except Exception:_KK=False
 return _KK
def _rd(src):
 for k,v in _RO.items():
  if src.startswith(k):return v+(_rd(r) if (r:=src[len(k):]) and _KJ.search(r) else r)
 return "".join(x.get("hira",x.get("orig","")) for x in kk.convert(src)) if src and (kk:=_kk()) else src
def _feed(s,pos,o,st,en,sp=None):
 h=s.translate(_K2H);i,n=0,len(h)
 while i<n:
  c,d=h[i],1
  if c in _SP:i+=1;continue
  if c=="ゔ":c,d=(_VM[h[i+1]],2) if i+1<n and h[i+1] in _VM else ("ぶ",1)
  a,b=sp or (pos+i,pos+i+d)
  if c=="ー":
   if en:en[-1]=b
  elif c in "あいうえお" and o and _KV.get(o[-1])==_KV[c]:en[-1]=b
  else:o.append(c);st.append(a);en.append(b)
  i+=d
def _smap(s):o,st,en=[],[],[];_feed(s,0,o,st,en);return "".join(o),st,en
def _kmap(s):
 if not _KJ.search(s) or not (kk:=_kk()):return _smap(s)
 o,st,en,p=[],[],[],0
 for it in kk.convert(s):
  if not (og:=it.get("orig","")):continue
  if _KJ.search(og):
   ko,kh,tl=og,it.get("hira",og),""
   while ko and kh and not _KJ.search(ko[-1]) and kh.endswith(oh:=ko[-1].translate(_K2H)):tl,ko,kh=ko[-1]+tl,ko[:-1],kh[:-len(oh)]
   if ko:_feed(kh,p,o,st,en,(p,p+len(ko)))
   if tl:_feed(tl,p+len(ko),o,st,en)
  else:_feed(og,p,o,st,en)
  p+=len(og)
 return "".join(o),st,en
_to_skeleton=lambda s:_smap(s)[0]
def _tre(ws):
 if not ws:return None
 rt={}
 for w in sorted(ws,key=len,reverse=True):
  n=rt
  for c in w:n=n.setdefault(c,{})
  n[""]=1
 def em(n):
  if not (ks:=[(k,v) for k,v in n.items() if k]):return ""
  a=[re.escape(k)+em(v) for k,v in ks]
  return f"(?:{'|'.join(a)}{'|' if '' in n else ''})" if len(a)>1 or "" in n else a[0]
 return re.compile(em(rt))
def _ci(r):
 i=0
 for c in r:
  if c.isalpha():i=i*26+(ord(c)&31)
  else:break
 return max(0,i-1)
def read_xlsx(path):
 nm,x=_NM,"xl/";it=lambda e:"".join(t.text or "" for t in e.iter(nm+"t"))
 with Z(path) as zf:
  ns,rd=set(zf.namelist()),lambda f:X(zf.read(f))
  ss,xr=x+"sharedStrings.xml",x+"_rels/workbook.xml.rels"
  sh=[it(s) for s in rd(ss).iter(nm+"si")] if ss in ns else []
  rl={r.get("Id"):N(t if t[:3]==x else x+t) for r in (rd(xr) if xr in ns else ()) for t in (r.get("Target","").lstrip("/"),)}
  out=[]
  for s in rd(x+"workbook.xml").iter(nm+"sheet"):
   if (tg:=rl.get(s.get(_NR+"id"))) not in ns:continue
   rows=[]
   for rw in rd(tg).iter(nm+"row"):
    vs,mc={},-1
    for c in rw.iter(nm+"c"):
     ci=_ci(cr) if (cr:=c.get("r")) else mc+1;ct=c.get("t");v=c.find(nm+"v");rv="" if v is None or v.text is None else v.text
     vs[ci]=it(el) if ct=="inlineStr" and (el:=c.find(nm+"is")) is not None else (sh[int(rv)] if ct=="s" and rv else (("TRUE" if rv=="1" else "FALSE") if ct=="b" else rv))
     mc=max(mc,ci)
    rows.append([vs.get(k,"") for k in range(mc+1)] if mc>=0 else [])
   out.append((s.get("name",""),rows))
  return out
@dataclass(frozen=True)
class GlossaryEntry:
 source:str;aliases:tuple[str,...];target:str;note:str;category:str
class GlossaryManager:
 def __init__(s,glossary_dir_or_file):
  s.path=Path(glossary_dir_or_file);s.entries,s.loaded_files,s._b,s._m,s._k=[],[],{},{},{};s._r=s._s=None;s.load()
 def load(s):
  en,lf,bk,em,sm=s.entries,s.loaded_files,s._b,s._m,s._k
  for x in en,lf,bk,em,sm:x.clear()
  ks,p=set(),s.path;fs=[p] if p.is_file() else (sorted(p.glob("*.xlsx")) if p.is_dir() else [])
  for xp in fs:
   if xp.name[:2]=="~$" or xp.suffix.lower()!=".xlsx":continue
   try:sh=read_xlsx(xp)
   except Exception:continue
   lf.append(xp.name)
   for sn,rows in sh:
    ic,im="校正" in sn or "修正" in sn,any(k in sn.lower() for k in ("hololive","vspo","nijisanji","にじさんじ","彩虹"))
    for r in rows[1:]:
     src,alr,tgt,nt=[v.strip() for v in (r+["","","",""])[:4]]
     if not src or not tgt or src[:4] in ("（範例）","(範例)"):continue
     al=tuple(filter(None,map(str.strip,re.split(r"[,，、/]",alr))))
     if ic:
      for w in (src,*al):
       if w!=tgt:
        em.setdefault(w,tgt)
        if len(sk:=_to_skeleton(w))>3:sm.setdefault(sk,tgt)
      continue
     i=len(en);en.append(GlossaryEntry(src,al,tgt,nt,f"{xp.stem}/{sn}"))
     if im and src==tgt and not src.isascii() and src!="ストグラ":
      for cd in (_to_skeleton(_rd(src)),_to_skeleton(src)):
       if len(cd)>3:sm.setdefault(cd,src)
     for kw in {src,*al}:
      nm=kw.lower().strip()
      for k in (nm,_to_skeleton(nm)):
       if (len(k)>1 or k and not k.isascii()) and (k,i) not in ks:ks.add((k,i));bk.setdefault(k[0],[]).append((k,i))
  s._s,s._r=_tre(sm),_tre(em);return len(en)
 def correct_jp_text(s,jp_text):
  if not jp_text:return jp_text
  o=jp_text
  if s._s:
   for mp in ((_smap,_kmap) if _KJ.search(o) else (_smap,)):
    sk,st,en=mp(o);ps,pv=[],0
    for m in s._s.finditer(sk):
     ms,me=m.start(),m.end()
     if (ms and st[ms]==st[ms-1]) or (me<len(en) and en[me-1]==en[me]):continue
     s0,e0,rp=st[ms],en[me-1],s._k[m.group(0)]
     if s0>=pv and not o[s0:e0].startswith(rp):ps.extend((o[pv:s0],rp));pv=e0
    if pv:o="".join((*ps,o[pv:]))
  return s._r.sub(lambda m:s._m[m.group(0)],o) if s._r else o
 def get_hotwords(s,title_hint="",max_words=8):
  if not s.entries or not title_hint or not title_hint.strip():return ""
  ws=dict.fromkeys(w for e in s.match(title_hint,None,"",6) for w in (e.source,*e.aliases[:2]) if len(w)>1)
  return " ".join([*ws][:max_words])
 def match(s,text,context_texts=None,streamer_hint="",max_entries=15):
  if not s.entries:return []
  cb=" ".join((text,*(context_texts[-3:] if context_texts else ()),streamer_hint)).lower();ca,best=cb+"\n"+_to_skeleton(cb),{}
  for c in set(ca):
   for kw,i in s._b.get(c,()):
    if kw in ca and len(kw)>best.get(i,0):best[i]=len(kw)
  return [s.entries[i] for i,_ in sorted(best.items(),key=lambda x:x[1],reverse=True)[:max_entries]]
 @staticmethod
 def format_for_prompt(entries):return "\n".join(f"- {e.source} → {e.target}" for e in entries)
