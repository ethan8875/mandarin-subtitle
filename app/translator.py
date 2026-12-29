"""多後端即時串流翻譯引擎：支援本機 Ollama（含 JSON Schema 結構化輸出）與雲端 OpenAI-compatible API。"""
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
PARTIAL_ZH_JSON_RE = re.compile(r'"zh"\s*:\s*"((?:[^"\\]|\\.)*)')
REFINE_TAG = "[修正前句]"

OLLAMA_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "zh": {"type": "string"},
        "fix_prev": {"type": "string"},
    },
    "required": ["zh"],
}

SYSTEM_PROMPT = """你是一位專精日本 VTuber 直播（雜談、遊戲實況、歌回）的即時口譯字幕員。
請將以下日文語音辨識句子翻譯成自然、口語、道地的台灣繁體中文。

規則：
1. 只輸出「目前這句」的繁體中文翻譯本身，絕對不要加解釋、引號、斜線多重翻譯（例如不要寫「大招 / 終極技能」，只選最自然的一個詞）。
2. 【人名保留日文原樣】：所有 VTuber 與日本成員的名字一律維持日文，不要翻成中文！
   - 唸全名就保留全名（例如「猫汰つな」留「猫汰つな」）。
   - 只唸名字或暱稱就只保留那個稱呼（例如只唸「つな」「ぺこら」「ひなーの」就留「つな」「ぺこら」「ひなーの」，不要硬補姓氏）。
   - 只唸姓氏就只保留姓氏（例如只唸「猫汰」就留「猫汰」）。
3. 保留 VTuber 直播的口語語氣、吐槽與情緒，不要翻成生硬書面語。
4. 若提供「專有名詞對照表」，請遵守指定的單一詞彙；並參考「前文脈絡」與「直播標題」修正語音辨識偶爾出現的同音錯字。
5. 若要求 JSON 格式，輸出 {"zh": "目前這句的繁體中文", "fix_prev": ""}；只有當目前這句明顯揭露上一句翻錯時才在 fix_prev 填入修正後的上一句，否則留空字串。
6. 若為純文字格式，第一行輸出目前這句的繁體中文；只有當上一句明顯翻錯時才在第二行加上「[修正前句] 修正後的上一句」。"""


def list_ollama_models(base_url: str = "http://127.0.0.1:11434", timeout: float = 1.0) -> list[str]:
    """查詢本機 Ollama 已安裝的所有模型名稱。"""
    try:
        resp = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return [m["name"] for m in data.get("models", []) if "name" in m]
    except Exception:
        return []


