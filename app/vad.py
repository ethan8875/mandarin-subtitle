"""極速低延遲 VAD 斷句模組（Stateful Silero ONNX + 連續環形預錄 + 前端動態 AGC + 靜音重置防漂移）。"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
import urllib.request
import numpy as np

from app.config import BASE_DIR

SILERO_MODEL_PATH = BASE_DIR / "models" / "silero_vad.onnx"
SILERO_DOWNLOAD_URL = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512  # 32ms @ 16kHz (Silero VAD 原生窗長)
CONTEXT_SAMPLES = 64
PRE_ROLL_FRAMES = 18  # ~576ms 連續句首預錄，防止日文輕聲子音與句首 1~2 字被切掉
JP_PREVIEW_INTERVAL_SEC = 0.45  # 說話過程中每 0.45s 送出日文即時預覽（逐詞浮現，不重複呼叫翻譯）

_COMPLETE_ENDINGS = ("。", "！", "？", "!", "?", "ね", "よ", "な", "た", "だ", "です", "ます", "かな", "よね", "ぞ", "わ", "草", "じゃん", "でしょ", "かも")
# 日文自然半句／段落結尾：遇到這些連接詞或逗號代表前半句已成段落，不需硬拖等整句講完
_CLAUSE_ENDINGS = ("、", "けど", "けれど", "けどさ", "から", "ので", "のに", "って", "けども", "だし", "てさ", "てね")
_EN_COMPLETE_ENDINGS = (".", "!", "?")
_EN_CLAUSE_ENDINGS = (",", " but", " because", " so", " though", " right", " wait")

# 段落切分設定：半句或一句講到段落（自然氣口或子句結尾）就切出翻譯，每段只翻一次絕不重翻三次
SPEED_PRESETS = {
    "fast": {"silence_end_sec": 0.24, "max_speech_sec": 3.6, "min_speech_sec": 0.16},
    "balanced": {"silence_end_sec": 0.28, "max_speech_sec": 4.2, "min_speech_sec": 0.16},
    "complete": {"silence_end_sec": 0.50, "max_speech_sec": 6.5, "min_speech_sec": 0.25},
}


@dataclass
class VADEvent:
    utterance_id: int
    audio: np.ndarray
    is_final: bool


class AdaptiveVADSegmenter:
    """
    使用 faster-whisper 內建 Silero VAD ONNX 模型，維持跨幀 LSTM 隱藏狀態 (h, c, context)：
    - 永不清空的 576ms 連續環形預錄緩衝 + 雙門檻遲滯，防句首吃字。
    - 前端輕量動態音量追蹤（Streaming AGC），低音量也能穩定觸發。
    - 連續靜音 2 秒自動重置 LSTM 狀態，根治長時間看台漂移漏句。
    - 採單句俐落切分（0.28s 停頓即送出），徹底避免長句反覆重翻三次的閱讀疲勞。
    """

    def __init__(self, speed: str = "balanced", threshold: float = 0.38, silence_end_sec: float = 0.45) -> None:
        self.threshold = threshold
        self.speed = speed if speed in SPEED_PRESETS else "balanced"
        self.base_silence_sec = max(0.20, min(1.00, float(silence_end_sec)))
        self._vad_session = None
        self._vad_input_names: set[str] = set()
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
        self._last_preview_samples = 0
        self._next_utt_id = 1
        self._current_utt_id = 0
        self._hangover_override_sec: float | None = None
        self._clause_split_utt_id: int = 0
        self._idle_silence_frames = 0
        self._running_rms = 0.06
        self.last_prob: float = 0.0
        self.last_rms: float = 0.0

    def _init_silero(self) -> None:
        """直接以 onnxruntime 載入獨立的 models/silero_vad.onnx，完全不依賴 faster-whisper。"""
        try:
            import onnxruntime as ort

            if not SILERO_MODEL_PATH.exists():
                SILERO_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
                urllib.request.urlretrieve(SILERO_DOWNLOAD_URL, str(SILERO_MODEL_PATH))

            opts = ort.SessionOptions()
            opts.inter_op_num_threads = 1
            opts.intra_op_num_threads = 1
            self._vad_session = ort.InferenceSession(
                str(SILERO_MODEL_PATH),
                providers=["CPUExecutionProvider"],
                sess_options=opts,
            )
            self._vad_input_names = {inp.name for inp in self._vad_session.get_inputs()}
        except Exception:
            self._vad_session = None
            self._vad_input_names = set()

    def set_speed(self, speed: str) -> None:
        if speed in SPEED_PRESETS:
            self.speed = speed

    def set_threshold(self, threshold: float) -> None:
        self.threshold = max(0.1, min(0.95, float(threshold)))

    def set_silence_sec(self, sec: float) -> None:
        self.base_silence_sec = max(0.20, min(1.00, float(sec)))

    def set_hangover_hint(
        self,
        text_jp: str,
        utterance_id: int = 0,
        is_preview: bool = False,
        language: str = "ja",
    ) -> None:
        """依日文／英文預覽的段落結尾動態決定切句時機：
        - 半句／段落已成形（逗號、句尾詞、連接詞）就縮短氣口門檻，立刻切出翻譯。
        - 若連講不停但預覽已達完整半句段落，主動觸發半句切分。
        """
        t = text_jp.strip()
        if not t:
            self._hangover_override_sec = None
            return
        if language == "en":
            tl = t.lower()
            words = len(tl.split())
            if tl.endswith(_EN_COMPLETE_ENDINGS):
                self._hangover_override_sec = max(0.16, self.base_silence_sec - 0.14)
                if is_preview and utterance_id and words >= 6:
                    self._clause_split_utt_id = utterance_id
            elif tl.endswith(_EN_CLAUSE_ENDINGS):
                self._hangover_override_sec = max(0.16, self.base_silence_sec - 0.12)
                if is_preview and utterance_id and words >= 9:
                    self._clause_split_utt_id = utterance_id
            else:
                self._hangover_override_sec = None
            return

        if t.endswith(_COMPLETE_ENDINGS):
            self._hangover_override_sec = max(0.16, self.base_silence_sec - 0.14)
            if is_preview and utterance_id and len(t) >= 10:
                self._clause_split_utt_id = utterance_id
        elif t.endswith(_CLAUSE_ENDINGS):
            # 半句段落已講完：只要極短氣口即可切出先翻，下一句再視語意決定要不要修正前句
            self._hangover_override_sec = max(0.16, self.base_silence_sec - 0.12)
            if is_preview and utterance_id and len(t) >= 13:
                self._clause_split_utt_id = utterance_id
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
        self._last_preview_samples = 0
        self._hangover_override_sec = None
        self._clause_split_utt_id = 0
        self._idle_silence_frames = 0
        self._running_rms = 0.06
        self.last_prob = 0.0

    def _speech_prob(self, frame: np.ndarray) -> float:
        rms = float(np.sqrt(np.mean(frame * frame)))
        self.last_rms = rms
        if rms > 0.002:
            self._running_rms = 0.96 * self._running_rms + 0.04 * rms
        vad_gain = min(6.0, max(1.0, 0.08 / max(self._running_rms, 0.004)))
        vad_frame = np.clip(frame * vad_gain, -1.0, 1.0).astype(np.float32, copy=False)

        if self._vad_session is not None:
            try:
                inp = np.concatenate([self._ctx, vad_frame]).reshape(1, FRAME_SAMPLES + CONTEXT_SAMPLES).astype(np.float32)
                self._ctx = vad_frame[-CONTEXT_SAMPLES:].copy()
                if "state" in self._vad_input_names:
                    # Silero v5/v6 單一 state tensor 格式 (2, 1, 128)
                    state = np.concatenate([self._h, self._c], axis=0)
                    out, new_state = self._vad_session.run(
                        None,
                        {"input": inp, "state": state, "sr": np.array(SAMPLE_RATE, dtype=np.int64)},
                    )
                    self._h = new_state[:1]
                    self._c = new_state[1:2]
                else:
                    # faster-whisper 內建 Silero 格式 (input, h, c)
                    out, self._h, self._c = self._vad_session.run(
                        None,
                        {"input": inp, "h": self._h, "c": self._c},
                    )
                prob = float(out.reshape(-1)[0])
                self.last_prob = prob
                return prob
            except Exception:
                pass
        prob = min(1.0, float(np.sqrt(np.mean(vad_frame * vad_frame))) * 18.0)
        self.last_prob = prob
        return prob

    def feed_events(self, chunk: np.ndarray) -> list[VADEvent]:
        """輸入 16kHz float32 音訊，依自然停頓切分出單句定稿事件（不重複輸出多餘草稿）。"""
        if chunk.size == 0:
            return []

        preset = SPEED_PRESETS[self.speed]
        effective_silence_sec = (
            self._hangover_override_sec
            if self._hangover_override_sec is not None
            else self.base_silence_sec
        )
        silence_end_samples = int(effective_silence_sec * SAMPLE_RATE)
        max_speech_samples = int(preset["max_speech_sec"] * SAMPLE_RATE)
        min_speech_samples = int(preset["min_speech_sec"] * SAMPLE_RATE)
        preview_interval_samples = int(JP_PREVIEW_INTERVAL_SEC * SAMPLE_RATE)
        preview_guard_samples = int(0.35 * SAMPLE_RATE)
        mid_pause_samples = int(max(0.16, self.base_silence_sec * 0.55) * SAMPLE_RATE)
        mid_speech_samples = int(1.6 * SAMPLE_RATE)
        min_clause_split_samples = int(1.35 * SAMPLE_RATE)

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
                    self._idle_silence_frames = 0
                    self._current_utt_id = self._next_utt_id
                    self._next_utt_id += 1
                    self._hangover_override_sec = None
                    take_n = min(len(self._ring), max(8, min(PRE_ROLL_FRAMES, self._frames_since_last_end + 4)))
                    ring_list = list(self._ring)
                    self._speech_frames = ring_list[-take_n:]
                    self._speech_samples = FRAME_SAMPLES
                    self._silence_samples = 0
                    self._last_preview_samples = 0
                elif prob < 0.12:
                    self._idle_silence_frames += 1
                    if self._idle_silence_frames >= 64:
                        self._h.fill(0.0)
                        self._c.fill(0.0)
                        self._idle_silence_frames = 0
                else:
                    self._idle_silence_frames = 0
            else:
                self._speech_frames.append(frame)
                is_speech = prob >= keep_th
                if is_speech:
                    self._speech_samples += FRAME_SAMPLES
                    self._silence_samples = 0
                else:
                    self._silence_samples += FRAME_SAMPLES

                clause_split_ready = (
                    self._clause_split_utt_id == self._current_utt_id
                    and self._speech_samples >= min_clause_split_samples
                )
                reached_end = (
                    self._silence_samples >= silence_end_samples
                    or (self._speech_samples >= mid_speech_samples and self._silence_samples >= mid_pause_samples)
                    or clause_split_ready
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
                    self._last_preview_samples = 0
                    self._frames_since_last_end = 0
                    self._hangover_override_sec = None
                    self._clause_split_utt_id = 0
                elif (
                    is_speech
                    and (self._speech_samples - self._last_preview_samples) >= preview_interval_samples
                    and (max_speech_samples - self._speech_samples) >= preview_guard_samples
                ):
                    # 說話過程中每 0.45 秒送出日文即時預覽（僅更新日文原文，不觸發中文重翻）
                    self._last_preview_samples = self._speech_samples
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
