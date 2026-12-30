"""多引擎語音辨識模組：支援 Faster-Whisper (large-v3-turbo / large-v3, CUDA FP16) 與 SenseVoice-Small (ONNX 多語超低延遲)。"""
from __future__ import annotations

from dataclasses import dataclass
import gc
import os
from pathlib import Path
import re
import sys
import tarfile
import time
import urllib.request

import numpy as np

from app.config import BASE_DIR

SENSEVOICE_MODEL_DIR = BASE_DIR / "models" / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
SENSEVOICE_DOWNLOAD_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2"
)

HALLUCINATION_EXACT = {
    "ご視聴ありがとうございました",
    "ご視聴ありがとうございました。",
    "ご覧いただきありがとうございました",
    "ご覧いただきありがとうございました。",
    "チャンネル登録お願いします",
    "チャンネル登録よろしくお願いします",
    "高評価お願いします",
    "おやすみなさい",
    "お疲れ様でした",
    "字幕",
    "字幕作成",
    "ありがとうございました",
    "ありがとうございました。",
    "ん",
    "あ",
    "う",
    "え",
    "お",
    "...",
    "。",
    "Thank you.",
    "Thank you for watching.",
    "Thanks for watching.",
    "Thanks for watching!",
    "you",
    "You",
}

HALLUCINATION_SUBSTRINGS = (
    "ご視聴ありがとう",
    "チャンネル登録",
    "高評価",
    "視聴いただきありがとう",
    "字幕は",
    "提供でお送りしました",
    "Amara.org",
    "Subtitles by",
)

MUSIC_SYMBOL_RE = re.compile(r"[♪♫♬♩🎵🎶]")
REPEAT_PHRASE_RE = re.compile(r"(.{2,10})\1{3,}")
ONLY_PUNCT_RE = re.compile(r"^[\s/\\.,。、!！?？…・\-_~～]+$")
SENSEVOICE_TAG_RE = re.compile(r"<\|[^|]+\|>")
LANG_TAG_RE = re.compile(r"<\|(ja|en|zh|ko|yue)\|>")


def register_cuda_dlls() -> None:
    """自動將 .venv 內安裝的 nvidia-cublas / nvidia-cudnn DLL 路徑加入搜尋目錄。"""
    if sys.platform != "win32":
        return
    site_packages = Path(sys.prefix) / "Lib" / "site-packages"
    dll_dirs = [
        site_packages / "nvidia" / "cublas" / "bin",
        site_packages / "nvidia" / "cudnn" / "bin",
        site_packages / "ctranslate2",
    ]
    for d in dll_dirs:
        if d.exists():
            try:
                os.add_dll_directory(str(d))
            except Exception:
                pass
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")


def _apply_soft_agc(audio_16k: np.ndarray, target_rms: float = 0.085) -> np.ndarray:
    if audio_16k.size == 0:
        return audio_16k
    rms = float(np.sqrt(np.mean(audio_16k * audio_16k)))
    if rms < 1e-4:
        return audio_16k
    gain = max(0.4, min(4.5, target_rms / rms))
    scaled = audio_16k * gain
    peak = float(np.max(np.abs(scaled)))
    if peak > 0.92:
        scaled = np.tanh(scaled / 0.92) * 0.92
    return scaled.astype(np.float32, copy=False)


def ensure_sensevoice_model() -> tuple[Path, Path]:
    model_file = SENSEVOICE_MODEL_DIR / "model.int8.onnx"
    tokens_file = SENSEVOICE_MODEL_DIR / "tokens.txt"
    if model_file.exists() and tokens_file.exists():
        return model_file, tokens_file

    models_root = BASE_DIR / "models"
    models_root.mkdir(parents=True, exist_ok=True)
    archive_path = models_root / "sensevoice.tar.bz2"

    urllib.request.urlretrieve(SENSEVOICE_DOWNLOAD_URL, str(archive_path))
    try:
        with tarfile.open(archive_path, "r:bz2") as tar:
            tar.extractall(path=models_root)
    finally:
        archive_path.unlink(missing_ok=True)
        # 刪除未使用的 894MB FP32 model.onnx 與範例音檔，僅保留 228MB int8 模型大幅瘦身
        unused_fp32 = SENSEVOICE_MODEL_DIR / "model.onnx"
        if unused_fp32.exists():
            unused_fp32.unlink(missing_ok=True)
        test_wavs = SENSEVOICE_MODEL_DIR / "test_wavs"
        if test_wavs.exists():
            for w in test_wavs.glob("*.wav"):
                w.unlink(missing_ok=True)

    if not model_file.exists() or not tokens_file.exists():
        raise RuntimeError("SenseVoice 模型解壓失敗，找不到 model.int8.onnx 或 tokens.txt")
    return model_file, tokens_file


@dataclass
class ASRResult:
    text: str
    elapsed_ms: int
    filtered: bool = False
    avg_logprob: float = 0.0
    language: str = "ja"


