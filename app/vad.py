"""自適應動態 VAD 斷句模組（Stateful Silero ONNX + 連續環形預錄 + 日文語法自適應停頓 + 1.0s 滾動增量預覽）。"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import numpy as np

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512  # 32ms @ 16kHz (Silero VAD 原生窗長)
CONTEXT_SAMPLES = 64
DRAFT_INTERVAL_SEC = 2.2  # 長句預覽間隔：兼顧首字速度，並大幅減少長句重複改寫頻率
PRE_ROLL_FRAMES = 18  # ~576ms 連續句首預錄，防止日文輕聲子音與句首 1~2 字被切掉

# 日文句尾語法判斷（SOV 結構：收尾助詞/句號縮短等待；未完助詞/接續詞延長等待避免切斷動詞）
_COMPLETE_ENDINGS = ("。", "！", "？", "!", "?", "ね", "よ", "な", "た", "だ", "です", "ます", "かな", "よね", "ぞ", "わ", "草")
_INCOMPLETE_ENDINGS = ("は", "が", "を", "に", "で", "と", "て", "って", "けど", "けれど", "から", "のに", "ので", "ば", "たら", "、", "…")

SPEED_PRESETS = {
    "fast": {"silence_end_sec": 0.35, "max_speech_sec": 5.0, "min_speech_sec": 0.16},
    "balanced": {"silence_end_sec": 0.46, "max_speech_sec": 7.0, "min_speech_sec": 0.18},
    "complete": {"silence_end_sec": 0.72, "max_speech_sec": 9.5, "min_speech_sec": 0.35},
}


@dataclass
class VADEvent:
    utterance_id: int
    audio: np.ndarray
    is_final: bool


class AdaptiveVADSegmenter:
    """
    使用 faster-whisper 內建 Silero VAD ONNX 模型，維持跨幀 LSTM 隱藏狀態 (h, c, context)。
    - 永不清空的 576ms 連續環形預錄緩衝 + 雙門檻遲滯，防句首吃字。
    - 支援日文語法自適應停頓 (Linguistic Adaptive Hangover)。
    - 每 1.0 秒送出滾動預覽 (Draft)，講完送出完整定稿 (Final)。
    """

    def __init__(self, speed: str = "balanced", threshold: float = 0.38) -> None:
        self.threshold = threshold
        self.speed = speed if speed in SPEED_PRESETS else "balanced"
        self._vad_session = None
        self._init_silero()

        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._ctx = np.zeros(CONTEXT_SAMPLES, dtype=np.float32)

        self._residual = np.zeros(0, dtype=np.float32)
        self._ring: deque[np.ndarray] = deque(maxlen=PRE_ROLL_FRAMES)
        self._frames_since_last_end = PRE_ROLL_FRAMES

        self._speech_frames: list[np.ndarray] = []
        self._in_speech = False
        self._speech_samples = 0
        self._silence_samples = 0
        self._last_draft_samples = 0
        self._next_utt_id = 1
        self._current_utt_id = 0
        self._hangover_override_sec: float | None = None
        self.last_prob: float = 0.0
        self.last_rms: float = 0.0

    def _init_silero(self) -> None:
        try:
            from faster_whisper.vad import get_vad_model

            model = get_vad_model()
            self._vad_session = getattr(model, "session", None)
        except Exception:
            self._vad_session = None

    def set_speed(self, speed: str) -> None:
        if speed in SPEED_PRESETS:
            self.speed = speed

    def set_threshold(self, threshold: float) -> None:
        self.threshold = max(0.1, min(0.95, float(threshold)))

    def set_hangover_hint(self, draft_jp: str) -> None:
        """根據目前草稿的日文句尾動態調整停頓等待秒數。"""
        t = draft_jp.strip()
        if not t:
            self._hangover_override_sec = None
            return
        if t.endswith(_INCOMPLETE_ENDINGS):
            self._hangover_override_sec = 0.68
        elif t.endswith(_COMPLETE_ENDINGS):
            self._hangover_override_sec = 0.34
        else:
            self._hangover_override_sec = None

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._ctx = np.zeros(CONTEXT_SAMPLES, dtype=np.float32)
        self._residual = np.zeros(0, dtype=np.float32)
        self._ring.clear()
        self._frames_since_last_end = PRE_ROLL_FRAMES
        self._speech_frames.clear()
        self._in_speech = False
        self._speech_samples = 0
        self._silence_samples = 0
        self._last_draft_samples = 0
        self._hangover_override_sec = None
        self.last_prob = 0.0

    def _speech_prob(self, frame: np.ndarray) -> float:
        rms = float(np.sqrt(np.mean(frame * frame)))
        self.last_rms = rms
        if self._vad_session is not None:
            try:
                inp = np.concatenate([self._ctx, frame]).reshape(1, FRAME_SAMPLES + CONTEXT_SAMPLES).astype(np.float32)
                self._ctx = frame[-CONTEXT_SAMPLES:].copy()
                out, self._h, self._c = self._vad_session.run(
                    None,
                    {"input": inp, "h": self._h, "c": self._c},
                )
                prob = float(out.reshape(-1)[0])
                self.last_prob = prob
                return prob
            except Exception:
                pass
        prob = min(1.0, rms * 18.0)
        self.last_prob = prob
        return prob

    def feed_events(self, chunk: np.ndarray) -> list[VADEvent]:
        """輸入 16kHz float32 音訊，回傳增量預覽 (is_final=False) 與定稿 (is_final=True) 事件清單。"""
        if chunk.size == 0:
            return []

        preset = SPEED_PRESETS[self.speed]
        effective_silence_sec = (
            self._hangover_override_sec
            if self._hangover_override_sec is not None
            else preset["silence_end_sec"]
        )
        silence_end_samples = int(effective_silence_sec * SAMPLE_RATE)
        max_speech_samples = int(preset["max_speech_sec"] * SAMPLE_RATE)
        min_speech_samples = int(preset["min_speech_sec"] * SAMPLE_RATE)
        draft_interval_samples = int(DRAFT_INTERVAL_SEC * SAMPLE_RATE)
        draft_guard_samples = int(0.6 * SAMPLE_RATE)
        mid_pause_samples = int(0.34 * SAMPLE_RATE)
        mid_speech_samples = int(3.8 * SAMPLE_RATE)

        start_th = max(0.15, self.threshold - 0.05)
        keep_th = max(0.10, self.threshold - 0.14)

        data = np.concatenate([self._residual, chunk]) if self._residual.size else chunk
        events: list[VADEvent] = []

        offset = 0
        total = data.size
        while offset + FRAME_SAMPLES <= total:
            frame = data[offset : offset + FRAME_SAMPLES]
            offset += FRAME_SAMPLES

            self._ring.append(frame)
            prob = self._speech_prob(frame)

            if not self._in_speech:
                self._frames_since_last_end += 1
                if prob >= start_th:
                    self._in_speech = True
                    self._current_utt_id = self._next_utt_id
                    self._next_utt_id += 1
                    self._hangover_override_sec = None
                    take_n = min(len(self._ring), max(8, min(PRE_ROLL_FRAMES, self._frames_since_last_end + 4)))
                    ring_list = list(self._ring)
                    self._speech_frames = ring_list[-take_n:]
                    self._speech_samples = FRAME_SAMPLES
                    self._silence_samples = 0
                    self._last_draft_samples = 0
            else:
                self._speech_frames.append(frame)
                is_speech = prob >= keep_th
                if is_speech:
                    self._speech_samples += FRAME_SAMPLES
                    self._silence_samples = 0
                else:
                    self._silence_samples += FRAME_SAMPLES

                reached_end = (
                    self._silence_samples >= silence_end_samples
                    or (self._speech_samples >= mid_speech_samples and self._silence_samples >= mid_pause_samples)
                    or self._speech_samples >= max_speech_samples
                )
                if reached_end:
                    if self._speech_samples >= min_speech_samples:
                        events.append(
                            VADEvent(
                                utterance_id=self._current_utt_id,
                                audio=np.concatenate(self._speech_frames),
                                is_final=True,
                            )
                        )
                    self._speech_frames.clear()
                    self._in_speech = False
                    self._speech_samples = 0
                    self._silence_samples = 0
                    self._last_draft_samples = 0
                    self._frames_since_last_end = 0
                    self._hangover_override_sec = None
                elif (
                    is_speech
                    and (self._speech_samples - self._last_draft_samples) >= draft_interval_samples
                    and (max_speech_samples - self._speech_samples) >= draft_guard_samples
                ):
                    self._last_draft_samples = self._speech_samples
                    events.append(
                        VADEvent(
                            utterance_id=self._current_utt_id,
                            audio=np.concatenate(self._speech_frames),
                            is_final=False,
                        )
                    )

        self._residual = data[offset:]
        return events

    def feed(self, chunk: np.ndarray) -> list[np.ndarray]:
        return [ev.audio for ev in self.feed_events(chunk) if ev.is_final]