class OllamaTranslator:
    """同時支援本機 Ollama（含 JSON Schema 結構化串流）與雲端 OpenAI-compatible API。"""

    def __init__(
        self,
        backend: str = "ollama",
        base_url: str = "http://127.0.0.1:11434",
        model: str = "gemma4:12b",
        cloud_api_url: str = "https://generativelanguage.googleapis.com/v1beta/openai",
        cloud_api_key: str = "",
        cloud_api_model: str = "gemini-2.5-flash",
        glossary: GlossaryManager | None = None,
        context_size: int = 4,
        disable_thinking: bool = True,
        retroactive_refine: bool = True,
        structured_json_output: bool = True,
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
        self.structured_json_output = structured_json_output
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
            ctx_lines = [f"日：{jp}\n中：{zh}" for jp, zh in list(self._history)[-self.context_size :]]
            parts.append("【前文脈絡（最後一筆為上一句）】\n" + "\n".join(ctx_lines))

        if self.glossary_enabled and self.glossary is not None:
            ctx_jp = [jp for jp, _ in self._history]
            matched = [
                e for e in self.glossary.match(jp_text, context_texts=ctx_jp, max_entries=12)
                if e.source not in pinned_sources
            ]
            if matched:
                parts.append("【本句相關名詞】\n" + self.glossary.format_for_prompt(matched[:8]))

        if low_confidence:
            parts.append(f"【目前這句（語音辨識信心偏低，請留意同音錯字並依上下文自然翻譯）】\n{jp_text}")
        else:
            parts.append(f"【目前這句（請翻譯成繁體中文）】\n{jp_text}")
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
    def _extract_streaming_json_zh(cls, raw: str) -> str:
        """在 JSON 尚未完全收尾前，即時抽出 "zh" 欄位的值供串流顯示。"""
        m = PARTIAL_ZH_JSON_RE.search(raw)
        if not m:
            return ""
        frag = m.group(1)
        # 處理常見 JSON 跳脫字元
        frag = frag.replace('\\"', '"').replace("\\n", " ").replace("\\\\", "\\")
        return cls._clean_line(frag)

    @classmethod
    def _parse_response(cls, raw: str, allow_refine: bool) -> tuple[str, str | None]:
        cleaned = cls._strip_think(raw).strip()
        if not cleaned:
            return "", None

        # 優先嘗試解析結構化 JSON 輸出
        if cleaned.startswith("{"):
            try:
                obj = json.loads(cleaned)
                if isinstance(obj, dict) and "zh" in obj:
                    zh = cls._clean_line(str(obj.get("zh", "")))
                    fp_raw = str(obj.get("fix_prev", "") or "").strip()
                    fp = cls._clean_line(fp_raw) if (allow_refine and fp_raw) else None
                    return zh, fp
            except Exception:
                # 若 JSON 被截斷，仍抽出 zh 欄位
                zh_partial = cls._extract_streaming_json_zh(cleaned)
                if zh_partial:
                    return zh_partial, None

        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        if not lines:
            return "", None

        current_zh = cls._clean_line(lines[0])
        refined_prev: str | None = None

        if allow_refine and len(lines) >= 2:
            for ln in lines[1:]:
                if REFINE_TAG in ln:
                    candidate = cls._clean_line(ln.split(REFINE_TAG, 1)[1].strip(" ：:"))
                    if candidate:
                        refined_prev = candidate
                    break

        return current_zh, refined_prev

    def translate_stream(
        self,
        jp_text: str,
        on_partial: Callable[[str], None] | None = None,
        is_draft: bool = False,
        low_confidence: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> tuple[str, str | None, int]:
        t0 = time.perf_counter()
        can_refine = (not is_draft) and self.retroactive_refine and len(self._history) >= 1
        user_prompt = self._build_user_prompt(jp_text, low_confidence=low_confidence)

        if self.backend == "cloud_api":
            accumulated, err = self._call_cloud_api(user_prompt, on_partial, is_draft, cancel_event)
        else:
            accumulated, err = self._call_ollama(user_prompt, on_partial, is_draft, cancel_event)

        if err:
            return f"[翻譯連線錯誤：{err}]", None, int((time.perf_counter() - t0) * 1000)

        if cancel_event is not None and cancel_event.is_set():
            return "", None, int((time.perf_counter() - t0) * 1000)

        final_zh, refined_prev = self._parse_response(accumulated, allow_refine=can_refine)

        if not is_draft:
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
        is_draft: bool,
        cancel_event: threading.Event | None,
    ) -> tuple[str, str | None]:
        use_json = self.structured_json_output and (not is_draft)
        payload: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "stream": True,
            "options": {
                "temperature": 0.25,
                "num_ctx": 2048,
                "num_predict": 64 if is_draft else 220,
                "repeat_penalty": 1.15,
                "stop": ["<|im_end|>", "<|endoftext|>", "/no_think", "/no_speak", "/ no_think", "/ no_speak", "///"],
            },
            "keep_alive": "60m",
        }
        if self.disable_thinking:
            payload["think"] = False
        if use_json:
            payload["format"] = OLLAMA_JSON_SCHEMA

        try:
            return self._run_ollama_stream(payload, on_partial, use_json, cancel_event), None
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 400:
                payload.pop("format", None)
                payload.pop("think", None)
                try:
                    return self._run_ollama_stream(payload, on_partial, False, cancel_event), None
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
        is_json_mode: bool,
        cancel_event: threading.Event | None,
    ) -> str:
        accumulated = ""
        last_emitted = ""
        with self._session.post(
            f"{self.base_url}/api/chat",
            json=payload,
            stream=True,
            timeout=(5, 25),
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
                        preview = (
                            self._extract_streaming_json_zh(accumulated)
                            if is_json_mode
                            else self._parse_response(accumulated, allow_refine=False)[0]
                        )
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
        is_draft: bool,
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
            "max_tokens": 80 if is_draft else 220,
            "stream": True,
        }
        accumulated = ""
        last_emitted = ""
        try:
            with self._session.post(url, headers=headers, json=payload, stream=True, timeout=(6, 25)) as resp:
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
