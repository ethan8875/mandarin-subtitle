"""極速純文字串流翻譯引擎：支援本機 Ollama（無 JSON Schema 開銷、固定 num_ctx 不重載）與雲端 OpenAI-compatible API。"""
from __future__ import annotations

from collections import deque
import json
import re
import threading
import time
from typing import Callable

import requests

from app.glossary import GlossaryManager

THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
SPECIAL_TOKEN_RE = re.compile(r"<\|[^|]+\|>")
CMD_LEAK_RE = re.compile(r"\s*/+\s*(?:no_)?(?:think|speak|talk|reply|output|translate)\b.*$", re.IGNORECASE)
MULTI_SLASH_RE = re.compile(r"/{2,}|\\{2,}")
REFINE_TAG = "[修正前句]"

SYSTEM_PROMPT = """你是一位專精日本 VTuber 與多語實況直播的即時口譯字幕員。
請將以下語音辨識句子翻譯成自然、口語、道地的台灣繁體中文。

規則：
1. 第一行只輸出「目前這句」的繁體中文翻譯本身，絕對不要加解釋、引號、斜線多重翻譯（只選最自然的一個詞）。
2. 【人名保留日文原樣】：所有 VTuber 與日本成員的名字一律維持日文，不要翻成中文！
   - 唸全名留全名（例如「猫汰つな」）；只唸名字或暱稱留那個稱呼（例如「つな」「ぺこら」）；只唸姓氏留姓氏。
3. 保留直播口語語氣與情緒，依上下文自然修正語音辨識偶爾出現的同音錯字。
4. 若提供「專有名詞對照表」，必須遵守指定的單一詞彙。
5. 上一句可能是半句先翻譯的。只有當「目前這句」明顯揭露上一句意思翻錯、或需要補齊關鍵語意時，才在第二行輸出：[修正前句] 修正後的完整繁中譯文（不要加任何說明、前綴字或重複日文原文）。如果上一句大致正確就絕對不要輸出第二行。"""


def list_ollama_models(base_url: str = "http://127.0.0.1:11434", timeout: float = 1.0) -> list[str]:
    try:
        resp = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return [m["name"] for m in data.get("models", []) if "name" in m]
    except Exception:
        return []


