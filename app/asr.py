"""Faster-Whisper GPU 日文語音辨識引擎（含防幻覺與歌回雜訊過濾）。"""
from __future__ import annotations

import gc
import os
from pathlib import Path
import re
import sys
import time
from dataclasses import dataclass

import numpy as np

# Whisper 在靜音、BGM 或歌聲時常見的日文幻覺字串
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


@dataclass
class ASRResult:
    text: str
    elapsed_ms: int
    filtered: bool = False
    avg_logprob: float = 0.0


def _apply_soft_agc(audio_16k: np.ndarray, target_rms: float = 0.085) -> np.ndarray:
    """輕量級自動增益正規化 (AGC)：提亮輕聲細語、防尖叫破音，且不產生降噪頻譜失真。"""
    if audio_16k.size == 0:
        return audio_16k
    rms = float(np.sqrt(np.mean(audio_16k * audio_16k)))
    if rms < 1e-4:
        return audio_16k
    # 限制增益倍率在 0.4x ~ 4.5x，避免把純底噪放大
    gain = max(0.4, min(4.5, target_rms / rms))
    scaled = audio_16k * gain
    peak = float(np.max(np.abs(scaled)))
    if peak > 0.92:
        scaled = np.tanh(scaled / 0.92) * 0.92
    return scaled.astype(np.float32, copy=False)


class WhisperASR:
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

    def unload(self) -> None:
        """釋放目前載入的 Whisper 模型與顯存，供熱切換模型使用。"""
        self._model = None
        gc.collect()

    def reload(self, new_model_name: str) -> None:
        """安全卸載舊模型並載入新模型。"""
        self.unload()
        self.model_name = new_model_name
        self.load()

    def load(self) -> None:
        register_cuda_dlls()
        from faster_whisper import WhisperModel

        try:
            self._model = WhisperModel(
                self.model_name,
                device=self.device,
                compute_type=self.compute_type,
            )
        except Exception:
            # 若 CUDA 初始化失敗則自動降級到 CPU int8，避免整個工具崩潰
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
        if no_speech_prob > 0.78:
            return True
        if len(cleaned) == 1 and avg_logprob < -0.95:
            return True
        if avg_logprob < -1.25 and len(cleaned) <= 12:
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
        fast_draft: bool = False,
    ) -> ASRResult:
        if self._model is None:
            self.load()

        t0 = time.perf_counter()
        # 輕量 AGC 自動平衡音量（輕聲提亮、尖叫限幅）+ 前後各補 0.25 秒靜音緩衝
        norm_audio = _apply_soft_agc(audio_16k.astype(np.float32, copy=False))
        pad = np.zeros(4000, dtype=np.float32)
        padded_audio = np.concatenate([pad, norm_audio, pad])

        # 文獻保護：anime-whisper 傳入 initial_prompt 會引發嚴重幻覺，自動強制設為 None
        is_anime_whisper = "anime-whisper" in self.model_name.lower()
        if is_anime_whisper:
            full_prompt = None
            eff_hotwords = None
        else:
            prompt_parts = ["日本語のライブ配信。"]
            if initial_prompt.strip():
                cleaned_hint = initial_prompt.strip().rstrip("。、,. ") + "。"
                prompt_parts.append(cleaned_hint)
            full_prompt = " ".join(prompt_parts)
            eff_hotwords = hotwords.strip() or None

        segments, _ = self._model.transcribe(
            padded_audio,
            language="ja",
            beam_size=1 if fast_draft else 3,
            best_of=1,
            patience=1.0,
            temperature=0.0,
            repetition_penalty=1.10,
            no_repeat_ngram_size=3,
            compression_ratio_threshold=2.2,
            vad_filter=False,
            condition_on_previous_text=False,
            no_speech_threshold=0.72,
            initial_prompt=full_prompt,
            hotwords=eff_hotwords,
        )

        texts: list[str] = []
        logprobs: list[float] = []
        for seg in segments:
            seg_text = seg.text.strip()
            if self._is_hallucination(seg_text, seg.avg_logprob, seg.no_speech_prob):
                continue
            texts.append(seg_text)
            logprobs.append(float(seg.avg_logprob))

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        final_text = "".join(texts).strip()
        mean_lp = sum(logprobs) / len(logprobs) if logprobs else 0.0
        return ASRResult(
            text=final_text,
            elapsed_ms=elapsed_ms,
            filtered=(not final_text),
            avg_logprob=mean_lp,
        )