class WhisperASR:
    """統一多引擎語音辨識：支援 large-v3-turbo、large-v3 (CUDA FP16) 與 sensevoice-small (ONNX 多語)。"""

    def __init__(
        self,
        model_name: str = "large-v3-turbo",
        device: str = "cuda",
        compute_type: str = "float16",
        filter_singing_hallucinations: bool = True,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.filter_singing_hallucinations = filter_singing_hallucinations
        self._model = None
        self._sv_recognizer = None

    def unload(self) -> None:
        self._model = None
        self._sv_recognizer = None
        gc.collect()

    def reload(self, new_model_name: str) -> None:
        self.unload()
        self.model_name = new_model_name
        self.load()

    def load(self) -> None:
        if self.model_name == "sensevoice-small":
            import sherpa_onnx

            model_file, tokens_file = ensure_sensevoice_model()
            self._sv_recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(model_file),
                tokens=str(tokens_file),
                language="auto",
                use_itn=True,
                num_threads=4,
                provider="cpu",
            )
            self._model = None
            return

        register_cuda_dlls()
        from faster_whisper import WhisperModel

        self._sv_recognizer = None
        try:
            self._model = WhisperModel(
                self.model_name,
                device=self.device,
                compute_type=self.compute_type,
            )
        except Exception:
            self.device = "cpu"
            self.compute_type = "int8"
            self._model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type="int8",
            )

    def _is_hallucination(self, text: str, avg_logprob: float, no_speech_prob: float) -> bool:
        cleaned = text.strip()
        if not cleaned:
            return True
        if ONLY_PUNCT_RE.match(cleaned):
            return True
        if no_speech_prob > 0.94 or (no_speech_prob > 0.85 and avg_logprob < -0.85):
            return True
        if len(cleaned) == 1 and avg_logprob < -0.95:
            return True
        if avg_logprob < -1.35 and len(cleaned) <= 12:
            return True
        if cleaned in HALLUCINATION_EXACT:
            return True
        for sub in HALLUCINATION_SUBSTRINGS:
            if sub in cleaned:
                return True
        if self.filter_singing_hallucinations:
            if MUSIC_SYMBOL_RE.search(cleaned):
                return True
            if REPEAT_PHRASE_RE.search(cleaned):
                return True
        return False

    def transcribe(
        self,
        audio_16k: np.ndarray,
        initial_prompt: str = "",
        hotwords: str = "",
        fast_preview: bool = False,
        language: str = "ja",
    ) -> ASRResult:
        if self._model is None and self._sv_recognizer is None:
            self.load()

        t0 = time.perf_counter()
        norm_audio = _apply_soft_agc(audio_16k.astype(np.float32, copy=False))

        # SenseVoice-Small (ONNX 多語超低延遲)
        if self._sv_recognizer is not None:
            pad = np.zeros(2400, dtype=np.float32)
            padded = np.concatenate([pad, norm_audio, pad])
            stream = self._sv_recognizer.create_stream()
            stream.accept_waveform(16000, padded)
            self._sv_recognizer.decode_stream(stream)
            raw = stream.result.text or ""
            m_lang = LANG_TAG_RE.search(raw)
            lang = m_lang.group(1) if m_lang else (language if language in ("ja", "en") else "ja")
            cleaned = SENSEVOICE_TAG_RE.sub("", raw).strip()
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            if self._is_hallucination(cleaned, 0.0, 0.0):
                return ASRResult(text="", elapsed_ms=elapsed_ms, filtered=True, language=lang)
            return ASRResult(text=cleaned, elapsed_ms=elapsed_ms, filtered=False, language=lang)

        # Faster-Whisper (CUDA FP16)
        pad = np.zeros(4000, dtype=np.float32)
        padded_audio = np.concatenate([pad, norm_audio, pad])

        whisper_lang = language if language in ("ja", "en") else None
        prompt_parts: list[str] = []
        if whisper_lang == "en":
            prompt_parts.append("English livestream.")
            if initial_prompt.strip():
                cleaned_hint = initial_prompt.strip().rstrip("。、,. ") + "."
                prompt_parts.append(cleaned_hint)
        elif whisper_lang == "ja":
            prompt_parts.append("日本語のライブ配信。")
            if initial_prompt.strip():
                cleaned_hint = initial_prompt.strip().rstrip("。、,. ") + "。"
                prompt_parts.append(cleaned_hint)
        elif initial_prompt.strip():
            prompt_parts.append(initial_prompt.strip())
        full_prompt = " ".join(prompt_parts) if prompt_parts else None
        eff_hotwords = hotwords.strip() or None

        segments, info = self._model.transcribe(
            padded_audio,
            language=whisper_lang,
            beam_size=1 if fast_preview else 5,
            best_of=1,
            patience=1.0,
            temperature=0.0 if fast_preview else (0.0, 0.2),
            repetition_penalty=1.10,
            no_repeat_ngram_size=3,
            compression_ratio_threshold=2.4,
            vad_filter=False,
            condition_on_previous_text=False,
            no_speech_threshold=0.90,
            initial_prompt=full_prompt,
            hotwords=eff_hotwords,
        )

        detected_lang = whisper_lang or getattr(info, "language", "ja") or "ja"
        texts: list[str] = []
        logprobs: list[float] = []
        for seg in segments:
            seg_text = seg.text.strip()
            if self._is_hallucination(seg_text, seg.avg_logprob, seg.no_speech_prob):
                continue
            texts.append(seg_text)
            logprobs.append(float(seg.avg_logprob))

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        joiner = " " if detected_lang == "en" else ""
        final_text = joiner.join(texts).strip()
        mean_lp = sum(logprobs) / len(logprobs) if logprobs else 0.0
        return ASRResult(
            text=final_text,
            elapsed_ms=elapsed_ms,
            filtered=(not final_text),
            avg_logprob=mean_lp,
            language=detected_lang,
        )