class OllamaTranslator:
    """純文字極速串流翻譯（最低首字延遲 TTFT），支援本機 Ollama 與雲端 OpenAI-compatible API。"""

    def __init__(
        self,
        backend: str = "ollama",
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen3:4b-instruct-2507-q4_K_M",
        cloud_api_url: str = "https://generativelanguage.googleapis.com/v1beta/openai",
        cloud_api_key: str = "",
        cloud_api_model: str = "gemini-2.5-flash",
        glossary: GlossaryManager | None = None,
        context_size: int = 2,
        disable_thinking: bool = True,
        retroactive_refine: bool = True,
    ) -> None:
        self.backend = backend
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.cloud_api_url = cloud_api_url.rstrip("/")
        self.cloud_api_key = cloud_api_key
        self.cloud_api_model = cloud_api_model
        self.glossary = glossary
        self.context_size = max(0, context_size)
        self.disable_thinking = disable_thinking
        self.retroactive_refine = retroactive_refine
        self.auto_title_hint: str = ""
        self.glossary_enabled = True
        self._history: deque[tuple[str, str]] = deque(maxlen=max(2, context_size))
        self._session = requests.Session()

    @property
    def active_model_label(self) -> str:
        return self.cloud_api_model if self.backend == "cloud_api" else self.model

    def clear_history(self) -> None:
        self._history.clear()

    def _build_user_prompt(self, jp_text: str, low_confidence: bool = False) -> str:
        """靜態 → 半靜態 → 動態順序排版，最大化 Ollama KV-Cache 前綴命中率。"""
        parts: list[str] = []
        pinned_sources: set[str] = set()

        if self.auto_title_hint.strip():
            parts.append(f"【目前直播標題】{self.auto_title_hint.strip()}")
            if self.glossary_enabled and self.glossary is not None:
                pinned = self.glossary.match(self.auto_title_hint, max_entries=8)
                if pinned:
                    pinned_sources = {e.source for e in pinned}
                    parts.append("【本場固定名詞】\n" + self.glossary.format_for_prompt(pinned))

        if self.context_size > 0 and self._history:
            ctx_lines = [f"原：{jp}\n中：{zh}" for jp, zh in list(self._history)[-self.context_size :]]
            parts.append("【前文脈絡】\n" + "\n".join(ctx_lines))

        if self.glossary_enabled and self.glossary is not None:
            ctx_jp = [jp for jp, _ in self._history]
            matched = [
                e for e in self.glossary.match(jp_text, context_texts=ctx_jp, max_entries=10)
                if e.source not in pinned_sources
            ]
            if matched:
                parts.append("【本句相關名詞】\n" + self.glossary.format_for_prompt(matched[:6]))

        if low_confidence:
            parts.append(f"【目前這句（請留意同音錯字並自然翻譯）】\n{jp_text}")
        else:
            parts.append(f"【目前這句】\n{jp_text}")
        return "\n\n".join(parts)

    @staticmethod
    def _strip_think(text: str) -> str:
        cleaned = THINK_BLOCK_RE.sub("", text)
        if "<think>" in cleaned:
            cleaned = cleaned.split("<think>", 1)[0]
        cleaned = SPECIAL_TOKEN_RE.sub("", cleaned)
        cleaned = MULTI_SLASH_RE.sub("", cleaned)
        return cleaned

    @classmethod
    def _clean_line(cls, line: str) -> str:
        line = CMD_LEAK_RE.sub("", line)
        line = MULTI_SLASH_RE.sub("", line)
        return line.strip(" /\\「」\"'")

    @classmethod
    def _parse_response(cls, raw: str, allow_refine: bool, prev_zh: str = "") -> tuple[str, str | None]:
        cleaned = cls._strip_think(raw).strip()
        if not cleaned:
            return "", None

        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        if not lines:
            return "", None

        current_zh = cls._clean_line(lines[0])
        refined_prev: str | None = None
        if allow_refine and len(lines) >= 2:
            for ln in lines[1:]:
                if REFINE_TAG in ln:
                    candidate = ln.split(REFINE_TAG, 1)[1].strip(" ：:")
                    # 防止小模型偶爾重複「修正後的上一句：」標籤
                    for bad_prefix in ("修正後的上一句：", "修正後的上一句:", "修正後：", "修正後:"):
                        if bad_prefix in candidate:
                            candidate = candidate.split(bad_prefix, 1)[1].strip()
                    candidate = cls._clean_line(candidate)
                    # 若修正結果為空、與原句相同、或誤把本句貼成前句，則忽略不亂改
                    if candidate and candidate != prev_zh and candidate != current_zh:
                        refined_prev = candidate
                    break
        return current_zh, refined_prev

    def translate_stream(
        self,
        jp_text: str,
        on_partial: Callable[[str], None] | None = None,
        low_confidence: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> tuple[str, str | None, int]:
        """純文字極速串流翻譯，回傳 (繁中翻譯 zh, 修正前句或 None, 耗時毫秒)。"""
        t0 = time.perf_counter()
        can_refine = self.retroactive_refine and len(self._history) >= 1
        user_prompt = self._build_user_prompt(jp_text, low_confidence=low_confidence)

        if self.backend == "cloud_api":
            accumulated, err = self._call_cloud_api(user_prompt, on_partial, cancel_event)
        else:
            accumulated, err = self._call_ollama(user_prompt, on_partial, cancel_event)

        if err:
            return f"[翻譯連線錯誤：{err}]", None, int((time.perf_counter() - t0) * 1000)

        if cancel_event is not None and cancel_event.is_set():
            return "", None, int((time.perf_counter() - t0) * 1000)

        prev_zh = self._history[-1][1] if self._history else ""
        final_zh, refined_prev = self._parse_response(accumulated, allow_refine=can_refine, prev_zh=prev_zh)

        if refined_prev and self._history:
            prev_jp, _ = self._history[-1]
            self._history[-1] = (prev_jp, refined_prev)
        if final_zh:
            self._history.append((jp_text, final_zh))

        elapsed = int((time.perf_counter() - t0) * 1000)
        return final_zh, refined_prev, elapsed

    def _call_ollama(
        self,
        user_prompt: str,
        on_partial: Callable[[str], None] | None,
        cancel_event: threading.Event | None,
    ) -> tuple[str, str | None]:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]
        # 非 instruct 版 Qwen3（如 qwen3:4b）的 Ollama template 會強制補上 <think>，
        # 透過 assistant prefill 空思考區塊減少偷跑思考
        model_l = self.model.lower()
        if self.disable_thinking and "qwen3" in model_l and "instruct" not in model_l:
            messages.append({"role": "assistant", "content": "<think>\n\n</think>\n\n"})

        payload: dict = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": 0.25,
                "num_ctx": 2048,
                "num_predict": 160,
                "repeat_penalty": 1.15,
                "stop": ["</think>", "<|im_end|>", "<|endoftext|>", "/no_think", "/no_speak", "/ no_think", "/ no_speak", "///"],
            },
            "keep_alive": "60m",
        }
        if self.disable_thinking:
            payload["think"] = False

        try:
            return self._run_ollama_stream(payload, on_partial, cancel_event), None
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 400 and "think" in payload:
                payload.pop("think", None)
                try:
                    return self._run_ollama_stream(payload, on_partial, cancel_event), None
                except Exception as exc2:
                    return "", str(exc2)
            return "", str(exc)
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                return "", None
            return "", str(exc)

    def _run_ollama_stream(
        self,
        payload: dict,
        on_partial: Callable[[str], None] | None,
        cancel_event: threading.Event | None,
    ) -> str:
        accumulated = ""
        last_emitted = ""
        with self._session.post(
            f"{self.base_url}/api/chat",
            json=payload,
            stream=True,
            timeout=(5, 20),
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines(decode_unicode=True):
                if cancel_event is not None and cancel_event.is_set():
                    break
                if not line:
                    continue
                data = json.loads(line)
                chunk = data.get("message", {}).get("content", "")
                if chunk:
                    accumulated += chunk
                    if on_partial:
                        preview, _ = self._parse_response(accumulated, allow_refine=False)
                        if preview and preview != last_emitted and REFINE_TAG not in preview:
                            last_emitted = preview
                            on_partial(preview)
                if data.get("done"):
                    break
        return accumulated

    def _call_cloud_api(
        self,
        user_prompt: str,
        on_partial: Callable[[str], None] | None,
        cancel_event: threading.Event | None,
    ) -> tuple[str, str | None]:
        if not self.cloud_api_key.strip():
            return "", "請先在設定面板填入雲端 API Key"
        url = f"{self.cloud_api_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.cloud_api_key.strip()}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.cloud_api_model.strip(),
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.25,
            "max_tokens": 160,
            "stream": True,
        }
        accumulated = ""
        last_emitted = ""
        try:
            with self._session.post(url, headers=headers, json=payload, stream=True, timeout=(6, 20)) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines(decode_unicode=True):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    data = json.loads(data_str)
                    delta = data.get("choices", [{}])[0].get("delta", {}).get("content", "")
                    if delta:
                        accumulated += delta
                        if on_partial:
                            preview, _ = self._parse_response(accumulated, allow_refine=False)
                            if preview and preview != last_emitted and REFINE_TAG not in preview:
                                last_emitted = preview
                                on_partial(preview)
            return accumulated, None
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                return "", None
            return "", str(exc)
