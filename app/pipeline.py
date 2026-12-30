"""即時字幕雙執行緒平行管線：日文 0.45s 逐詞即時預覽 + 最新優先純文字極速翻譯（絕不卡 ...）。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import queue
import re
import threading
import time
from typing import Callable

import numpy as np

from app.asr import WhisperASR
from app.audio_capture import ChromeAudioCapture, LoopbackAudioCapture
from app.config import AppConfig
from app.glossary import GlossaryManager
from app.translator import OllamaTranslator
from app.vad import AdaptiveVADSegmenter, VADEvent


_JA_KANA_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")
_CJK_RE = re.compile(r"[\u4E00-\u9FFF]")
_EN_WORD_RE = re.compile(r"[A-Za-z]{2,}")


def detect_language_from_title(title: str) -> str | None:
    """從 Chrome 直播標題快速推斷主要語種（零耗時）：
    - 含日文平假名／片假名 → 'ja'
    - 無假名與漢字、且含英文單詞（>=2 詞或 >=8 字母）→ 'en'
    - 無法判斷（例如只有 'APEX'）→ None（交給首句語音自動偵測並鎖定）
    """
    t = title.strip()
    if not t:
        return None
    if _JA_KANA_RE.search(t):
        return "ja"
    if _CJK_RE.search(t):
        return None
    words = [w for w in _EN_WORD_RE.findall(t) if w.lower() not in ("youtube", "twitch", "live", "stream")]
    if len(words) >= 2 or sum(len(w) for w in words) >= 8:
        return "en"
    return None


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


@dataclass
class _LLMJob:
    utterance_id: int
    timestamp: str
    text: str
    language: str
    asr_ms: int
    low_confidence: bool


class CaptionPipeline:
    """
    2-Stage 平行架構：
    - 說話過程中每 0.45s 即時更新「日文逐詞預覽」（不呼叫翻譯，零重翻疲勞）。
    - 講完一句立刻送入「最新優先」翻譯佇列（最多只保留畫面可見句數，自動丟棄已捲出畫面的舊句，徹底解決卡 ...）。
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

        # ASR 佇列：定稿永遠優先於日文預覽；預覽只保留最新一筆
        self._asr_final_q: queue.Queue[VADEvent] = queue.Queue(maxsize=6)
        self._asr_preview_lock = threading.Lock()
        self._asr_latest_preview: VADEvent | None = None
        self._asr_work_ev = threading.Event()

        # LLM 佇列：只保留最新 max_lines 句，自動丟棄已捲出畫面的過期舊句
        self._llm_lock = threading.Lock()
        self._llm_pending: list[_LLMJob] = []
        self._llm_work_ev = threading.Event()

        self._last_final_item: CaptionItem | None = None
        self._last_jp_for_prompt: str = ""
        self._auto_title: str = ""
        self._detected_stream_lang: str | None = None
        self._warmup_until: float = 0.0
        self._pending_asr_model: str | None = None
        self._pending_audio_restart: bool = False
        self._active_audio_sig: tuple[str, int | None] = (config.audio_mode, config.audio_device_index)

        self.vad = AdaptiveVADSegmenter(
            speed="balanced",
            threshold=config.vad_threshold,
            silence_end_sec=config.vad_silence_sec,
        )
        self.asr = WhisperASR(
            model_name=config.whisper_model,
            device=config.whisper_device,
            compute_type=config.whisper_compute_type,
            filter_singing_hallucinations=config.filter_singing_hallucinations,
        )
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
            self._detected_stream_lang = detect_language_from_title(title)

    def _effective_asr_language(self) -> str:
        pref = self.config.asr_language
        if pref in ("ja", "en"):
            return pref
        if self._detected_stream_lang in ("ja", "en"):
            return self._detected_stream_lang
        return "auto"

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self.vad.reset()
            self._drain_queues()
            self.on_status("已暫停辨識")
        else:
            self.on_status("即時翻譯運行中")

    def apply_config(self, cfg: AppConfig) -> None:
        self.config = cfg
        self.vad.set_speed("balanced")
        self.vad.set_threshold(cfg.vad_threshold)
        self.vad.set_silence_sec(cfg.vad_silence_sec)
        self.asr.filter_singing_hallucinations = cfg.filter_singing_hallucinations

        if cfg.whisper_model != self.asr.model_name:
            if self._running:
                self._pending_asr_model = cfg.whisper_model
                self._asr_work_ev.set()
            else:
                self.asr.unload()
                self.asr.model_name = cfg.whisper_model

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

        self._asr_thread = threading.Thread(target=self._asr_worker_loop, name="ASRWorker", daemon=True)
        self._llm_thread = threading.Thread(target=self._llm_worker_loop, name="LLMWorker", daemon=True)
        self._asr_thread.start()
        self._llm_thread.start()

    def stop(self) -> None:
        self._running = False
        self._stop_event.set()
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
        while not self._asr_final_q.empty():
            try:
                self._asr_final_q.get_nowait()
            except queue.Empty:
                break
        with self._asr_preview_lock:
            self._asr_latest_preview = None
        with self._llm_lock:
            self._llm_pending.clear()

    def _on_audio_chunk(self, chunk_16k: np.ndarray) -> None:
        if self._paused or self._stop_event.is_set() or time.monotonic() < self._warmup_until:
            return
        for ev in self.vad.feed_events(chunk_16k):
            if ev.is_final:
                with self._asr_preview_lock:
                    if self._asr_latest_preview and self._asr_latest_preview.utterance_id == ev.utterance_id:
                        self._asr_latest_preview = None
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
                with self._asr_preview_lock:
                    self._asr_latest_preview = ev
            self._asr_work_ev.set()

    def _pop_next_asr_event(self) -> VADEvent | None:
        try:
            return self._asr_final_q.get_nowait()
        except queue.Empty:
            pass
        with self._asr_preview_lock:
            ev = self._asr_latest_preview
            self._asr_latest_preview = None
            return ev

    def _enqueue_llm_job(self, job: _LLMJob) -> None:
        max_keep = max(1, min(3, self.config.max_lines))
        with self._llm_lock:
            self._llm_pending.append(job)
            # 自動丟棄已捲出畫面的過期舊句，永遠優先翻譯眼前看得到的句子
            if len(self._llm_pending) > max_keep:
                self._llm_pending = self._llm_pending[-max_keep:]
        self._llm_work_ev.set()

    def _pop_next_llm_job(self) -> _LLMJob | None:
        with self._llm_lock:
            if not self._llm_pending:
                return None
            return self._llm_pending.pop(0)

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
        self.on_status(f"正在載入語音辨識模型 ({self.config.whisper_model})...")
        try:
            if self.asr.model_name != self.config.whisper_model:
                self.asr.reload(self.config.whisper_model)
            else:
                self.asr.load()
        except Exception as exc:
            self.on_status(f"語音辨識模型載入失敗：{exc}")
            self._running = False
            return

        if self._stop_event.is_set():
            return

        src_tag = self._start_capture()
        self.on_status(f"運行中（{src_tag}） | {self.asr.model_name} | {self.translator.active_model_label}")

        while not self._stop_event.is_set():
            if self._pending_asr_model is not None:
                target_m = self._pending_asr_model
                self._pending_asr_model = None
                self.on_status(f"正在熱切換語音辨識模型 ({target_m})...")
                try:
                    self._drain_queues()
                    self.asr.reload(target_m)
                    self.on_status(
                        f"已切換模型 | {self.asr.model_name} | {self.translator.active_model_label}"
                    )
                except Exception as exc:
                    self.on_status(f"切換模型失敗：{exc}")
                continue

            if self._pending_audio_restart:
                self._pending_audio_restart = False
                self.vad.reset()
                self._drain_queues()
                src_tag = self._start_capture()
                self.on_status(
                    f"已切換音訊（{src_tag}） | {self.asr.model_name} | {self.translator.active_model_label}"
                )
                continue

            ev = self._pop_next_asr_event()
            if ev is None:
                self._asr_work_ev.wait(timeout=0.15)
                self._asr_work_ev.clear()
                continue

            if self._paused:
                continue

            is_preview = not ev.is_final
            try:
                # 注意：絕不把原始直播標題（含日期如 2026.12、表情符號）塞進 Whisper initial_prompt，
                # 否則靜音或短音段會把標題文字當成前一句話而產生「2026年12月」幻覺。
                # 標題僅用於萃取乾淨的詞彙表 hotwords（如成員名）與交給 Ollama 翻譯脈絡。
                prompt_hint = self._last_jp_for_prompt[-40:] if self._last_jp_for_prompt else ""
                hotwords = self.glossary.get_hotwords(self._auto_title)
                eff_lang = self._effective_asr_language()

                asr_res = self.asr.transcribe(
                    ev.audio,
                    initial_prompt=prompt_hint,
                    hotwords=hotwords,
                    fast_preview=is_preview,
                    language=eff_lang,
                )
                if asr_res.filtered or not asr_res.text:
                    continue

                # 自動模式若標題無法判斷，依第一句完整語音偵測結果鎖定該場直播語言
                if (
                    not is_preview
                    and self.config.asr_language == "auto"
                    and self._detected_stream_lang is None
                    and asr_res.language in ("ja", "en")
                ):
                    self._detected_stream_lang = asr_res.language

                corrected_text = (
                    self.glossary.correct_jp_text(asr_res.text)
                    if asr_res.language == "ja"
                    else asr_res.text
                )
                ts = datetime.now().strftime("%H:%M:%S")

                # 日文／英文逐詞即時預覽：只更新原文不呼叫翻譯，同時通知 VAD 若已形成半句段落就立刻切出翻譯
                if is_preview:
                    if asr_res.language in ("ja", "en"):
                        self.vad.set_hangover_hint(
                            corrected_text,
                            utterance_id=ev.utterance_id,
                            is_preview=True,
                            language=asr_res.language,
                        )
                    if self.config.display_mode != "zh_only":
                        self.on_caption(
                            CaptionItem(
                                id=ev.utterance_id,
                                timestamp=ts,
                                jp=corrected_text,
                                zh="",
                                is_final=False,
                                asr_ms=asr_res.elapsed_ms,
                            )
                        )
                    continue

                self._last_jp_for_prompt = corrected_text
                if asr_res.language in ("ja", "en"):
                    self.vad.set_hangover_hint(
                        corrected_text,
                        utterance_id=ev.utterance_id,
                        is_preview=False,
                        language=asr_res.language,
                    )

                if self.config.display_mode == "jp_only":
                    done_item = CaptionItem(
                        id=ev.utterance_id,
                        timestamp=ts,
                        jp=corrected_text,
                        zh="",
                        is_final=True,
                        asr_ms=asr_res.elapsed_ms,
                    )
                    self._last_final_item = done_item
                    self.on_caption(done_item)
                    continue

                # 立即顯示完整日文原文（不放礙眼的「...」佔位符，等中文首字 0.1 秒內直接流進來）
                self.on_caption(
                    CaptionItem(
                        id=ev.utterance_id,
                        timestamp=ts,
                        jp=corrected_text,
                        zh="",
                        is_final=False,
                        asr_ms=asr_res.elapsed_ms,
                    )
                )

                self._enqueue_llm_job(
                    _LLMJob(
                        utterance_id=ev.utterance_id,
                        timestamp=ts,
                        text=corrected_text,
                        language=asr_res.language,
                        asr_ms=asr_res.elapsed_ms,
                        low_confidence=(asr_res.avg_logprob < -0.55),
                    )
                )
            except Exception as exc:
                self.on_status(f"語音辨識發生錯誤：{exc}")

    def _llm_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            job = self._pop_next_llm_job()
            if job is None:
                self._llm_work_ev.wait(timeout=0.15)
                self._llm_work_ev.clear()
                continue

            if self._paused:
                continue

            try:
                def _on_partial(partial_zh: str) -> None:
                    if not self._stop_event.is_set():
                        self.on_caption(
                            CaptionItem(
                                id=job.utterance_id,
                                timestamp=job.timestamp,
                                jp=job.text,
                                zh=partial_zh,
                                is_final=False,
                                asr_ms=job.asr_ms,
                            )
                        )

                final_zh, refined_prev_zh, tr_ms = self.translator.translate_stream(
                    job.text,
                    on_partial=_on_partial,
                    low_confidence=job.low_confidence,
                )
                if not final_zh:
                    continue

                if refined_prev_zh and self._last_final_item is not None:
                    updated_prev = CaptionItem(
                        id=self._last_final_item.id,
                        timestamp=self._last_final_item.timestamp,
                        jp=self._last_final_item.jp,
                        zh=refined_prev_zh,
                        is_final=True,
                        asr_ms=self._last_final_item.asr_ms,
                        translate_ms=self._last_final_item.translate_ms,
                        is_refinement=True,
                    )
                    self.on_caption(updated_prev)

                done_item = CaptionItem(
                    id=job.utterance_id,
                    timestamp=job.timestamp,
                    jp=job.text,
                    zh=final_zh,
                    is_final=True,
                    asr_ms=job.asr_ms,
                    translate_ms=tr_ms,
                )
                self._last_final_item = done_item
                self.on_caption(done_item)

                self.on_status(
                    f"運行中 | ASR {job.asr_ms}ms + 翻譯 {tr_ms}ms | {self.translator.active_model_label}"
                )
            except Exception as exc:
                self.on_status(f"翻譯發生錯誤：{exc}")
