import json
from dataclasses import asdict,dataclass,field
from pathlib import Path
BASE_DIR=Path(__file__).resolve().parents[1]
CONFIG_PATH=BASE_DIR/"config.json"
DEFAULT_GLOSSARY_DIR="glossary"
_OL="qwen3:4b-instruct-2507-q4_K_M"
_fd=lambda c,d:c(**{k:v for k,v in d.items() if k in c.__dataclass_fields__})
s,i,b,f,T=str,int,bool,float,True

@dataclass
class OverlayProfile:
  x:i=260;y:i=860;width:i=1100;jp_font_size:i=16;zh_font_size:i=24;bottom_margin:i=72;offset_x_ratio:f=.5

_pf=lambda *a:field(default_factory=lambda:OverlayProfile(*a))

@dataclass
class AppConfig:
  audio_mode:s="chrome_only";audio_device_index:i|None=None;target_app:s="auto"
  vad_threshold:f=.38;vad_silence_sec:f=.45;filter_singing_hallucinations:b=T
  whisper_model:s="auto";asr_language:s="auto";whisper_device:s="cuda";whisper_compute_type:s="float16"
  translator_backend:s="embedded";ollama_url:s="http://127.0.0.1:11434";ollama_model:s=_OL;vtuber_lora_enabled:b=T
  cloud_api_url:s="https://generativelanguage.googleapis.com/v1beta/openai";cloud_api_key:s="";cloud_api_model:s="gemini-2.5-flash"
  context_sentences:i=2;disable_thinking:b=T;retroactive_refine:b=False
  glossary_dir:s=DEFAULT_GLOSSARY_DIR;glossary_enabled:b=T
  display_mode:s="both";max_lines:i=2;jp_color:s="#F3F4F6";zh_color:s="#FFFFFF";font_family:s="Microsoft JhengHei UI"
  click_through:b=T;auto_start:b=T;idle_hide_seconds:f=4.
  auto_track_chrome:b=T;lock_video_bottom_center:b=T;hide_when_not_watching:b=T
  windowed_profile:OverlayProfile=_pf(260,820,960,15,22,64);fullscreen_profile:OverlayProfile=_pf(310,900,1300,18,28,84)
  hotkey_toggle_pause:s="Alt+P";hotkey_toggle_hide:s="Alt+H";hotkey_toggle_lock:s="Alt+L"

  def resolved_glossary_dir(self):
    p=Path(self.glossary_dir)
    return BASE_DIR/p if not p.is_absolute() else (p if p.exists() else BASE_DIR/DEFAULT_GLOSSARY_DIR)

  def save(self,path=CONFIG_PATH):
    try:
      p=Path(self.glossary_dir)
      if p.is_absolute(): self.glossary_dir=p.resolve().relative_to(BASE_DIR).as_posix()
    except Exception: pass
    path.write_text(json.dumps(asdict(self),ensure_ascii=False,indent=2),"utf-8")

  @classmethod
  def load(cls,path=CONFIG_PATH):
    try: raw=json.loads(path.read_text("utf-8")) if path.exists() else None
    except Exception: raw=None
    if not isinstance(raw,dict): c=cls(); c.save(path); return c
    ps={k:raw.pop(k,None) for k in ("windowed_profile","fullscreen_profile")}
    if raw.get("ollama_model")=="qwen3:4b": raw["ollama_model"]=_OL
    if raw.get("whisper_model") in ("large-v3-turbo","large-v3"): raw["whisper_model"]="auto"
    c=_fd(cls,raw)
    for k,v in ps.items():
      if isinstance(v,dict): setattr(c,k,_fd(OverlayProfile,v))
    return c
