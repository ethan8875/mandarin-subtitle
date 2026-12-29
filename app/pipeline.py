"""即時字幕雙執行緒平行管線：AudioCapture -> AdaptiveVAD -> ASRWorker -> LLMWorker (LA-2 + GER + 串流取消)。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import queue
import threading
import time
from typing import Callable

import numpy as np

from app.asr import WhisperASR
from app.audio_capture import ChromeAudioCapture, LoopbackAudioCapture
from app.config import AppConfig
from app.diarizer import OnlineSpeakerDiarizer
from app.glossary import GlossaryManager
from app.translator import OllamaTranslator
from app.vad import AdaptiveVADSegmenter, VADEvent


def _longest_common_prefix(a: str, b: str) -> str:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return a[:i]


@dataclass
class CaptionItem:
    id: int
    timestamp: str
    jp: str
    zh: str
    is_final: bool
    asr_ms: int = 0
    translate_ms: int = 0
    is_refinement: bool = False
    speaker_tag: str = ""
    speaker_color: str = ""


@dataclass
class _LLMJob:
    utterance_id: int
    timestamp: str
    jp: str
    is_final: bool
    asr_ms: int
    low_confidence: bool
    speaker_tag: str = ""
    speaker_color: str = ""


class CaptionPipeline:
    """
    2-Stage 平行架構（消除 ASR 與 LLM 串行等待）：
    - ASRWorker：專責 Whisper GPU 辨識、LocalAgreement-2 穩定草稿、日文語法停頓回饋給 VAD。
    - LLMWorker：專責 Ollama 串流翻譯；若同句定稿抵達而草稿仍在生成，立刻中斷草稿讓定稿優先輸出。
    """

    def __init__(
        self,
        config: AppConfig,
        glossary: GlossaryManager,
        on_caption: Callable[[CaptionItem], None],
        on_status: Callable[[str], None],
    ) -> None:
        self.config = config
        self.glossary = glossary
        self.on_caption = on_caption
        self.on_status = on_status

        self._running = False
        self._paused = False
        self._stop_event = threading.Event()

        # Stage 1: VAD -> ASR 佇列（定稿優先於草稿）
        self._asr_final_q: queue.Queue[VADEvent] = queue.Queue(maxsize=8)
        self._asr_draft_lock = threading.Lock()
        self._asr_latest_draft: VADEvent | None = None
        self._asr_work_ev = threading.Event()

        # Stage 2: ASR -> LLM 佇列（定稿優先於草稿，並可即時中斷進行中的草稿）
        self._llm_final_q: queue.Queue[_LLMJob] = queue.Queue(maxsize=8)
        self._llm_draft_lock = threading.Lock()
        self._llm_latest_draft: _LLMJob | None = None
        self._llm_work_ev = threading.Event()
        self._active_draft_cancel = threading.Event()
        self._active_draft_utt_id: int = -1

        # LocalAgreement-2 (LA-2) 草稿狀態追蹤
        self._la_utt_id: int = -1
        self._la_prev_hyp: str = ""
        self._la_last_sent_len: int = 0

        self._last_final_item: CaptionItem | None = None
        self._last_jp_for_prompt: str = ""
        self._auto_title: str = ""
        self._warmup_until: float = 0.0
        self._pending_whisper_model: str | None = None
        self._pending_audio_restart: bool = False
        self._active_audio_sig: tuple[str, int | None] = (config.audio_mode, config.audio_device_index)

        self.vad = AdaptiveVADSegmenter(
            speed="balanced",
            threshold=config.vad_threshold,
        )
        self.asr = WhisperASR(
            model_name=config.whisper_model,
            device=config.whisper_device,
            compute_type=config.whisper_compute_type,
            filter_singing_hallucinations=config.filter_singing_hallucinations,
        )
        self.diarizer = OnlineSpeakerDiarizer()
        self.translator = OllamaTranslator(
            backend=config.translator_backend,
            base_url=config.ollama_url,
            model=config.ollama_model,
            cloud_api_url=config.cloud_api_url,
            cloud_api_key=config.cloud_api_key,
            cloud_api_model=config.cloud_api_model,
            glossary=glossary,
            context_size=config.context_sentences,
            disable_thinking=config.disable_thinking,
            retroactive_refine=config.retroactive_refine,
            structured_json_output=config.structured_json_output,
        )
        self.translator.glossary_enabled = config.glossary_enabled

        self._capture: ChromeAudioCapture | LoopbackAudioCapture | None = None
        self._asr_thread: threading.Thread | None = None
        self._llm_thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    def set_auto_title(self, title: str) -> None:
        if title and title != self._auto_title:
            self._auto_title = title
            self.translator.auto_title_hint = title

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self.vad.reset()
            self._drain_queues()
            self._active_draft_cancel.set()
            self.on_status("已暫停辨識")
        else:
            self.on_status("即時翻譯運行中")

    def apply_config(self, cfg: AppConfig) -> None:
        self.config = cfg
        self.vad.set_speed("balanced")
        self.vad.set_threshold(cfg.vad_threshold)
        self.asr.filter_singing_hallucinations = cfg.filter_singing_hallucinations

        # 熱切換 Whisper 模型：不需重開程式，自動排程給 ASRWorker 釋放舊顯存並載入新模型
        if cfg.whisper_model != self.asr.model_name:
            if self._running:
                self._pending_whisper_model = cfg.whisper_model
                self._asr_work_ev.set()
            else:
                self.asr.unload()
                self.asr.model_name = cfg.whisper_model

        # 熱切換音訊裝置（自動 / 實體裝置）
        new_audio_sig = (cfg.audio_mode, cfg.audio_device_index)
        if new_audio_sig != self._active_audio_sig:
            self._active_audio_sig = new_audio_sig
            if self._running:
                self._pending_audio_restart = True
                self._asr_work_ev.set()

        self.translator.backend = cfg.translator_backend
        self.translator.base_url = cfg.ollama_url.rstrip("/")
        self.translator.model = cfg.ollama_model
        self.translator.cloud_api_url = cfg.cloud_api_url.rstrip("/")
        self.translator.cloud_api_key = cfg.cloud_api_key
        self.translator.cloud_api_model = cfg.cloud_api_model
        self.translator.context_size = cfg.context_sentences
        self.translator.disable_thinking = cfg.disable_thinking
        self.translator.retroactive_refine = cfg.retroactive_refine
        self.translator.structured_json_output = cfg.structured_json_output
        self.translator.glossary_enabled = cfg.glossary_enabled

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._paused = False
        self._stop_event.clear()
        self.vad.reset()
        self._drain_queues()
        self._last_final_item = None
        self._last_jp_for_prompt = ""
        self._la_utt_id = -1
        self._la_prev_hyp = ""
        self._la_last_sent_len = 0

        self._asr_thread = threading.Thread(target=self._asr_worker_loop, name="ASRWorker", daemon=True)
        self._llm_thread = threading.Thread(target=self._llm_worker_loop, name="LLMWorker", daemon=True)
        self._asr_thread.start()
        self._llm_thread.start()

    def stop(self) -> None:
        self._running = False
        self._stop_event.set()
        self._active_draft_cancel.set()
        self._asr_work_ev.set()
        self._llm_work_ev.set()
        if self._capture is not None:
            self._capture.stop()
            self._capture = None
        self._drain_queues()
        if self._asr_thread and self._asr_thread.is_alive():
            self._asr_thread.join(timeout=3.0)
        if self._llm_thread and self._llm_thread.is_alive():
            self._llm_thread.join(timeout=3.0)
        self.on_status("已停止")

    def _drain_queues(self) -> None:
        for q in (self._asr_final_q, self._llm_final_q):
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
        with self._asr_draft_lock:
            self._asr_latest_draft = None
        with self._llm_draft_lock:
            self._llm_latest_draft = None

    def _on_audio_chunk(self, chunk_16k: np.ndarray) -> None:
        if self._paused or self._stop_event.is_set() or time.monotonic() < self._warmup_until:
            return
        events = self.vad.feed_events(chunk_16k)
        for ev in events:
            if ev.is_final:
                with self._asr_draft_lock:
                    if self._asr_latest_draft and self._asr_latest_draft.utterance_id == ev.utterance_id:
                        self._asr_latest_draft = None
                if self._asr_final_q.full():
                    try:
                        self._asr_final_q.get_nowait()
                    except queue.Empty:
                        pass
                try:
                    self._asr_final_q.put_nowait(ev)
                except queue.Full:
                    pass
            else:
                with self._asr_draft_lock:
                    self._asr_latest_draft = ev
            self._asr_work_ev.set()

    def _pop_next_asr_event(self) -> VADEvent | None:
        try:
            return self._asr_final_q.get_nowait()
        except queue.Empty:
            pass
        with self._asr_draft_lock:
            d = self._asr_latest_draft
            self._asr_latest_draft = None
            return d

    def _enqueue_llm_job(self, job: _LLMJob) -> None:
        if job.is_final:
            # 若 LLM 正在翻譯這一句的舊草稿，立刻發出取消訊號讓定稿秒插隊
            if self._active_draft_utt_id == job.utterance_id:
                self._active_draft_cancel.set()
            with self._llm_draft_lock:
                if self._llm_latest_draft and self._llm_latest_draft.utterance_id == job.utterance_id:
                    self._llm_latest_draft = None
            if self._llm_final_q.full():
                try:
                    self._llm_final_q.get_nowait()
                except queue.Empty:
                    pass
            try:
                self._llm_final_q.put_nowait(job)
            except queue.Full:
                pass
        else:
            with self._llm_draft_lock:
                self._llm_latest_draft = job
        self._llm_work_ev.set()

    def _pop_next_llm_job(self) -> _LLMJob | None:
        try:
            return self._llm_final_q.get_nowait()
        except queue.Empty:
            pass
        with self._llm_draft_lock:
            d = self._llm_latest_draft
            self._llm_latest_draft = None
            return d

    def _start_capture(self) -> str:
        if self._capture is not None:
            self._capture.stop()
            self._capture = None
        if self.config.audio_mode == "chrome_only":
            self._capture = ChromeAudioCapture(
                on_audio_chunk=self._on_audio_chunk,
                on_error=lambda msg: self.on_status(msg),
            )
            src_tag = "僅 Chrome 音訊"
        else:
            self._capture = LoopbackAudioCapture(
                on_audio_chunk=self._on_audio_chunk,
                device_index=self.config.audio_device_index,
                on_error=lambda msg: self.on_status(msg),
            )
            src_tag = "系統音訊"
        self._warmup_until = time.monotonic() + 0.5
        self._capture.start()
        return src_tag

    def _asr_worker_loop(self) -> None:
        self.on_status(f"正在載入 Whisper 模型 ({self.config.whisper_model})...")
        try:
            if self.asr.model_name != self.config.whisper_model:
                self.asr.reload(self.config.whisper_model)
            else:
                self.asr.load()
        except Exception as exc:
            self.on_status(f"Whisper 載入失敗：{exc}")
            self._running = False
            return

        if self._stop_event.is_set():
            return

        src_tag = self._start_capture()
        self.on_status(
            f"運行中（{src_tag}） | Whisper: {self.asr.model_name} | {self.translator.active_model_label}"
        )

        while not self._stop_event.is_set():
            # 檢查是否有待執行的熱切換（模型或音訊裝置）
            if self._pending_whisper_model is not None:
                target_m = self._pending_whisper_model
                self._pending_whisper_model = None
                self.on_status(f"正在切換 Whisper 模型 ({target_m})...")
                try:
                    self._drain_queues()
                    self.asr.reload(target_m)
                    self.on_status(
                        f"已切換模型 | Whisper: {self.asr.model_name} | {self.translator.active_model_label}"
                    )
                except Exception as exc:
                    self.on_status(f"切換 Whisper 模型失敗：{exc}")
                continue

            if self._pending_audio_restart:
                self._pending_audio_restart = False
                self.vad.reset()
                self._drain_queues()
                src_tag = self._start_capture()
                self.on_status(
                    f"已切換音訊（{src_tag}） | Whisper: {self.asr.model_name} | {self.translator.active_model_label}"
                )
                continue

            ev = self._pop_next_asr_event()
            if ev is None:
                self._asr_work_ev.wait(timeout=0.2)
                self._asr_work_ev.clear()
                continue

            if self._paused:
                continue

            is_draft = not ev.is_final
            try:
                hints: list[str] = []
                if self._auto_title:
                    hints.append(self._auto_title[:50])
                if self._last_jp_for_prompt:
                    hints.append(self._last_jp_for_prompt[-40:])
                prompt_hint = " ".join(hints)
                hotwords = self.glossary.get_hotwords(self._auto_title)

                asr_res = self.asr.transcribe(
                    ev.audio,
                    initial_prompt=prompt_hint,
                    hotwords=hotwords,
                    fast_draft=is_draft,
                )
                if asr_res.filtered or not asr_res.text:
                    continue

                corrected_jp = self.glossary.correct_jp_text(asr_res.text)
                ts = datetime.now().strftime("%H:%M:%S")

                if is_draft:
                    # 1. 回饋給 VAD 做日文語法自適應停頓（未完助詞延長、收尾詞縮短）
                    self.vad.set_hangover_hint(corrected_jp)

                    # 2. LocalAgreement-2 (LA-2) 草稿穩定化：比對相鄰兩次草稿，避免重複呼叫 LLM 與閃爍
                    if self._la_utt_id != ev.utterance_id:
                        self._la_utt_id = ev.utterance_id
                        self._la_prev_hyp = corrected_jp
                        self._la_last_sent_len = 0
                        # 第一次草稿達 5 字以上即可先送出，壓低首字延遲
                        if len(corrected_jp) < 5:
                            continue
                        send_jp = corrected_jp
                    else:
                        stable = _longest_common_prefix(self._la_prev_hyp, corrected_jp)
                        self._la_prev_hyp = corrected_jp
                        # 僅當新講出的日文明顯增加（>= 10 字）時才更新草稿翻譯，減少長句反覆改寫
                        if len(corrected_jp) < self._la_last_sent_len + 10 and len(stable) < self._la_last_sent_len + 8:
                            continue
                        send_jp = corrected_jp
                    self._la_last_sent_len = len(send_jp)
                else:
                    self._last_jp_for_prompt = corrected_jp
                    send_jp = corrected_jp

                # 多人連動說話者辨識（若開啟）
                spk_tag, spk_color = ("", "")
                if self.config.enable_diarization and not is_draft:
                    spk_tag, spk_color = self.diarizer.identify(ev.audio)

                # 立即推送日文原文至畫面（若純日文模式則直接結束）
                if self.config.display_mode == "jp_only":
                    done_item = CaptionItem(
                        id=ev.utterance_id,
                        timestamp=ts,
                        jp=send_jp,
                        zh="",
                        is_final=ev.is_final,
                        asr_ms=asr_res.elapsed_ms,
                        speaker_tag=spk_tag,
                        speaker_color=spk_color,
                    )
                    if ev.is_final:
                        self._last_final_item = done_item
                    self.on_caption(done_item)
                    continue

                self.on_caption(
                    CaptionItem(
                        id=ev.utterance_id,
                        timestamp=ts,
                        jp=send_jp,
                        zh="...",
                        is_final=False,
                        asr_ms=asr_res.elapsed_ms,
                        speaker_tag=spk_tag,
                        speaker_color=spk_color,
                    )
                )

                self._enqueue_llm_job(
                    _LLMJob(
                        utterance_id=ev.utterance_id,
                        timestamp=ts,
                        jp=send_jp,
                        is_final=ev.is_final,
                        asr_ms=asr_res.elapsed_ms,
                        low_confidence=(asr_res.avg_logprob < -0.55),
                        speaker_tag=spk_tag,
                        speaker_color=spk_color,
                    )
                )
            except Exception as exc:
                self.on_status(f"語音辨識發生錯誤：{exc}")

    def _llm_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            job = self._pop_next_llm_job()
            if job is None:
                self._llm_work_ev.wait(timeout=0.2)
                self._llm_work_ev.clear()
                continue

            if self._paused:
                continue

            is_draft = not job.is_final
            cancel_ev: threading.Event | None = None
            if is_draft:
                self._active_draft_cancel.clear()
                self._active_draft_utt_id = job.utterance_id
                cancel_ev = self._active_draft_cancel
            else:
                self._active_draft_utt_id = -1

            try:
                def _on_partial(partial_zh: str) -> None:
                    if not self._stop_event.is_set() and (cancel_ev is None or not cancel_ev.is_set()):
                        self.on_caption(
                            CaptionItem(
                                id=job.utterance_id,
                                timestamp=job.timestamp,
                                jp=job.jp,
                                zh=partial_zh,
                                is_final=False,
                                asr_ms=job.asr_ms,
                                speaker_tag=job.speaker_tag,
                                speaker_color=job.speaker_color,
                            )
                        )

                final_zh, refined_prev_zh, tr_ms = self.translator.translate_stream(
                    job.jp,
                    on_partial=_on_partial,
                    is_draft=is_draft,
                    low_confidence=job.low_confidence,
                    cancel_event=cancel_ev,
                )

                if cancel_ev is not None and cancel_ev.is_set():
                    continue
                if not final_zh:
                    continue

                if (not is_draft) and refined_prev_zh and self._last_final_item is not None:
                    updated_prev = CaptionItem(
                        id=self._last_final_item.id,
                        timestamp=self._last_final_item.timestamp,
                        jp=self._last_final_item.jp,
                        zh=refined_prev_zh,
                        is_final=True,
                        asr_ms=self._last_final_item.asr_ms,
                        translate_ms=self._last_final_item.translate_ms,
                        is_refinement=True,
                        speaker_tag=self._last_final_item.speaker_tag,
                        speaker_color=self._last_final_item.speaker_color,
                    )
                    self.on_caption(updated_prev)

                done_item = CaptionItem(
                    id=job.utterance_id,
                    timestamp=job.timestamp,
                    jp=job.jp,
                    zh=final_zh,
                    is_final=job.is_final,
                    asr_ms=job.asr_ms,
                    translate_ms=tr_ms,
                    speaker_tag=job.speaker_tag,
                    speaker_color=job.speaker_color,
                )
                if job.is_final:
                    self._last_final_item = done_item
                self.on_caption(done_item)

                tag = "預覽" if is_draft else ("已修正前句" if refined_prev_zh else "定稿")
                self.on_status(
                    f"運行中（{tag}） | ASR {job.asr_ms}ms + 翻譯 {tr_ms}ms | {self.translator.active_model_label}"
                )
            except Exception as exc:
                self.on_status(f"翻譯發生錯誤：{exc}")
            finally:
                if is_draft:
                    self._active_draft_utt_id = -1
