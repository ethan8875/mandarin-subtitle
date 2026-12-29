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
    # 音訊與模式
    audio_mode: str = "chrome_only"  # "chrome_only" (自動) | "system" (指定裝置)
    audio_device_index: int | None = None
    stream_mode: str = "talk_game"  # "talk_game" (雜談與遊戲) | "singing" (歌回)
    vad_threshold: float = 0.38

    # Whisper ASR
    whisper_model: str = "large-v3-turbo"
    whisper_device: str = "cuda"
    whisper_compute_type: str = "float16"
    filter_singing_hallucinations: bool = True

    # 翻譯引擎（本機 Ollama 或 雲端 OpenAI-compatible API）
    translator_backend: str = "ollama"  # "ollama" | "cloud_api"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "gemma4:12b"
    cloud_api_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    cloud_api_key: str = ""
    cloud_api_model: str = "gemini-2.5-flash"
    context_sentences: int = 4
    disable_thinking: bool = True
    retroactive_refine: bool = True
    structured_json_output: bool = True

    # 詞彙表資料夾（自動載入內含的所有 .xlsx 檔案）
    glossary_dir: str = DEFAULT_GLOSSARY_DIR
    glossary_enabled: bool = True

    # 顯示模式與外觀
    display_mode: str = "both"  # "both" | "zh_only" | "jp_only"
    max_lines: int = 2
    show_furigana: bool = False  # 日文漢字假名標音
    enable_diarization: bool = False  # 多人連動說話者自動標示
    jp_color: str = "#F3F4F6"
    zh_color: str = "#FFFFFF"
    font_family: str = "Microsoft JhengHei UI"
    click_through: bool = False

    # Chrome 自動追蹤、影片中央鎖定、非直播自動隱藏、自動啟動與無聲自動消失
    auto_start: bool = True
    idle_hide_seconds: float = 8.0
    auto_track_chrome: bool = True
    lock_video_bottom_center: bool = False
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
        """解析詞彙表資料夾路徑（永遠支援資料夾搬移）。"""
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
        cfg = cls(**filtered)
        if isinstance(win_raw, dict):
            p_fields = {f.name for f in OverlayProfile.__dataclass_fields__.values()}
            cfg.windowed_profile = OverlayProfile(**{k: v for k, v in win_raw.items() if k in p_fields})
        if isinstance(fs_raw, dict):
            p_fields = {f.name for f in OverlayProfile.__dataclass_fields__.values()}
            cfg.fullscreen_profile = OverlayProfile(**{k: v for k, v in fs_raw.items() if k in p_fields})
        return cfg
