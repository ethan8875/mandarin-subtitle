from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"
DEFAULT_GLOSSARY_DIR = "glossary"


@dataclass
class OverlayProfile:
    """單一顯示模式（視窗或全螢幕）的字幕版面設定。"""
    x: int = 260
    y: int = 860
    width: int = 1100
    jp_font_size: int = 16
    zh_font_size: int = 24
    bottom_margin: int = 72
    offset_x_ratio: float = 0.5


@dataclass
class AppConfig:
    # 音訊與斷句
    audio_mode: str = "chrome_only"  # "chrome_only" (自動) | "system" (指定裝置)
    audio_device_index: int | None = None
    vad_threshold: float = 0.38
    vad_silence_sec: float = 0.45  # 使用者可調斷句延遲 (0.20 ~ 1.00 秒)
    filter_singing_hallucinations: bool = True

    # 語音辨識模型（large-v3-turbo / large-v3 / sensevoice-small）與辨識語言
    whisper_model: str = "large-v3-turbo"
    asr_language: str = "auto"  # "auto" | "ja" | "en"
    whisper_device: str = "cuda"
    whisper_compute_type: str = "float16"

    # 翻譯引擎（本機 Ollama 或 雲端 OpenAI-compatible API）
    translator_backend: str = "ollama"  # "ollama" | "cloud_api"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b-instruct-2507-q4_K_M"
    cloud_api_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    cloud_api_key: str = ""
    cloud_api_model: str = "gemini-2.5-flash"
    context_sentences: int = 2
    disable_thinking: bool = True
    retroactive_refine: bool = True

    # 詞彙表資料夾（自動載入內含的所有 .xlsx 檔案）
    glossary_dir: str = DEFAULT_GLOSSARY_DIR
    glossary_enabled: bool = True

    # 顯示模式與外觀
    display_mode: str = "both"  # "both" | "zh_only" | "jp_only"
    max_lines: int = 2
    jp_color: str = "#F3F4F6"
    zh_color: str = "#FFFFFF"
    font_family: str = "Microsoft JhengHei UI"
    click_through: bool = True

    # Chrome 自動追蹤、影片中央鎖定（自動偵測一般/劇院版面）、非直播立即自動隱藏
    auto_start: bool = True
    idle_hide_seconds: float = 4.0
    auto_track_chrome: bool = True
    lock_video_bottom_center: bool = True
    hide_when_not_watching: bool = True

    windowed_profile: OverlayProfile = field(
        default_factory=lambda: OverlayProfile(
            x=260, y=820, width=960, jp_font_size=15, zh_font_size=22, bottom_margin=64
        )
    )
    fullscreen_profile: OverlayProfile = field(
        default_factory=lambda: OverlayProfile(
            x=310, y=900, width=1300, jp_font_size=18, zh_font_size=28, bottom_margin=84
        )
    )

    # 全域快捷鍵
    hotkey_toggle_pause: str = "Alt+P"
    hotkey_toggle_hide: str = "Alt+H"
    hotkey_toggle_lock: str = "Alt+L"

    def resolved_glossary_dir(self) -> Path:
        p = Path(self.glossary_dir)
        if not p.is_absolute():
            return BASE_DIR / p
        if p.exists():
            return p
        return BASE_DIR / DEFAULT_GLOSSARY_DIR

    def save(self, path: Path = CONFIG_PATH) -> None:
        try:
            gp = Path(self.glossary_dir)
            if gp.is_absolute():
                rel = gp.resolve().relative_to(BASE_DIR.resolve())
                self.glossary_dir = rel.as_posix()
        except Exception:
            pass
        data = asdict(self)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "AppConfig":
        if not path.exists():
            cfg = cls()
            cfg.save(path)
            return cfg
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            cfg = cls()
            cfg.save(path)
            return cfg

        win_raw = raw.pop("windowed_profile", None)
        fs_raw = raw.pop("fullscreen_profile", None)

        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        if filtered.get("ollama_model") == "qwen3:4b":
            filtered["ollama_model"] = "qwen3:4b-instruct-2507-q4_K_M"
        cfg = cls(**filtered)
        if isinstance(win_raw, dict):
            p_fields = {f.name for f in OverlayProfile.__dataclass_fields__.values()}
            cfg.windowed_profile = OverlayProfile(**{k: v for k, v in win_raw.items() if k in p_fields})
        if isinstance(fs_raw, dict):
            p_fields = {f.name for f in OverlayProfile.__dataclass_fields__.values()}
            cfg.fullscreen_profile = OverlayProfile(**{k: v for k, v in fs_raw.items() if k in p_fields})
        return cfg
